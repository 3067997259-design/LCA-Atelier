"""Post-hoc cross-check using a design-aligned crop and Hough circles.

Coordinates in this file are equivalent millimetres on the drawing. No input
to either the sampler or the automatic correction comes from this module.
"""

import argparse
import json
from pathlib import Path
from statistics import mean

import cv2 as cv
import numpy as np

from .common import digest, new_run, save, seal, verify, read
from .c_measure import evidence, need
from .c_report import data_source
from .c_tools import load_png
from .sight import rgb


def flatten(q):
    return cv.getPerspectiveTransform(
        np.float32(q), np.float32([[0, 0], [352, 0], [352, 1360], [0, 1360]])
    )


def mm(transform, xy):
    p = cv.perspectiveTransform(np.float32([[xy]]), transform)[0, 0] / 8
    return [round(float(n), 4) for n in p]


def circle(image, transform):
    # The top 38 mm can contain either hole. The target hole is never an argument.
    tile = cv.warpPerspective(image, transform, (352, 304))
    luminance = cv.GaussianBlur(cv.cvtColor(tile, cv.COLOR_RGB2GRAY), (9, 9), 2)
    detected = cv.HoughCircles(
        luminance,
        cv.HOUGH_GRADIENT,
        1,
        70,
        param1=32,
        param2=20,
        minRadius=19,
        maxRadius=65,
    )
    if detected is None or len(detected[0]) != 1:
        return None
    return [round(float(n) / 8, 4) for n in detected[0, 0]]


def record(row, base, guide, mode):
    key = row["key"]
    pose = row["pose"]
    p = base / "cards" / key
    g = row["grade"]
    plan = read(guide / (pose + ".json"))
    item = plan["scene"]["bookmark"]
    q = plan["projected"]["bookmark"]
    need(
        [item["w"], item["h"]] == [44, 170] and q == g["target"]["corners"],
        "Use a known camera",
    )
    T = flatten(q)
    frozen = flatten(g["before"]["corners"])
    needs = item["hole"]
    out = dict(
        key=key,
        pose=pose,
        family=mode,
        seed=row["seed"],
        expected=[needs["x"], needs["y"], needs["r"]],
        corners=q,
        using_measured=mm(frozen, g["before"]["holes"][0]["xy"]),
        method=row["mode"],
        input=pose + "_" + ("regions" if mode == "region" else row["mode"]) + ".png",
    )
    for field, phase in (("original", "before"), ("result", "after")):
        file = p / (field + ".png")
        need(digest(file) == g[field + "_hash"], "Mismatch between PNG and scores")
        im = rgb(load_png(file, "RGB"))
        h = circle(im, T)
        out[field] = dict(
            design_hough=h,
            design_first=mm(T, g[phase]["holes"][0]["xy"]),
            observed_hough=circle(im, frozen) if field == "original" else None,
            sha=digest(file),
            distance_px=None
            if h is None
            else round(
                float(np.linalg.norm(np.array(h[:2]) - out["expected"][:2]))
                * 1650
                / 900,
                3,
            ),
        )
    return out


def compare(rows, stage):
    groups = {}
    for category in sorted({r["family"] for r in rows}):
        subset = [r for r in rows if r["family"] == category]
        xs = {
            k: [
                r[stage]["design_hough"][0]
                for r in subset
                if r["pose"] == k and r[stage]["design_hough"]
            ]
            for k in "PM"
        }
        means = {k: round(mean(v), 4) if v else None for k, v in xs.items()}
        found = [r[stage] for r in subset if r[stage]["design_hough"]]
        groups[category] = dict(
            count=len(subset),
            measured=len(found),
            within4=sum(x["distance_px"] <= 4 for x in found),
            x_mm=means,
            difference_mm=round(means["M"] - means["P"], 4)
            if all(xs.values())
            else None,
            range_x=[min(sum(xs.values(), [])), max(sum(xs.values(), []))]
            if found
            else None,
        )
    return groups


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--paper", required=True)
    name = p.parse_args().paper
    base = evidence(name, "02c-paper")
    data = data_source(name, "paper")
    guide = evidence(data["guide"], "02c-guides")
    counts = {}
    for k in ("P", "M"):
        reg = rgb(load_png(guide / (k + "_regions.png"), "RGB"))
        h = np.asarray(load_png(guide / (k + "_hole.png"), "L")) == 255
        n = int(h.sum())
        need(n > 0 and np.all(reg[h] == [216, 151, 73]), "Missing hole pixels")
        counts[k] = n
    rows = []
    for r in data["rows"].values():
        if r["arm"][:-1] in ("region", "flat", "light", "line"):
            rows.append(record(r, base, guide, r["arm"][:-1]))
    need(rows, "No eligible paired condition")
    stats = dict(
        paper=base.name,
        guide=guide.name,
        full_hole_pixels=counts,
        source=digest(__file__),
        example="Post hoc diagnostic in a known camera, no manual labels, no proof of cause",
        first=compare(rows, "original"),
        after=compare(rows, "result"),
        rows=rows,
    )
    out = new_run("02c-holes")
    save(out / "measurements.json", stats)
    payload = json.dumps(stats, ensure_ascii=False, allow_nan=False).replace(
        "<", "\\u003c"
    )
    page = Path(__file__).with_name("holes.html").read_text(encoding="utf8")
    (out / "index.html").write_text(page.replace("__STUDY__", payload), encoding="utf8")
    seal(out)
    print("VERIFIED", out.name, verify(out), len(rows), stats["first"], flush=True)


if __name__ == "__main__":
    main()
