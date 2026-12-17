"""Transfer colour statistics, never shapes, from the tilted project to a corrected portrait.

Unscored experiment. Geometry, artist corrections and the exposure map are
from the already committed acting project. There is no new landmark input.
"""

import argparse
import shutil
import time

import cv2
import numpy as np
from PIL import Image

from ..canvas import read_ora, render
from .session import WORK, check, digest, read, save, seal, utc, scoped
from .plates import rgb, rgba, changes
from .portrait_player import unroll, reconstruct, READING, CLOSED
from .mixer import EYES, GAZE

ROOT = WORK / "exploration"
CAST = ROOT / "cast-01"
ORIGIN = ROOT / "matte-03" / "wash.ora"
ROLES = {1: "hair", 2: "skin", 9: "collar", 10: "bow", 4: "iris"}
STOPS = [0.01, 0.07, 0.17, 0.28, 0.42, 0.56, 0.73, 0.87, 0.97, 0.99]


def smooth(x):
    k = np.clip(x, 0.0, 1.0)
    return k * k * (3.0 - 2.0 * k)


def lum(a):
    return 0.2989 * a[..., 0] + 0.587 * a[..., 1] + 0.114 * a[..., 2]


def distribution(path):
    """Record only robust tone samples. No image patches or contours."""
    size, layers = read_ora(path)
    plate = {int(item.name.split()[0]): item for item in layers}

    def matte(index):
        layer = plate[index]
        h, w = size[1], size[0]
        field = np.zeros((h, w), np.uint8)
        i, j = layer.y, layer.x
        field[i : i + layer.image.height, j : j + layer.image.width] = np.asarray(layer.image)[..., 3]
        return field

    check(all(i in plate for i in (*ROLES, 41, 42, 80)), "Unknown palette")
    pigment = rgb(render(size, layers))
    clear = matte(80) < 30
    samples = {}
    for code, k in ROLES.items():
        region = (matte(code) > 235) & clear
        if k == "iris":
            region &= (matte(42) < 52) & (matte(41) > 201)
        colors = np.float32(pigment[region])
        check(len(colors) > 450, "Too little evidence for " + k)
        luma = lum(colors)
        stops = np.quantile(luma, STOPS)
        step = []
        for level in stops:
            near = colors[abs(luma - level) < max(4.0, np.quantile(abs(luma - level), 0.046) + 0.5)]
            step.append(np.median(near, axis=0).round(2).tolist())
        samples[k] = dict(n=len(colors), stops=step)
    return dict(source_sha256=digest(path), levels=STOPS, materials=samples)


def interpolate(stops, quantiles):
    table = np.float32(stops)
    return np.stack([np.interp(quantiles, STOPS, c).astype(np.float32) for c in table.T], axis=2)


def sample_world(colour, mask):
    return np.round(np.median(colour[mask], axis=0), 2).tolist() if mask.any() else []


def scan_layer(book, gaze, region, xx, yy, cx, cy, dx, dy, guess, rx, ry, orig):
    """Recover the actual window visible through a descending eyelid, then
    register grain and catchlights against the original neutral layer.
    Restrict the search to one scalar (normalized eyeball size in pixels).
    The same scale must explain the vertical and horizontal displacements.
    """
    face, groups = book
    patch, point = groups[gaze]
    canvas = Image.new("L", face.size)
    canvas.paste(patch.getchannel("A"), point)
    cap = np.asarray(canvas)[region].astype(np.float32) / 255.0
    dense = cap > 0.707
    top = dense.argmax(axis=0)
    bottom = len(dense) - dense[::-1].argmax(axis=0)
    span = bottom - top
    row = np.arange(len(dense), dtype=np.float32)[:, None]
    fraction = (row - top) / np.maximum(4, span)
    # Use carrier alpha too: some outer columns have detached pencil lines.
    gate = (
        cap
        * smooth((span - 0.43 * ry) / (0.33 * ry))
        * smooth((fraction - 0.063) / 0.178)
        * smooth((1.06 - fraction) / 0.14)
    )
    center = abs(xx - cx - dx * guess) < 0.60 * rx
    valid = center & (gate > 0.75)
    check(valid.sum() > 72, "Closed eye registered as open")
    base = np.asarray(face.convert("L"), np.float32)
    current = lum(orig)[valid]
    # page.drawing() projections apply to local image coordinates before
    # the downward motion is converted to pixels.
    amount = 0.492 if gaze == "page centre" else 0.464
    width = 1.0 - 0.098 * amount
    height = 1.0 + 0.142 * amount
    scales = np.linspace(0.77, 1.24, 31, dtype=np.float32)[:, None] * guess
    x = cx + (xx[valid][None, :] - cx - dx * scales) * width
    y = cy + (yy[valid][None, :] - cy - dy * scales) * height
    candidates = cv2.remap(base, x.astype(np.float32), y.astype(np.float32), cv2.INTER_LINEAR)

    # Compare local texture. The overlying lid shadow can change luminance.
    def normalized(x):
        return (x - x.mean(axis=-1, keepdims=True)) / np.maximum(x.std(axis=-1, keepdims=True), 1.0)

    cost = np.mean(np.minimum(1.25, abs(normalized(candidates) - normalized(current))), axis=1)
    cost += 0.071 * ((scales[:, 0] / guess - 1.0) / 0.23) ** 2
    scale = float(scales[int(cost.argmin()), 0])
    return (
        gate,
        scale,
        dict(estimate=float(guess), used=scale, residual=float(cost.min()), samples=int(valid.sum())),
    )


def eye_colour(r, scope, view, eyes, palette, book):
    """A closed eye receives no iris plate. Move the open iris with the same
    measured pixel shift as the page scan. Only change existing marks."""
    check(not (set(eyes) & READING and set(eyes) & CLOSED), "Incompatible eyes")
    if set(eyes) & CLOSED:
        return Image.new("RGBA", view.size), []
    picture = rgb(view)
    result = Image.new("RGBA", view.size)
    samples = []
    scale = r["measurements"]["iris_sep"] / 225.0
    for side, (stats, match) in enumerate(zip(r["measurements"]["eyes"], r["eyes"], strict=True)):
        cx = stats["x"] + match["translation"][0]
        cy = stats["y"] + match["translation"][1]
        rx, ry = stats["rx"], stats["ry"]
        active = set(eyes) & READING
        x0, y0 = cx, cy
        fit = {}
        if active:
            gaze = next(iter(active))
            dx, dy = r["actions"]["paint"][gaze][side]["shift"]
            cx += dx * scale
            cy += dy * scale
            rx *= 1.048
            ry *= 0.936
        # Every observation is in the same native frame. Never stretch
        # or move the source texture.
        left, top = round(cx - 1.34 * rx), round(cy - 1.34 * ry)
        right, bottom = round(cx + 1.34 * rx) + 1, round(cy + 1.34 * ry) + 1
        check(0 <= left < right <= view.width and 0 <= top < bottom <= view.height, "Iris lies off paper")
        region = np.s_[top:bottom, left:right]
        yy, xx = np.mgrid[top:bottom, left:right].astype(np.float32)
        orig = picture[region].astype(np.float32)
        if active:
            mask, scale_used, fit = scan_layer(
                book, gaze, region, xx, yy, x0, y0, dx, dy, scale, rx, ry, orig
            )
            cx = x0 + dx * scale_used
            cy = y0 + dy * scale_used
        px = (xx - cx) / rx
        py = (yy - cy) / ry
        radius = np.hypot(px, py)
        luma = lum(orig)
        # Protect whites, bright flecks of reflected light and the darker
        # pencil. A coloured skin pixel should not become a green eyelid.
        warm = smooth((orig[..., 0] - orig[..., 1] - 5.0) / 19.0)
        amount = smooth((1.055 - radius) / 0.175) * scope[region]
        amount *= smooth((244.0 - luma) / 24.0) * smooth((luma - 42.0) / 46.0) * (1.0 - 0.969 * warm)
        peak = py < (-0.762 if not active else -0.231)
        if active:
            amount *= mask
        else:
            amount *= smooth((py + 1.01) / 0.23)
        core = (amount > 0.45) & (radius < 0.9) & ~peak
        if core.sum() < 64:
            samples.append(dict(side=side, no_data=True, core=int(core.sum())))
            continue
        # Keep nearly all paper grain, and compress only the low-frequency
        # luminance variation into the new pigment range.
        density = cv2.GaussianBlur(luma, (0, 0), max(0.95, 0.055 * rx))
        hist = np.quantile(density[core], STOPS)
        rank = np.interp(density, hist, STOPS).astype(np.float32)
        # The highlights and outline are exempt, so this is a body wash.
        quantiles = 0.772 * rank + 0.228 * smooth(0.5 + 0.508 * py)
        rgba_target = interpolate(palette["materials"]["iris"]["stops"], quantiles)
        flecks = (luma - density)[..., None]
        target = rgba_target + flecks
        opacity = amount * 0.745
        plate = rgba(target, 255.0 * opacity)
        result.alpha_composite(plate, (left, top))
        done = Image.alpha_composite(view.crop((left, top, right, bottom)), plate)
        diff = changes(done, view.crop((left, top, right, bottom)))
        check(not (diff & ~scope[region]).any(), "Iris outside eye")
        samples.append(
            dict(
                side=side,
                core=int(core.sum()),
                before=sample_world(orig, core),
                after=sample_world(rgb(done), core),
                fit=fit,
                changed=int(diff.sum()),
                refl=int((diff & (luma >= 244.0)).sum()),
            )
        )
    return result, samples


def exposure(path):
    data = read(path / "cast.json")
    book = unroll(path / "acting.ora", data["archive"], data["parent"])
    eyes = np.asarray(Image.open(path / "scope-eye.png").convert("L")) > 0
    pins = np.asarray(Image.open(path / "scope-pin.png").convert("L")) > 0
    return data, book, eyes, pins


def panel(views, box=None, step=406):
    tiles = []
    for v in views:
        img = v if box is None else v.crop(box)
        h = round(img.height * step / img.width)
        tiles.append(img.convert("RGB").resize((step, h), Image.Resampling.LANCZOS))
    dst = Image.new("RGB", (step * len(tiles) + 8 * (len(tiles) - 1), h), "#ede8db")
    for j, im in enumerate(tiles):
        dst.paste(im, (j * (step + 8), 0))
    return dst


def eye_test(tag):
    dest = scoped(ROOT, tag)
    dest.mkdir()
    started = time.monotonic()
    shutil.copyfile(__file__, dest / "paint.py")
    palette = distribution(ORIGIN)
    save(dest / "palette.json", palette)
    names = read(CAST / "project.json")["rows"]
    tests = {}
    for name in names:
        path = CAST / name
        r, book, eyes, pins = exposure(path)
        bbox = Image.fromarray(eyes).getbbox()
        pad = int(0.064 * (bbox[2] - bbox[0]))
        box = tuple(v + m * pad for v, m in zip(bbox, [-1, -1, 1, 1]))
        examples = []
        results = {}
        for label, layers in zip(GAZE, EYES, strict=True):
            view = reconstruct(book, layers)
            plate, info = eye_colour(r, eyes, view, layers, palette, book)
            new = Image.alpha_composite(view, plate)
            change = changes(new, view)
            check(not np.any(change & (~eyes | pins)), "Paint outside eye")
            if set(layers) & CLOSED:
                check(not change.any(), "Colour transferred while blinking")
            if label in {"listen", "down"}:
                examples.extend((view, new))
            results[label] = info
        panel(examples, box, 324).save(dest / (name + ".png"))
        tests[name] = results
    save(dest / "results.json", dict(at=utc(), seconds=time.monotonic() - started, rows=tests))
    seal(dest)
    print(tag, len(tests), time.monotonic() - started)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    a = ap.parse_args()
    eye_test(a.name)
