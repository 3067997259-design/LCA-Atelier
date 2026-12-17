"""Late, unscored replay of the tilted drawing. Only the ORA is an input.

The caller supplies the stored colour project. It contains its own pose-
specific calibration in the material layers, including two iris washes.
There are no additional drawing.jpg, front views, references, comparison
PNGs, keypoints or parameters indexed by a character, seed or filename.
"""

import argparse
from dataclasses import dataclass
from pathlib import Path
import shutil
import time

import cv2
import numpy as np
from PIL import Image

from ..canvas import read_ora, render
from .session import WORK, check, digest, save, seal, scoped, utc
from .plates import changes, pixel_sha, quant, rgb, rgba, save_ora

HOME = WORK / "exploration"


def array(stack, index):
    return np.array(stack[index].getchannel("A"), np.float32) / 255.0


@dataclass
class Angle:
    base: Image.Image
    planes: dict
    centers: np.ndarray
    distance: float
    axis: np.ndarray
    down: np.ndarray
    a: np.ndarray
    b: np.ndarray
    metrics: list

    def grid(self, step=206):
        w, h = round(step * 2.36), round(step * 1.23)
        u = self.axis * self.distance / step
        v = self.down * self.distance / step
        start = self.centers.mean(0) - 0.5 * w * u - 0.47 * h * v
        return (w, h), np.stack([u, v, start], axis=1).astype(np.float32)

    def aligned(self, data, step=206, degree=cv2.INTER_CUBIC):
        size, trans = self.grid(step)
        return cv2.warpAffine(data, trans, size, flags=degree | cv2.WARP_INVERSE_MAP)


def parse(file):
    size, stack = read_ora(file)
    layers = {}
    for layer in stack:
        tag = int(layer.name.split(" ")[0])
        check(tag not in layers, "Duplicate parts")
        expanded = Image.new("RGBA", size)
        expanded.paste(layer.image, (layer.x, layer.y))
        layers[tag] = expanded
    check({0, 1, 2, 3, 4, 12, 34, 35, 41, 42, 80, 90} <= layers.keys(), "Not a compatible colour project")
    image = render(size, stack)
    mask = (array(layers, 4) > 0.61).astype("uint8")
    n, labels, stats, centers = cv2.connectedComponentsWithStats(mask)
    ids = [i for i in range(1, n) if stats[i, 4] >= max(16, 0.045 * mask.sum())]
    check(len(ids) == 2, "Must be able to see two separated irises")
    ids = sorted(ids, key=lambda i: centers[i, 0])
    # Retain subpixel fractions across translations. Rounding the
    # absolute coordinates to float32 here made pixels depend on padding.
    pts = centers[ids].copy()
    delta = pts[1] - pts[0]
    d = float(np.linalg.norm(delta))
    check(0.04 * min(size) < d < 0.58 * min(size), "Unexpected eye scale")
    axis = delta / d
    down = np.array([-axis[1], axis[0]], np.float64)
    check(down[1] > 0.50, "Inverted gaze frame")
    c = pts.mean(0)
    y, x = np.mgrid[: size[1], : size[0]].astype(np.float64)
    a = ((x - c[0]) * axis[0] + (y - c[1]) * axis[1]) / d
    b = ((x - c[0]) * down[0] + (y - c[1]) * down[1]) / d
    metrics = []
    whites = array(layers, 3) > 0.51
    for i, ident in enumerate(ids):
        sign = -1 if i == 0 else 1
        iris = labels == ident
        dx = a - sign * 0.5
        eye = (whites | iris) & (a * sign > 0) & (abs(dx) < 0.49)

        def bounds(region):
            return (
                np.quantile(dx[region], [0.017, 0.983]).tolist()
                + np.quantile(b[region], [0.017, 0.983]).tolist()
            )

        check(eye.sum() > iris.sum() + 20, "No visible white")
        metrics.append(
            dict(iris=bounds(iris), eye=bounds(eye), area=int(iris.sum()), center=pts[i].tolist())
        )
    return Angle(image, layers, pts, d, axis, down, a.astype(np.float32), b.astype(np.float32), metrics)


def overview(d, pose):
    power = array(pose.planes, 80)
    paint = rgb(pose.base)
    ink = np.repeat((1 - power)[:, :, None] * 255, 3, axis=2)
    detail = np.stack([array(pose.planes, j) for j in (1, 4, 3)], 2)
    scene = quant(pose.aligned(paint, 253))
    guard = quant(pose.aligned(detail, 253) * 255.0)
    clear = quant(pose.aligned(ink, 253))
    Image.fromarray(np.concatenate([scene, clear, guard], 0)).save(d / "look.png")


def build(file, tag, mode="measure"):
    t = time.perf_counter()
    dest = scoped(HOME, tag)
    dest.mkdir(exist_ok=False)
    shutil.copyfile(__file__, dest / "parts.py")
    state = parse(file)
    overview(dest, state)
    extra = {}
    if mode != "measure":
        extra = edit(dest, state, mode)
    save(
        dest / "run.json",
        dict(
            at=utc(),
            reference=digest(file),
            source=file.name,
            base=pixel_sha(state.base),
            source_kind="late assisted pose-specific ORA",
            d=state.distance,
            axis=state.axis.tolist(),
            locations=state.metrics,
            parameters=extra,
            mode=mode,
            elapsed_s=time.perf_counter() - t,
            sampling=0,
            comparison_loaded=False,
            add_points=0,
        ),
    )
    seal(dest)
    print(tag, state.distance, state.metrics)


def smooth(x):
    r = np.clip(x, 0, 1)
    return r * r * (3.0 - 2 * r)


def map_eye(q, data, eye, x, y):
    sign = -1 if eye == 0 else 1
    cx, cy = q.centers[eye]
    u = q.axis * sign * q.distance
    v = q.down * q.distance
    xx = x * u[0] + y * v[0] + cx
    yy = x * u[1] + y * v[1] + cy
    # Quantize once on the interpolation lattice before throwing away precision.
    return cv2.remap(
        data,
        np.float32(np.rint(32 * xx) / 32.0),
        np.float32(np.rint(32 * yy) / 32.0),
        cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )


def glare(q, tag):
    mask = array(q.planes, tag) > 0.71
    check(mask.any(), "Missing source pigment")
    return np.array(q.planes[tag].convert("RGB"), np.float32)[mask].mean(axis=0)


def extrema(values, sign):
    return (-values[1], -values[0]) if sign < 0 else (values[0], values[1])


def ridge(q, eye):
    """A hair boundary continues vertically past both ends of a lash.

    Search over shallow quadratic continuations in the eye's outward axis.
    Give the parts over and under the eye priority over ambiguous crossings.
    """
    sign = 2 * eye - 1
    meta = q.metrics[eye]
    lo, hi = extrema(meta["eye"], sign)
    ink = array(q.planes, 80)
    hair = array(q.planes, 1)
    # The pencil often redraws the same line with different pressure.
    # Score the locations, not the sum of its individual passes.
    energy = cv2.GaussianBlur(ink, (0, 0), 0.8)
    shift, slope, curve = np.meshgrid(
        np.arange(-0.14, 0.145, 0.012),
        np.arange(-0.88, 0.46, 0.067),
        np.arange(-0.64, 0.25, 0.11),
        indexing="ij",
    )
    u = hi + shift.ravel()[:, None]
    v = slope.ravel()[:, None]
    w = curve.ravel()[:, None]
    y = np.linspace(-0.46, 0.428, 90, dtype=np.float32)[None, :]
    x = u + y * v + y * y * w
    lightning = map_eye(q, energy, eye, x, y)
    support = 0.33 + 0.67 * smooth((abs(y) - 0.054) / 0.12)
    line = np.minimum(1.0, lightning * 1.68)
    cross = map_eye(q, hair, eye, x + 0.061, y) - map_eye(q, hair, eye, x - 0.061, y)
    robust = np.mean(support * (line + 0.125 * cross), 1)
    prior = 0.057 * (shift.ravel() / 0.136) ** 2 + 0.019 * curve.ravel() ** 2
    # If a candidate swallows the outer corner before it reaches the lash,
    # it is often the crease above the eye. Follow the line outside it.
    at_brow = (u - 0.23 * v + 0.23**2 * w).ravel()
    at_rim = (u + 0.16 * v + 0.16**2 * w).ravel()
    prior += 0.22 * np.maximum(0, (hi * 0.968 - at_brow) / 0.119) ** 2
    prior += 0.16 * np.maximum(0, (extrema(meta["iris"], sign)[1] * 0.93 - at_rim) / 0.087) ** 2
    idx = np.argmax(robust - prior)
    return dict(
        intercept=float(u[idx, 0]),
        slope=float(v[idx, 0]),
        curve=float(w[idx, 0]),
        strength=float(robust[idx]),
    )


def arc(z, vertex, peak, inside, outside):
    a = z - vertex
    return peak + np.where(
        a < 0, (inside - peak) * (a / vertex) ** 2, (outside - peak) * (a / (1.0 - vertex)) ** 2
    )


def fit_lid(q, eye):
    # Estimate the top lash through the dominant arc of the pencil strokes.
    sign = 2 * eye - 1
    meta = q.metrics[eye]
    lo, hi = extrema(meta["eye"], sign)
    left, right = extrema(meta["iris"], sign)
    inner = min(left * 1.91, lo)
    outer = hi
    x = np.linspace(inner, outer, 97, dtype=np.float32)[None, :]
    vertex, peak, inside, outside = np.meshgrid(
        np.arange(0.26, 0.65, 0.038),
        np.arange(meta["iris"][2] * 1.84, meta["iris"][2] * 0.833, 0.012),
        np.arange(-0.264, -0.061, 0.021),
        np.arange(-0.06, 0.102, 0.022),
        indexing="ij",
    )
    v, p, s, t = (k.ravel()[:, None] for k in (vertex, peak, inside, outside))
    z = (x - inner) / (outer - inner)
    y = arc(z, v, p, s, t)
    ink = array(q.planes, 80)
    strength = cv2.GaussianBlur(ink, (0, 0), max(0.54, 0.013 * q.distance))
    scores = []
    for chunk in range(0, len(y), 4000):
        line = map_eye(q, strength, eye, x, y[chunk : chunk + 4000])
        scores.extend(np.minimum(1.0, line * 1.32).mean(axis=1))
    ideal = (hi - inner) * 0.032
    score = (
        np.array(scores)
        - 0.055 * ((vertex.ravel() - 0.442) / 0.24) ** 2
        - 0.032 * ((t.ravel() - ideal) / 0.14) ** 2
    )
    best = score.argmax()
    fit = [float(i[best, 0]) for i in (v, p, s, t)]
    return dict(params=fit, begin=float(inner), end=float(outer), strength=float(score[best]))


def lid_fit(q):
    fitted = []
    for i in (0, 1):
        fit = fit_lid(q, i)
        wall = ridge(q, i)
        check(fit["strength"] > 0.37 and wall["strength"] > 0.22, "Weak lid/hair support")
        fitted.append(dict(lid=fit, wall=wall))
    return fitted


def evaluate(fit, x, y):
    e = fit["lid"]
    t = (x - e["begin"]) / (e["end"] - e["begin"])
    p = arc(np.clip(t, 0, 1), *e["params"])
    g = fit["wall"]
    boundary = g["intercept"] + y * g["slope"] + y * y * g["curve"]
    return t, p, boundary


def marks(d, q, fit):
    image = q.aligned(rgb(q.base), 287)
    h, w = image.shape[:2]
    yy, xx = np.mgrid[:h, :w].astype(np.float32)
    y = (yy - h * 0.47) / 287
    for i in (0, 1):
        x = (xx - w * 0.5) * (2 * i - 1) / 287 - 0.5
        t, p, wall = evaluate(fit[i], x, y)
        keep = (abs(y) < 0.47) & (abs(x) < 0.68)
        image[(abs(y - p) < 0.005) & (t >= 0) & (t <= 1)] = [254, 95, 64]
        image[(abs(x - wall) < 0.005) & keep] = [36, 147, 135]
        image[((x * x + y * y) < 0.00019)] = [36, 147, 135]
    Image.fromarray(image).save(d / "links.png")


def edit(d, q, mode):
    info = lid_fit(q)
    marks(d, q, info)
    result = dict(traces=info)
    if mode != "fit":
        result.update(test(d, q, info, mode))
    return result


def stroke(x, y):
    return np.exp(-0.5 * ((x - y[0]) / y[1]) ** 2)


def trace_pressure(q, i, fit, t):
    z = np.linspace(0.0, 1.0, 100, dtype=np.float32)
    xp = fit["lid"]["begin"] + (fit["lid"]["end"] - fit["lid"]["begin"]) * z
    yp = arc(z, *fit["lid"]["params"])
    scan = map_eye(
        q, array(q.planes, 80), i, xp[None, :], yp[None, :] + np.linspace(-0.065, 0.075, 24)[:, None]
    )
    strongest = scan.max(axis=0)
    center = scan.sum(axis=0)
    pressure = 0.7 * strongest + 0.3 * center / np.maximum(0.85, np.quantile(center, 0.86))
    return np.interp(t, z, pressure).astype(np.float32)


def wing(q, i, fit, action):
    # Work on the native grid. No counter-rotation or scale is applied to the
    # parent, including its existing crease, hair and cheek pencil marks.
    sign = i * 2 - 1
    cx, cy = q.centers[i]
    r = round(q.distance * 0.751)
    bb = (
        max(0, round(cx - r)),
        max(0, round(cy - r)),
        min(q.base.width, round(cx + r)),
        min(q.base.height, round(cy + r)),
    )
    cut = np.s_[bb[1] : bb[3], bb[0] : bb[2]]
    x = q.a[cut] * sign - 0.5
    y = q.b[cut]
    t, old, wall = evaluate(fit, x, y)
    iris = q.metrics[i]["iris"]
    lid = fit["lid"]
    end = max(iris[1], -iris[0])
    edge = min(lid["end"], fit["wall"]["intercept"] + 0.023)
    # Protect ink that continues above and below this eye.
    outer = x - wall
    other = outer > 0.145
    extent = np.exp(-0.5 * (x / (end + 0.025)) ** 6)
    top = old - 0.075 - 0.043 * np.exp(-0.5 * ((t - 0.56) / 0.31) ** 2)
    bottom = iris[3] + 0.122 + 0.064 * extent
    stay = smooth((y - top) / 0.043) * smooth((bottom - y) / 0.039)
    stay *= smooth((t + 0.063) / 0.08) * smooth((1.105 - t) / 0.117)
    stay *= smooth((0.089 - outer) / 0.065)
    crossing = smooth((outer - 0.013) / 0.046) * smooth((0.132 - outer) / 0.048)
    crossing *= smooth((0.152 - abs(y - 0.047)) / 0.058) * smooth((t - 0.883) / 0.135)
    crossing *= smooth((fit["lid"]["end"] - 0.325) / 0.073 + 0.78)
    stay = np.maximum(stay, crossing)
    stay[other] = 0.0
    # Leave the existing blush hatch uncovered where the whites have
    # disappeared. Keep it on its own graphite level.
    hatching = smooth((y - max(0.202, iris[3] + 0.022)) / 0.038) * smooth((0.409 - y) / 0.026)
    graphite_alpha = array(q.planes, 80)[cut]
    new = rgb(q.base)[cut].astype(np.float32)
    # Reconstitute the ground from the skin, warm shadow and blush plates.
    under = glare(q, 2)
    peach = np.zeros_like(new) + under
    for tag, radius in ((34, 0.077), (35, 0.099)):
        col = np.asarray(q.planes[tag])
        mobile = col[:, :, 3].astype(np.float32)
        hue = np.median(col[mobile > mobile.max() * 0.72, :3], axis=0)
        tone = cv2.GaussianBlur(mobile, (0, 0), q.distance * radius)[cut] / 255.0
        peach += (hue - peach) * tone[:, :, None]
    blush = smooth((y + 0.024) / 0.402) * np.exp(-((x / 0.417) ** 2))
    peach += np.float32([0, -9, -8]) * blush[:, :, None]
    # Return a sliver of shade beneath the fringe without restoring the eye.
    shade = np.maximum(smooth((old + 0.19 - y) / 0.376) * 0.56, smooth((x - wall + 0.133) / 0.296))
    peach += np.float32([-19, -27, -26]) * shade[:, :, None]
    white = glare(q, 3)
    graphite = glare(q, 80)

    def wash(col, rate):
        nonlocal peach
        peach = peach + (col - peach) * np.clip(rate, 0.0, 1.0)[:, :, None]

    z = (x - lid["begin"] - 0.019) / (edge - lid["begin"] - 0.021)
    cur = np.clip(z, 0, 1)
    bend = 4.0 * cur * (1.0 - cur)
    # Use a fraction of the measured aperture rather than a fixed number
    # of screen pixels. On a tilted drawing these values run in local y.
    quiet = 0.057 - 0.062 * cur + 0.073 * bend
    if action == "smile":
        quiet = 0.075 - 0.049 * cur - 0.106 * bend
    if action == "down":
        # The eyelid rolls over a curved surface. Move the centre farther
        # than the ends, which remain near the two anatomical canthi.
        # Preserve more opening on the near side. The original inner tip
        # belongs partly to the lid crease so do not pull that corner up.
        peak, high, h0, h1 = lid["params"]
        height = -0.41 * (iris[3] - iris[2]) + 0.103
        centre = min(0.57, peak + 0.071)
        inside = 0.041 + 0.054 * (h0 - high)
        outside = 0.029 + 0.19 * h1
        target = arc(cur, centre, height, inside, outside)
        # A downward motion in the camera must be projected onto both
        # coordinates of the rolled eye, scaled for the far iris.
        rx = 0.5 * (iris[1] - iris[0])
        ry = 0.5 * (iris[3] - iris[2])
        width = edge - lid["begin"]
        shift = 0.5 * (edge + lid["begin"]) + sign * q.axis[1] * width * 0.126
        travel = 0.085 + 0.147 * ry
        # The iris foreshortens as it approaches the lower margin.
        # Straightening the occluded rim in a tilted eye creates a square.
        dest = (y - travel) / 1.17
        row = x - shift + (dest + 0.031) * 0.069
        core = 0.858 * row
        pigment = map_eye(q, rgb(q.planes[41]), i, core, dest)
        color = map_eye(q, array(q.planes, 41), i, core, dest)
        ivory = map_eye(q, array(q.planes, 42), i, core, dest - 0.037)
        baseline = np.float32([51.0, 68.0, 68.0])
        iris_rgb = baseline + (pigment - baseline) * smooth((color - 0.016) / 0.77)[:, :, None]
        iris_rgb += (np.float32([255.0, 254.0, 246.0]) - iris_rgb) * ivory[:, :, None]
        dist = np.hypot(row / (rx * 1.142), dest / (ry * 1.006))
        moved = smooth((1.055 - dist) / 0.179)
        # The bottom has its own arc, displaced a little toward the iris.
        # Taper both ends by the upper arc, not by chopping at x=constant.
        rim = arc(cur, 0.524, 0.86 * iris[3] + 0.029, inside - 0.023, outside - 0.031)
        window = smooth((y - target + 0.023) / 0.045) * smooth((rim + 0.024 - y) / 0.049)
        window *= smooth(z / 0.055) * smooth((1.0 - z) / 0.099)
        wash(white, window * 0.927)
        wash(iris_rgb, window * moved)
        wash(graphite, 0.20 * stroke(y, (target, 0.079)) * window)
        wash(graphite, 0.65 * stroke(dist, (0.932, 0.081)) * window)
        wash(
            graphite,
            0.362
            * stroke(y, (rim - 0.006, 0.009))
            * smooth((moved - 0.128) / 0.45)
            * smooth(z / 0.184)
            * smooth((1.0 - z) / 0.127),
        )
    else:
        target = quiet
    pressure = trace_pressure(q, i, fit, z)
    # The strip carries the actual variation of each upper lash. Keep the
    # corners softer than the middle and sink its shadow on the skin.
    target += 0.029 * (pressure - 0.787)
    width = 0.009 + 0.0063 * cur + 0.0106 * pressure
    length = smooth((z + 0.019) / 0.108) * smooth((1.021 - z) / 0.078)
    fold = stroke(y, (target - 0.062 - 0.028 * bend, 0.009)) * np.maximum(0, 1.0 - (cur - 0.418) ** 2 * 7.0)
    shadow = stroke(y, (target - 0.013, 0.054)) * length
    lash = stroke(y, (target, width)) * length
    wash(graphite, 0.084 * shadow + 0.134 * fold * length)
    wash(graphite, lash * (0.51 + 0.53 * pressure))
    if action == "down":
        # Trace the actual pencil around its lifted edge in arc coordinates.
        # Use only the broken soft marks outside a dense backing stroke.
        dist = y - target
        inherited = map_eye(
            q, array(q.planes, 80), i, x - 0.043 * smooth((cur - 0.46) / 0.473), old + dist * 0.91
        )
        edge_band = stroke(dist, (-0.004, 0.038)) * length
        wash(graphite, inherited * edge_band * 0.8)
    # Give the tips a direction continuous with the ink on the old drawing.
    for j in (0.908, 0.82, 0.766):
        t0 = z - j
        base = 0.057 - 0.062 * j + 0.073 * (4 * j * (1.0 - j))
        if action == "smile":
            base = 0.075 - 0.049 * j - 0.106 * (4 * j * (1.0 - j))
        if action == "down":
            base = arc(j, centre, height, inside, outside)
        tip = smooth((t0 + 0.026) / 0.042) * smooth((0.098 - t0) / 0.079)
        wash(graphite, 0.695 * stroke(y, (base + t0 * 0.664, 0.0103)) * tip)
    # Restore the ink on strokes which continue below and beside the eye.
    # The old green fringe must not travel across these hair separators.
    deep = smooth((outer + 0.044) / 0.053)
    hair = glare(q, 1)
    wash(hair, 0.745 * deep)
    kept = np.maximum(hatching.astype(np.float32), deep)
    wash(graphite, graphite_alpha * kept)
    # A lash tip can stick out past a lock. Estimate the continuation of
    # the strand on each side of the crossing, removing the short spur.
    f = fit["wall"]
    planes = []
    for v in (-0.231, -0.181, -0.146, 0.13, 0.175, 0.216):
        ny = y + v
        nx = outer + f["intercept"] + ny * f["slope"] + ny * ny * f["curve"]
        planes.append(map_eye(q, rgb(q.base), i, nx, ny))
    recon = np.median(planes, axis=0)
    small = smooth((np.mean(recon, 2) - np.mean(new, 2) - 9) / 65.0)
    wash(recon, small * crossing * 0.552)
    result = rgba(peach, 255.0 * stay)
    delta = np.zeros_like(q.a, dtype=np.float32)
    delta[cut] = stay
    guard = np.zeros_like(q.a, dtype=bool)
    guard[cut] = other
    return result, bb, delta, guard


def eye_layers(d, q, info):
    panels = [q.aligned(rgb(q.base), 228)]
    details = {}
    layers = [("original", q.base)]
    for act in ("down", "blink", "smile"):
        motion = Image.new("RGBA", q.base.size)
        mask = np.zeros_like(q.a, dtype=np.float32)
        protection = np.zeros_like(mask, bool)
        for i in (0, 1):
            patch, box, hold, wall = wing(q, i, info[i], act)
            motion.alpha_composite(patch, box[:2])
            check(not ((mask > 0) & (hold > 0)).any(), "Eye windows cross")
            mask = np.maximum(mask, hold)
            protection |= wall
        result = Image.alpha_composite(q.base, motion)
        delta = changes(q.base, result)
        check(delta.any() and not (delta & protection).any(), "Hair contour changed")
        check(not (delta & (mask <= 0)).any(), "Outside cap changed")
        result.save(d / (act + ".png"))
        panels.append(q.aligned(rgb(result), 228))
        details[act] = dict(changed=int(delta.sum()), outside=0, wall=0, pixels=pixel_sha(result))
        layers.append((act, motion, False))
    Image.fromarray(np.vstack(panels)).save(d / "choices.png")
    Image.fromarray(quant(mask * 255)).save(d / "control.png")
    out = save_ora(d, "acting", layers)
    check(pixel_sha(out) == pixel_sha(q.base), "Base changed")
    return dict(actions=details, layers={g[0]: g[1] for g in layers[1:]})


def dot(q, threshold):
    mask = array(q.planes, 80)
    n, labels, stats, centroids = cv2.connectedComponentsWithStats((mask > threshold).astype(np.uint8))
    found = []
    for j in range(1, n):
        span = max(stats[j, 2], stats[j, 3]) / q.distance
        if not 0.035 < span < 0.214 or stats[j, 4] / q.distance**2 < 0.00035:
            continue
        selected = labels == j
        if not (abs(q.a[selected].mean()) < 0.49 and 0.383 < q.b[selected].mean() < 0.849):
            continue
        if array(q.planes, 2)[selected].mean() < 0.53:
            continue
        found.append((centroids[j], selected))
    check(len(found) == 1, "No unique isolated mouth mark")
    return found[0]


def find_speech(q):
    tests = [dot(q, v) for v in (0.165, 0.22, 0.32)]
    centers = np.array([item[0] for item in tests], np.float64)
    mark = tests[1][1]
    center = centers.mean(0)
    roll = centers - center
    spread = np.linalg.norm(roll, axis=1).max()
    check(spread < 0.045 * q.distance, "Unstable centre of mouth")
    coords = np.column_stack(np.nonzero(mark))[:, ::-1]
    _, _, v = np.linalg.svd(coords - center, full_matrices=False)
    direction = v[0].copy()
    if direction.dot(q.axis) < 0:
        direction = -direction
    # Typical freehand dots have an unreliable angle. Interpolate towards
    # the line of the eyes instead of fitting a rigid frontal smile.
    ex = 0.713 * q.axis + 0.287 * direction
    ex /= np.linalg.norm(ex)
    span = np.sqrt(np.max(np.sum((coords - center) ** 2, axis=1)))
    vals = array(q.planes, 80)[mark]
    return dict(
        cx=float(center[0]),
        cy=float(center[1]),
        drift_px=float(spread),
        axis=ex.tolist(),
        radius=float(span),
        lead=float(np.quantile(vals, 0.86)),
    )


def lips(q, loc, style):
    center = np.array([loc["cx"], loc["cy"]])
    size = np.clip(loc["radius"] / q.distance, 0.036, 0.062)
    ratio = size / 0.047
    y, x = np.mgrid[: q.base.height, : q.base.width].astype(np.float64)
    dx = (x - center[0]) / q.distance
    dy = (y - center[1]) / q.distance
    u, v = loc["axis"]
    a = (u * dx + v * dy) / ratio
    b = (-v * dx + u * dy) / ratio
    dis = np.hypot(a, b)
    # Reconstruct the empty paper colour from a clean ring on the same
    # side of the cheek. Never sample another view or a prior expression.
    ring = (dis > 0.077) & (dis < 0.179) & (array(q.planes, 80) < 0.062)
    skin = rgb(q.base).astype(np.float32)
    ring &= skin.min(axis=2) > 166
    check(ring.sum() > 45, "No safe skin support")
    co = np.stack([a, b, np.ones_like(a)], axis=2)
    solution = np.linalg.lstsq(co[ring], skin[ring], rcond=None)[0]
    ground = co @ solution
    graphite = glare(q, 80)
    strength = loc["lead"]
    if style == "slight":
        half = 0.109
        t = a / half
        line = 0.022 - 0.038 * t * t - 0.006 * t
        thickness = 0.008 + 0.007 * smooth(1.0 - abs(t))
        power = smooth((1.094 - abs(t)) / 0.325)
        body = stroke(b, (line, thickness)) * power
        light = stroke(b, (line + 0.022, 0.024)) * power
        ground += (np.float32([220, 130, 127]) - ground) * (0.22 * light[:, :, None])
        ground += (graphite - ground) * body[:, :, None] * strength * 0.93
        width = np.maximum(power * stroke(b, (line, 0.022)), smooth((0.097 - dis) / 0.032))
    elif style == "voice":
        shape = np.hypot(a / 0.068, (b - 0.009) / 0.042)
        contour = stroke(shape, (0.81, 0.215))
        inside = smooth((1.06 - shape) / 0.355)
        paint = np.zeros_like(ground) + np.float32([152, 84, 82])
        paint += np.float32([74, 53, 42]) * smooth((b + 0.014) / 0.064)[:, :, None]
        ground += (paint - ground) * inside[:, :, None] * 0.86
        ground += (graphite - ground) * contour[:, :, None] * strength * 0.76
        width = smooth((0.105 - dis) / 0.029)
    else:
        raise ValueError("Unknown mouth")
    patch = rgba(ground, 255 * width)
    return patch


def test(d, q, info, mode):
    result = eye_layers(d, q, info)
    patches = result.pop("layers")
    if mode != "combine":
        return result
    loc = find_speech(q)
    full = [("original", q.base)]
    full.extend([(k, v, False) for k, v in patches.items()])
    mouth = {k: lips(q, loc, k) for k in ("slight", "voice")}
    full.extend([(k, v, False) for k, v in mouth.items()])
    for a in patches.values():
        for b in mouth.values():
            check(not np.any((array({0: a}, 0) > 0) & (array({0: b}, 0) > 0)), "Mouth crosses gaze")
    image = save_ora(d, "performance", full)
    check(pixel_sha(image) == pixel_sha(q.base), "Parent drift")
    result["mouth"] = loc
    cues = {
        "look": (),
        "watch": ("down",),
        "read": ("down", "voice"),
        "blink": ("blink",),
        "warm": ("smile", "slight"),
        "reply": ("voice",),
        "think": ("down", "slight"),
        "quiet": ("blink", "slight"),
        "air": ("blink", "voice"),
    }
    variants = {**patches, **mouth}
    reader = {}
    panels = []
    for name, commands in cues.items():
        form = q.base.copy()
        for k in commands:
            form.alpha_composite(variants[k])
        changed = changes(q.base, form)
        locked = (array(q.planes, 12) > 0.05) | (q.b > 1.0) | (q.b < -0.48)
        check(not (changed & locked).any(), "Outside face")
        reader[name] = dict(
            controls=list(commands), pixels=pixel_sha(form), changed=int(changed.sum()), outside=0
        )
        form.save(d / ("cue-" + name + ".png"))
        panels.append(form)
    for zoom in (True, False):
        w = 296 if zoom else 340
        h = 292 if zoom else 399
        layout = Image.new("RGB", (w * 3 + 40, h * 3 + 40), "#ede9df")
        for i, im in enumerate(panels):
            if zoom:
                center = q.centers.mean(0) + q.down * q.distance * 0.26
                half = np.array([q.distance * 1.287, q.distance * 1.27])
                sample = im.crop(tuple(round(float(c)) for c in [*(center - half), *(center + half)]))
            else:
                sample = im
            layout.paste(
                sample.resize((w, h), Image.Resampling.LANCZOS),
                (10 + (i % 3) * (w + 10), 10 + (i // 3) * (h + 10)),
            )
        layout.save(d / ("heads.png" if zoom else "story.png"))
    result["cues"] = reader
    result["ora"] = digest(d / "performance.ora")
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("tag")
    ap.add_argument("--mode", default="measure")
    ap.add_argument("--project", type=Path, default=HOME / "matte-03/wash.ora")
    a = ap.parse_args()
    build(a.project, a.tag, a.mode)
