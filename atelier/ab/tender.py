"""Small actions above and below the lashes. Untouched input remains a layer."""

import sys
import time
import cv2
import numpy as np
from PIL import Image, ImageDraw

from .gaze_fit import X0, Y0, X, Y, S, H, W, extract, blur, gray, soften, samples
from .gaze_move import remap, blend, archive_source, project, prepare
from .session import scoped, check, utc, save, seal
from .focus import HOME, matrix, panel
from .plates import quant, rgba, pixel_sha, changes


LIFT = 71


def top_region(im, s, index):
    shifted = dict(s, lids=[dict(item, y=item["y"] - LIFT * s["distance"] / S) for item in s["lids"]])
    return extract(im, shifted, index)


def gold_region(a):
    r, g, b = a.transpose(2, 0, 1)
    detect = (r > 166) & (g - b > 46) & (r - b > 56) & (r - g > 9) & (r - g < 57)
    cap = cv2.dilate(detect.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (25, 25)))
    return cap > 0


def detect(a, e):
    x = e["iris"]["x"]
    g = gray(a)
    smooth = blur(g, 0.91)
    score = blur(g, 4.1) - smooth
    dx = cv2.Sobel(smooth, cv2.CV_32F, 1, 0)
    dy = cv2.Sobel(smooth, cv2.CV_32F, 0, 1)
    orient = blur(abs(dy), 1.85) / (9.0 + blur(abs(dx), 1.81) + blur(abs(dy), 1.85))
    response = blur(soften((score - 0.13) / 27.0) * soften((orient - 0.20) / 0.48), 1.28)
    response[gold_region(a)] = 0
    # Estimate an arc from long, mostly horizontal marks lying above
    # the eyelid crease. Rows touching image edges have no support.
    h, p, q = np.meshgrid(
        np.arange(-115.0, -34.0, 2.0), np.linspace(-0.36, 0.43, 24), np.linspace(0.00, 0.52, 13)
    )
    us = np.linspace(-43.0, 48.0, 45)
    xs = us + x
    ys = Y0 + LIFT + h.reshape(-1, 1) + p.reshape(-1, 1) * us + q.reshape(-1, 1) * us**2 / 71
    signal = samples(response, xs, ys)
    merit = signal.mean(axis=1) + 0.56 * np.minimum(
        signal[:, :16].mean(axis=1), signal[:, 25:].mean(axis=1)
    )
    merit -= abs(h.ravel() + 61) * 0.00052 + abs(p.ravel() - 0.02) * 0.026
    merit -= abs(q.ravel() - 0.18) * 0.032
    k = merit.argmax()
    return dict(
        x=x,
        y=Y0 + LIFT + float(h.ravel()[k]),
        slope=float(p.ravel()[k]),
        radius=float(q.ravel()[k]),
        merit=float(merit[k]),
        present=bool(merit[k] > 0.060),
    )


def brow(q, xx):
    t = xx - q["x"]
    return q["y"] + t * q["slope"] + t * t * q["radius"] / 71


def diagram(tag):
    out = scoped(HOME, tag)
    out.mkdir()
    t = time.monotonic()
    archive_source(out, __file__)
    data = {}
    tiles = {}
    for k, im, s, fit in prepare():
        for i, e in enumerate(fit):
            a = top_region(im, s, i)
            q = detect(a, e)
            data[k + "-" + str(i)] = q
            img = Image.fromarray(quant(a))
            xx = np.linspace(q["x"] - 44, q["x"] + 49, 47)
            points = list(zip(xx, brow(q, xx)))
            ImageDraw.Draw(img).line(points, fill="#267066" if q["present"] else "#b73335", width=1)
            tiles[k + f" {i} {q['merit']:.2f}"] = img.crop((0, 36, W, 193))
    matrix(tiles, 6).save(out / "loc.png")
    save(out / "report.json", dict(at=utc(), time_s=time.monotonic() - t, rows=data))
    seal(out)


def lift_brow(a, e, level):
    q = detect(a, e)
    before = gray(a)
    r = X - q["x"]
    curve = brow(q, X)
    dist = Y - curve
    limit = np.exp(-(((r + 5.0) / 55.0) ** 4))
    support = soften((14.0 - abs(dist)) / 6.0) * limit * soften((93.0 - abs(r)) / 22.0)
    dx = blur(abs(cv2.Sobel(before, cv2.CV_32F, 1, 0)), 1.61)
    dy = blur(abs(cv2.Sobel(before, cv2.CV_32F, 0, 1)), 1.61)
    steep = soften((dx - 1.75 * dy - 9.0) / 33.0)
    crossing = cv2.dilate(steep, np.ones((8, 3), np.uint8))
    code = soften((q["merit"] - 0.050) / 0.14)
    cap = support * (1.0 - 0.91 * crossing) * (~gold_region(a)) * code
    move = level * np.clip(2.0 + 0.068 * r, -3, 4.45)
    # The axial component of movement relaxes the inner brow, with less
    # change at the hairs which pass in front of it.
    softened = remap(a, X - 0.97 * level, Y - move * limit)
    return softened, cap, q


def ease_cheek(a, e, level):
    # This window is centred lower than the lash: preserve the outer boundary
    # and hatching, broadening the blush and lifting it by a few pixels.
    x = e["iris"]["x"]
    lower = e["iris"]["y"] + e["iris"]["ry"]
    y = lower + 32.0
    u = (X - x - 8.0) / 62.0
    v = (Y - y) / 24.0
    inner = np.exp(-u * u - 0.59 * v * v)
    shade = soften((Y - lower - 2.0) / 17.0) * soften((1.18 - abs(u)) / 0.34) * soften((2.82 - v) / 0.59)
    shift = remap(a, X - 0.38 * level, Y + inner * 3.46 * level)
    color = gray(shift)
    warm = soften((color - 112.0) / 95.0) * inner * level
    shift = blend(shift, np.float32([255.0, 143.0, 141.0]), warm * 0.155)
    cap = shade * soften((inner - 0.009) / 0.23)
    # Preserve creases or side hair that are darker than the red hatching.
    cap *= soften((gray(a) - 99.0) / 71.0)
    cap *= soften((H - 4 - Y) / 12.0) * soften((W - 4 - X) / 11.0) * soften((X - 4.0) / 11.0)
    return shift, cap, dict(height=float(y))


def native_brows(im, s, fit, level):
    from .gaze_fit import base_axes

    h, w = im.height, im.width
    alpha = np.zeros((h, w), np.float32)
    shade = np.zeros((h, w, 3), np.float32)
    rows = []
    for idx, e in enumerate(fit):
        a = top_region(im, s, idx)
        brow_patch, cap, info = lift_brow(a, e, level)
        cx, cy, side, scale = base_axes(s, idx)
        radius = round(S * scale * 0.43)
        x0, x1 = max(0, int(cx - radius)), min(w, int(cx + radius))
        y0, y1 = max(0, int(cy - radius * 1.38)), min(h, int(cy))
        yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
        x = X0 + (xx - cx) * side / scale
        y = Y0 + LIFT + (yy - cy) / scale
        sh = remap(brow_patch, x, y)
        m = np.clip(cv2.remap(np.float32(cap), x, y, cv2.INTER_LINEAR), 0, 1)
        check(not (alpha[y0:y1, x0:x1] * m > 0).any(), "Eyebrow overlap")
        patch = shade[y0:y1, x0:x1]
        patch[m > 0] = sh[m > 0]
        alpha[y0:y1, x0:x1] = np.maximum(alpha[y0:y1, x0:x1], m)
        rows.append(info)
    return rgba(shade, alpha * 255), rows


def expressive(im, stats, fit, level=1.0):
    from .breath import release

    edit, lids, lip, info = release(im, stats, fit, level)
    raised, rows = native_brows(im, stats, fit, level)
    _, cheek, patch = project(im, stats, fit, ease_cheek, level)
    # Build the visible expression only from the same underlying exposure.
    # No transfer samples, past faces or other candidates enter this step.
    maps = [("eyebrows", raised), ("cheeks", cheek), ("lids", lids), ("mouth", lip)]
    top = Image.new("RGBA", im.size)
    for name, coat in maps:
        top = Image.alpha_composite(top, coat)
    info.update(arches=rows, blush=patch)
    trial = Image.alpha_composite(im, top)
    return trial, top, maps, info


def audition(tag, level):
    out = scoped(HOME, tag)
    out.mkdir()
    t = time.monotonic()
    archive_source(out, __file__, "breath.py", "edge_lock.py", "gaze_move.py", "gaze_fit.py")
    samples = {}
    rows = {}
    for k, im, s, fit in prepare():
        trial, patch, maps, info = expressive(im, s, fit, level)
        bounds = patch.getbbox()
        patch.crop(bounds).save(out / (k + "-patch.png"))
        rows[k] = dict(
            bounds=bounds,
            ink=info,
            source=pixel_sha(im),
            edited=pixel_sha(trial),
            changes=int(changes(im, trial).sum()),
        )
        samples[k] = panel(trial, s)
    matrix(samples).save(out / "board.png")
    save(out / "result.json", dict(at=utc(), duration_s=time.monotonic() - t, level=level, rows=rows))
    seal(out)


if __name__ == "__main__":
    audition(sys.argv[1], float(sys.argv[2]))
