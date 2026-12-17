"""Analysis-only material ownership. Estimate the two sides of long locks by
following existing pigment under a weak width prior between archived grips.
Occlusion is explicit. The paths affect hidden colour, never the source ink.
"""

import numpy as np
import cv2

from .flat import axis, curve_distance, NECK, TOP, TIE, COLLAR, HAIR, FACE, HAND, PAPER
from .plates import grow, shrink


def path_cost(energy, anchor, width, allowed=None):
    """Smooth Viterbi paths, with no manually specified waypoints."""
    h, w = energy.shape
    first = np.arange(w, dtype=np.float32)
    distance = np.square((first[None, :] - anchor[:, None]) / width)
    cost = distance * 0.16 - energy
    if allowed is not None:
        cost[~allowed] += 21.0
    offsets = np.arange(-4, 5)
    z = first.astype(int)[None, :] + offsets[:, None]
    prev = np.clip(z, 0, w - 1)
    penalty = 0.076 * np.abs(offsets[:, None]) ** 1.65
    back = np.zeros((h, w), np.int16)
    score = cost[0]
    seq = np.arange(w)
    for r in range(1, h):
        total = score[prev] + penalty
        ii = np.argmin(total, axis=0)
        score = cost[r] + total[ii, seq]
        back[r] = offsets[ii]
    trace = np.zeros(h, np.int32)
    trace[-1] = np.argmin(score)
    for r in range(h - 2, -1, -1):
        trace[r] = np.clip(trace[r + 1] + back[r + 1, trace[r + 1]], 0, w - 1)
    return trace


def locks(ink, blue, p, unit):
    h, w = ink.shape
    order = np.arange(h, dtype=np.float32)
    xx = np.arange(w, dtype=np.float32)[None, :]
    # Long aligned marks count more than crosshatching or a horizontal collar.
    guide = np.clip((ink + 0.44 * blue) / 114.0, 0.0, 1.0)
    gx = cv2.Sobel(guide, -1, 1, 0)
    gy = cv2.Sobel(guide, -1, 0, 1)
    energy = cv2.GaussianBlur(guide * (1.14 - 0.46 * (np.abs(gy) > np.abs(gx))), (5, 5), 0.97)
    out = []
    details = {}
    for key in ("R", "L"):
        hand = p[key + "_grip"]
        lock = p[key + "_lock"]
        y0 = int(p["chin"][1] - 0.29 * unit)
        y1 = int(lock[1] + 0.024 * unit)
        lane = np.s_[y0:y1]
        roots = [p["R_shoulder"][0], p["ear"][0] - 0.4 * unit]
        root = roots[0 if key == "R" else 1]
        t = np.clip((order - hand[1]) / (lock[1] - hand[1]), 0.0, 1.0)
        signed = 1.0 if key == "R" else -1.0
        start = hand[0] + (0.38 if key == "R" else 0.12) * unit
        end = lock[0] + (0.25 if key == "R" else -0.072) * unit
        center = np.interp(order, [y0, hand[1], lock[1]], [root, start, end])
        center += signed * unit * 0.117 * np.sin(t * np.pi)
        radius = unit * (0.247 + 0.07 * t - 0.155 * t**6)
        # No contour is extrapolated past the end of the original lock.
        near = energy[lane]
        a = path_cost(
            near, (center - radius)[lane], unit * 0.114, xx < center[lane, None] - radius[lane, None] * 0.22
        )
        b = path_cost(
            near, (center + radius)[lane], unit * 0.114, xx > center[lane, None] + radius[lane, None] * 0.22
        )
        patch = (xx >= a[:, None]) & (xx <= b[:, None])
        full = np.zeros(ink.shape, bool)
        full[lane] = patch
        details[key] = dict(
            rows=[y0, y1],
            l=a.tolist(),
            r=b.tolist(),
            edge_hit=float(np.mean([near[np.arange(len(a)), k].mean() for k in (a, b)])),
        )
        out.append(full)
    return out, details


def revise(weights, lab, ink, blue, p):
    _, _, _, d = axis(p)
    y, x = np.mgrid[: lab.shape[0], : lab.shape[1]].astype(np.float32)
    shoulder = (p["L_shoulder"] + p["R_shoulder"]) / 2
    middle = (p["R_grip"] + p["L_grip"]) / 2
    down = np.float32([0, d])
    right = np.float32([d, 0])

    def force(tag, mask, w):
        weights[mask] = 0
        weights[:, :, tag][mask] = w

    blocks, info = locks(ink, blue, p, d)
    hair = blocks[0] | blocks[1]
    face = (lab == FACE) | (y < p["chin"][1] - 0.23 * d)
    # The body behind the locks. A neck triangle is limited to the upper half.
    a = (x - middle[0]) / d
    b = (y - middle[1]) / d
    chest = (b > -0.08) & (y < p["hem"][1] - 0.052 * d) & (a > -0.72) & (a < 1.31)
    force(TOP, chest & ~hair, 0.058)
    bodyaxis = curve_distance(x, y, shoulder, p["navel"]) / d
    force(NECK, (y > p["hem"][1] + 0.04 * d) & (bodyaxis < 1.01) & ~(lab == PAPER), 0.083)
    # The rear hair must not turn into skin below either grip.
    rear = (x < p["navel"][0] - 0.51 * d) & (y > p["hem"][1] - 0.095 * d) & (lab != PAPER)
    force(HAIR, rear & ~grow(lab == PAPER, 5), 0.093)
    below = (
        (x > p["L_lock"][0] + 0.045 * d) & (x < p["L_elbow"][0] + 0.12 * d) & (y > p["hem"][1] + 0.43 * d)
    )
    force(HAIR, below & (lab != PAPER), 0.074)
    # Interleaved front of the uniform. The two ends hang under the knot.
    ux = a - 0.21 * b
    neckpiece = (np.abs(ux) < (0.17 + 0.087 * b)) & (b > 0.16) & (b < 1.11 + 0.21 * (ux > 0))
    division = (abs(ux) < b * 0.052) & (b > 0.71)
    wings = (abs(a) < 0.58) & (b > -0.076 - 0.27 * abs(a)) & (b < 0.16 + 0.21 * abs(a))
    collar = curve_distance(
        x, y, p["R_shoulder"] + 0.08 * right, middle - 0.014 * down, p["L_shoulder"] - 0.08 * right
    )
    collar = (collar < 0.18 * d) & (y > p["chin"][1] + 0.12 * d)
    force(COLLAR, shrink(collar, 2), 0.137)
    force(TIE, (neckpiece & ~division) | wings, 0.102)
    # The two cuffs are a different material than either hand.
    hands = np.zeros_like(hair)
    for key in ("R", "L"):
        at = p[key + "_grip"]
        elbow = (p["R_lock"] - 0.59 * right) if key == "R" else p["L_elbow"]
        u = elbow - at
        u *= d / np.linalg.norm(u)
        reach = curve_distance(x, y, at - u * 0.165, at + u * 0.48)
        cuff = curve_distance(x, y, at + u * 0.77, elbow)
        force(TOP, (cuff < 0.375 * d) & (lab != PAPER), 0.089)
        hands |= reach < 0.265 * d
    # Foreground ordering at each intersection. Resolve high contrast regions
    # along the strongest stroke, leaving uncertainty for the harmonic solve.
    force(HAIR, shrink(hair, 1) & ~face, 0.192)
    force(HAND, shrink(hands, 2), 0.173)
    force(HAIR, (lab == HAIR) & face, 0.027)
    # Prior support comes from interiors; maintain even semitransparent ink.
    return weights, info, hair, hands
