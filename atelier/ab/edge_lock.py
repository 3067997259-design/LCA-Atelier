"""Look for a dark silhouette or foreground strand spanning an eyelid change.
Infer only the narrow junction across an eye corner. No new face outline.
"""

import numpy as np
from .gaze_fit import gray, blur, soften, samples, X, Y, W, H


def outer_line(a, e):
    j = e["lash"]["temporal"]
    y0 = e["lash"]["centre"][j]
    xx, slope, curvature = np.meshgrid(
        np.arange(j - 24.0, min(j + 21.0, 193.0)),
        np.arange(-0.53, 0.535, 0.048),
        np.arange(-0.30, 0.41, 0.07),
    )
    t = np.arange(-60.0, 68.0, 2.1, dtype=np.float32)
    x = xx.reshape(-1, 1) + slope.reshape(-1, 1) * t + curvature.reshape(-1, 1) * t * t / 64.0
    y = t + y0
    g = blur(gray(a), 0.82)
    mid = samples(g, x, y)
    side = np.minimum(samples(g, x + 4.05, y), samples(g, x - 4.05, y))
    mean = 0.5 * (samples(g, x + 3.8, y) + samples(g, x - 3.8, y))
    # A main outline may have a much darker occluding surface to one side.
    # A long line must have directional contrast on the same trajectory
    # both above and below the eye corner.
    ridge = np.clip((0.34 * side + 0.66 * mean - mid) / 42.0, -0.3, 1.0) * soften((242.0 - mid) / 23.0)
    inside = (x >= 130) & (x < W - 2)
    ridge = np.where(inside, ridge, -0.16)
    before = ridge[:, t < -14].mean(axis=1)
    after = ridge[:, t > 13].mean(axis=1)
    change = ridge[:, abs(t) < 19].mean(axis=1)
    merit = 0.29 * (before + after) + 0.36 * np.minimum(before, after) + 0.14 * change
    merit -= (
        0.0033 * np.abs(xx.ravel() - j) + 0.029 * np.abs(slope.ravel()) + 0.041 * abs(curvature.ravel())
    )
    # If the model stacked a near face outline and a second outer mass,
    # prefer the inner wall when it is well-supported on both sides.
    high = float(merit.max())
    delta = xx.ravel() - j
    keep = (merit > max(0.20, 0.74 * high)) & (before > 0.12) & (after > 0.14) & (delta > -14)
    ii = int(np.argmax(merit - 0.019 * delta - (~keep) * 4.0)) if keep.any() else int(merit.argmax())
    q = dict(
        x=float(xx.ravel()[ii]),
        y=y0,
        slope=float(slope.ravel()[ii]),
        curve=float(curvature.ravel()[ii]),
        before=float(before[ii]),
        after=float(after[ii]),
        strength=float(merit[ii]),
        through=float(change[ii]),
    )
    q["present"] = q["strength"] > 0.171 and min(q["before"], q["after"]) > 0.097
    return q


def pos(q, yy):
    v = yy - q["y"]
    return q["x"] + q["slope"] * v + q["curve"] * v * v / 64.0


def block(q, margin=1.12):
    if not q["present"]:
        return np.ones((H, W), np.float32)
    return soften((pos(q, Y) - X + 0.10) / margin)


def measure(tag):
    import time
    from .focus import HOME, matrix
    from .gaze_fit import extract
    from .gaze_move import archive_source, prepare
    from .session import scoped, save, seal, utc
    from .plates import quant
    from PIL import Image, ImageDraw

    out = scoped(HOME, tag)
    out.mkdir()
    t = time.monotonic()
    archive_source(out, __file__)
    cases = {}
    details = {}
    for key, im, stats, fit in prepare():
        for i, e in enumerate(fit):
            patch = extract(im, stats, i)
            q = outer_line(patch, e)
            img = Image.fromarray(quant(patch))
            y = np.arange(56, 194)
            color = "#0a7867" if q["present"] else "#df5036"
            ImageDraw.Draw(img).line(list(zip(pos(q, y), y)), fill=color, width=2)
            cases[key + f" {i}  {q['strength']:.2f}"] = img
            details[key + "-" + str(i)] = q
    matrix(cases, 6).save(out / "locator.png")
    save(out / "results.json", dict(at=utc(), elapsed=time.monotonic() - t, geometry=details))
    seal(out)
