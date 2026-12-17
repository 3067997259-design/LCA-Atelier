"""A relaxed blink, an exhalation and smiling eyes are different actions.

Per-side geometry and ink are read only from the corresponding open eye.
Taozi's two poses and the supplied design sheet informed the distinction
between actions; no other character pixels are read or copied into a portrait.
"""

import sys
import time

import numpy as np
from PIL import Image

from .session import WORK, utc, scoped, save, check, digest, seal
from .plates import pixel_sha, changes, rgba
from .gaze_fit import extract, base_axes, gray, soften, X0, Y0, W
from .gaze_move import frame, remap, archive_source, prepare
from .breath import lip_data, mouth
from .socket_fit import fit_once, balance, texture
from .fold import erase
from .focus import HOME, matrix
from .spacing import registered


# Depth on the open eye, curve heights in fractions of the aperture,
# slope of the crease, pressure of the brush, motion of the mouth.
POSES = {
    "blink": (0.734, 0.059, 0.167, 0.018, 0.94, 0.0),
    "rest": (0.68, 0.027, 0.157, 0.039, 1.0, 0.75),
    "warm": (0.591, -0.138, -0.078, 0.043, 1.07, 1.0),
}


def imprint(a, e):
    """Preserve hue and the subtle graphite gradations of the original lash."""
    z = e["lash"]
    i, j = z["medial"], z["temporal"]
    c = np.float32(z["centre"])
    u = np.arange(W, dtype=np.float32)[None, :]
    v = np.arange(-8.0, 8.125, 0.5, dtype=np.float32)[:, None]
    band = remap(a, np.broadcast_to(u, (len(v), W)), c + v)
    values = gray(band)
    keep = (u[0] >= i + 0.18 * (j - i)) & (u[0] <= j - 0.14 * (j - i))
    dark = np.percentile(values[:, keep], 18)
    marks = band[:, keep]
    ink = np.median(marks[gray(marks) <= dark], axis=0)
    grain = band - np.median(band, axis=0)
    return ink.astype(np.float32), grain


def stylus(a, e, name, xx, yy):
    iris, cx, u, c, w, line, top, floor, gap = frame(e)
    i, j = e["lash"]["medial"], e["lash"]["temporal"]
    base, near, away, tilt, weight, smile = POSES[name]
    length = j - i
    span = length * 0.955
    start = i - 0.033 * length
    height = top + base * gap
    inward = (cx - i) / (j - i)
    # Derive a weak directional bias from each lid. Don't mirror the
    # strokes or use the same Bézier path for both eyes.
    bias = np.clip((inward - 0.392) * 0.19, -0.018, 0.018)
    side = e["image_direction"]
    center = 0.39 + bias * 0.85

    def axis(t):
        p = (t - center) / np.where(t < center, center, 1.0 - center)
        q = height - gap * np.where(t < center, near, away) * (p**2)
        tension = 0.35 * side + gap * bias
        return q + tension * (2.0 * t - 1.0) - gap * 0.021 * t * np.exp(-(((t - 0.949) / 0.112) ** 2))

    z = (xx - start) / span
    t = np.clip(z, 0.0, 1.0)
    dist = yy - axis(t)
    ink, grain = imprint(a, e)
    # A line enters with almost no pressure, grows just outside the
    # iris, then leaves the canvas in a point.
    pen = np.maximum(0.02, np.sin(t**1.34 * np.pi)) ** 0.585
    pressure = (0.72 * pen + 0.28 * np.exp(-(((t - 0.718) / 0.21) ** 2))) * weight
    radius = 3.76 * pressure + 0.11
    main = soften((radius + 1.12 - abs(dist)) / 2.0) * soften(z / 0.067) * soften((1.0 - z) / 0.133)
    # Ink the upper edge with a low-opacity dry stroke.
    taper = soften((t - 0.045) / 0.173) * soften((0.896 - t) / 0.273)
    trace = dist + 2.75 + 2.06 * pen + 2.74 * np.sin(4.0 * t + side * 0.53)
    line = soften((1.35 - abs(trace)) / 1.38) * taper * 0.19
    # Each small flick leaves the lash on its own tangent. Close to the
    # bridge there is practically no fringe.
    flicks = np.zeros_like(xx)
    for j0, rise, size, alpha in (
        (0.485, 5.37, 4.3, 0.62),
        (0.641, 7.55, 6.8, 0.85),
        (0.771, 8.0, 9.8, 0.94),
        (0.886, 4.15, 9.3, 0.89),
    ):
        u0 = j0 + side * (j0 - 0.63) * 0.029 + bias
        sx = (z - u0) * span
        sy = yy - axis(np.array(u0))
        a0 = rise * (1.0 + 0.07 * side) * (0.93 if name == "warm" else 1.0)
        q = np.clip((sx * size + sy * a0) / (size**2 + a0**2), 0.0, 1.0)
        sep = np.hypot(sx - q * size, sy - q * a0 - 2.03 * q * (1.0 - q))
        mark = soften((2.31 * (1.0 - q) + 0.87 - sep) / 1.56) * soften((1.0 - q) / 0.29)
        flicks = np.maximum(flicks, alpha * mark)
    # Upward thin continuation at the outer corner.
    sep = abs(dist + (z - 0.834) * span * 0.081 + 1.63)
    end = soften((0.995 - z) / 0.118) * soften((z - 0.68) / 0.105) * soften((2.14 - sep) / 1.56)
    black = np.maximum.reduce((main, line, flicks, end))
    active = soften((z + 0.055) / 0.14) * soften((1.068 - z) / 0.14)
    # Light fold follows the volume of the eye above the dark lash.
    stroke = dist + 9.7 + gap * (tilt * (1 - t) + 0.016 * (t - 0.61))
    fold = (
        soften((1.53 - abs(stroke)) / 1.72)
        * soften((t - 0.044) / 0.12)
        * soften((0.881 - t) / 0.272)
        * 0.49
    )
    alpha = np.maximum(black, fold)
    # Sample a real ink residue in the new tangent coordinates.
    ul = i + (0.12 + 0.76 * t) * length
    vl = np.clip(15.0 + dist * 3.33, 2.0, 29.0)
    residue = np.clip(remap(grain, ul, vl), -42.0, 54.0)
    shade = np.clip(ink[None, None, :] + residue * 0.413 + np.float32([5.0, 4.0, 5.0]), 1.0, 236.0)
    # Soft red shadow is distinct from ink.
    falloff = active * np.exp(-(((dist + 4.0) / 14.0) ** 2))
    tint = falloff * 0.175
    opacity = alpha + (1.0 - alpha) * tint
    colour = (
        shade * alpha[..., None] + (tint * (1.0 - alpha))[..., None] * np.float32([209.0, 143.0, 121.0])
    ) / np.maximum(opacity[..., None], 1e-6)
    return (
        colour,
        opacity,
        dict(
            shape=name,
            from_x=float(start),
            span=float(span),
            ink=ink.tolist(),
            rise=float(away * gap),
            closure=float(height),
            pressure=weight,
        ),
    )


def eyelids(im, s, fit, props, name):
    alpha = np.zeros((im.height, im.width), np.float32)
    rg = np.zeros(alpha.shape + (3,), np.float32)
    logs = []
    mid = s["mid"][0]
    for i, e in enumerate(fit):
        a = extract(im, s, i)
        cx, cy, side, scale = base_axes(s, i)
        px = cx - side * props["offset"]
        xx0, xx1 = max(0, int(px - 111 * scale - 2)), min(im.width, int(px + 111 * scale + 2))
        yy0, yy1 = max(0, int(cy - 31 * scale)), min(im.height, int(cy + 117 * scale + 2))
        y, x = np.mgrid[yy0:yy1, xx0:xx1].astype(np.float32)
        X = X0 + (x - px) * side / scale
        Y = Y0 + (y - cy) / scale
        brush, level, info = stylus(a, dict(e, image_direction=side), name, X, Y)
        level = level * soften(((x - mid) * side - 0.068 * s["distance"]) / (0.05 * s["distance"]))
        sl = np.s_[yy0:yy1, xx0:xx1]
        check(not ((alpha[sl] > 0.001) & (level > 0.001)).any(), "Lids overlap")
        rg[sl] = np.where((level > 0)[..., None], brush, rg[sl])
        alpha[sl] = np.maximum(level, alpha[sl])
        logs.append(info)
    alpha[props["pin"]] = 0.0
    return rgba(rg, alpha * 255), logs


def study(tag):
    t = time.monotonic()
    out = scoped(HOME, tag)
    out.mkdir()
    archive_source(
        out, __file__, "fold.py", "socket_fit.py", "gaze_fit.py", "gaze_move.py", "spacing.py", "breath.py"
    )
    boards = {}
    rows = {}
    for k, im, s, fit in prepare():
        parts = fit_once(im, s, fit)
        props = balance(im, s, fit, parts, 0.71, 0.125, 0.045)
        base = props["im"]
        lay, _, foldinfo = erase(parts["blank"], s, fit)
        surface = texture(lay, props["mx"], props["my"])
        poses = {}
        lip = lip_data(base, s)
        boards[k + "  open"] = registered(base, s, 131)
        for name, details in POSES.items():
            outlay, info = eyelids(im, s, fit, props, name)
            close = Image.alpha_composite(surface, outlay)
            if details[-1] > 0:
                close = Image.alpha_composite(close, mouth(base, s["distance"], lip, details[-1]))
            label = k + "-" + name
            close.save(out / (label + ".png"))
            boards[label] = registered(close, s, 131)
            count = changes(close, base)
            check(not count[props["pin"]].any(), "Blink touches pin")
            poses[name] = dict(pixels=pixel_sha(close), lids=info, changed=int(count.sum()))
        rows[k] = dict(
            original=pixel_sha(im),
            parent=pixel_sha(base),
            gesture=poses,
            fold=foldinfo,
            solve=props["report"],
        )
        print(k, [q["changed"] for q in poses.values()], flush=True)
    for arm in ("Q0", "Q1", "Q2"):
        matrix({k: p for k, p in boards.items() if arm in k}, len(POSES) + 1).save(out / (arm + ".png"))
    save(
        out / "report.json",
        dict(
            at=utc(),
            elapsed=time.monotonic() - t,
            rows=rows,
            poses=POSES,
            feedback=digest(WORK / "feedback-01.json"),
            status="post-intervention study, no grade",
        ),
    )
    seal(out)


if __name__ == "__main__":
    study(sys.argv[1])
