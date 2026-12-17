"""Bounded displacement inside an eye window by integrating a smooth velocity.

V1 used a fixed point approximation without a gradient bound, leading to folds.
This branch reuses the parent and its detected parts, with a *paired* scope.
"""

import numpy as np
import cv2

from .parts import eye_projection, ranges
from .plates import grow, shrink, feather, rgb, changes, combine
from .session import check
from PIL import Image


def smooth(x):
    n = np.clip(x, 0, 1)
    return n * n * (3 - 2 * n)


def allowed(crop, face, mats, action):
    d = face["interocular"]
    y, x = ranges(mats["hair"].shape)
    room = np.zeros_like(mats["hair"])
    preserve = grow(mats["mouth"], d * 0.03)
    for i, e in enumerate(face["eyes"]):
        s, v, _ = eye_projection(x, y, e)
        # Envelope of the aperture, excluding the distant extremities of
        # the quadratic ridge so they cannot curl down into the cheek.
        z = y - e["cy"]
        axis = np.clip(s, -0.5, 0.5) * np.clip(e["coef"][1], -0.19 * d, 0.19 * d)
        window = (s / 0.63) ** 2 + ((z - axis - 0.046 * d) / (0.36 * d)) ** 2 < 1.0
        iris = ((x - e["pupil"][0]) / (0.258 * d)) ** 2 + ((y - e["pupil"][1]) / (0.276 * d)) ** 2 < 1
        envelope = window | iris
        if action == "think":
            envelope |= grow(mats["brow" + str(i)], 0.102 * d)
        else:
            preserve |= grow(mats["brow" + str(i)], 0.058 * d)
        room |= envelope
    r, g, b = rgb(crop).astype(np.float32).transpose(2, 0, 1)
    pigment = (r - g > 28) & (g > 129) | (b - g > 3) & (b > 128)
    # Isolated warm pixels inside an eye are usually its own amber shade.
    # Only exclude substantial locks connected to the rest of the hair.
    n, cc, boxes, _ = cv2.connectedComponentsWithStats(shrink(grow(pigment, 1), 1).astype(np.uint8))
    big = np.zeros_like(room)
    for i in range(1, n):
        if boxes[i, 4] > d * d * 0.047 and np.any((cc == i) & ~room):
            big |= cc == i
    if action == "think":
        big &= ~grow(mats["brow0"] | mats["brow1"], 0.04 * d)
    return room & ~preserve & ~big


def field(face, mats, action, cap):
    """A stationary velocity, zero in a neighbourhood of the protected area."""
    y, x = ranges(cap.shape)
    d = face["interocular"]
    up = action == "glance"
    dx = np.zeros_like(x)
    dy = np.zeros_like(y)
    for i, e in enumerate(face["eyes"]):
        px, py = e["pupil"]
        s, _, _ = eye_projection(x, y, e)
        shaft = y - e["cy"] - np.clip(s, -0.5, 0.5) * np.clip(e["coef"][1], -0.19 * d, 0.19 * d)
        width = e["width"]
        ex = (x - px) / d
        ey = (y - py) / d
        near = smooth((0.342 - np.abs(ex)) / 0.174) * smooth((0.36 - np.abs(ey)) / 0.18)
        iris = near * smooth((0.18 + shaft / d) / 0.22)
        lash = (
            smooth((0.59 - np.abs(s)) / 0.35)
            * smooth((0.241 + shaft / d) / 0.123)
            * smooth((0.34 - shaft / d) / 0.218)
        )
        if up:
            vx = (0.069 if i else 0.023) * iris
            vy = -max(0.061, width / d * 0.105) * np.maximum(lash, 0.95 * iris)
            vy -= 0.022 * iris
        else:
            vx = -0.053 * iris * smooth((shaft / d + 0.038) / 0.12)
            vy = 0.021 * lash + 0.027 * iris
            brow = mats["brow" + str(i)]
            sign = 1 if i == 0 else -1
            before = (e["cx"] - x) / d if i else (x - e["cx"]) / d
            sc = smooth((before + 0.28) / 0.55)
            active = feather(grow(brow, 0.05 * d), 0.025 * d) * smooth((-shaft / d - 0.09) / 0.1)
            vy += active * (sc - 0.34) * 0.055
            vx += active * sign * 0.029 * sc
        dx += vx * d
        dy += vy * d
    # Bound the local first derivative by tying taper length to desired travel.
    distance = cv2.distanceTransform(cap.astype(np.uint8), cv2.DIST_L2, 5)
    radii = np.full_like(x, 0.192 * d)
    for e in face["eyes"]:
        px, py = np.rint(e["pupil"]).astype(int)
        dxp = (x - px) / d
        dyp = (y - py) / d
        extent = smooth((0.43 - np.hypot(dxp, dyp)) / 0.18)
        cut = np.clip(1.65 * distance[py, px], 0.115 * d, 0.192 * d)
        radii = np.minimum(radii, (1 - extent) * (0.192 * d) + extent * cut)
    smooth_edge = smooth(distance / radii)
    vx = cv2.GaussianBlur(dx, (0, 0), 0.034 * d) * smooth_edge
    vy = cv2.GaussianBlur(dy, (0, 0), 0.034 * d) * smooth_edge
    return vx, vy


def inverse(vx, vy, steps=32):
    y, x = ranges(vx.shape)
    mx, my = x.copy(), y.copy()
    for _ in range(steps):
        ax = cv2.remap(vx, mx, my, cv2.INTER_LINEAR)
        ay = cv2.remap(vy, mx, my, cv2.INTER_LINEAR)
        mx -= ax / steps
        my -= ay / steps
    return mx, my


def determinant(mx, my):
    a, b = np.gradient(mx)
    c, d = np.gradient(my)
    return b * c - a * d


def warp(crop, face, mats, action, cap):
    vx, vy = field(face, mats, action, cap)
    # Fall back towards smaller excursions if severe compression is predicted.
    for multiplier in [1.0, 0.85, 0.7, 0.55, 0.4, 0.25]:
        mx, my = inverse(vx * multiplier, vy * multiplier)
        jac = determinant(mx, my)
        if float(jac.min()) >= 0.22 and float(jac.max()) < 5.0:
            break
    check(float(jac.min()) > 0, "Folding flow field")
    q = cv2.remap(rgb(crop), mx, my, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT_101)
    patch = combine(crop, Image.fromarray(q), cap * 255).convert("RGB")
    check(not (changes(patch, crop) & ~cap).any(), "Outside change")
    # Estimate final displacements with the forward rather than backward map.
    rx, ry = inverse(-vx * multiplier, -vy * multiplier)
    motion = []
    for e in face["eyes"]:
        a, b = np.rint(e["pupil"]).astype(int)
        motion.append(dict(dx=float(rx[b, a] - a), dy=float(ry[b, a] - b)))
    return patch, dict(
        steps=32,
        amplitude=multiplier,
        motion=motion,
        min_jacobian=float(jac.min()),
        max_jacobian=float(jac.max()),
    )
