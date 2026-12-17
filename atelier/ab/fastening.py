"""Can the branch of a V or attached T be removed without repainting hair?

This is a retrospective CPU diagnostic on all nine candidates. Colour does
not specify actual clip count. Keep both interpretations, do not adopt them.
No prompts, other portraits, manual control points or sampling.
"""

import math
import sys
import shutil
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .plates import rgb, quant, rgba, save_ora, diff_plate, changes, grow
from .session import WORK, check, utc, save, seal, read, digest, scoped
from .motion import smooth
from .blind import board
from ..common import verify


def clusters(a, frame, side):
    yy, xx = np.mgrid[: a.shape[0], : a.shape[1]].astype(np.float32)
    d = frame["distance"]
    cx, cy = frame["mid"]
    r, g, b = a.astype(np.float32).transpose(2, 0, 1)
    u = side * (xx - cx) / d
    zone = (u > 0.28) & (u < 1.34) & (yy > cy - 1.42 * d) & (yy < cy - 0.149 * d)
    amber = (g - b) - 0.25 * (r - g)
    lo, hi = np.percentile(amber[zone], [90, 99.8])
    white = (
        zone & (amber > max(lo + 0.21 * (hi - lo), lo + 9.0, 27)) & (r > 131) & (g > 106) & (r > g - 4.0)
    )
    n, cc, boxes, centers = cv2.connectedComponentsWithStats(
        cv2.morphologyEx(white.astype("uint8"), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    )
    items = []
    for j in range(1, n):
        if boxes[j, 4] < d * d * 0.004:
            continue
        pts = np.column_stack(np.where(cc == j)[::-1]).astype(np.float32)
        center, size, angle = cv2.minAreaRect(pts)
        m, M = sorted(size)
        if m < 0.014 * d or M < 0.11 * d or M > 0.91 * d:
            continue
        hull = cv2.contourArea(cv2.convexHull(pts))
        aspect = m / M
        fill = len(pts) / (m * M)
        items.append(
            (
                dict(
                    center=center,
                    box=boxes[j].tolist(),
                    minor=m,
                    major=M,
                    area=len(pts),
                    aspect=aspect,
                    fill=fill,
                    empty=1 - len(pts) / max(1.0, hull),
                    side=side,
                    branch=bool(aspect > 0.42 and fill < 0.51),
                ),
                cc == j,
            )
        )
    return sorted(items, key=lambda t: -t[0]["area"])


def spine(label):
    """Search the thickest continuous run, then refit it to the median
    cross sections. In ambiguous V ties, prefer the upper arm."""
    yy, xx = np.where(label)
    pts = np.column_stack([xx, yy]).astype(np.float32)
    o = pts.mean(axis=0)
    x, y = (pts - o).T
    scores = []
    for theta in np.arange(-90.0, 90.0, 1.25):
        rad = math.radians(theta)
        cs, sn = math.cos(rad), math.sin(rad)
        u = x * cs + y * sn
        v = -x * sn + y * cs
        line = np.rint(v).astype(int)
        row = np.arange(line.min(), line.max() + 1)
        counts = np.bincount(line - row[0]).astype(np.float32)
        density = cv2.GaussianBlur(counts[None, :], (0, 0), 2.0)[0]
        idx = int(density.argmax())
        near = abs(v - row[idx]) < 3.0
        if near.sum() < 12:
            continue
        span = np.ptp(u[near])
        grade = float(density[idx] * 0.68 + span * 0.32) - 0.029 * row[idx]
        scores.append((grade, float(theta), row[idx]))
    check(scores, "No dominant branch")
    grade, degrees, offset = max(scores)
    rad = math.radians(degrees)
    axis = np.array([math.cos(rad), math.sin(rad)], np.float32)
    ortho = np.array([-axis[1], axis[0]], np.float32)
    u = (pts - o) @ axis
    v = (pts - o) @ ortho - offset
    a = np.rint(u).astype(int)
    cuts = []
    for c in np.unique(a):
        hit = v[(a == c) & (np.abs(v) < 19.0)]
        if len(hit) < 3 or min(abs(hit)) > 1.45:
            continue
        gaps = np.split(hit[np.argsort(hit)], np.where(np.diff(np.sort(hit)) > 2.0)[0] + 1)
        main = min(gaps, key=lambda row: min(abs(row)))
        cuts.append([c, float(main.min()), float(main.max())])
    check(len(cuts) > 9, "No continuous core")
    q, lo, hi = np.asarray(cuts).T
    source = (hi - lo) > 1.6
    low, high = np.percentile(lo[source], 63), np.percentile(hi[source], 37)
    mid = o + axis * ((q.min() + q.max()) * 0.5) + ortho * (offset + 0.5 * (low + high))
    return dict(
        center=mid.tolist(),
        orientation=degrees,
        length=float(q.max() - q.min()),
        half_width=float((high - low + 1.0) * 0.5),
        score=grade,
    )


def remove(a, mask, axis, d):
    y, x = np.mgrid[: a.shape[0], : a.shape[1]].astype(np.float32)
    m, n = axis["center"]
    phi = math.radians(axis["orientation"])
    tang = (x - m) * math.cos(phi) + (y - n) * math.sin(phi)
    orth = (y - n) * math.cos(phi) - (x - m) * math.sin(phi)
    r = axis["half_width"]
    tip = np.maximum(0.0, abs(tang) - axis["length"] * 0.5 + 0.35 * r)
    perp = np.hypot(orth, tip)
    active = mask & (perp > r + 0.89)
    room = grow(active, max(3, 0.026 * d))
    refined = room & (perp > r + 1.12)
    core = room & (perp > r - 1.0)
    cleaned = cv2.inpaint(a, quant(255 * core), max(3.0, d * 0.027), cv2.INPAINT_TELEA)
    # Keep the main strip intact. Remove unwanted branches only in a
    # bounded region defined by the identified coloured component.
    weight = smooth((perp - (r + 1.025)) / 1.59) * refined
    patch = rgba(cleaned, weight * 255)
    after = Image.alpha_composite(Image.fromarray(a).convert("RGBA"), patch)
    return after, patch, refined


def run(name, prior="roll-02", heads="sight-01", follow=True):
    t = time.monotonic()
    d = scoped(WORK / "exploration", name)
    d.mkdir()
    shutil.copyfile(__file__, d / "source.py")
    refine = remove
    if follow:
        from .threading_hair import repair

        refine = repair
        shutil.copyfile(Path(__file__).with_name("threading_hair.py"), d / "threading_hair.py")
    origin = WORK / "exploration" / prior
    frames = WORK / "exploration" / heads
    verify(origin)
    verify(frames)
    cases = read(origin / "report.json")["rows"]
    before = read(frames / "check.json")["rows"]
    rows = {}
    cards = {}
    for k, meta in sorted(cases.items()):
        raw = origin / (k + ".png") if meta["corrected"] else WORK / "portraits" / k / "portrait.png"
        base = Image.open(raw).convert("RGBA")
        frame = meta.get("remeasure", before[k]["contour"])
        pixels = rgb(base)
        positives = clusters(pixels, frame, 1)
        negatives = clusters(pixels, frame, -1)
        desc = dict(
            parent=raw.relative_to(WORK).as_posix(),
            digest=digest(raw),
            right=[a for a, _ in positives],
            left=[b for b, _ in negatives],
            changed=0,
            attempt=False,
        )
        rows[k] = desc
        if len(positives) != 1 or negatives or not positives[0][0]["branch"]:
            continue
        info, region = positives[0]
        axis = spine(region)
        after, patch, edit = refine(pixels, region, axis, frame["distance"])
        delta = changes(base, after)
        check(not np.any(delta & ~edit), "Deferred edit leaked")
        src = save_ora(d, k, [("original", base), ("remove suspected arm", patch)])
        check(not changes(after, src).any(), "Inconsistent edit")
        post = clusters(rgb(after), frame, 1)
        desc.update(changed=int(delta.sum()), attempt=True, axis=axis, after=[a for a, _ in post])
        diff_plate(base, after, 4.0).save(d / (k + "-diff.png"))
        Image.fromarray(quant(edit * 255)).save(d / (k + "-scope.png"))
        x, y = info["center"]
        w = int(round(max(66.0, info["major"] * 0.74)))
        box = (round(x - w), round(y - w), round(x + w), round(y + w))
        for i, image in enumerate([base, after]):
            cards[k + ("  prior" if i == 0 else "  trim")] = image.crop(box).resize(
                (375, 375), Image.Resampling.LANCZOS
            )
    if cards:
        board(d / "detail.png", cards, 2, 375)
    save(
        d / "report.json",
        dict(
            at=utc(),
            elapsed=time.monotonic() - t,
            primary=False,
            model_calls=0,
            note="Gold morphology only. Neither accessory count nor correct identity follows. All trial frames kept.",
            rows=rows,
        ),
    )
    seal(d)
    for k, v in rows.items():
        print(k, len(v["right"]), len(v["left"]), v["changed"])


if __name__ == "__main__":
    run(sys.argv[1])
