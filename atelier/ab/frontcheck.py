"""Locate a possible frontal donor without seeing any of its alternatives.

Coordinates in the returned frame are screen coordinates. A positive horizontal
coordinate corresponds to her left *only on a true frontal*. A pair of blobs
alone is never a positive adoption or an identity judgement.
"""

import numpy as np
import cv2
from PIL import ImageDraw

from .plates import rgb, grow, ellipse


def regions(b, pad):
    """Connected components on a joined mask with statistics on original support."""
    joined = cv2.morphologyEx(b.astype(np.uint8), cv2.MORPH_CLOSE, ellipse(pad))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(joined)
    for i in range(1, n):
        x, y, w, h, k = map(int, stats[i])
        if k < 18:
            continue
        v, u = np.where((lab[y : y + h, x : x + w] == i) & b[y : y + h, x : x + w])
        if u.size > 12:
            yield x + u, y + v, [x, y, w, h]


def eyes(image):
    r, g, b = rgb(image).astype(np.int16).transpose(2, 0, 1)
    luma = (r * 3 + g * 6 + b) / 10.0
    green = (g >= r + 2) & (g >= b + 1) & (g < 225) & (luma > 27)
    dark = luma < 131
    candidates = []
    for u, v, box in regions(green, 6):
        x, y, w, h = box
        if min(h, w) < 8 or max(h, w) > 206 or not (0.35 < w / h < 2.05) or u.size < 78:
            continue
        cx, cy = float(np.median(u)), float(np.median(v))
        if not (118 < cx < 906 and 200 < cy < 725):
            continue
        s = max(w, h)
        lane = dark[
            max(0, int(cy - 0.95 * s)) : int(cy + 0.28 * s), max(0, int(cx - 0.86 * s)) : int(cx + 0.86 * s)
        ]
        lid = float(lane.mean())
        if lid < 0.028:
            continue
        candidates.append(dict(x=cx, y=cy, w=w, h=h, sz=s, k=int(u.size), box=box, lid=lid))
    matched = []
    for a in candidates:
        for c in candidates:
            d = c["x"] - a["x"]
            if not (84 < d < 376):
                continue
            x = (a["x"] + c["x"]) / 2
            y = (a["y"] + c["y"]) / 2
            tilt = abs(a["y"] - c["y"]) / d
            ratio = min(a["sz"], c["sz"]) / max(a["sz"], c["sz"])
            if tilt > 0.245 or abs(x - 512) > 145 or ratio < 0.51:
                continue
            if not all(0.113 <= q["sz"] / d <= 0.69 for q in [a, c]):
                continue
            score = (
                min(a["k"], c["k"]) ** 0.5
                * (ratio**1.6)
                * np.exp(-tilt * 3 - abs(x - 512) / 170 - abs(y - 478) / 300)
            )
            matched.append((float(score), dict(mid=[x, y], sep=d, tilt=tilt, scale=ratio, eyes=[a, c])))
    return max(matched, key=lambda t: t[0])[1] if matched else {}, candidates


def pin(image, frame):
    """Flag only a gold accessory with locally distinct chroma. Muted slivers
    and ochre strands remain ambiguous. Never infer a side from head roll alone."""
    a = rgb(image)
    r, g, b = a.astype(np.int16).transpose(2, 0, 1)
    x, y = frame["mid"]
    d = frame["sep"]
    yy, xx = np.ogrid[: len(g), : g.shape[1]]
    zone = (
        (np.abs(xx - x) / d > 0.19)
        & (np.abs(xx - x) / d < 1.42)
        & ((y - yy) / d > 0.14)
        & ((y - yy) / d < 1.72)
    )
    gold = (
        zone
        & (r > 154)
        & (r >= g - 1)
        & (g > 109)
        & (g - b >= 24)
        & (r - b >= 49)
        & (g - b > 0.52 * (r - g))
    )
    props = []
    for u, v, box in regions(gold, max(2, round(0.021 * d))):
        if not 0.0022 * d * d <= u.size <= 0.133 * d * d:
            continue
        hull = cv2.minAreaRect(np.column_stack([u, v]).astype(np.float32))
        w, h = sorted(hull[1])
        if not (0.112 * d < h < 0.83 * d and 0.016 * d < w < 0.30 * d and h / w > 1.36):
            continue
        x1, y1, bw, bh = box
        shape = np.zeros((bh + 60, bw + 60), np.uint8)
        shape[v - y1 + 30, u - x1 + 30] = 1
        vs, us = np.where(grow(shape, round(0.055 * d)) & ~grow(shape, 3))
        vs = np.clip(vs + y1 - 30, 0, 1023)
        us = np.clip(us + x1 - 30, 0, 1023)
        if us.size < 24:
            continue
        chroma = r - b
        delta = float(np.median(chroma[v, u]) - np.median(chroma[vs, us]))
        purity = float(u.size / (w * h))
        if delta < 13 or purity < 0.21:
            continue
        points = cv2.boxPoints(hull).round().astype(int).tolist()
        props.append(
            dict(
                box=box,
                side="right" if float(u.mean()) > x else "left",
                points=points,
                delta=delta,
                purity=purity,
                length=h,
                area=int(u.size),
            )
        )
    return props


def structure(image, frame):
    """Search short continuous jaw evidence and neck below it. These are
    conservative vetoes, not a learned face quality estimator."""
    a = rgb(image)
    x, y = frame["mid"]
    d = frame["sep"]
    r, g, b = a.astype(np.int16).transpose(2, 0, 1)
    luma = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY)
    skin = (r > 165) & (r - g > 0) & (r - g < 87) & (g - b > -14) & (g > 109) & (r - b < 95)

    def band(cx, cy, w, h):
        x0, x1 = np.clip([round(x + d * (cx - w)), round(x + d * (cx + w))], 0, 1024)
        y0, y1 = np.clip([round(y + d * (cy - h)), round(y + d * (cy + h))], 0, 1024)
        return np.s_[y0:y1, x0:x1]

    def coverage(mask, q):
        return float(mask[q].mean()) if mask[q].size else 0.0

    # Short arcs around the midline, from the lower lip down to the neck.
    q = band(0, 0.975, 0.20, 0.365)
    edge = cv2.Canny(luma, 42, 99) > 0
    lines = grow(edge, max(1, 0.013 * d))[q]
    if not lines.size:
        return dict(usable=False, problems=["head outside the frame"])
    row = lines.sum(axis=1)
    i = int(np.argmax(row))
    jaw_y = int(i + q[0].start)
    jaw = (jaw_y - y) / d
    jaw_score = float(row[i] / lines.shape[1])
    checks = dict(
        roll=frame["tilt"] <= 0.094,
        eye_scale=frame["scale"] >= 0.69,
        centre=abs(x - 512) < min(0.47 * d, 92),
        chin=jaw_score >= 0.17 and jaw_y < 985,
        cheek=coverage(skin, band(0, 0.33, 0.31, 0.19)) > 0.37,
        neck=coverage(skin, band(0, jaw + 0.13, 0.18, 0.125)) > 0.20,
        shoulder=min(coverage(luma < 240, band(sign * 0.82, jaw + 0.5, 0.42, 0.21)) for sign in (-1, 1))
        > 0.07,
    )
    return dict(
        usable=all(checks.values()),
        jaw=float(jaw),
        jaw_y=jaw_y,
        arc=jaw_score,
        problems=[k for k, v in checks.items() if not v],
    )


def inspect(image):
    frame, candidates = eyes(image)
    summary = dict(
        frame=frame,
        candidates=candidates,
        detected=[],
        body=dict(usable=False, problems=["no reliable iris pair"]),
    )
    if frame:
        summary.update(detected=pin(image, frame), body=structure(image, frame))
    return summary


def diagnostic(image, summary):
    out = image.convert("RGB")
    draw = ImageDraw.Draw(out)
    for c in summary["candidates"]:
        x, y, w, h = c["box"]
        draw.rectangle((x, y, x + w, y + h), outline="#aa8375", width=2)
    if summary["frame"]:
        frame = summary["frame"]
        x, y = frame["mid"]
        d = frame["sep"]
        draw.line((x, y - 1.5 * d, x, y + d * 1.15), fill="#11867f", width=2)
        draw.line([x - d * 0.7, y, x + d * 0.7, y], fill="#11867f", width=2)
        for k in frame["eyes"]:
            u, v = k["x"], k["y"]
            draw.ellipse((u - 5, v - 5, u + 5, v + 5), fill="#11867f")
        for q in summary["detected"]:
            draw.polygon([tuple(p) for p in q["points"]], outline="#cc3920", width=3)
        if "jaw_y" in summary["body"]:
            v = summary["body"]["jaw_y"]
            draw.line((x - 0.23 * d, v, x + 0.23 * d, v), fill="#11867f", width=2)
    return out
