"""Pixel-only, dry query for a mouth on a revised portrait.

The worker receives only concatenated RGB, 1024 square, via its stdin. No
saved geometry, labels, file names or pixels of other poses are passed to a
single detection. This is for measurement only. It writes no pictures.
"""

import hashlib
import json
import os
from pathlib import Path
import sys
import time
import cv2
import numpy as np
from PIL import Image

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from atelier.ab.breath import lip_data
from atelier.ab.sight import pair_lids

SIDE = 1024
LENGTH = 3 * SIDE * SIDE


def required(value, reason):
    if not value:
        raise ValueError(reason)


def jaw_vertex(gray, stats):
    """Vote for a tapering bilateral outline, without first finding a mouth."""
    cx, cy = stats["mid"]
    d = stats["distance"]
    x0, x1 = int(cx - 0.69 * d), int(cx + 0.69 * d)
    y0, y1 = int(cy + 0.056 * d), min(SIDE, int(cy + 1.92 * d))
    a = gray[y0:y1, x0:x1]

    def smooth(a, radius):
        return cv2.GaussianBlur(a, (0, 0), max(0.65, radius))

    ink = smooth(a, 0.005 * d)
    around = smooth(a, 0.021 * d)
    upper = np.roll(smooth(a, 0.010 * d), max(1, round(0.04 * d)), axis=0)
    diff = np.clip((around - ink - 1) / 29, 0, 1)
    edge = np.clip((upper - ink - 1) / 57, 0, 1)
    surface = np.clip((upper - 169) / 55, 0, 1)
    response = smooth((0.64 * diff + 0.36 * edge) * (0.24 + 0.76 * surface), 0.008 * d)
    # Two arms both have to follow the same vertex. The central horizontal
    # lip and the dark neck alone are poor explanations for both long arms.
    xs, ys, slopes = np.meshgrid(
        np.linspace(-0.18, 0.18, 15), np.linspace(0.54, 1.68, 88), np.linspace(0.17, 0.65, 9)
    )
    a, b, c = [m.reshape(-1, 1).astype(np.float32) for m in (xs, ys, slopes)]
    dx = np.linspace(0.057, 0.403, 27, dtype=np.float32)
    rows = cy - y0 + d * (b - c * dx)
    profiles = [
        cv2.remap(
            response,
            (cx - x0 + d * (a + sign * dx)).astype(np.float32),
            rows.astype(np.float32),
            cv2.INTER_LINEAR,
        )
        for sign in [-1, 1]
    ]
    left_arm, right_arm = (p.mean(axis=1) for p in profiles)
    vote = (
        left_arm
        + right_arm
        + 0.67 * np.minimum(left_arm, right_arm)
        - 0.29 * abs(a[:, 0])
        - 0.084 * abs(b[:, 0] - 0.99)
    )
    k = int(vote.argmax())
    required(float(np.minimum(left_arm, right_arm)[k]) > 0.10, "No bilateral jaw support")
    return (float(cx + d * a[k, 0]), float(cy + d * b[k, 0]), float(vote[k]))


def compact(gray, pixels, stats, vertex):
    x, y, merit = vertex
    d = stats["distance"]
    # Lips are expected above the underside of the chin and below the eyes.
    # Roll and thin nose shadow can move the inferred midline by a few pixels.
    cx, cy = stats["mid"]
    axis = x * 0.64 + cx * 0.36
    x0, x1 = int(axis - 0.34 * d), int(axis + 0.34 * d) + 1
    y0, y1 = int(max(cy + 0.115 * d, y - 0.57 * d)), int(y - 0.112 * d)
    g = gray[y0:y1, x0:x1]
    required(min(g.shape) > 7, "No face surface")
    r, _, b = pixels[y0:y1, x0:x1].transpose(2, 0, 1)

    def light(a, sx, sy):
        return cv2.GaussianBlur(a, (0, 0), max(0.65, d * sx), sigmaY=max(0.65, d * sy))

    v, u = np.mgrid[y0:y1, x0:x1].astype(np.float32)
    midline = (u - axis) / d
    rise = (y - v) / d
    contrast = np.clip((light(g, 0.028, 0.029) - g - 3.0) / 46.0, 0, 1)
    ink = contrast * np.clip((239 - g) / 56.0, 0, 1) * (0.65 + 0.35 * np.clip((r - b + 5) / 33.0, 0, 1))
    row = light(ink, 0.051, 0.015)
    spot = light(ink, 0.014, 0.054)
    prior = np.exp(-0.55 * ((midline / 0.105) ** 2 + ((rise - 0.329) / 0.135) ** 2))
    response = row / (0.25 + spot) * prior
    peak = int(response.argmax())
    iy, ix = np.unravel_index(peak, g.shape)
    required(float(response[iy, ix]) > 0.012, "No isolated lip signal")
    region = (np.abs(u - x0 - ix) < 0.165 * d) & (np.abs(v - y0 - iy) < 0.055 * d) & (ink > 0.068)
    required(region.sum() > 3, "Too little ink")
    weights = ink[region]

    def quant(a, frac):
        i = np.argsort(a)
        cumulative = np.cumsum(weights[i])
        return float(a[i][np.searchsorted(cumulative, cumulative[-1] * frac)])

    left, right = (quant(u[region], f) for f in (0.02, 0.98))
    width = right - left
    required(0.020 * d < width < 0.298 * d, "Not a short lip")
    centre = (left + right) * 0.5
    centerline = quant(v[region], 0.50)
    return [centre, centerline], dict(
        jaw=[x, y], jaw_score=merit, width=width, strength=float(response[iy, ix])
    )


def point(x):
    return [x["cx"], x["cy"]]


def analyze(raw):
    t = time.monotonic()
    im = Image.frombytes("RGB", (SIDE, SIDE), raw)
    result = dict(sha256=hashlib.sha256(raw).hexdigest(), original=None, bracket=None)
    try:
        stats = pair_lids(im)
    except (RuntimeError, ValueError, IndexError, cv2.error) as exc:
        result.update(missing_lids=str(exc), seconds=time.monotonic() - t)
        return result
    result.update(lid_mid=stats["mid"], distance=stats["distance"], lid_seconds=time.monotonic() - t)
    t1 = time.monotonic()
    try:
        result["original"] = point(lip_data(im, stats))
    except (RuntimeError, ValueError, IndexError, cv2.error) as exc:
        result["original_error"] = str(exc)
    result["original_seconds"] = time.monotonic() - t1
    t2 = time.monotonic()
    try:
        pixels = np.array(im, dtype=np.float32)
        gray = cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)
        jaw = jaw_vertex(gray, stats)
        result["bracket"], result["measurement"] = compact(gray, pixels, stats, jaw)
    except (ValueError, IndexError, cv2.error) as exc:
        result["bracket_error"] = str(exc)
    result.update(bracket_seconds=time.monotonic() - t2, seconds=time.monotonic() - t)
    return result


def worker():
    cv2.setNumThreads(1)
    # Additional read guard for the experiment tree. Imports are already done.
    forbidden = Path(__file__).resolve().parents[2] / "runs"

    def guard(event, arguments):
        if event == "open" and not isinstance(arguments[0], int):
            path = Path(os.fsdecode(arguments[0])).resolve()
            if path.is_relative_to(forbidden):
                raise PermissionError("Worker may not open any trial data")

    sys.addaudithook(guard)
    try:
        (forbidden / "__test__").open("rb")
    except PermissionError:
        print(json.dumps(dict(guard="blocked", pid=os.getpid())), flush=True)
    else:
        raise RuntimeError("Read guard self-check failed")
    while data := sys.stdin.buffer.read(LENGTH):
        required(len(data) == LENGTH, "Truncated RGB")
        print(json.dumps(analyze(data), allow_nan=False), flush=True)


if __name__ == "__main__":
    worker()
