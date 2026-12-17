"""Render expression sprites, pose proofs and a layered scene with directional light."""

from __future__ import annotations
from pathlib import Path
import argparse
import numpy as np
from PIL import Image, ImageFilter, ImageChops, ImageDraw
from .turn import turn, font
from .pen import raster, svg, save_art
from .fabric import materials
from .hero import figure, STAGE
from .motion import seat, relax, twist
from .air import terrace, nearby, atmos
from .portrait import project, separate
from .face import EMOTIONS, LABELS
from ..common import save, read, digest, new_run, seal, verify
from ..canvas import read_ora, render
from ..demo import export_krita
from ..c_measure import evidence, need

KRITA = Path("D:/Krita (x64)/bin/krita.exe")
EXPR = (-161, -53, 322, 352)
POSES = {
    "journal": ((-251, -70, 503, 1260), relax),
    "seated": ((-203, -84, 588, 1024), seat),
    "pivot": ((-289, -70, 601, 1260), twist),
}


def protect(size, z):
    allow = Image.new("L", size)
    brush = ImageDraw.Draw(allow)
    # An explicit exclusion window guards the entire cranium, clip, ears, clothes and hair beyond the face.
    for x1, y1, x2, y2 in [(-70, 76, 70, 159), (-31, 141, 31, 188)]:
        brush.rectangle(
            tuple((p - EXPR[i % 2]) * z for i, p in enumerate([x1, y1, x2, y2])),
            fill=255,
        )
    return allow


def drift(a, b, allow):
    need(a.size == b.size == allow.size and a.mode == b.mode == "RGBA", "Sprite format")
    mask = ImageChops.difference(a, b)
    delta = mask.getchannel("R")
    for ch in "GBA":
        delta = ImageChops.lighter(delta, mask.getchannel(ch))
    return int(np.count_nonzero(np.asarray(delta))), int(
        np.count_nonzero(np.asarray(ImageChops.subtract(delta, allow)))
    )


def sprite(out):
    z = 3
    reference = None
    records = {}
    panel = Image.new("RGB", (2320, 1460), "#fffaf2")
    d = ImageDraw.Draw(panel)
    for i, name in enumerate(EMOTIONS):
        layers = turn("front", name)
        im = save_art(out, "face-" + name, EXPR, layers, materials(), z)
        if reference is None:
            reference = im
            allowed = protect(im.size, z)
            allowed.save(out / "mutable.png")
        n, bad = drift(reference, im, allowed)
        need((i == 0 or n >= 2500) and bad == 0, "Outside face: " + str([name, n, bad]))
        records[name] = dict(changed=n, protected=bad)
        x = 30 + (i % 4) * 577
        y = 44 + (i // 4) * 712
        small = im.resize((529, 577), Image.Resampling.LANCZOS)
        panel.paste(small, (x, y), small)
        d.text(
            (x + 263, y + 613),
            str(i + 1).zfill(2) + "   " + LABELS[i],
            font=font(34),
            anchor="mm",
            fill="#504a68",
        )
    panel.save(out / "faces.png")
    return records


def extent(im):
    x, y, right, bottom = im.getbbox()
    w, h = im.size
    need(min(x, y, w - right, h - bottom) > 0, "Cropped pose")
    return x, y, right, bottom


def floor(layers, frame, names):
    results = {k: layers[k].getbbox()[3] + frame[1] - 1 for k in names}
    need(
        max(results.values()) - min(results.values()) <= 6,
        "Support levels " + str(results),
    )
    return results


def poses(out):
    results = {}
    for key, (box, fn) in POSES.items():
        parts = fn()
        images = separate(box, parts, 1)
        im = save_art(out, key, box, parts, materials(), 3)
        results[key] = dict(bounds=extent(im))
        if key == "seated":
            ground = floor(images, box, ["stool", "leg", "far-leg"])
            skirt = np.asarray(images["pleats"].getchannel("A")) > 130
            stool = np.asarray(images["stool"].getchannel("A")) > 130
            last = max(i for i in np.where(skirt[:, 180])[0]) + box[1]
            surface = min(i for i in np.where(stool[:, 180])[0]) + box[1]
            need(
                abs(last - surface) <= 2 and int((skirt & stool).sum()) > 40,
                "Seat clearance",
            )
            results[key].update(bottom=ground, seat=[int(last), int(surface)])
        else:
            heavy, other = (
                ("support", "soft-leg") if key == "journal" else ("rest", "step")
            )
            y = images[heavy].getbbox()[3] + box[1] - 1
            need(
                abs(y - 1150) < 4 and images[other].getbbox()[3] + box[1] - 1 < y,
                "Bad support",
            )
            results[key].update(support=y)
    return results


def light(figure, z):
    # Interior directional rim. Only the figure silhouette writes this buffer.
    alpha = figure.getchannel("A")
    shifted = Image.new("L", figure.size)
    shifted.paste(alpha, (z * 3, z * 2))
    band = ImageChops.subtract(alpha, shifted).filter(
        ImageFilter.GaussianBlur(0.78 * z)
    )
    haze = ImageChops.subtract(
        alpha, shifted.filter(ImageFilter.GaussianBlur(13 * z))
    ).point(lambda i: round(i * 0.56))
    shine = ImageChops.multiply(alpha, ImageChops.add(band, haze)).point(
        lambda i: round(i * 0.82)
    )
    ink = Image.new("RGBA", figure.size, "#fff4b2")
    ink.putalpha(shine)
    return ink


def art(out):
    layers = figure()
    single = separate(STAGE, layers, 1)
    base = project(out, "cel", single)
    floor_y = single["grounded"].getbbox()[3] + STAGE[1] - 1
    need(1147 <= floor_y <= 1164, "Floor position")
    for leg in ["grounded", "raised"]:
        upper = np.asarray(single[leg].getchannel("A")) > 140
        hem = np.asarray(single["skirt"].getchannel("A")) > 130
        y = single[leg].getbbox()[1]
        need(not (upper[y : y + 20, :] & ~hem[y : y + 20, :]).any(), "Exposed cut")
    sky = terrace()
    near = nearby()
    defs = materials() + atmos()
    z = 3
    cel = save_art(out, "vector-key", STAGE, layers, materials(), z)
    key = Image.alpha_composite(cel, light(cel, z))
    extent(key)
    key.save(out / "key.png")
    high = raster(svg(STAGE, sky, defs, z)).filter(ImageFilter.GaussianBlur(1.45 * z))
    high.alpha_composite(key)
    high.alpha_composite(raster(svg(STAGE, near, defs, z)))
    high.save(out / "letter.png", compress_level=4)
    high.thumbnail((990, 1330), Image.Resampling.LANCZOS)
    high.convert("RGB").save(out / "letter-preview.jpg", quality=94, subsampling=0)
    scene = {
        "sea": raster(svg(STAGE, sky, defs)).filter(ImageFilter.GaussianBlur(1.45)),
        **single,
        "rim": light(base, 1),
        "paper": raster(svg(STAGE, near, defs)),
    }
    flat = project(out, "scene", scene)
    return dict(
        support=floor_y, scene_layers=len(scene), native_size=flat.size, full=key.size
    )


def interchange(out, src, key, psd=True):
    size, original = read_ora(src)
    result = {}
    kra = out / (key + ".kra")
    export_krita(KRITA, out, src, kra)
    paths = [kra]
    if psd:
        f = out / (key + ".psd")
        export_krita(KRITA, out, kra, f)
        paths.append(f)
    for path in paths:
        check = out / (key + path.suffix + "-check.ora")
        export_krita(KRITA, out, path, check)
        size2, loaded = read_ora(check)
        need(size2 == size and len(loaded) == len(original), "Layer count")
        for x, y in zip(original, loaded, strict=True):
            need(
                (x.name, x.visible, x.opacity) == (y.name, y.visible, y.opacity),
                "Layer name or mode",
            )
            need(
                render(size, [x]).tobytes() == render(size, [y]).tobytes(),
                "Layer pixels " + x.name,
            )
        result[path.suffix] = dict(hash=digest(path), layers=len(loaded), delta=0)
    png = out / (key + "-native.png")
    export_krita(KRITA, out, kra, png)
    expected = render(size, original)
    delta = np.abs(
        np.asarray(expected).astype(np.int16)
        - np.asarray(Image.open(png).convert("RGBA"))
    )
    result["native_png"] = dict(
        peak=int(delta.max()),
        mean=float(delta.mean()),
        changed=int((delta.max(axis=2) > 0).sum()),
    )
    need(
        delta.max() <= 2 and delta.mean() < 0.03,
        "Visible merge " + str(result["native_png"]),
    )
    return result


def build(views):
    src = evidence(views, "02d-views")
    d = evidence(read(src / "views.json")["portrait"], "02d-portrait")
    out = new_run("02d-motion")
    print("Working in", out.name, flush=True)
    expressions = sprite(out)
    print("Protected", expressions, flush=True)
    posture = poses(out)
    print("Support", posture, flush=True)
    metrics = art(out)
    print("Rendered", metrics, flush=True)
    native = interchange(out, out / "scene.ora", "scene")
    print("Scene", native, flush=True)
    parts = interchange(out, d / "parts.ora", "portrait")
    print("Portrait", parts, flush=True)
    save(
        out / "motion.json",
        dict(
            views=views,
            expressions=expressions,
            posture=posture,
            metrics=metrics,
            scene=native,
            portrait=parts,
            script=digest(__file__),
            krita=digest(KRITA),
            status="candidate",
        ),
    )
    seal(out)
    print("VERIFIED", out.name, verify(out))
    return out


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--views", required=True)
    build(**vars(a.parse_args()))
