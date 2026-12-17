"""Ablations for the author's first intervention.

The same material plate is used for both the fixed eyes and the silhouette
studies. Do not squeeze the eyes to slim a face, or squeeze the jaw to
suggest expression. No additional learned model or sampling.
"""

import sys
import time

import cv2
import numpy as np
from PIL import Image

from .session import WORK, save, utc, digest, check, seal, scoped
from .focus import HOME, matrix
from .plates import rgb, changes, pixel_sha
from .level import estimate_joint
from .motion import determinant
from .spacing import registered, facts, translation
from .reseat import isolate, put_eyes
from .gaze_fit import soften, blur, gray
from .gaze_move import prepare, archive_source, remap
from .breath import lip_data


def estimate_chin(im, s):
    d = s["distance"]
    joint = estimate_joint(im, s)
    lip = lip_data(im, s)
    # Fit a tapered arc under the mouth. The first joint can land on the
    # adjacent neck strokes, so measure again close to the centre of the chin.
    g = gray(rgb(im))
    grad = np.abs(cv2.Sobel(g, cv2.CV_32F, 0, 1))
    signals = blur(
        soften((blur(g, 0.028 * d) - g - 4.0) / 42.0) * (0.45 + 0.55 * soften(grad / 120.0)), 1.06
    )
    xs, ys, slope = np.meshgrid(
        np.arange(-0.18, 0.181, 0.03), np.arange(0.197, 0.498, 0.008), np.linspace(0.13, 0.64, 15)
    )
    xx, yy, roll = [v.reshape(-1, 1) for v in (xs, ys, slope)]
    x = np.linspace(-0.256, 0.256, 67)
    rx = lip["cx"] + d * (xx + x)
    ry = lip["cy"] + d * (yy - roll * np.abs(x))
    val = cv2.remap(signals, np.float32(rx), np.float32(ry), cv2.INTER_LINEAR)
    score = val.mean(axis=1) + 0.52 * np.minimum(val[:, :26].mean(axis=1), val[:, -26:].mean(axis=1))
    score -= 0.48 * abs(xx[:, 0]) + 0.87 * abs(yy[:, 0] - (joint["y"] - lip["cy"]) / d)
    i = int(score.argmax())
    return dict(
        x=float(rx[i, 33]),
        y=float(ry[i, 33]),
        slope=float(roll[i, 0]),
        joint=joint,
        mouth=lip,
        merit=float(score[i]),
    )


def displacement(shape, s, geo, chin, shrink, lift, pin):
    """Inverse mapping. Width and vertical compression have independent controls."""
    w, h = shape
    d = s["distance"]
    x0, y0 = s["mid"]
    yy, xx = np.mgrid[:h, :w].astype(np.float32)
    mid = (geo["eyes"][0]["wall"] + geo["eyes"][1]["wall"]) * 0.5
    half = geo["face"] * 0.5
    lip = chin["mouth"]
    roll = soften((yy - y0) / (0.95 * d))
    centre = mid + 0.80 * roll * (chin["x"] - mid)
    u = (xx - centre) / half
    v = (yy - y0) / d
    b = chin["y"]
    m = lip["cy"]
    # Move both the temple and lower cheek in a continuous field. Let the
    # chin keep a little weight. The hair above the brow and the shoulders
    # retain their original coordinates.
    span = soften((1.80 - abs(u)) / 0.71)
    upper = soften((v + 0.69) / 0.95)
    lower = soften((b + 0.302 * d - yy) / (0.643 * d))
    gain = upper * lower * (0.865 + 0.225 * np.exp(-(((yy - m + 0.14 * d) / (0.277 * d)) ** 2)))
    pin_margin = cv2.distanceTransform((~pin).astype("uint8"), cv2.DIST_L2, 5)
    protection = soften(pin_margin / (0.42 * d))
    dx = half * shrink * np.clip(u, -1.01, 1.01) * gain * span * protection
    # Independent taper from lower lash to mouth, then mouth to chin.
    active = soften((v - 0.26) / 0.535) * 0.385 + soften((yy - m + 0.058 * d) / (0.328 * d)) * 0.615
    neck = soften((b + 0.437 * d - yy) / (0.409 * d))
    side = soften((1.45 - abs(u)) / 0.785)
    dy = d * lift * active * neck * side * protection
    my = yy + dy
    mx = xx + dx
    jac = determinant(mx, my)
    check(np.isfinite(jac).all() and jac.min() > 0.27 and jac.max() < 2.65, "Folded cheek surface")
    return (
        mx,
        my,
        dict(
            min_j=float(jac.min()),
            max_j=float(jac.max()),
            shift_x=float(abs(dx).max()),
            shift_y=float(abs(dy).max()),
            pin_fixed=bool((dx[pin] == 0).all() and (dy[pin] == 0).all()),
        ),
    )


def fit_image(im, blank, mask, pin, s, geo, chin, offset, shrink, lift):
    mx, my, record = displacement(im.size, s, geo, chin, shrink, lift, pin)
    surface = Image.fromarray(remap(rgb(blank), mx, my)).convert("RGBA")
    out, proof = put_eyes(im, surface, mask, pin, s, geo, offset)
    check(not changes(im, out)[pin].any(), "Pin moved")
    return out, dict(geometry=record, verification=proof)


VARIANTS = {
    "gap": (0.0, 0.0),
    "slim5": (0.055, 0.0),
    "slim10": (0.105, 0.0),
    "rise6": (0.082, 0.067),
    "rise11": (0.082, 0.114),
}


def experiment(tag):
    root = scoped(HOME, tag)
    root.mkdir()
    t = time.monotonic()
    archive_source(root, __file__, "spacing.py", "reseat.py", "gaze_move.py", "gaze_fit.py")
    rows = {}
    plates = {}
    for k, im, s, fit in prepare():
        geo = facts(im, s, fit)
        blank, mask, traces, pin = isolate(im, s, fit, geo)
        chin = estimate_chin(im, s)
        offset = translation(geo, 0.765)
        row = dict(chin=chin, base=pixel_sha(im), offset=offset, results={})
        for tag0, q in VARIANTS.items():
            shot, info = fit_image(im, blank, mask, pin, s, geo, chin, offset, *q)
            label = k + "-" + tag0
            shot.save(root / (label + ".png"))
            plates[label] = registered(shot, s, 119)
            row["results"][tag0] = dict(**info, pixels=pixel_sha(shot))
        rows[k] = row
        print(
            k,
            round(chin["y"]),
            offset,
            [round(r["geometry"]["min_j"], 2) for r in row["results"].values()],
            flush=True,
        )
    for group in ("Q0", "Q1", "Q2"):
        matrix({k: v for k, v in plates.items() if group in k}, len(VARIANTS)).save(root / (group + ".png"))
    save(
        root / "report.json",
        dict(
            at=utc(),
            elapsed=time.monotonic() - t,
            rows=rows,
            variants=VARIANTS,
            feedback=digest(WORK / "feedback-01.json"),
            status="supplement after author correction",
        ),
    )
    seal(root)


if __name__ == "__main__":
    experiment(sys.argv[1])
