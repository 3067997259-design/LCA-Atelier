"""Reading lower on the page without translating the whole eye with the iris.

The eye socket, iris travel, upper lash, lower rim and the direction of the
outer flicks are separate controls. Source rasters remain immutable.
"""

import sys
import time

import numpy as np
from PIL import Image

from .plates import pixel_sha, changes, rgba
from .gaze_fit import X0, Y0, W, base_axes, extract, soften, gray, line1
from .gaze_move import prepare, archive_source, frame, remap, blend
from .doze import imprint
from .session import WORK, check, save, digest, scoped, seal, utc
from .speech import take
from .focus import HOME, matrix
from .spacing import registered


# Upper pupil position is relative to the original aperture. A look down
# can be more or less decisive without converting to a blink.
STUDY = {
    "glance": (0.404, 0.833, -0.04),
    "line": (0.455, 0.89, 0.0),
    "near": (0.523, 0.911, 0.043),
}


def filament(ink, c, w, a, x, y):
    # Sample the parent line on a slightly shortened tangent segment.
    # Avoid treating an old, very dark upper iris as a second lash.
    xpos = np.arange(W)
    c0 = np.interp(x, xpos, c[0]).astype(np.float32)
    width = np.interp(x, xpos, w[0]).astype(np.float32)
    ink0 = remap(a, x, c0 + y)
    grey = gray(ink0)
    lane = soften((y + 1.91 * width + 1.7) / 4.7) * soften((width + 0.43 - y) / 2.96)
    keep = soften((227.0 - grey) / 68.0) * lane
    colour = blend(ink0, ink, soften((grey - 156.0) / 74.0) * 0.28)
    return colour, keep


def drawing(a, e, values, x, y):
    iris, cx, u, c, w, line, top, floor, gap = frame(e)
    z = e["lash"]
    i, j = z["medial"], z["temporal"]
    span = j - i
    amount, depth, direction = values
    bias = e["image_direction"]
    ink, grain = imprint(a, e)
    # Aperture and convergence are independent. Keep some paper white
    # on either side of the iris even at the ends of a line.
    t = (x - i) / span
    q = np.clip(t, 0.0, 1.0)
    alpha = soften((t + 0.015) / 0.162) * soften((1.052 - t) / 0.123)
    middle = np.clip((cx - i) / span + 0.041, 0.384, 0.505)
    p = (q - middle) / np.where(q < middle, middle, 1.0 - middle)
    ht = top + gap * amount
    inner = gap * (0.189 - 0.201 * amount)
    outer = gap * (0.251 - 0.526 * amount)
    slope = np.where(q < middle, inner, outer)
    ylash = ht + slope * (0.66 * p * p + 0.34 * p * p * abs(p)) + 0.032 * gap * (middle - q)
    ylash += 0.49 * np.sin(9.1 * q + bias * 0.43) * np.sin(np.pi * q)
    # Preserve the turning part of the individual upper lash. Allow a
    # longer tail on the temporal end instead of straightening the arc.
    guide = line1(c[0], 4.64)
    ref = np.interp(x, np.arange(W), guide).astype(np.float32) - guide[round(cx)]
    fan = 0.291 + 0.125 * soften((q - 0.714) / 0.27)
    ylash += fan * ref
    dist = y - ylash
    # A shallow, asymmetric lower rim. The outer corner meets the upper
    # one; the inside dissipates under the skin.
    curve = (x - cx) / (j - cx)
    low = floor + gap * (0.065 - 0.137 * curve**2 - 0.245 * curve**4)
    low = np.where(x < cx, floor + gap * (0.065 - 0.405 * curve**2 - 0.003 * abs(curve)), low)
    lim = y - low
    inside = soften((dist + 0.31) / 1.41) * soften((1.17 - lim) / 1.73)
    half = soften((t + 0.012) / 0.13) * soften((0.994 - t) / 0.204)
    # Derive the white from the open eye before tinting it under the lid.
    val = gray(a)
    ref = np.percentile(a[val >= np.percentile(val, 84.0)], 64, axis=0)
    white = 0.81 * ref + 0.19 * np.float32([254.8, 246.0, 239.0])
    sclera = white - np.exp(-(((dist - 3.0) / 13.0) ** 2))[..., None] * np.float32([23.0, 27.0, 27.0])
    # The original iris and its reflected light travel together. Crop
    # at the rim, leaving their colour and stroke shape intact.
    dx = direction * bias * 216.0 + 2.2
    dy = float(depth * gap + top - e["pupil"]["y"])
    qx = cx + (x - cx - dx) * (1.0 - 0.098 * amount)
    qy = iris["y"] + (y - dy - iris["y"]) * (1.0 + 0.142 * amount)
    px = (qx - cx - iris["lean"] * (qy - iris["y"])) / iris["rx"]
    py = (qy - iris["y"]) / iris["ry"]
    radius = np.hypot(px, py)
    src = remap(a, qx, qy)
    # Hide pixels from the old upper eyelid above the iris boundary.
    safe = np.interp(qx, np.arange(W), c[0]).astype(np.float32)
    exclusion = soften((safe + 4.0 - qy) / 4.0)
    src = blend(src, 0.57 * ink + 0.43 * ref, exclusion * 0.667)
    annulus = soften((1.082 - radius) / 0.103)
    shade = 0.223 * np.exp(-(((dist - 5.0) / 11.8) ** 2))
    src = blend(src, ink, shade)
    globe = blend(sclera, src, annulus)
    # Thin reflected pressure/contact under the iris; let the sclera taper.
    rim = soften((1.5 - abs(lim + 0.42)) / 1.78)
    globe = blend(globe, ink, rim * (0.015 + 0.338 * annulus))
    # Reuse colour and texture from the actual lash; taper both ends.
    ax = i + span * (0.036 + 0.911 * q)
    prop = 0.677 + 0.224 * q - 0.292 * q**8
    mark, near = filament(ink, c, w, a, ax, dist / prop)
    near *= alpha
    # Preserve a taper on the inward edge rather than ending it abruptly.
    near *= soften((t + 0.027) / 0.073)
    # Supplemental corner, fold and a few irregular, very light ticks.
    # An outer lash fans out and then turns down. Follow the old drawing
    # in tangential coordinates instead of drawing a straight corner.
    active = soften((q - 0.717) / 0.208)
    ref_x = x + (x - i - 0.843 * span) * 0.08
    source_c = np.interp(ref_x, np.arange(W), c[0]).astype(np.float32)
    ref_y = source_c + dist / (0.866 + 0.14 * q)
    old_tip = remap(a, ref_x, ref_y)
    on_paper = soften((232.0 - gray(old_tip)) / 82.0)
    edge = soften((dist + 12.0) / 5.0) * soften((33.0 - dist) / 9.0)
    inside_arc = soften((t - 0.692 - dist * 0.0012) / 0.126)
    outer = on_paper * edge * inside_arc
    outer *= soften((1.032 - t - 0.0021 * dist) / 0.062)
    outer *= soften((23.0 - dist) / 9.7) * soften((dist + 10.9) / 3.9)
    mark = blend(mark, old_tip, active)
    near = (
        np.maximum(near * (1.0 - active), outer * active)
        + np.minimum(near * (1.0 - active), outer * active) * 0.835
    )
    # A small wing softens the join between the crease and the outer lash.
    sep = abs(dist + 1.27 + (t - 0.86) * span * 0.279)
    flick = soften((2.64 - sep) / 1.64) * soften((q - 0.67) / 0.18) * soften((1.045 - t) / 0.103) * 0.91
    flick = np.maximum(
        flick,
        soften((1.82 - abs(dist - 1.0 + (t - 0.864) * span * 0.135)) / 1.904)
        * soften((q - 0.781) / 0.11)
        * soften((1.068 - t) / 0.12)
        * 0.93,
    )
    far = soften((1.57 - abs(y - ylash + 13.6 + 2.5 * p - 0.33 * p**2)) / 1.61)
    far *= 0.41 * soften((q - 0.039) / 0.136) * soften((0.86 - q) / 0.218)
    ticks = np.zeros_like(x)
    for m, a0 in ((0.671, 1.07), (0.729, 1.14), (0.802, 1.126)):
        tiny = abs((q - m) * span - 0.31 * (lim - 1.9))
        tip = soften((a0 + 0.42 - tiny) / 1.32) * soften((3.33 - abs(lim - 3.27)) / 1.6)
        ticks = np.maximum(ticks, tip * 0.36)
    accents = np.maximum.reduce((flick, far, ticks))
    cap = inside * np.maximum(half * 0.792, annulus * soften((t + 0.051) / 0.086))
    # All contributions here are premultiplied for edge registration.
    mass = cap * (1.0 - near)
    natural = (mark * near[..., None] + globe * mass[..., None]) * (1.0 - accents)[..., None]
    value = natural + ink * accents[..., None]
    purity = (near + mass) * (1.0 - accents) + accents
    value /= np.maximum(purity[..., None], 1e-7)
    return value, purity, dict(shift=[dx * bias, dy], open=float(gap), height=float(ht), ink=ink.tolist())


def look(im, s, fit, props, setting):
    h, w = im.height, im.width
    alpha = np.zeros((h, w), np.float32)
    paint = np.zeros((h, w, 3), np.float32)
    mid = s["mid"][0]
    reports = []
    for side, e in enumerate(fit):
        cx, cy, sign, scale = base_axes(s, side)
        x0 = cx - sign * props["offset"]
        left, right = int(x0 - 110 * scale), int(x0 + 110 * scale + 2)
        upper, lower = int(cy - 47 * scale), int(cy + 125 * scale + 2)
        check(0 <= left < right <= w and 0 <= upper < lower <= h, "Bad reading window")
        yy, xx = np.mgrid[upper:lower, left:right].astype(np.float32)
        x = X0 + sign * (xx - x0) / scale
        y = Y0 + (yy - cy) / scale
        layer, cap, info = drawing(extract(im, s, side), dict(e, image_direction=sign), setting, x, y)
        cap *= soften(((xx - mid) * sign - 0.064 * s["distance"]) / (0.034 * s["distance"]))
        sl = np.s_[upper:lower, left:right]
        check(not ((alpha[sl] > 0) & (cap > 0)).any(), "Merged reading layers")
        alpha[sl] = np.maximum(alpha[sl], cap)
        paint[sl] = np.where((cap > 0)[..., None], layer, paint[sl])
        reports.append(info)
    alpha[props["pin"]] = 0.0
    return rgba(paint, alpha * 255.0), reports


def inspect(tag):
    t = time.monotonic()
    folder = scoped(HOME, tag)
    folder.mkdir()
    archive_source(folder, __file__, "doze.py", "speech.py", "socket_fit.py", "jawline.py")
    cells = {}
    rows = {}
    for k, im, s, fit in prepare():
        _, props = take(im, s, fit)
        base = props["im"]
        cases = {}
        cells[k + "  open"] = registered(base, s, 120)
        for name, val in STUDY.items():
            reading, report = look(im, s, fit, props, val)
            shot = Image.alpha_composite(props["closed"], reading)
            label = k + "-" + name
            shot.save(folder / (label + ".png"))
            cells[label] = registered(shot, s, 120)
            cnt = changes(shot, base)
            check(not cnt[props["pin"]].any(), "Touched pin")
            cases[name] = dict(data=report, changed=int(cnt.sum()), image=pixel_sha(shot))
        rows[k] = dict(parent=pixel_sha(base), poses=cases)
        print(k, flush=True)
    for arm in ("Q0", "Q1", "Q2"):
        matrix({k: v for k, v in cells.items() if arm in k}, 4).save(folder / (arm + ".png"))
    save(
        folder / "report.json",
        dict(
            at=utc(),
            elapsed_s=time.monotonic() - t,
            rows=rows,
            settings=STUDY,
            author=digest(WORK / "feedback-01.json"),
            scored=False,
        ),
    )
    seal(folder)


if __name__ == "__main__":
    inspect(sys.argv[1])
