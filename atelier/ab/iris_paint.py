"""Approximate the hidden sliver of iris with source-derived pigment only."""

import cv2
import numpy as np
from .plates import feather


def sat(q):
    a = np.clip(q, 0.0, 1.0)
    return a * a * (3.0 - 2.0 * a)


def change(a, b, q):
    a = np.asarray(a, np.float32)
    return a + (np.asarray(b, np.float32) - a) * np.clip(q, 0, 1)[:, :, None]


def iris_chip(frame, e, observed, travel, rise):
    x, y, dx, dy, rx, ry, far = [e[k] for k in ("x", "y", "dx", "dy", "width", "height", "far")]
    tx = dx - travel
    ty = dy - rise
    v = ty / ry
    # Fit the width and tangent only to rows with adequate colour evidence.
    py = e["center"][1]
    span = []
    for row in range(round(py - ry), round(py + ry)):
        loc = dx[row, observed[row]]
        if len(loc) > rx * 1.04 and loc.max() - loc.min() > 1.29 * rx:
            span.append((row - py, 0.5 * (loc.max() + loc.min()), loc.max() - loc.min()))
    if len(span) < 4:
        shear = e["skew"]
        cx = 0.0
        half = rx
    else:
        data = np.float32(span)
        shear, cx = np.polyfit(data[:, 0], data[:, 1], 1)
        shear = np.clip(shear, -0.4, 0.72)
        half = np.clip(np.percentile(data[:, 2], 89) * 0.5, rx * 0.77, rx * 1.2)
    cx = np.clip(cx, -rx * 0.115, rx * 0.115)
    if far:
        shear = np.clip(max(0.659, shear), 0, 0.76)
        half *= 0.75
    elif rx / ry > 1.38:
        shear = max(0.37, shear)
        half *= 0.94
    ax = (tx - shear * ty - cx) / half
    ay = ty / max(ry * 1.35, half * 0.96)
    r = np.hypot(ax, ay)
    a = frame.astype(np.float32)

    # Reuse the actual pupil and its reflections. Away from the accepted
    # region, mix toward the existing upper/lower median colours.
    def sig(z):
        return cv2.remap(
            z,
            (x - travel).astype(np.float32),
            (y - rise).astype(np.float32),
            cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_REFLECT_101,
        )

    patch = sig(a)
    support = feather(observed, 0.58)
    valid = sig(support)
    r0, g0, b0 = a.transpose(2, 0, 1)
    select = observed & (g0 < 231) & (np.hypot(dx / rx, dy / ry) < 1.15)
    light = select & (dy > 0.22 * ry) & (g0 > 155) & (g0 - b0 > 7)
    shade = select & (dy < -0.29 * ry) & (g0 > 97) & (g0 < 198)
    rim = select & (g0 < 131) & (np.abs(dx) > rx * 0.56)

    def pigment(m, fall):
        tone = np.median(a[m], axis=0) if m.sum() >= 3 else np.percentile(a[select], fall, axis=0)
        return np.float32(tone)

    top_color = pigment(shade, 35)
    bottom_color = pigment(light, 85)
    line_color = pigment(rim, 8)
    tone = change(top_color, bottom_color, sat((v + 0.025 - 0.145 * ax) / 0.438))
    tone = change(tone, line_color, sat((-v - 0.017) / 1.36) * 0.24)
    # Include specular dots which were missed by the colour mask.
    inside = (r < 0.7) & (patch[:, :, 1] > 220.0) & (v < 0.028)
    needed = (1 - sat((r - 0.546) / 0.243)) * sat((valid - 0.023) / 0.66)
    needed *= sat((v + 0.89) / 0.48)
    if far or rx / ry > 1.38:
        needed *= 1 - sat((v - 0.29) / 0.37)
    blended = np.maximum(needed, inside.astype(np.float32))
    mixed = change(tone, patch, blended)
    # The original has a dark upper rim and a narrow, lighter lower arc.
    thickness = 1.56 / half
    line_color = np.minimum(line_color, np.percentile(a[select], 2, axis=0))
    edge = sat((r - (1 - 1.19 * thickness)) / (thickness * 1.58))
    mixed = change(mixed, line_color, edge * (1.0 - 0.21 * sat((v + 0.04) / 1.14)))
    if far:
        mixed = change(mixed, line_color, edge * 0.6)
    alpha = sat((1.0 + 0.81 * thickness - r) / (1.28 * thickness))
    desc = dict(
        shear=float(shear),
        cx=float(cx),
        half=float(half),
        upper=top_color.tolist(),
        lower=bottom_color.tolist(),
        rim=line_color.tolist(),
    )
    return mixed, alpha, desc
