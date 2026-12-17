"""Infer a few additional occlusion interfaces for the wash error study.

All traces are argmins in the existing sketch. The geometric priors depend on
intake landmarks in eye-pair units and are specific to this pose. No new
traced line, mask, brush stroke or foreign drawing is used.
"""

import cv2
import numpy as np

from .flat import coord, HAIR, PAPER, BOW, TOP, NECK, HAND, FACE
from .hairfield import path_cost
from .plates import shrink, grow


def dark_band(ink, blue, ratio=0.56):
    a = np.clip(ink / 124, 0, 1)
    b = np.clip(blue / 61, 0, 1)
    shape = a + ratio * b * (1 - a)
    return cv2.GaussianBlur(
        shape * (0.70 + 0.30 * (np.abs(cv2.Sobel(shape, -1, 1, 0)) >= np.abs(cv2.Sobel(shape, -1, 0, 1)))),
        (5, 5),
        0.94,
    )


def adjust(weights, lab, ink, blue, hair, p):
    x, y, c, u, v, d, xx, yy = coord(lab.shape, p)
    line = dark_band(ink, blue, 0.74)
    profile = np.arange(lab.shape[0], dtype=np.float32)
    down = np.float32([0, d])
    right = np.float32([d, 0])

    def assign(k, m, w=0.111, r=0):
        if r:
            m = shrink(m, r)
        weights[m] = 0
        weights[:, :, k][m] = w

    def route(pts, slack=0.14, guide=line):
        ys = [int(a[1]) for a in pts]
        xs = [a[0] for a in pts]
        first, end = ys[0], min(ys[-1] + 1, len(profile))
        axis = np.interp(profile, ys, xs)
        run = path_cost(guide[first:end], axis[first:end], slack * d)
        return (profile[:, None] >= first) & (profile[:, None] < end), np.pad(
            run, (first, len(profile) - end), mode="edge"
        )[:, None]

    # Ribbon far outline. The blue bow is partly drawn with draft blue only.
    tip = p["bow_tip"]
    outer = p["bow_outer"]
    tail = p["bow_tail"]
    ch = p["chin"]
    mid = 0.5 * (p["L_grip"] + p["R_grip"])
    # Split at the indentation: blue construction can encode two alternatives.
    bow_trace = dark_band(ink, blue, 1.0)
    top, k = route(
        [
            tip,
            tip + down * 0.45,
            outer - 0.30 * down - 0.035 * right,
            outer - 0.015 * right,
            tail - 0.14 * right,
        ],
        0.19,
        bow_trace,
    )
    rr, m = route(
        [
            tip - 0.08 * right,
            p["crown"] + 0.10 * right,
            p["ear"] + 0.47 * right,
            p["L_shoulder"] + 0.58 * right,
        ],
        0.18,
    )
    visible = top & rr & (x > m) & (x < k)
    preserve_head = grow(lab == HAIR, 2)
    assign(BOW, visible & ~preserve_head, 0.041, 1)
    assign(PAPER, top & (x > k) & (x > m) & (x > p["ear"][0] + 0.18 * d), 0.156, 2)
    # The bow tail is behind the sleeve. Recover a coherent outer edge.
    tail_range, tail_x = route(
        [
            tail - 0.085 * down - 0.023 * right,
            tail + 0.3 * down + 0.472 * right,
            tail + down * 0.55 + 0.22 * right,
        ],
        0.124,
        bow_trace,
    )
    sleeve_end = p["L_elbow"]
    range2, sleeve_x = route(
        [
            p["L_shoulder"] - 0.34 * down + 0.51 * right,
            p["L_shoulder"] + 0.59 * right + 0.05 * down,
            sleeve_end + 0.15 * right - 0.33 * down,
            sleeve_end,
        ],
        0.12,
    )
    assign(BOW, tail_range & (x < tail_x) & (x > sleeve_x), 0.066, 1)
    assign(PAPER, tail_range & (x > tail_x) & (x > sleeve_x), 0.092, 2)
    # Off-white under the jaw belongs to the rear hair. The inner limit is
    # the original near-vertical line falling from the right cheek.
    lower, k = route(
        [
            p["R_cheek"] + 0.088 * right,
            ch - 0.55 * right,
            mid - 0.14 * right - 0.30 * down,
            p["R_grip"] + 0.46 * right,
        ],
        0.11,
    )
    left = x < k
    rear = (x > p["R_iris"][0] - 0.62 * d) & lower & left & (lab != FACE)
    assign(HAIR, rear, 0.091, 2)
    # The most likely hem is the broad ink-blue edge normal to the trunk.
    sailor = p["sailor"]
    hem = p["hem"]
    waist = hem[0] + (p["navel"][0] - hem[0]) * np.clip((y - hem[1]) / (p["navel"][1] - hem[1]), 0, 1)
    stripe = (x > p["R_lock"][0] + 0.43 * d) & (x < p["L_lock"][0] - 0.05 * d)
    field = dark_band(ink.T, blue.T, 0.98)
    edge = path_cost(field, np.full(len(field), hem[1], np.float32), 0.125 * d)
    below = y > edge[None, :]
    assign(NECK, stripe & below, 0.131, 1)
    assign(TOP, stripe & ~below & (y > sailor[1] + 0.47 * d) & ~hair, 0.083, 1)
    # Unobserved far sleeve is bounded by blue. Use the same trace procedure.
    grip = p["R_grip"]
    end = p["R_lock"]
    hspan, hl = route(
        [
            grip - 0.34 * right - 0.20 * down,
            grip - 0.505 * right + 0.45 * down,
            end - 0.632 * right - 0.88 * down,
            end - 0.84 * right - 0.06 * down,
            end - 0.64 * right + 0.326 * down,
        ],
        0.145,
    )
    hd, hr = route(
        [
            grip + 0.184 * right - 0.168 * down,
            grip + 0.012 * right + 0.36 * down,
            end + 0.44 * right - 0.29 * down,
            end - 0.32 * right + 0.324 * down,
        ],
        0.137,
    )
    inside = hspan & hd & (x > hl) & (x < hr)
    is_hand = y < grip[1] + 0.437 * d + (x - grip[0]) * 0.018
    assign(TOP, inside & ~is_hand, 0.112, 2)
    assign(HAND, inside & is_hand, 0.152, 1)
    assign(HAIR, hspan & (x < hl) & (x > hl - 0.27 * d) & (lab != PAPER), 0.06, 2)
    # Near hand and forelock follow parallel arcs under the jaw.
    grip = p["L_grip"]
    hh, hl = route(
        [
            grip - 0.09 * right - 0.214 * down,
            grip - 0.10 * right,
            grip + 0.004 * right + 0.31 * down,
            grip + 0.25 * right + 0.612 * down,
        ],
        0.108,
    )
    _, hr = route(
        [
            grip + 0.09 * right - 0.214 * down,
            grip + 0.275 * right,
            grip + 0.443 * right + 0.49 * down,
            grip + 0.30 * right + 0.612 * down,
        ],
        0.10,
    )
    nearhand = hh & (x > hl) & (x < hr)
    assign(HAND, nearhand, 0.131, 2)
    assign(HAIR, hair & ~nearhand & ~inside & (y > ch[1] + 0.2 * d), 0.192, 1)
    # Clean upper sleeve and the material showing behind it.
    span, side = route(
        [
            p["L_shoulder"] + 0.1 * down,
            p["L_lock"] + 0.27 * right - 0.02 * down,
            sleeve_end - 0.45 * right - 0.092 * down,
            sleeve_end - 0.042 * right,
        ],
        0.133,
    )
    fore = range2 & span & (x > side) & (x < sleeve_x)
    assign(TOP, fore & ~hair & ~nearhand, 0.14, 2)
    back = span & (x > sleeve_x) & (lab != PAPER) & (y > tail[1] + 0.71 * d)
    assign(HAIR, back, 0.088, 3)
    # Preserve the sleeve cuffs above the implied waist.
    in_left = (x < waist - d * 0.62) & (x >= p["R_lock"][0] + 0.18 * d) & (y >= hem[1])
    assign(HAIR, in_left & (lab != PAPER), 0.068, 3)
    for mask in (inside, nearhand):
        # leave edges to the solver
        weights[grow(mask, 1) & ~shrink(mask, 2)] *= 0.48
    barrier = np.clip(np.maximum(ink / 111, blue / 74), 0, 1)
    weights *= np.maximum(0.05, 1.0 - barrier[:, :, None])
    return weights, visible, nearhand, fore
