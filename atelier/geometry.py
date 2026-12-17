"""Independent constraints for one illustrated open book and one punched bookmark.

All distances refer to the common desk plane. A model's output must be judged separately.
"""

from math import cos, hypot, isfinite, radians, sin, dist
from copy import deepcopy

from .stage import SCENE, bounds, local_xy, project_many, rect, sample

LIMITS = {
    "gap_mm": 8,
    "adjacency_fraction": 0.50,
    "axis_tolerance_deg": 12,
    "min_hole_margin_mm": 2,
    "hole_top_fraction": 0.18,
    "max_hole_width_ratio": 0.36,
    "length_ratio": [0.43, 0.92],
    "slenderness": [2.8, 6.8],
    "book_aspect": [1.05, 1.85],
    "min_hole_px": 5,
    "min_framing_px": 4,
    "max_projection_error_px": 2,
}

LABELS = {
    "support": "完全落在桌面",
    "overlap": "书签与书分离",
    "gap": "保留桌面间隙",
    "side": "侧别与并排关系",
    "scale": "书与纸片比例",
    "axis": "书脊方向",
    "hole": "单孔位置与边距",
    "framing": "边界与可见性",
    "perspective": "共享相机投影",
}


# These are study limits for a specific drawing brief, not universal laws.
def validate(s):
    def same_shape(a, b):
        if type(b) is dict:
            if type(a) is not dict or set(a) != set(b):
                raise ValueError("Incomplete or unknown scene keys")
            for k, val in b.items():
                same_shape(a[k], val)
        elif type(b) in (int, float):
            if (
                type(a) not in (int, float)
                or not -10000 <= a <= 10000
                or not isfinite(a)
            ):
                raise ValueError("Expected a bounded finite scalar")
        elif type(b) is list:
            if (
                type(a) is not list
                or len(a) != len(b)
                or not all(type(i) is int for i in a)
            ):
                raise ValueError("Invalid resolution")
        elif type(a) is not str:
            raise ValueError("Expected string")

    same_shape(s, SCENE)
    if s["schema"] != SCENE["schema"] or s["side"] not in {"left", "right"}:
        raise ValueError("Unsupported drawing schema or side")
    if any(i < 512 or i > 1536 or i % 16 for i in s["canvas"]):
        raise ValueError("Canvas must be 512..1536, in steps of 16")
    for k in ("desk", "book", "bookmark"):
        if any(not 1 <= s[k][d] <= 1000 for d in ("w", "h")):
            raise ValueError("Invalid physical dimensions")
    for k in ("book", "bookmark"):
        obj = s[k]
        if abs(obj["angle"]) > 180 or abs(obj["cx"]) > 1200 or abs(obj["cy"]) > 1200:
            raise ValueError("Invalid object placement")
    cam = s["camera"]
    if not (
        0 <= cam["tilt"] <= 65
        and 520 <= cam["distance"] <= 3000
        and 200 <= cam["focal_px"] <= 4000
        and abs(cam["shift_y"]) <= 500
    ):
        raise ValueError("Camera outside study bounds")
    if not 0 < s["bookmark"]["hole"]["r"] <= 100:
        raise ValueError("Hole must have positive radius")
    return s


def unproject(s, u, v):
    """Map screen pixels to desk mm. The horizon has no finite inverse."""
    c = s["camera"]
    a = radians(c["tilt"])
    du = u - s["canvas"][0] / 2
    dv = v - s["canvas"][1] / 2 - c["shift_y"]
    denom = c["focal_px"] * cos(a) + dv * sin(a)
    if denom <= 1e-7:
        raise ValueError("Point on or above horizon")
    dy = dv * c["distance"] / denom
    return (
        du * (c["distance"] - dy * sin(a)) / c["focal_px"] + s["desk"]["w"] / 2,
        dy + s["desk"]["h"] / 2,
    )


def hole_ring(obj, n=96):
    p = obj["hole"]
    return [
        local_xy(
            obj,
            p["x"] + p["r"] * cos(radians(i * 360 / n)),
            p["y"] + p["r"] * sin(radians(i * 360 / n)),
        )
        for i in range(n)
    ]


def edges(poly):
    return zip(poly, poly[1:] + poly[:1])


def area(p):
    return 0.5 * abs(sum(x * v - y * u for (x, y), (u, v) in edges(p)))


def cross(a, b, p):
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def clip(p, container):
    """Sutherland-Hodgman against a convex, positive-signed-area polygon."""
    for a, b in edges(container):
        q = []
        for i, j in edges(p):
            ci, cj = cross(a, b, i), cross(a, b, j)
            if ci >= 0:
                q.append(i)
            if (ci < 0) != (cj < 0):
                t = ci / (ci - cj)
                q.append(tuple(i[k] + t * (j[k] - i[k]) for k in (0, 1)))
        p = q
    return p


def point_to_edge(p, a, b):
    x, y = b[0] - a[0], b[1] - a[1]
    t = max(0, min(1, ((p[0] - a[0]) * x + (p[1] - a[1]) * y) / (x * x + y * y)))
    return hypot(p[0] - a[0] - t * x, p[1] - a[1] - t * y)


def separation(p, q):
    if area(clip(p, q)) > 1e-7:
        return 0
    return min(
        point_to_edge(v, a, b)
        for u, w in ((p, q), (q, p))
        for v in u
        for a, b in edges(w)
    )


def projected(s):
    validate(s)
    desk = s["desk"]
    polygons = {
        "desk": [(0, 0), (desk["w"], 0), (desk["w"], desk["h"]), (0, desk["h"])],
        "book": rect(s["book"]),
        "bookmark": rect(s["bookmark"]),
        "hole": hole_ring(s["bookmark"]),
    }
    return {k: project_many(s, p) for k, p in polygons.items()}


def audit(s, observed=None):
    """Optional external screen vertices are in TL,TR,BR,BL order, relative to the object."""
    pp = projected(s)
    b, m = s["book"], s["bookmark"]
    desk = [
        (0, 0),
        (s["desk"]["w"], 0),
        (s["desk"]["w"], s["desk"]["h"]),
        (0, s["desk"]["h"]),
    ]
    bp, mp = rect(b), rect(m)
    coverage = [min(1, area(clip(p, desk)) / area(p)) for p in (bp, mp)]
    common = area(clip(bp, mp))
    gap = separation(bp, mp)
    # Side, clearance and alignment are evaluated in the reader's book coordinate frame.
    a = radians(b["angle"])

    def axes(p):
        dx, dy = p[0] - b["cx"], p[1] - b["cy"]
        return dx * cos(a) + dy * sin(a), dy * cos(a) - dx * sin(a)

    xs, ys = zip(*(axes(p) for p in mp))
    fraction = max(0, min(max(ys), b["h"] / 2) - max(min(ys), -b["h"] / 2)) / (
        max(ys) - min(ys)
    )
    clearance = (min(xs) if s["side"] == "right" else -max(xs)) - b["w"] / 2
    book_angle = abs(b["angle"])
    angle = abs((m["angle"] - b["angle"] + 180) % 360 - 180)
    hole = m["hole"]
    margin = (
        min(hole["x"], hole["y"], m["w"] - hole["x"], m["h"] - hole["y"]) - hole["r"]
    )
    ratio = m["h"] / b["h"]
    slim = m["h"] / m["w"]
    ar = b["w"] / b["h"]
    minimum = min(
        min(x, y, s["canvas"][0] - x, s["canvas"][1] - y)
        for k in ("book", "bookmark")
        for x, y in pp[k]
    )
    hx, hy = zip(*pp["hole"])
    diameter = min(max(hx) - min(hx), max(hy) - min(hy))
    limits = LIMITS

    def between(value, name):
        return limits[name][0] <= value <= limits[name][1]

    errors = {}
    if observed is not None:
        if not isinstance(observed, dict) or set(observed) != {"book", "bookmark"}:
            raise ValueError("Missing corner sets")
        for k, pts in observed.items():
            if (
                not isinstance(pts, (list, tuple))
                or len(pts) != 4
                or any(
                    not isinstance(p, (list, tuple))
                    or len(p) != 2
                    or not all(type(v) in (int, float) and abs(v) <= 100000 for v in p)
                    for p in pts
                )
            ):
                raise ValueError("Invalid corners")
            errors[k] = max(dist(p, ref) for p, ref in zip(pts, pp[k]))
    # Independent ray inversion also catches swapped axes and incorrect origins.
    residual = max(
        dist(unproject(s, *p), orig)
        for k, q in [("book", bp), ("bookmark", mp)]
        for p, orig in zip(pp[k], q)
    )
    checks = dict(
        support=min(coverage) >= 1 - 1e-7,
        overlap=common < 1e-7,
        gap=gap >= limits["gap_mm"] - 1e-7,
        side=clearance >= -1e-7 and fraction >= limits["adjacency_fraction"],
        scale=between(ratio, "length_ratio")
        and between(slim, "slenderness")
        and between(ar, "book_aspect"),
        axis=book_angle <= 30 and angle <= limits["axis_tolerance_deg"],
        hole=margin >= limits["min_hole_margin_mm"]
        and hole["y"] <= m["h"] * limits["hole_top_fraction"]
        and 2 * hole["r"] <= m["w"] * limits["max_hole_width_ratio"],
        framing=minimum >= limits["min_framing_px"]
        and diameter >= limits["min_hole_px"],
        perspective=residual < 1e-6
        and max(errors.values(), default=0) <= limits["max_projection_error_px"],
    )
    metrics = dict(
        book_support=coverage[0],
        bookmark_support=coverage[1],
        overlap_mm2=common,
        gap_mm=gap,
        side_clearance_mm=clearance,
        adjacency=fraction,
        angle_delta_deg=angle,
        bookmark_to_page=ratio,
        slenderness=slim,
        book_aspect=ar,
        hole_margin_mm=margin,
        hole_min_span_px=diameter,
        frame_margin_px=minimum,
        ray_error_mm=residual,
        max_vertex_error_px=max(errors.values(), default=0)
        if observed is not None
        else None,
    )
    return dict(
        ok=all(checks.values()),
        scope="desk-plane drawing only",
        checks=checks,
        violations=[k for k, v in checks.items() if not v],
        metrics={k: None if v is None else round(v, 6) for k, v in metrics.items()},
        canvas_boxes={k: bounds(pp[k]) for k in ("book", "bookmark")},
    )


def propose_move(s):
    """Find a nearby legal bookmark centre without editing design or camera."""
    current = audit(s)
    if current["ok"]:
        return deepcopy(s)
    if any(
        k in current["violations"] for k in ("scale", "axis", "hole", "perspective")
    ):
        return None
    m = s["bookmark"]
    candidates = [
        (x, y)
        for x in range(0, int(s["desk"]["w"]) + 1, 5)
        for y in range(0, int(s["desk"]["h"]) + 1, 5)
    ]
    candidates.sort(key=lambda p: dist(p, (m["cx"], m["cy"])))
    trial = deepcopy(s)
    # Quick rejection using the desk, side and long edge before running full geometry.
    a = radians(s["book"]["angle"])
    for x, y in candidates:
        lateral = (x - s["book"]["cx"]) * cos(a) + (y - s["book"]["cy"]) * sin(a)
        if (1 if s["side"] == "right" else -1) * lateral < s["book"]["w"] / 2 + m[
            "w"
        ] * 0.45:
            continue
        if x < m["w"] * 0.45 or y < m["h"] * 0.30:
            continue
        trial["bookmark"].update(cx=x, cy=y)
        if audit(trial)["ok"]:
            return trial
    return None


def fixtures():
    """Reproducible controls and independent interventions with expected primary flags."""
    for side in ("right", "left"):
        yield "base-" + side, sample(side), None, None
    for i, angle in enumerate((-7, 4, 10)):
        s = sample()
        s["book"]["angle"] = angle
        s["bookmark"]["angle"] = angle
        s["camera"]["tilt"] = i * 15
        yield f"rotate-{angle}", s, None, None
    for name, object_name, patch, flag in [
        ("over-book", "bookmark", dict(cx=270), "overlap"),
        ("desk-edge", "bookmark", dict(cx=465), "support"),
        ("no-gap", "bookmark", dict(cx=348), "gap"),
        ("wrong-side", "scene", dict(side="left"), "side"),
        ("too-wide", "bookmark", dict(w=80), "scale"),
        ("too-long", "bookmark", dict(h=225), "scale"),
        ("wrong-angle", "bookmark", dict(angle=31), "axis"),
        ("upside-down", "bookmark", dict(angle=180), "axis"),
        ("exits-paper", "hole", dict(x=2), "hole"),
        ("middle-punch", "hole", dict(y=85), "hole"),
        ("tiny-hole", "hole", dict(r=0.5), "framing"),
        ("crop", "camera", dict(focal_px=2800), "framing"),
    ]:
        s = sample()
        obj = (
            s
            if object_name == "scene"
            else s["bookmark"]["hole"]
            if object_name == "hole"
            else s[object_name]
        )
        obj.update(patch)
        yield name, s, None, flag
    s = sample()
    corners = {k: v for k, v in projected(s).items() if k in ("book", "bookmark")}
    a, b = corners["bookmark"][2]
    corners["bookmark"][2] = (a - 24, b + 6)
    yield "warped-corner", s, corners, "perspective"
    s = sample()
    s["bookmark"].update(cx=180, cy=380, angle=45)
    s["bookmark"]["hole"]["r"] = 19
    yield "compound", s, None, "overlap"


def check_fixtures():
    rows = []
    for name, scene, external, expected in fixtures():
        report = audit(scene, external)
        correct = report["ok"] if expected is None else expected in report["violations"]
        rows.append(
            dict(
                name=name,
                expected=expected,
                violations=report["violations"],
                correct=correct,
                scene=scene,
                external=external,
            )
        )
    return dict(total=len(rows), correct=sum(a["correct"] for a in rows), items=rows)
