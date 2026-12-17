"""Author correction 01. Test interval before changing the lower face.

All measurements come from the already recorded lids, irises and side
edges. Paired relaxed limits are development choices, not population data.
"""

import time
import sys

import cv2
import numpy as np
from PIL import Image

from .plates import changes, rgb, pixel_sha, quant, grow
from .session import WORK, check, save, seal, utc, scoped, digest
from .gaze_fit import X0, Y0, base_axes, extract, soften
from .gaze_move import archive_source, prepare, remap
from .focus import HOME, matrix
from .fastening import clusters
from .edge_lock import outer_line, pos
from .motion import determinant


def facts(im, s, fit):
    eyes = []
    for i, e in enumerate(fit):
        cx, cy, sgn, scale = base_axes(s, i)
        item = extract(im, s, i)
        iris = e["iris"]
        k = iris["x"]
        shape = outer_line(item, e)

        def xnat(n):
            return float(cx + sgn * scale * (n - X0))

        def ynat(n):
            return float(cy + scale * (n - Y0))

        a, b = (e["lash"][z] for z in ("medial", "temporal"))
        xwall = pos(shape, iris["y"])
        eyes.append(
            dict(
                edge=shape,
                wall=xnat(xwall),
                x=xnat(k),
                y=ynat(iris["y"]),
                rx=float(iris["rx"] * scale),
                ry=float(iris["ry"] * scale),
                start=xnat(a),
                end=xnat(b),
                width=float((b - a) * scale),
            )
        )
    width = sum(e["width"] * 0.5 for e in eyes)
    sep = eyes[1]["x"] - eyes[0]["x"]
    gap = eyes[1]["start"] - eyes[0]["start"]
    face = eyes[1]["wall"] - eyes[0]["wall"]
    return dict(
        eyes=eyes,
        eye_width=width,
        interval=gap / width,
        space=gap,
        iris_sep=sep,
        face=face,
        fraction=sep / face,
    )


def guard(im, s):
    flags = clusters(rgb(im), s, 1) + clusters(rgb(im), s, -1)
    check(len(flags) > 0, "Uncertain side before fit")
    return grow(np.logical_or.reduce([area for _, area in flags]), round(0.061 * s["distance"]))


def translation(metrics, ratio):
    g = metrics["space"]
    w = metrics["eye_width"]
    d = metrics["iris_sep"]
    # Rigid integer travel within the iris. Clamp only the most extreme gap.
    return int(round(np.clip(0.5 * (g - ratio * w), 0.0, 0.114 * d)))


def coordinates(im, s, fit, pose, px):
    y, x = np.mgrid[: im.height, : im.width].astype(np.float32)
    mx = x.copy()
    my = y.copy()
    masks = []
    for i, e in enumerate(fit):
        cx, cy, sgn, scale = base_axes(s, i)
        stop = pose["eyes"][i]["edge"]
        check(stop["present"], "No side stroke")
        iris = e["iris"]
        u = X0 + (x - cx) * sgn / scale
        v = Y0 + (y - cy) / scale
        shift = px / scale
        wall = pos(stop, np.clip(v, 61.0, 184.0))
        left = float(e["lash"]["medial"])
        # Target width eases the temple toward the locked hair or side.
        # A monotone ramp has a plateau over the original eye pigment.
        inner = soften((u + shift - left + 26.0) / 22.0)
        rigid = iris["x"] + 1.13 * iris["rx"]
        limit = wall - 2.0
        q = np.clip((limit - u) / np.maximum(limit - (rigid - shift), 1.0), 0.0, 1.0)
        taper = q * q * (3.0 - 2.0 * q)
        upper = soften((v - (Y0 - 47.0)) / 38.0)
        bottom = soften(((iris["y"] + iris["ry"]) + 35.0 - v) / 31.0)
        weight = taper * inner * upper * bottom
        masks.append(weight)
        mx += weight * sgn * px
    check(not ((masks[0] > 0) & (masks[1] > 0)).any(), "Two-eye crossover")
    pin = guard(im, s)
    mx[pin] = x[pin]
    det = determinant(mx, my)
    stats = dict(
        min_det=float(det.min()),
        max_det=float(det.max()),
        pin=int(pin.sum()),
        active=int((abs(mx - x) > 0.01).sum()),
    )
    return mx, my, stats


def apply(im, mx, my):
    return Image.fromarray(quant(remap(rgb(im), mx, my))).convert("RGBA")


def registered(im, s, d=167):
    cx, cy = s["mid"]
    unit = s["distance"] / d
    w, h = round(d * 2.46), round(d * 2.75)
    M = np.float32([[unit, 0, cx - 0.5 * w * unit], [0, unit, cy - 1.36 * d * unit]])
    x = cv2.warpAffine(
        rgb(im),
        M,
        (w, h),
        flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(254, 253, 250),
    )
    return Image.fromarray(x)


def trial(tag, ratios):
    folder = scoped(HOME, tag)
    folder.mkdir()
    t = time.monotonic()
    archive_source(folder, __file__, "edge_lock.py", "gaze_fit.py")
    check((WORK / "feedback-01.json").exists(), "Unscored author correction only")
    rows = {}
    pictures = {}
    for k, im, s, fit in prepare():
        pose = facts(im, s, fit)
        row = dict(pixels=pixel_sha(im), estimates=pose, results={})
        pictures[k + "  IN"] = registered(im, s, 142)
        for ratio in ratios:
            px = translation(pose, ratio)
            mx, my, info = coordinates(im, s, fit, pose, px)
            changed = apply(im, mx, my)
            name = f"{k}-{int(ratio * 100):02d}"
            changed.save(folder / (name + ".png"))
            row["results"][str(ratio)] = dict(
                offset=px,
                target_ratio=(pose["space"] - 2 * px) / pose["eye_width"],
                frame=info,
                diff=int(changes(im, changed).sum()),
                fingerprint=pixel_sha(changed),
            )
            pictures[name + "  " + str(px) + "px"] = registered(changed, s, 142)
        rows[k] = row
        print(
            k,
            [v["offset"] for v in row["results"].values()],
            [round(v["frame"]["min_det"], 2) for v in row["results"].values()],
        )
    for group in ("Q0", "Q1", "Q2"):
        matrix({k: v for k, v in pictures.items() if group in k}, len(ratios) + 1).save(
            folder / (group + ".png")
        )
    save(
        folder / "results.json",
        dict(
            at=utc(),
            elapsed=time.monotonic() - t,
            values=ratios,
            rows=rows,
            feedback=digest(WORK / "feedback-01.json"),
            purpose="author-corrected development, no adoption",
        ),
    )
    seal(folder)


if __name__ == "__main__":
    trial(sys.argv[1], list(map(float, sys.argv[2:])))
