"""A diagnostic after visual screening, never used for Q3 scores.

Find the paired upper lids by contrast, across image scales. Retain the older
detectors to distinguish missed roles from missed drawings. All trials are
1024px portraits; the method need not generalise to other subjects.
"""

import math
import time
import shutil
import cv2
import numpy as np
from PIL import Image, ImageDraw

from .plates import rgb
from .frontcheck import inspect, diagnostic
from .graphite import propose
from .session import WORK, utc, check, save, seal, read
from .blind import reveal, board


def profile(im):
    a = rgb(im).astype(np.float32)
    r, g, b = a.transpose(2, 0, 1)
    luma = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY)
    # Reject blue checks and cloth. The lash needs to be locally darker
    # than both the eye and the forehead. No chroma constraint on the iris.
    warmth = np.clip((r - b + 8) / 15, 0, 1) * np.clip((g - b + 8) / 10, 0, 1)
    baseline = cv2.blur(luma, (27, 48))
    darkness = np.clip((181 - luma) / 79, 0, 1) * np.clip((baseline - luma + 2) / 61, 0, 1)
    ink = warmth * darkness
    hard = np.abs(cv2.Sobel(luma, cv2.CV_32F, 0, 1))
    soft = np.abs(cv2.Sobel(luma, cv2.CV_32F, 1, 0))
    text = (hard + 28.0) / (hard + soft + 56.0)
    scores = ink * (0.36 + text * 1.2)
    return scores, ink, luma


def peaks(scores):
    h, w = scores.shape
    candidates = []
    for f in (0.011, 0.018, 0.026):
        heat = cv2.GaussianBlur(scores, (0, 0), w * f, sigmaY=w * f * 0.354)
        support = (heat == cv2.dilate(heat, np.ones((43, 47), np.uint8))) & (heat > 0.026)
        y, x = np.where(support)
        for v, u in zip(y, x):
            if w * 0.118 < u < w * 0.882 and h * 0.19 < v < h * 0.685:
                candidates.append((float(heat[v, u]), int(u), int(v)))
    out = []
    for q in sorted(candidates, reverse=True):
        if any(math.hypot(q[1] - x, q[2] - y) < 19 for _, x, y in out):
            continue
        out.append(q)
    return out[:28]


def fit(ink, loc, d, sign, roll):
    x0, y0 = loc
    u = np.linspace(-0.26, 0.26, 65)
    h, a, j = np.meshgrid(
        np.linspace(-0.047, 0.077, 12), np.linspace(-0.34, 0.22, 12), np.linspace(0.40, 1.86, 8)
    )
    xv = sign * u
    yv = h.reshape(-1, 1) + (roll * xv - a.reshape(-1, 1) * u) + j.reshape(-1, 1) * u * u
    x = np.rint(x0 + xv * d).astype(np.int32)
    y = np.rint(y0 + yv * d).astype(np.int32)
    broad = cv2.GaussianBlur(ink, (0, 0), 2.7)
    energy = broad[y, x]
    grade = (
        energy.mean(axis=1) + np.minimum(energy[:, :25].mean(axis=1), energy[:, -25:].mean(axis=1)) * 0.54
    )
    idx = np.argmax(grade)
    support = energy[idx] > 0.102
    valid = y[idx]
    span = float(np.ptp(x[support])) if support.sum() >= 3 else 0.0
    if span < 0.153 * d:
        return None
    mid = float(0.5 * (np.abs(energy[idx]) * x).sum() / energy[idx].sum() + 0.5 * x[support].mean())
    xp = (mid - x0) / d
    c = float(h.ravel()[idx])
    linear = float(roll - sign * a.ravel()[idx])
    curve = float(j.ravel()[idx])
    yy = float(y0 + d * (c + xp * linear + xp * xp * curve))
    pts = np.column_stack([x, valid]).tolist()
    return dict(
        x=mid,
        y=yy,
        w=span,
        score=float(grade[idx]),
        points=pts,
        curve=[float(x0), float(y0), float(d), c, linear, curve],
    )


def pair_lids(im):
    scores, ink, _luma = profile(im)
    rows = peaks(scores)
    matches = []
    for sa, xa, ya in rows:
        for sb, xb, yb in rows:
            d = xb - xa
            if not 89 < d < 335 or abs(ya - yb) >= 0.32 * d:
                continue
            xm, ym = (xa + xb) / 2, (ya + yb) / 2
            if abs(xm - 512) > 129 or not 235 < ym < 636:
                continue
            grade = (sa * sb) ** 0.5 * math.exp(
                -abs(xm - 512) / 142 - abs(ym - 437) / 339 - 0.62 * abs(yb - ya) / d
            )
            matches.append((grade, xa, ya, xb, yb))
    check(matches, "No matching warm contours")
    result = []
    for grade, xa, ya, xb, yb in sorted(matches, reverse=True)[:4]:
        d = xb - xa
        roll = (yb - ya) / d
        first = fit(scores, (xa, ya), d, -1, roll)
        second = fit(scores, (xb, yb), d, 1, roll)
        if not (first and second):
            continue
        u = second["x"] - first["x"]
        v = second["y"] - first["y"]
        angle = math.degrees(math.atan2(v, u))
        width_ratio = min(first["w"], second["w"]) / max(first["w"], second["w"])
        confidence = grade * (first["score"] * second["score"]) ** 0.5 * math.sqrt(width_ratio)
        result.append(
            dict(
                lids=[first, second],
                mid=[(first[k] + second[k]) * 0.5 for k in ["x", "y"]],
                tilt=angle,
                distance=math.hypot(u, v),
                grade=confidence,
                width_ratio=width_ratio,
            )
        )
    check(result, "Insufficient arc")
    return max(result, key=lambda k: k["grade"])


def proof(im, data):
    out = im.convert("RGB")
    draw = ImageDraw.Draw(out)
    a, b = data["lids"]
    for part in [a, b]:
        draw.line([tuple(pt) for pt in part["points"]], fill="#0e776c", width=4)
        x, y = part["x"], part["y"]
        draw.ellipse((x - 7, y - 7, x + 7, y + 7), fill="#0e776c", outline="#fffcfc", width=2)
    draw.line((a["x"], a["y"], b["x"], b["y"]), fill="#0e776c", width=2)
    return out


def run(name):
    out = WORK / "exploration" / name
    out.mkdir()
    t = time.monotonic()
    trials = reveal("A2")
    rows = {}
    items = {}
    captions = {}
    for k, v in sorted(trials.items()):
        p = WORK / "portraits" / k
        im = Image.open(p / "portrait.png").convert("RGB")
        before = inspect(im)
        stored = read(p / "report.json")["detector"]
        check(stored == before, "Donor criteria changed")
        meta = dict(primary=before, gate=v["gate"], used=v["continue"], case=v["label"])
        try:
            m = propose(im)
        except Exception as e:
            meta["fallback_error"] = str(e)
        else:
            meta["fallback"] = m
            diagnostic(im, m).save(out / (k + "-grey.png"))
        shot = im
        try:
            fit = pair_lids(im)
            meta["contour"] = fit
            shot = proof(im, fit)
            captions[k] = k + "   %+.1f deg" % fit["tilt"]
        except Exception as e:
            captions[k] = k + " ?"
            meta["contour_error"] = str(e)
        shot.save(out / (k + "-lids.png"))
        items[k] = shot
        rows[k] = meta
        print(captions[k], meta.get("contour", {}).get("mid"))
    board(out / "board.png", items, 3, 320, captions)
    shutil.copyfile(__file__, out / "source.py")
    save(
        out / "check.json",
        dict(
            at=utc(),
            elapsed=time.monotonic() - t,
            rows=rows,
            role="after review, never alters scored eligibility or debit",
        ),
    )
    seal(out)


if __name__ == "__main__":
    import sys

    run(sys.argv[1])
