"""Shape intervention: preserve eye detail and ease the actual pencil contour.

The fitted path follows the visible chin; the neck hatch is a distractor. The
operator is low-pass in arclength near the turn, not a second drawn outline.
"""

import sys
import time

import numpy as np
from PIL import Image, ImageDraw

from .session import WORK, scoped, check, save, digest, utc, seal
from .gaze_fit import gray, blur, soften, line1
from .gaze_move import remap, archive_source, prepare
from .spacing import registered
from .focus import HOME, matrix
from .plates import rgb, changes, pixel_sha
from .socket_fit import fit_once, balance, texture, put_eyes
from .motion import determinant


def trace(im, s, chin):
    d = s["distance"]
    cx, cy = chin["x"], chin["y"]
    g = gray(rgb(im))
    # Sample columns in a band about the estimated V. The top side of
    # the line is lit skin. Neck hatching is usually below this boundary.
    x = np.arange(round(cx - 0.404 * d), round(cx + 0.405 * d), dtype=np.float32)
    y0 = cy - chin["slope"] * abs(x - cx)
    radius = round(d * 0.097)
    v = np.arange(-radius, radius + 1, dtype=np.float32)[:, None]
    y = y0 + v
    col = np.broadcast_to(x, y.shape)
    ink = remap(blur(g, 0.825), col, y)
    area = remap(blur(g, 0.019 * d), col, y)
    high = remap(blur(g, 1.21), col, y - 0.027 * d)
    low = remap(blur(g, 1.21), col, y + 0.020 * d)
    detail = soften((area - ink - 1.7) / 36.0)
    warm = soften((high - 184.0) / 53.0)
    edge = soften((high - ink - 2.0) / 61.0)
    core = soften((low - ink) / 48.0)
    cost = -(0.32 * detail + 0.23 * warm + 0.30 * edge + 0.15 * core) + 0.31 * (v / radius) ** 2
    # Find a smooth, connected boundary. The transition cost is defined
    # in original coordinates to avoid imposing a cusp at the estimate.
    running = cost[:, 0].copy()
    history = []
    for j in range(1, len(x)):
        step = y[:, j - 1, None] - y[None, :, j]
        scores = running[:, None] + 0.129 * step**2
        prev = np.argmin(scores, axis=0)
        running = cost[:, j] + np.min(scores, axis=0)
        history.append(prev)
    ind = int(running.argmin())
    path = [ind]
    for j in range(len(history) - 1, -1, -1):
        ind = int(history[j][ind])
        path.append(ind)
    marks = path[::-1], np.arange(len(x))
    yi = y[marks]
    yi = line1(yi, d * 0.0106)
    support = float(np.mean(detail[marks] * warm[marks]))
    midpoint = abs(x - cx) < 0.135 * d
    check(midpoint.any(), "No centreline")
    u0 = float(x[midpoint][np.argmax(yi[midpoint])])
    return dict(
        x=x.tolist(),
        y=yi.tolist(),
        support=support,
        peak_x=u0,
        peak_y=float(yi[midpoint].max()),
        trusted=support > 0.305 and abs(u0 - cx) < d * 0.11,
    )


def ease(mx, my, jaw, s, strength=1.0):
    d = s["distance"]
    x = np.float32(jaw["x"])
    y = np.float32(jaw["y"])
    k = np.argmax(y)
    softened = line1(y, d * 0.098)
    exposed = soften((0.289 * d - abs(x - x[k])) / (0.16 * d))
    warp = (y - softened) * exposed * float(strength)
    warp = line1(warp, d * 0.015)
    warp = np.clip(warp, -0.008 * d, 0.043 * d)
    if not jaw["trusted"]:
        warp *= 0
    lift = np.interp(mx, x, warp, left=0.0, right=0.0).astype(np.float32)
    ref = np.interp(mx, x, y).astype(np.float32)
    amount = lift * soften((0.29 * d - abs(my - ref)) / (0.215 * d))
    dy = my + amount
    jac = determinant(mx, dy)
    check(float(jac.min()) > 0.234 and float(jac.max()) < 2.5, "Crease in jaw field")
    return dy, dict(
        peak=float(warp.max()),
        valley=float(warp.min()),
        min_j=float(jac.min()),
        max_j=float(jac.max()),
        strength=strength,
    )


def size_rule(s, parts, jaw):
    geo = parts["bounds"]
    d = s["distance"]
    face = geo["face"]
    eye_y = sum(e["y"] for e in geo["eyes"]) * 0.5
    # Estimate post-correction width once. A hair boundary is an uncertain
    # face landmark, so cap how strongly this can drive the lower face.
    px = int(round(min(0.5 * (geo["space"] - 0.708 * geo["eye_width"]), 0.118 * geo["iris_sep"])))
    px = max(1, px)
    target = (geo["space"] - 2 * px) / geo["eye_width"]
    slim = np.clip(0.115 + 0.35 * (0.505 - (geo["iris_sep"] - 2.0 * px) / (0.92 * face)), 0.098, 0.136)
    project = face * (1.0 - 0.80 * slim)
    rise = (jaw["peak_y"] - eye_y - 0.585 * project) / d - 0.019
    return float(target), float(slim), float(np.clip(rise, 0.028, 0.12))


def head(im, s, fit, parts, jaw, level=1.0):
    ratio, slim, rise = size_rule(s, parts, jaw)
    props = balance(im, s, fit, parts, ratio, slim, rise)
    my, report = ease(props["mx"], props["my"], jaw, s, level)
    base = texture(parts["blank"], props["mx"], my)
    result, proof = put_eyes(im, base, parts["mask"], parts["pin"], s, parts["bounds"], props["offset"])
    check(not any(e["different"] for e in proof["eyes"]), "Damaged iris")
    check(not (changes(im, result) & props["pin"]).any(), "Pin moved")
    props.update(my=my, skin=base, im=result)
    props["report"].update(proof=proof, turn=report)
    return props


def draw_path(im, s, jaw):
    x, y = jaw["x"], jaw["y"]
    pic = im.convert("RGB")
    p = ImageDraw.Draw(pic)
    p.line([(u, v + 6.0) for u, v in zip(x, y)], width=2, fill="#127264" if jaw["trusted"] else "#9e3817")
    return registered(pic, s, 175).crop((61, 339, 369, 478))


def trial(tag):
    d = scoped(HOME, tag)
    d.mkdir()
    t = time.monotonic()
    archive_source(d, __file__, "socket_fit.py", "contour.py", "reseat.py", "spacing.py")
    rows = {}
    boards = {}
    checks = {}
    for k, im, s, fit in prepare():
        parts = fit_once(im, s, fit)
        jaw = trace(im, s, parts["chin"])
        checks[k] = draw_path(im, s, jaw)
        boards[k + "  before"] = registered(im, s, 130)
        past = Image.open(HOME / "socket-01" / (k + "-s2.png"))
        boards[k + "  s2"] = registered(past, s, 130)
        rows[k] = dict(chin=jaw, original=pixel_sha(im), items={})
        for n, amount in [("line", 0.0), ("ease", 1.0), ("max", 1.74)]:
            style = head(im, s, fit, parts, jaw, amount)
            label = k + "-" + n
            style["im"].save(d / (label + ".png"))
            boards[label] = registered(style["im"], s, 130)
            rows[k]["items"][n] = dict(**style["report"], pixels=pixel_sha(style["im"]))
        print(
            k,
            jaw["trusted"],
            [round(v, 3) for v in size_rule(s, parts, jaw)],
            round(rows[k]["items"]["ease"]["turn"]["peak"], 1),
            flush=True,
        )
    matrix(checks).save(d / "locator.png")
    for arm in ("Q0", "Q1", "Q2"):
        matrix({k: p for k, p in boards.items() if arm in k}, 5).save(d / (arm + ".png"))
    save(
        d / "report.json",
        dict(
            at=utc(),
            elapsed=time.monotonic() - t,
            rows=rows,
            feedback=digest(WORK / "feedback-01.json"),
            status="unscored, after author review",
        ),
    )
    seal(d)


if __name__ == "__main__":
    trial(sys.argv[1])
