"""Verify which eye detail survived the proportional edit of each parent.

The three panels (iris ellipse, match rectangle and near-lash ink) can overlap.
All checks use the old and new neutral drawings, before any optional change of
eye colour or gaze. Measurements of the chin are control point travel only.
"""

import argparse
import shutil
import time
import cv2
import numpy as np
from PIL import Image

from ..common import verify
from .session import WORK, check, read, scoped, save, seal, utc
from .gaze_fit import base_axes, X0, Y0, gray
from .gaze_move import prepare
from .plates import pixel_sha, rgb
from .sight import pair_lids

CAST = WORK / "exploration/cast-01"
EARLY = WORK / "exploration/second-take"


def compare(old, new, x, y, sx):
    check(len(x) > 0 and x.shape == y.shape, "No pixel correspondence")
    check(np.min(x + sx) >= 0 and np.max(x + sx) < old.shape[1], "Translated outside canvas")
    contrast = np.abs(old[y, x].astype(np.int16) - new[y, x + sx]).max(axis=1)
    return dict(
        samples=len(x),
        exact=int(np.sum(contrast == 0)),
        above_8=int(np.sum(contrast > 8)),
        above_32=int(np.sum(contrast > 32)),
        peak=int(contrast.max()),
    )


def lash_support(source, stats, estimated, index):
    """High-contrast points in a band at the originally fitted upper lid."""
    cx, cy, sign, scale = base_axes(stats, index)
    lid = estimated["lash"]
    h, w = source.shape[:2]
    # Work in bounded local coordinates and take native pixels, no resampling.
    x = np.arange(max(0, round(cx - 125 * scale)), min(w, round(cx + 125 * scale)), dtype=int)
    y = np.arange(max(0, round(cy - 80 * scale)), min(h, round(cy + 90 * scale)), dtype=int)
    xs, ys = np.meshgrid(x, y)
    local = sign * (xs - cx) / scale + X0
    offset = (ys - cy) / scale + Y0
    axis = np.arange(len(lid["centre"]))
    ridge = np.interp(local, axis, lid["centre"])
    thickness = np.interp(local, axis, lid["width"])
    t = (local - lid["medial"]) / (lid["temporal"] - lid["medial"])
    region = (t >= 0) & (t <= 1) & (np.abs(offset - ridge) <= thickness * 0.75 + 1.5)
    luminance = gray(source[ys, xs])
    background = cv2.GaussianBlur(luminance, (0, 0), max(2.0, scale * 9.0))
    dark = region & (luminance < 192) & (background - luminance > 9)
    return xs[dark], ys[dark], t[dark]


def evaluate(k, im, s, fit):
    data = read(CAST / k / "cast.json")
    parent = Image.open(EARLY / k / "listen.png")
    result = Image.open(CAST / k / "listen.png")
    check(
        pixel_sha(im) == pixel_sha(parent) == data["source"] and pixel_sha(result) == data["parent"],
        "Different sources",
    )
    one, two = rgb(parent), rgb(result)
    actual = pair_lids(result)
    check(abs(actual["distance"] - data["redetected"]["distance"]) < 1e-6, "New lid detection changed")
    report = []
    h, w = one.shape[:2]
    for i, e in enumerate(data["measurements"]["eyes"]):
        motion = (1 if i == 0 else -1) * data["face"]["motion"]
        x0, x1 = [round(e["x"] + d) for d in (-e["rx"] - 3, e["rx"] + 3)]
        y0, y1 = [round(e["y"] + d) for d in (-e["ry"] - 3, e["ry"] + 3)]
        check(x0 >= 0 and x1 <= w and y0 >= 0 and y1 <= h, "Iris outside image")
        y, x = np.mgrid[y0:y1, x0:x1]
        zone = ((x - e["x"]) / e["rx"]) ** 2 + ((y - e["y"]) / e["ry"]) ** 2 < 0.68
        iris = compare(one, two, x[zone], y[zone], motion)
        check(iris["samples"] == data["face"]["proof"]["eyes"][i]["core"] == iris["exact"], "Iris changed")
        # Search independently over the entire corrected canvas.
        x0, y0, x1, y1 = data["eyes"][i]["source"]
        sample = one[y0:y1, x0:x1]
        score = cv2.matchTemplate(two, sample, cv2.TM_SQDIFF)
        dx, dy = cv2.minMaxLoc(score)[2]
        check((dx - x0, dy - y0) == (motion, 0), "Unexpected best match")
        check(np.array_equal(sample, two[dy : dy + y1 - y0, dx : dx + x1 - x0]), "Changed texture")
        count = int(sample.shape[0] * sample.shape[1])
        check(count == data["eyes"][i]["samples"], "Sampling area changed")
        xx, yy, t = lash_support(one, s, fit[i], i)
        high = compare(one, two, xx, yy, motion)
        inner = t < 0.19
        outer = t > 0.81
        tips = {}
        for name, use in (("medial", inner), ("temporal", outer)):
            if use.any():
                tips[name] = compare(one, two, xx[use], yy[use], motion)
        report.append(
            dict(motion=motion, core=iris, template=count, detected=[dx, dy], lash=high, tips=tips)
        )
    a = float(data["turn"]["peak_y"])
    b = float(data["mouth"]["chin_after"][1])
    return dict(
        eyes=report,
        old_lid_distance=s["distance"],
        new_lid_distance=actual["distance"],
        old_lid_gap_ratio=data["measurements"]["interval"],
        new_lid_gap_estimate=data["face"]["ratio"],
        chin_rise=a - b,
        nominal_gap_reduction=2 * data["face"]["motion"],
    )


def run(name):
    started = time.monotonic()
    verify(CAST)
    verify(EARLY)
    d = scoped(WORK / "review", name)
    d.mkdir(exist_ok=False)
    rows = {k: evaluate(k, im, s, fit) for k, im, s, fit in prepare()}
    check(len(rows) == 9, "Missing head")
    eyes = [m for r in rows.values() for m in r["eyes"]]
    fields = ("samples", "exact", "above_8", "above_32")

    def add(rows0):
        return {c: sum(r.get(c, 0) for r in rows0) for c in fields}

    aggregate = dict(
        iris=add([r["core"] for r in eyes]),
        rectangle=sum(r["template"] for r in eyes),
        lash=add([r["lash"] for r in eyes]),
        medial=add([r["tips"].get("medial", {}) for r in eyes]),
        temporal=add([r["tips"].get("temporal", {}) for r in eyes]),
        inward=sum(v["old_lid_distance"] > v["new_lid_distance"] for v in rows.values()),
        chin_lift=[min(v["chin_rise"] for v in rows.values()), max(v["chin_rise"] for v in rows.values())],
        visible_lid_change=[v["old_lid_distance"] - v["new_lid_distance"] for v in rows.values()],
    )
    save(
        d / "report.json",
        dict(
            at=utc(),
            seconds=time.monotonic() - started,
            rows=rows,
            counts=aggregate,
            reference="Neutral corrected drawing vs neutral before adjustment. Full-canvas rectangle search; iris ellipse and high-contrast band tested at registered integer translation. Groups overlap. No subsequent tints or expression patches included.",
            caveats="Near-lash evidence uses the original fit and can include fringe or paper. Sampled upper-lid distances are re-estimates (contrast, fitted arc and width are coupled), not inner corner distances. Chin is displacement of the same reference point through the stored map, not a new landmark or evidence of apparent age.",
        ),
    )
    shutil.copyfile(__file__, d / "procedure.py")
    seal(d)
    print(aggregate)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("name")
    run(p.parse_args().name)
