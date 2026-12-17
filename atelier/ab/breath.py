"""Re-use the actual ink of a pencil or painted portrait to release tension.
All actions start from the same registered drawing and the same fits.
"""

import sys
import time

import cv2
import numpy as np
from PIL import Image, ImageDraw

from .focus import HOME, matrix, panel
from .gaze_move import archive_source, prepare, project, faceskin, frame, dermis, remap, blend
from .gaze_fit import X, Y, W, blur, line1, gray, soften, squash
from .session import scoped, check, save, seal, utc
from .plates import rgb, rgba, changes, pixel_sha


def lip_data(im, stats):
    """Look for a short, warm line between nose and chin, not a dark pixel."""
    x0, y0 = stats["mid"]
    d = stats["distance"]
    w = int(0.64 * d)
    h = int(0.495 * d)
    left = round(x0 - 0.5 * w)
    above = round(y0 + 0.437 * d)
    a = rgb(im)[above : above + h, left : left + w].astype(np.float32)
    g = gray(a)
    r, s, b = a.transpose(2, 0, 1)
    y, x = np.mgrid[:h, :w].astype(np.float32)
    u = (left + x - x0) / d
    v = (above + y - y0) / d
    darkness = np.clip((blur(g, 0.026 * d) - g - 5) / 72.0, 0.0, 1.0)
    contrast = squash((232.0 - g) / 60.0)
    penalty = squash((r - b + 5) / 32.0)
    strength = darkness * contrast * (0.72 + 0.28 * penalty)
    arena = (abs(u) < 0.236) & (v > 0.552) & (v < 0.876)
    # Strength across a lip tends to span multiple columns of ink.
    weighted = cv2.GaussianBlur(strength * arena, (0, 0), d * 0.055, sigmaY=d * 0.012)
    kernel = cv2.GaussianBlur(strength * arena, (0, 0), d * 0.011, sigmaY=d * 0.050)
    score = (
        weighted / (0.25 + kernel * 0.8) * np.exp(-0.39 * ((u / 0.17) ** 2 + ((v - 0.703) / 0.138) ** 2))
    )
    iy, ix = np.unravel_index(int(score.argmax()), g.shape)
    core = (strength > 0.044) & (np.abs(x - ix) < 0.129 * d) & (np.abs(y - iy) < 0.046 * d) & arena
    low = np.maximum(0.0, strength - 0.044) * core
    check(float(low.sum()) > 1.0e-3, "No lip support")

    def quantile(field, weight, q):
        idx = np.argsort(field)
        c = weight[idx].cumsum()
        return float(field[idx][np.searchsorted(c, c[-1] * q)])

    yv, xv = np.where(core)
    weights = low[core]
    xmin = quantile(xv, weights, 0.027)
    xmax = quantile(xv, weights, 0.973)
    radius = max(0.5 * (xmax - xmin) + 0.006 * d, 0.035 * d)
    cx = 0.5 * (xmin + xmax)
    dx = (xv - cx) / radius
    basis = np.stack((dx * 0 + 1, dx, dx * dx), axis=1)
    wt = np.sqrt(weights / (1.0 + abs(dx) ** 4 * 0.25))
    beta = np.linalg.lstsq(basis * wt[:, None], yv * wt, rcond=None)[0]
    median = quantile(yv, weights, 0.5)
    intercept, gradient, curvature = [float(q) for q in beta]
    baseline = float(np.clip(intercept, median - 0.026 * d, median + 0.026 * d))
    return dict(
        cx=cx + left,
        cy=baseline + above,
        rx=radius,
        tilt=float(np.clip(gradient, -0.018 * d, 0.018 * d)),
        curvature=float(np.clip(curvature, -0.019 * d, 0.019 * d)),
        value=float(score[iy, ix]),
        strength=float(low.sum()),
        samples=int(core.sum()),
    )


def mouth_view(im, p):
    view = im.convert("RGB")
    pen = ImageDraw.Draw(view)
    x, y, w = p["cx"], p["cy"], p["rx"]
    pen.rectangle((x - w - 2, y - w * 0.58, x + w + 2, y + w * 0.58), outline="#16746b", width=1)
    u = np.linspace(-1, 1, 41)
    pen.line(list(zip(x + u * w, y + p["tilt"] * u + p["curvature"] * u * u)), fill="#be3366", width=1)
    return view


def mouth(im, d, info, level=1.0):
    """Bend the existing lip, keeping pen lift and weight. Protect the nose."""
    cx, cy, w = info["cx"], info["cy"], info["rx"]
    x0, y0 = round(cx - 0.233 * d), round(cy - 0.11 * d)
    rh, rw = round(0.221 * d), round(0.466 * d)
    y, x = np.mgrid[y0 : y0 + rh, x0 : x0 + rw].astype(np.float32)
    a = rgb(im)[y0 : y0 + rh, x0 : x0 + rw].astype(np.float32)
    sx = 1 + level * np.clip((0.107 * d - w) / w, 0.20, 1.35)
    u = (x - cx) / (w * sx)
    profile = info["tilt"] * u + info["curvature"] * u * u
    target = 0.011 * d - 0.023 * d * u * u + 0.33 * info["tilt"] * u
    delta = level * (target - profile)
    cap = soften((1.76 - abs(u)) / 0.52) * soften((0.082 * d - abs(y - cy)) / (0.042 * d))
    orig_x = cx + w * u
    reshaped = remap(a, orig_x - x0, y - delta - y0)
    out = Image.new("RGBA", im.size, (0, 0, 0, 0))
    out.paste(rgba(reshaped, cap * 255), (x0, y0))
    return out


def inspection(tag):
    out = scoped(HOME, tag)
    out.mkdir()
    t = time.monotonic()
    archive_source(out, __file__)
    samples = {}
    trials = {}
    movements = {}
    for k, im, stats, fit in prepare():
        q = lip_data(im, stats)
        samples[k] = panel(mouth_view(im, q), stats, 140)
        layer = mouth(im, stats["distance"], q)
        img = Image.alpha_composite(im, layer)
        trials[k] = panel(img, stats, 184)
        movements[k] = q
    matrix(samples).save(out / "check.png")
    matrix(trials).save(out / "board.png")
    save(out / "result.json", dict(at=utc(), elapsed=time.monotonic() - t, observations=movements))
    seal(out)


def clip_dark(skin, a, p, rel, level):
    # Add only a very weak warm fold from the original skin, never new
    # isolated black arcs. Keep crease separation proportional to the lid.
    k = np.exp(-(((rel + 13.0 - 4.0 * p**2) / 2.9) ** 2)) * soften((0.67 - abs(p)) / 0.48)
    return k[:, :, None] * np.float32([7.0, 10.0, 9.0]) * (0.35 + 0.65 * level)


def closed(a, e, level=1.0):
    """Reprint the same pressure profile on a lowered, softened upper arch."""
    iris, cx, u, c, w, line, top, floor, gap = frame(e)
    z = e["lash"]
    i, j = z["medial"], z["temporal"]
    yrest = Y - c
    # Restore the exposed region from the warm nose bridge. The upper crease
    # and real hair ends stay visible, unlike the original guided relief.
    gy = gray(a)
    pts = np.arange(6, 19, dtype=np.float32)[:, None]
    sample = remap(gy, np.broadcast_to(X[0], (len(pts), W)), c - pts)
    best = (sample - 1.0 * abs(pts - 13.0)).argmax(axis=0)
    extra = line1(pts[best, 0], 1.75)[None, :]
    fringe = soften((yrest + extra + 1.9) / 3.65)
    r = ((X - iris["x"] - iris["lean"] * (Y - iris["y"])) / iris["rx"]) ** 2 + (
        (Y - iris["y"]) / iris["ry"]
    ) ** 2
    ir = squash((1.47 - r) / 0.27)
    support = soften((X - i + 9) / 8.0) * soften((j + 7 - X) / 6.0)
    corner = soften((X - cx - iris["rx"] * 0.45) / 15.0)
    old_end = c + 13 + corner * 17
    lower = soften((np.maximum(line + 11.0, old_end) - Y) / 9.0)
    cap = fringe * np.maximum(support * lower, ir)
    skin = faceskin(a, e)
    # The curved lash is derived from the supporting pixels along the old
    # stroke. Flatten local deviations only to the extent needed to close it.
    p = (X - (i + j) * 0.5) / ((j - i) * 0.5)
    height = gap * (0.607 - 0.088 * level)
    base = top + height
    arc = base + gap * ((0.018 + 0.275 * level) * p**2 + 0.048 * p)
    smoothed = line1(c[0], 4.0)[None, :]
    arch = arc + 0.29 * (c - smoothed)
    rel = Y - arch
    thickness = 0.79 + 0.20 * p - 0.30 * p * p - 0.27 * p**6
    off = rel / np.clip(thickness, 0.21, 1.25)
    source_x = (i + j) * 0.5 + (X - (i + j) * 0.5) * 0.81
    source_line = np.interp(source_x, np.arange(W), c[0]).astype(np.float32)
    source_y = source_line + off
    stroke = remap(a, source_x, source_y)
    shade = soften((off + 2.20 * w + 2.0) / 5.0) * soften((w + 0.7 - off) / 3.4)
    # Discard pale iris fragments on the lower side.
    color = gray(stroke)
    dark = soften((226.0 - color) / 70.0)
    taper = soften((0.943 - abs(p)) / 0.234)
    reflection = soften((1.12 - abs(p)) / 0.305)
    pen = shade * (0.32 + 0.68 * dark) * taper
    cap = np.maximum(cap, soften((abs(p) * -1.0 + 1.014) / 0.153) * soften((13.0 - abs(rel)) / 5.4))
    skin = skin - np.exp(-(((rel + 4.0) / 13.0) ** 2))[:, :, None] * reflection[:, :, None] * np.float32(
        [6.0, 10.0, 10.0]
    )
    skin, tracks = dermis(a, e, skin, yrest)
    warmth = level * np.exp(-(((rel - 29.0) / 32.0) ** 2) - ((p - 0.14) / 0.84) ** 2)
    skin = blend(skin, np.float32([255, 176, 164]), 0.235 * warmth)
    # Cheeks are warmer than the nose bridge. Blend out before the existing
    # hatching, avoiding a new pale island on top of the blush.
    mix = soften((Y - floor - 2.0) / 14.0)
    skin = blend(skin, a, mix)
    skin = skin - clip_dark(skin, a, p, rel, level)
    painted = blend(skin, stroke, pen)
    return painted, cap, dict(strands=tracks, closure=float(height))


def release(im, stats, fit, level=1.0):
    lip = lip_data(im, stats)
    main, overlay, data = project(im, stats, fit, closed, level)
    smile = mouth(im, stats["distance"], lip, level)
    overlap = (np.asarray(smile)[:, :, 3] > 0) & (np.asarray(overlay)[:, :, 3] > 0)
    check(not overlap.any(), "Mouth and blink overlap")
    result = Image.alpha_composite(main, smile)
    return result, overlay, smile, dict(eyes=data, mouth=lip)


def audition(tag, level=1.0):
    out = scoped(HOME, tag)
    out.mkdir()
    t = time.monotonic()
    archive_source(out, __file__, "gaze_move.py", "gaze_fit.py", "edge_lock.py")
    samples = {}
    rows = {}
    for k, im, stats, fit in prepare():
        result, overlay, smile, info = release(im, stats, fit, level)
        layer = Image.alpha_composite(overlay, smile)
        rect = layer.getbbox()
        layer.crop(rect).save(out / (k + "-patch.png"))
        samples[k] = panel(result, stats)
        rows[k] = dict(
            data=info,
            bounds=rect,
            changed=int(changes(im, result).sum()),
            initial=pixel_sha(im),
            edited=pixel_sha(result),
        )
    matrix(samples).save(out / "board.png")
    save(out / "result.json", dict(at=utc(), elapsed=time.monotonic() - t, level=level, rows=rows))
    seal(out)


if __name__ == "__main__":
    audition(sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 1.0)
