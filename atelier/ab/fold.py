"""Separate the moving fold of an open eye from the occluding fringe."""

import time
import sys
import cv2
import numpy as np
from PIL import Image, ImageDraw

from .session import scoped, utc, save, seal, digest, WORK
from .gaze_fit import X, Y, W, extract, soften, gray, blur
from .gaze_move import frame, remap, prepare, archive_source, blend, project
from .focus import HOME, matrix
from .socket_fit import separation
from .plates import quant, changes, pixel_sha


def along(q, x):
    v = (x - q["x"]) / 52.0
    return q["y"] + q["tilt"] * v + q["bow"] * v * v


def fold(a, e):
    iris, cx, u, c, w, line, top, floor, gap = frame(e)
    raw = gray(a)
    sm = blur(raw, 0.55)
    # A gently sloped dark ridge with skin on both sides. Avoid pulling
    # a stray downstroke when the line shares a crossing with a strand.
    dx = cv2.Sobel(sm, cv2.CV_32F, 1, 0)
    dy = cv2.Sobel(sm, cv2.CV_32F, 0, 1)
    tx = blur(dx * dx, 1.66)
    ty = blur(dy * dy, 1.66)
    orient = ty / (tx + ty + 34.0)
    contrast = np.minimum(blur(raw, 3.85) - sm, 268.0 - sm)
    ridge = soften((contrast - 0.2) / 23.0) * soften((orient - 0.21) / 0.54)
    x0 = cx + 3.0
    level, angle, bow = np.meshgrid(
        top + np.arange(-37.0, -10.0, 0.87), np.arange(-20.0, 22.1, 1.89), np.arange(3.0, 32.0, 2.25)
    )
    v = np.linspace(-0.88, 1.0, 66, dtype=np.float32)[None, :]
    yy = level.reshape(-1, 1) + angle.reshape(-1, 1) * v + bow.reshape(-1, 1) * v * v
    xx = np.broadcast_to(52.0 * v + x0, yy.shape)
    response = remap(blur(ridge, 1.41), xx, yy)
    value = 0.6 * response.mean(axis=1) + 0.4 * np.minimum(
        response[:, :29].mean(axis=1), response[:, 32:].mean(axis=1)
    )
    value -= (
        0.0013 * np.abs(angle.ravel())
        + 0.0010 * np.abs(bow.ravel() - 16.0)
        + 0.001 * abs(level.ravel() - top + 20.0)
    )
    k = value.argmax()
    info = dict(
        x=x0,
        y=float(level.ravel()[k]),
        bow=float(bow.ravel()[k]),
        tilt=float(angle.ravel()[k]),
        confidence=float(value[k]),
        active=bool(value[k] > 0.064),
    )
    return info, ridge, orient


def strand_paths(a, q):
    """Protect a local strand crossing or entering the open fold.

    The tangent is estimated on each side of the band. No decision depends
    on a portrait name, camera index, skin colour label or new hand point.
    """
    tone = gray(a)
    ridge = soften((blur(tone, 2.92) - blur(tone, 0.55) - 1.7) / 29.0)
    intercept = np.arange(W, dtype=np.float32)[None, None, :]
    centre = along(q, intercept)
    tilt = np.arange(-1.07, 1.08, 0.048, dtype=np.float32)[:, None, None]
    v = np.r_[np.arange(-18.0, -4.0), np.arange(4.0, 16.0)].astype(np.float32)[None, :, None]
    xx = intercept + tilt * v
    yy = np.broadcast_to(centre + v, xx.shape)

    def sample(delta):
        return remap(ridge, (xx + delta).reshape(-1, W), yy.reshape(-1, W)).reshape(xx.shape)

    power = sample(0) - 0.42 * (sample(3.6) + sample(-3.6))
    high = power[:, :14].mean(axis=1)
    low = power[:, 14:].mean(axis=1)
    near = power[:, 14:20].mean(axis=1)
    score = 0.474 * high + 0.14 * low + 0.19 * near + 0.30 * np.minimum(high, low)
    score -= 0.08 * abs(tilt[:, 0, :])
    # Skip a path that is tangent to the fold itself.
    deriv = (q["tilt"] + 2.0 * q["bow"] * (intercept[0, 0] - q["x"]) / 52.0) / 52.0
    score -= 0.46 * soften((tilt[:, 0, :] * deriv - 0.38) / 0.524)
    best = score.argmax(axis=0)
    merit = score.max(axis=0)
    keep = (merit > 0.113) & (cv2.dilate(merit[None, :], np.ones((1, 4), np.uint8))[0] == merit)
    gate = np.zeros_like(X)
    for ind in np.where(keep)[0]:
        m = tilt[best[ind], 0, 0]
        y = along(q, ind)
        dist = abs(X - ind - (Y - y) * m) / np.hypot(1.0, m)
        opacity = soften((merit[ind] - 0.095) / 0.19)
        protect = soften((2.88 - dist) / 1.77) * opacity
        gate = np.maximum(gate, protect * soften((17.0 - abs(Y - y)) / 6.0))
    return gate


def remove(a, e, level):
    q, ridge, orientation = fold(a, e)
    iris, cx, u, c, w, line, top, floor, gap = frame(e)
    mid = along(q, X)
    dist = Y - mid
    dx = abs((X - q["x"]) / 52.0)
    # Freeze long upright strokes with support on the hair side, but not
    # local diagonals parallel to the eyelid. Low confidence stays untouched.
    g = gray(a)
    test = (blur(g, 3.1) - blur(g, 0.56) > 7.2) & (orientation < 0.44)
    crossing = blur(test.astype(np.float32), 1.69)
    protect = np.maximum(soften((crossing - 0.011) / 0.132), strand_paths(a, q))
    inside = soften((1.26 - dx) / 0.325) * soften((top + 10.0 - Y) / 12.0)
    inside *= soften((12.0 - abs(dist)) / 5.0)
    if not q["active"]:
        inside *= 0.0
    # Propagate only a short distance past a measured horizontal ridge.
    seed = (ridge > 0.071) & (abs(dist) < 4.25) & (inside > 0)
    expand = cv2.dilate(seed.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
    mask = inside * expand * (1.0 - protect)
    fit_cv = soften((q["confidence"] - 0.05) / 0.12)
    mask *= fit_cv
    # Interpolate new paper between both sides without touching the thin,
    # steep hair tips. Leave a faint ghost of the crease as skin relief.
    upper = remap(a, X, mid - 7.0)
    lower = remap(a, X, mid + 7.0)
    t = soften((dist + 7.0) / 14.0)
    back = blend(upper, lower, t)
    sg = gray(back)
    extra = soften((219.0 - sg) / 24.0)
    midcolor = blur(a, 7.4)
    fill = blend(back, np.maximum(midcolor, back), extra)
    fill = blend(fill, blur(fill, 1.37), 0.61 + 0.0 * X)
    return fill, mask * 0.957, q


def erase(ground, s, fit):
    return project(ground, s, fit, remove, 1.0)


def demo(tag):
    d = scoped(HOME, tag)
    d.mkdir()
    t = time.monotonic()
    archive_source(d, __file__, "socket_fit.py")
    cells = {}
    rows = {}
    for k, im, s, fit in prepare():
        blank, mask, trace, pin = separation(im, s, fit)
        erased, layer, points = erase(blank, s, fit)
        for i, e in enumerate(fit):
            a = extract(blank, s, i)
            b = extract(erased, s, i)
            info = points[i]["evidence"]
            img = Image.fromarray(quant(a))
            pen = ImageDraw.Draw(img)
            x = np.arange(25.0, 159.0)
            pen.line(
                list(zip(x, along(info, x) + 4.5)), fill="#267967" if info["active"] else "#c13a38", width=1
            )
            item = Image.new("RGB", (W * 2, 100))
            item.paste(img.crop((0, 22, W, 122)))
            item.paste(Image.fromarray(quant(b)).crop((0, 22, W, 122)), (W, 0))
            cells[k + f" {i}   {info['confidence']:.2f}"] = item
        rows[k] = dict(fold=points, changes=int(changes(blank, erased).sum()), pixels=pixel_sha(erased))
        erased.save(d / (k + ".png"))
        print(k, rows[k]["changes"], flush=True)
    matrix(cells, 2).save(d / "folds.png")
    save(
        d / "read.json",
        dict(
            at=utc(), elapsed_s=time.monotonic() - t, rows=rows, feedback=digest(WORK / "feedback-01.json")
        ),
    )
    seal(d)


if __name__ == "__main__":
    demo(sys.argv[1])
