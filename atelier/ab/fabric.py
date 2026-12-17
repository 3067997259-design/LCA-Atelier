"""Local prior for folded cloth in the unscored wash study."""

import numpy as np

from .flat import coord, curve_distance, TOP, COLLAR, TIE, HAND
from .plates import shrink, grow


def tailoring(weights, lab, ink, blue, hair, hands, p):
    x, y, c, u, v, d, xx, yy = coord(lab.shape, p)
    cuff = p["L_elbow"]
    right = np.float32([d, 0])
    down = np.float32([0, d])
    # Infer the lowest point of the upper neckline near the middle of the
    # inter-hand segment. Increase weight on structural blue separators.
    knot = 0.5 * (p["R_grip"] + p["L_grip"])
    x0, y0 = knot
    a = (x - x0) / d
    b = (y - y0) / d
    t = p["sailor"] - knot
    s = np.linalg.norm(t)
    t = t / s
    cross = a * t[1] - b * t[0]
    along = a * t[0] + b * t[1]

    def own(k, mask, w=0.15, r=1):
        inside = shrink(mask, r)
        weights[inside, :] = 0
        weights[:, :, k][inside] = w

    # Fastening and loop mass. Separate tails leave a notch of the white
    # blouse. Shape taper depends on how far it hangs from the grip segment.
    near_motion = curve_distance(x, y, p["L_grip"], cuff)
    neck = (np.abs(a) < 0.88) & (b > -0.245) & (b < 1.385) & ~hair & (near_motion > 0.304 * d)
    own(TOP, neck, 0.117)
    junction = (cross / 0.16) ** 2 + ((along - 0.033) / 0.14) ** 2 <= 1.0
    stop = ((b - 0.03) / 0.19) ** 2 + ((a - 0.339) / 0.33) ** 2 <= 1.12
    start = ((b - 0.025) / 0.171) ** 2 + ((a + 0.32) / 0.289) ** 2 <= 1.07
    # The tie is partly in front of the blouse and partly hidden by the
    # forelocks. Reject ghost blocks from the old monolithic flat.
    base = 0.095 + 0.091 * along
    axis1 = cross - 0.115 - 0.022 * along + 0.03 * np.sin(along * 3.0)
    axis2 = cross + 0.043 + 0.38 * along
    first = (abs(axis1) < base) & (along > 0.056) & (along < 1.19 - 0.633 * axis1)
    other = (abs(axis2) < (0.093 + 0.15 * along)) & (along > 0.056) & (along < 0.923 + 0.56 * axis2)
    first &= b < 1.28 - np.maximum(0, 0.29 - a)
    other &= b < 1.13 + 0.34 * a
    own(TIE, (first | other) & neck & ~hair, 0.18, 2)
    own(TIE, (junction | stop | start) & ~hair & neck, 0.18)
    # Align a dark sailor collar to the neck cut. A narrow light stripe
    # belongs to the same material and can be switched off separately.
    section = curve_distance(
        x,
        y,
        p["R_shoulder"] - 0.34 * right,
        knot + 0.095 * down,
        p["L_shoulder"] - 0.18 * right - 0.071 * down,
    )
    collar = (section < 0.186 * d) & ~hair & (a < 1.58) & (b < 0.218) & (b > -0.98) & (a > -0.48)
    free = collar & ~(first | other | stop | start | junction)
    own(COLLAR, free, 0.133, 1)
    # Right hand on screen. Preserve the thumb and index as one warm mass
    # up to their contact crease. The lock continues below the hand.
    g = p["L_grip"]
    t = (cuff - g) / np.linalg.norm(cuff - g)
    relative_x = (x - g[0]) / d
    m = (y - g[1]) / d
    section = relative_x * t[1] - m * t[0]
    reach = relative_x * t[0] + m * t[1]
    hand = (
        (abs(section - 0.025) < (0.247 + 0.016 * reach))
        & (reach > -0.222 - 0.162 * section)
        & (reach < 0.579)
    )
    ends = (section - 0.044) ** 2 / 0.19**2 + (reach - 0.46) ** 2 / 0.208**2 < 1
    hand = (hand | ends) & (relative_x < 0.502) & (m > -0.304)
    own(HAND, hand, 0.207, 2)
    # Where a sleeve occludes the mass of hair at the hand, trace the lower
    # opening left by the black graphite on either side. The existing visible
    # contour has higher priority than a gap in the old colour silhouette.
    fore = p["R_grip"]
    a = (x - fore[0]) / d
    b = (y - fore[1]) / d
    cap = (b > -0.212) & (b < 0.518) & (abs(a + 0.071 + 0.232 * b) < 0.274)
    own(HAND, cap & ~grow(hair, 2), 0.119, 1)
    top = (b > -0.31 + 0.14 * abs(a)) & (b < 0.15) & (abs(a + 0.003) < 0.256)
    own(HAND, top, 0.15)
    hidden = (x > knot[0] - 0.22 * d) & (x < knot[0] + 0.24 * d) & (b < -0.212) & (y > knot[1] - 0.252 * d)
    own(COLLAR, hidden & ~hair, 0.083, 1)
    line = smooth_taper(np.maximum(ink / 111, blue / 85), 0.002, 0.91)
    # Cap the influence of opaque marks. Their job is to block spread.
    weights *= np.maximum(0.061, 1.0 - line[:, :, None])
    return weights


def smooth_taper(t, a, b):
    v = np.clip((t - a) / (b - a), 0, 1)
    return v * v * (3.0 - 2.0 * v)
