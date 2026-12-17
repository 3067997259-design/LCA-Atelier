"""Route a polyline through fixed contact pads. Millimetres in illustration space."""

import math
import numpy as np

ROOTS = [
    [0, 2, 3, 4, 5],
    [0, 6, 7, 8, 9, 10],
    [0, 11, 12, 13, 14, 15],
    [0, 16, 17, 18, 19, 20],
    [0, 21, 22, 23, 24, 25],
]
PAIRS = np.array([(a, b) for group in ROOTS for a, b in zip(group, group[1:])])
TIPS = (5, 10)


def unit(p):
    n = np.linalg.norm(p)
    if not np.isfinite(n) or n < 1e-9:
        raise ValueError("Zero direction")
    return p / n


def dot(a, b):
    return np.sum(a * b, axis=-1)


def point_dist(p, a, b):
    v = b - a
    t = np.clip(dot(p - a, v) / np.maximum(dot(v, v), 1e-24), 0, 1)
    return np.linalg.norm(p - a - t[..., None] * v, axis=-1)


def segment_dist(a, b, c, d):
    # Boundary minimizers and the unconstrained solution where it lies inside both segments.
    u, v, r = b - a, d - c, a - c
    x, y, z = dot(u, u), dot(u, v), dot(v, v)
    p, q = dot(r, u), dot(r, v)
    denom = x * z - y * y
    s = (y * q - z * p) / np.maximum(denom, 1e-24)
    t = (x * q - y * p) / np.maximum(denom, 1e-24)
    inside = (denom > 1e-16) & (s >= 0) & (s <= 1) & (t >= 0) & (t <= 1)
    dist = np.linalg.norm(r + s[..., None] * u - t[..., None] * v, axis=-1)
    return np.minimum.reduce(
        [
            np.where(inside, dist, np.inf),
            point_dist(a, c, d),
            point_dist(b, c, d),
            point_dist(c, a, b),
            point_dist(d, a, b),
        ]
    )


def clearance(h, route, radius):
    a, b = route[None, :-1], route[None, 1:]
    ids = PAIRS[:, 1]
    gaps = (
        point_dist(h[ids, None], a, b)
        - radius
        - np.where(np.isin(ids, TIPS), 2.15, 2.31)[:, None]
    )
    contact = max(abs(gaps[np.isin(ids, TIPS)].min(axis=1)))
    # Keep both intended contacts only on the straight central run.
    gaps[np.isin(ids, TIPS), 2:4] = np.inf
    # Conservative capsule bound on linearly tapered finger segments.
    u, v = h[PAIRS[:, 0], None], h[ids, None]
    t = np.linspace(0, 1, 17)[None, :, None]
    centers = u + (v - u) * t
    dist = segment_dist(centers[:, :-1, None], centers[:, 1:, None], a, b)
    shaft = dist - radius - (2.20 - 0.22 * t[:, :-1])
    worst = int(ids[gaps.min(axis=1).argmin()])
    return dict(
        other_pad_margin=float(gaps.min()),
        nearest_pad=worst,
        shaft_margin=float(shaft.min()),
        tangent_error=float(contact),
    )


def body_margin(body, route, rad):
    head = body[6]
    a, b = route[:-1], route[1:]
    head_clear = (
        point_dist(
            np.zeros(3), (a - head) / [96, 103, 87], (b - head) / [96, 103, 87]
        ).min()
        - 1
    ) * 87
    ears = min(point_dist(head + [x, -17, 3], a, b).min() - 20 for x in (-94, 94))
    # Right sleeve, collar and the shoulder bounding sphere. The diagnostic uses no full hair mesh.
    sleeve = min(
        segment_dist(body[13], body[14], a, b).min() - 31,
        segment_dist(body[12], body[13], a, b).min() - 37,
    )
    shoulder = point_dist(body[3], a, b).min() - 100
    neck = segment_dist(body[3], head, a, b).min() - 38
    return float(min(head_clear, ears, sleeve, shoulder, neck) - rad)


def plan(data):
    keys = list(data["hand"])
    if [keys[i] for i in TIPS] != ["ThumbTip", "IndexTip"]:
        raise ValueError("Unexpected hand layout")
    h = np.asarray(list(data["hand"].values()))
    body = np.asarray(data["after"])
    head = body[6]
    g = np.asarray(data["goal"])
    axis = unit(h[10] - h[5])
    rad = float(np.linalg.norm(h[10] - h[5]) / 2 - 2.15)
    if rad <= 0 or np.linalg.norm((h[10] + h[5]) / 2 - g) > 0.001:
        raise ValueError("No pinch")
    start = unit(np.cross(axis, [1.0, 0, 0]))
    second = np.cross(axis, start)

    def check(route):
        result = clearance(h, route, rad)
        result["body_margin"] = body_margin(body, route, rad)
        result["pad"] = keys[result["nearest_pad"]]
        return result

    def route(v, length, x, z):
        return np.array(
            [
                head + [-71, 68, 40],
                head + [-107, 29, 74],
                g + length * v,
                g,
                g - length * v,
                head + [-125 + x, -161, 87 + z],
            ]
        )

    initial = check(route(start, 33, 0, 0))
    best = None
    attempts = ok = 0
    for turn in range(-88, 89, 4):
        t = math.radians(turn)
        v = start * math.cos(t) + second * math.sin(t)
        if v[1] < 0.30:
            continue
        for length in (14, 22, 33):
            for x in (-56, -28, 0, 28, 56):
                for z in (-66, -38, 0, 36, 62, 91):
                    points = route(v, length, x, z)
                    report = check(points)
                    attempts += 1
                    if not (
                        report["tangent_error"] < 0.001
                        and report["other_pad_margin"] > 0.5
                        and report["shaft_margin"] > 0.05
                        and report["body_margin"] > 1
                    ):
                        continue
                    ok += 1
                    delta = np.diff(points, axis=0)
                    dirs = delta / np.linalg.norm(delta, axis=1)[:, None]
                    kink = float(
                        np.degrees(
                            np.arccos(np.clip(dot(dirs[:-1], dirs[1:]), -1, 1))
                        ).max()
                    )
                    score = kink + math.hypot(x, z) * 0.23 + abs(turn) * 0.05
                    if best is None or score < best["score"]:
                        best = dict(
                            initial=initial,
                            final=report,
                            angle=turn,
                            tail=[x, z],
                            straight=length,
                            points=points.tolist(),
                            radius=rad,
                            kink=kink,
                            score=score,
                        )
    if not best:
        raise ValueError("No safe strand direction")
    return dict(**best, attempts=attempts, feasible=ok)
