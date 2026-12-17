"""Small changes of aperture with the local paper grain and detected lip.

The variation called 'air' uses two separate boundaries and a tiny warm
interior. Its corners have hardly any smile. 'smile' relaxes the eyelids
independently, so closing the eyes need not imply amusement.
"""

import sys
import time

import numpy as np
from PIL import Image

from .gaze_move import remap, prepare, blend, archive_source
from .gaze_fit import gray, soften, blur
from .plates import rgba, rgb, pixel_sha, changes
from .breath import lip_data
from .jawline import head, trace
from .doze import eyelids
from .socket_fit import fit_once, texture
from .fold import erase
from .session import utc, scoped, check, save, digest, seal, WORK
from .focus import HOME, matrix
from .spacing import registered


# Half width, upper bow, lower bow, corner lift, openness.
LIPS = {
    "air": (0.058, 0.019, 0.014, 0.001, 0.89),
    "sigh": (0.075, 0.017, 0.014, 0.006, 0.9),
    "speak": (0.069, 0.024, 0.029, 0.002, 1.0),
    "smile": (0.101, 0.0, 0.004, 0.019, 0.21),
}


def lip_patch(im, s, lip, name):
    d = s["distance"]
    width, up, down, rise, saturation = LIPS[name]
    cx, cy, ox = lip["cx"], lip["cy"], lip["rx"]
    w = np.clip(width * d * 0.77 + 0.23 * ox, 0.82 * width * d, 1.18 * width * d)
    x0, y0 = round(cx - 0.239 * d), round(cy - 0.135 * d)
    x1, y1 = round(cx + 0.239 * d), round(cy + 0.135 * d)
    sy, sx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
    x = sx - cx
    y = sy - cy
    base = rgb(im)[y0:y1, x0:x1].astype(np.float32)
    u = x / w
    in_lip = (abs(x) < ox + 0.021 * d) & (abs(y) < 0.027 * d)
    region = base[in_lip]
    # Colour of the original mouth, keeping a little of its own paper.
    intensity = np.mean(region, axis=1)
    dark = region[intensity <= np.percentile(intensity, 8.0)]
    ink = np.median(dark, axis=0)
    paper = np.median(region[intensity >= np.percentile(intensity, 63.0)], axis=0)
    # High-frequency tooth of the local paper and skin in the surrounding
    # area, sampled below the lower lip. Preserve side hatching.
    p = remap(base, sx - x0, 0.075 * d + 0.37 * y + cy - y0)
    soft = p - blur(p, 1.5)
    tone = paper + np.clip(soft, -3.5, 3.5)
    old = max(0.073 * d, ox + 0.024 * d)
    cover = soften((max(old, w) + 0.035 * d - abs(x)) / (0.034 * d))
    cover *= soften((0.089 * d - abs(y)) / (0.031 * d))
    neutral = np.maximum(0.0, 1.0 - u * u)
    tilt = np.clip(lip["tilt"] * 0.43, -0.006 * d, 0.006 * d)
    axis = tilt * u + d * (0.004 - rise * u * u)
    phase = y - axis
    upper = -up * d * (neutral**0.85) * (1.0 - 0.205 * u)
    lower = down * d * (neutral**0.84) * (1.0 + 0.105 * u)
    # Place the weight on the upper arc, leaving the lower line half open.
    visible = soften((1.069 - abs(u)) / 0.183)
    alpha = soften((phase - upper + 0.56) / 1.16) * soften((lower - phase + 0.52) / 1.12) * visible
    bias = soften((phase - upper + 0.47) / np.maximum(1.0, lower - upper + 0.89))
    red = ink * 0.46 + np.float32([194.0, 106.0, 97.0]) * 0.54
    pink = ink * 0.33 + np.float32([251.0, 170.0, 144.0]) * 0.67
    interior = blend(red, pink, bias)
    body = blend(tone, interior, alpha * saturation)
    width_px = np.clip(0.0058 * d, 0.87, 1.46)
    t = soften((1.092 - abs(u)) / 0.173)
    wet = soften((abs(u) - 0.09) / 0.71)
    hi = t * soften((width_px + 0.68 - abs(phase - upper)) / 1.32)
    lo = t * soften((width_px + 0.39 - abs(phase - lower)) / 1.23)
    if name == "smile":
        shape = 1.0 - 0.54 * np.exp(-(((u - 0.07) / 0.39) ** 2))
        top = hi * shape * 0.963
        bottom = lo * 0.09
    else:
        top = hi * (0.746 + 0.23 * wet)
        bottom = lo * (0.17 + 0.48 * wet)
    arc = ink * 0.857 + np.float32([105.0, 52.0, 42.0]) * 0.143
    coloured = blend(body, arc, np.maximum(top, bottom))
    # A trace of warm shadow below, much lighter than the interior.
    crimson = np.exp(-((u / 0.77) ** 2) - ((phase - lower - 2.0) / (0.021 * d)) ** 2)
    coloured = blend(coloured, np.float32([222.0, 132.0, 112.0]), crimson * 0.121)
    out = Image.new("RGBA", im.size)
    out.paste(rgba(coloured, cover * 255.0), (x0, y0))
    return out, dict(
        size=float(w),
        colour=ink.tolist(),
        tilt=float(tilt),
        envelope=out.getbbox(),
        y=cy,
        x=cx,
        configuration=name,
    )


def project_point(mx, my, cx, cy):
    """Invert a previously checked smooth warp without searching the face."""
    u, v = float(cx), float(cy)
    for _ in range(20):
        ix = int(np.floor(u))
        iy = int(np.floor(v))
        check(0 <= ix < mx.shape[1] - 1 and 0 <= iy < mx.shape[0] - 1, "Out-of-bounds landmark")
        dx = u - ix
        dy = v - iy
        ww = np.array([[(1.0 - dx) * (1.0 - dy), dx * (1.0 - dy)], [(1.0 - dx) * dy, dx * dy]])
        eu = float((mx[iy : iy + 2, ix : ix + 2] * ww).sum()) - cx
        ev = float((my[iy : iy + 2, ix : ix + 2] * ww).sum()) - cy
        if max(abs(eu), abs(ev)) < 1e-5:
            return u, v
        u -= eu
        v -= ev
    raise ValueError("Inconsistent landmark map")


def registered_lip(parent, stats, previous, mx, my, jaw):
    """A moved drawing is still the same drawing.

    Refitting the mouth by appearance alone can mistake the chin for a
    dark lip. The fitting result is evidence, not the editing coordinate.
    """
    d = stats["distance"]
    cx, cy = previous["cx"], previous["cy"]
    x, y = project_point(mx, my, cx, cy)
    left = project_point(mx, my, cx - previous["rx"], cy)
    right = project_point(mx, my, cx + previous["rx"], cy)
    z = project_point(mx, my, jaw["peak_x"], jaw["peak_y"])
    fit = lip_data(parent, stats)
    dx, dy = fit["cx"] - x, fit["cy"] - y
    disagreement = bool(np.hypot(dx, dy) > 0.037 * d)
    # Require evidence of actual mouth ink at the propagated landmark.
    a = gray(rgb(parent))
    yi, xi = np.mgrid[: a.shape[0], : a.shape[1]].astype(np.float32)
    valid = (abs(xi - x) < 0.148 * d) & (abs(yi - y) < 0.045 * d)
    ink = valid & (a < 224.0) & (blur(a, 0.022 * d) - a > 7.0)
    check(float(ink.sum()) > max(4.0, 0.00032 * d * d), "No ink at carried mouth")
    check(z[1] - y > 0.16 * d, "Mouth at risk of crossing chin")
    transformed = dict(previous, cx=x, cy=y, rx=0.5 * (right[0] - left[0]))
    return transformed, dict(
        detected=fit,
        projected=[x, y],
        abstained_from_redetection=disagreement,
        deviation_px=float(np.hypot(dx, dy)),
        ink=int(ink.sum()),
        chin_after=z,
        clearance=float(z[1] - y),
        rule="carry original anchor through verified geometry",
    )


def take(im, s, fit):
    parts = fit_once(im, s, fit)
    jaw = trace(im, s, parts["chin"])
    props = head(im, s, fit, parts, jaw)
    closed, _, foldinfo = erase(parts["blank"], s, fit)
    ground = texture(closed, props["mx"], props["my"])
    lip, cross = registered_lip(props["im"], s, parts["chin"]["mouth"], props["mx"], props["my"], jaw)
    props.update(closed=ground, fold=foldinfo, jaw=jaw, lip=lip, cross=cross)
    return parts, props


def study(tag):
    folder = scoped(HOME, tag)
    folder.mkdir()
    t = time.monotonic()
    archive_source(folder, __file__, "jawline.py", "fold.py", "doze.py", "socket_fit.py")
    cells = {}
    details = {}
    rows = {}
    for k, im, s, fit in prepare():
        parts, props = take(im, s, fit)
        base = props["im"]
        lid, eye = eyelids(im, s, fit, props, "rest")
        close = Image.alpha_composite(props["closed"], lid)
        lip = props["lip"]
        record = {}
        cells[k + "  open"] = registered(base, s, 122)
        for name in LIPS:
            patch, row = lip_patch(base, s, lip, name)
            sample = Image.alpha_composite(close, patch)
            label = k + "-" + name
            sample.save(folder / (label + ".png"))
            cells[label] = registered(sample, s, 122)
            frame = registered(sample, s, 410)
            loc = round(1.36 * 410 + (lip["cy"] - s["mid"][1]) * 410 / s["distance"])
            details[label] = frame.crop((415, loc - 42, 591, loc + 42))
            record[name] = dict(
                info=row, changed=int(changes(sample, base).sum()), pixels=pixel_sha(sample)
            )
        rows[k] = dict(parent=pixel_sha(base), modes=record, lip=lip, lids=eye, cross=props["cross"])
        print(
            k,
            round(props["cross"]["deviation_px"], 2),
            props["cross"]["abstained_from_redetection"],
            flush=True,
        )
    matrix(details, 4).save(folder / "tips.png")
    for arm in ("Q0", "Q1", "Q2"):
        matrix({k: p for k, p in cells.items() if arm in k}, 5).save(folder / (arm + ".png"))
    save(
        folder / "report.json",
        dict(
            at=utc(),
            elapsed_s=time.monotonic() - t,
            rows=rows,
            recipes=LIPS,
            author=digest(WORK / "feedback-01.json"),
        ),
    )
    seal(folder)


if __name__ == "__main__":
    study(sys.argv[1])
