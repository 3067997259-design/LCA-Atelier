"""Analytic camera and physical constraints in millimetres. x right, y back, z up.
Opaque tea and a simplified solid elliptical spoon bowl. Images use pixel centres.
"""

from dataclasses import asdict, dataclass, replace
from math import cos, sin, radians, hypot, isfinite, pi
import numpy as np


@dataclass(frozen=True)
class Table:
    side: int = 1
    elevation: float = 33
    azimuth: float = 0
    distance: float = 418
    focal: float = 1740
    focus: float = 59
    radius: float = 41
    wall: float = 4
    height: float = 88
    floor: float = 6
    level: float = 72
    foot: float = 0
    handle: float = 31
    spoon_tip: float = 142
    shift: float = 0
    spoon_yaw: float = 39
    spoon_lift: float = 0
    shaft: float = 2.8
    board: float = 210
    light_side: int = -1

    def json(self):
        return asdict(self)

    @classmethod
    def load(cls, values):
        if type(values) is not dict or values.keys() != asdict(cls()).keys():
            raise ValueError("Unknown or missing scene field")
        result = cls(**values)
        validate(result)
        return result


def validate(s):
    for k, v in asdict(s).items():
        if (
            type(v) not in (int, float)
            or not isfinite(v)
            or abs(v) > 1000
            and k != "focal"
        ):
            raise ValueError("Not a finite scene parameter")
    if s.side not in (-1, 1) or s.light_side not in (-1, 1):
        raise ValueError("Invalid side")
    for key, lo, hi in (
        ("elevation", 18, 76),
        ("azimuth", -70, 70),
        ("distance", 280, 800),
        ("focal", 800, 2700),
        ("focus", 30, 110),
        ("radius", 32, 56),
        ("wall", 1.8, 9),
        ("height", 72, 105),
        ("floor", 3, 10),
        ("level", 0, 124),
        ("foot", -14, 15),
        ("handle", 8, 53),
        ("spoon_tip", 84, 172),
        ("shift", -130, 130),
        ("spoon_yaw", -85, 85),
        ("spoon_lift", -12, 50),
        ("shaft", 1, 6),
        ("board", 40, 400),
    ):
        if not lo <= getattr(s, key) <= hi:
            raise ValueError("Parameter out of domain " + key)


def pair(side=1):
    if side not in (-1, 1):
        raise ValueError("Unknown side")
    return Table(side=side, light_side=-side)


def camera(s):
    a, b = radians(s.elevation), radians(s.azimuth)
    f = np.array([sin(b) * cos(a), cos(b) * cos(a), -sin(a)])
    x = np.array([cos(b), -sin(b), 0.0])
    y = np.cross(f, x)
    o = np.array([0.0, 0.0, s.focus]) - s.distance * f
    return o, np.stack([x, y, f])


def project3(s, points, size=1024):
    o, axes = camera(s)
    xyz = (np.asarray(points) - o) @ axes.T
    if np.any(xyz[..., 2] <= 0):
        raise ValueError("Behind camera")
    return size * (0.5 + xyz[..., :2] * (s.focal / 1024) / xyz[..., 2:]), xyz[..., 2]


def unproject3(s, p, depth, size=1024):
    o, axes = camera(s)
    screen = (np.asarray(p) / size - 0.5) * (1024 / s.focal)
    unit = np.concatenate([screen, np.ones_like(screen[..., :1])], axis=-1)
    return o + np.asarray(depth)[..., None] * (unit @ axes)


def parts(s):
    validate(s)
    cx = s.shift - 12 * s.side
    top = s.foot + s.height
    inside = s.radius - s.wall
    # The tilted round shaft touches the inner rim at its outward generator.
    # Its centreline crosses q=-13 at the floor. Solve for dq/dz.
    base = s.foot + s.floor
    lo, hi = 0.0, 2.0
    for _ in range(50):
        m = (lo + hi) / 2
        if -13 + (s.height - s.floor) * m + s.shaft * hypot(1, m) > inside:
            hi = m
        else:
            lo = m
    m = (lo + hi) / 2
    u = np.array([-s.side * cos(radians(s.spoon_yaw)), sin(radians(s.spoon_yaw)), 0.0])
    vertical = np.array([0.0, 0.0, 1.0])
    axis = (m * u + vertical) / hypot(1, m)
    cross = np.cross(vertical, u)
    thin = np.cross(axis, cross)
    # The solid envelope of the bowl is tangent to the bottom, not below it.
    axes = np.stack([axis, cross, thin])
    radii = np.array([19.0, 10.0, 3.3])
    down = np.linalg.norm(axes[:, 2] * radii)

    def spoon(z):
        return np.array([cx, 0, z + s.spoon_lift]) + u * (-13 + (z - base) * m)

    bowl = spoon(base + down)
    shaft_lo = spoon(base + down + 12 * axis[2])
    shaft_hi = spoon(s.foot + s.spoon_tip)
    t = np.linspace(0, pi, 25)
    loop = np.column_stack(
        [
            cx + s.side * (s.radius - 1 + s.handle * np.sin(t)),
            np.zeros_like(t),
            s.foot + s.height * (0.525 + 0.28 * np.cos(t)),
        ]
    )
    return dict(
        cx=cx,
        top=top,
        base=base,
        inside=inside,
        slope=m,
        across=u,
        bowl=bowl,
        axes=axes,
        radii=radii,
        shaft_lo=shaft_lo,
        shaft_hi=shaft_hi,
        loop=loop,
        tube=5.6,
        contact=np.array([cx, 0.0, top]) + u * inside,
        bowl_floor=bowl[2] - down,
    )


def audit3(s):
    p = parts(s)
    centre = np.array([p["cx"], 0, 0])
    top = p["top"]
    theta = np.linspace(0, 2 * pi, 129)
    rim = np.column_stack(
        [p["cx"] + s.radius * np.cos(theta), s.radius * np.sin(theta), theta * 0 + top]
    )
    # Independent support function bounds for the submerged bowl.
    horizontal = np.stack([np.cos(theta), np.sin(theta), theta * 0], axis=1)
    extent = (
        horizontal @ (p["bowl"] - centre)
        + np.linalg.norm((horizontal @ p["axes"].T) * p["radii"], axis=1)
    ).max()
    lo, hi = p["shaft_lo"], p["shaft_hi"]
    rim_point = lo + (hi - lo) * ((top - lo[2]) / (hi[2] - lo[2]))
    gap = (
        p["inside"]
        - np.linalg.norm((rim_point - centre)[:2])
        - s.shaft * np.linalg.norm(hi - lo) / (hi[2] - lo[2])
    )
    points = np.concatenate([rim, rim - [0, 0, s.height], p["loop"], [lo, hi]])
    pix, z = project3(s, points)
    pad = (
        np.r_[
            np.zeros(len(rim) * 2),
            np.full(len(p["loop"]), p["tube"]),
            [s.shaft, s.shaft],
        ]
        * s.focal
        / (z - p["tube"])
        * 1.25
    )
    bounds = np.r_[(pix - pad[:, None]).min(axis=0), (pix + pad[:, None]).max(axis=0)]
    conditions = dict(
        table=abs(s.foot) < 1e-6 and abs(p["cx"]) + s.radius <= s.board,
        wall=s.wall >= 2 and s.floor >= 4,
        fill=(s.level == 0 or s.floor + 3 <= s.level <= s.height - 4),
        bottom=abs(p["bowl_floor"] - p["base"]) < 0.05,
        bowl_inside=extent < p["inside"] - 0.5,
        rim_clear=gap >= -0.02,
        rest=abs(gap) < 0.05 and lo[2] < top < hi[2] - s.shaft,
        loop=s.handle > 2 * p["tube"] + 4
        and (p["loop"][[0, -1], 2] > s.foot + p["tube"]).all(),
        handle_clears_desk=p["loop"][:, 2].min() > p["tube"],
        framed=bounds[:2].min() > 4 and bounds[2:].max() < 1020,
        opaque_bowl=s.level == 0
        or 2 * p["bowl"][2] - p["bowl_floor"] < s.level + s.foot,
    )
    conditions = {k: bool(v) for k, v in conditions.items()}
    return dict(
        ok=all(conditions.values()),
        checks=conditions,
        aperture_gap_mm=float(gap),
        bowl_gap_mm=float(p["bowl_floor"] - p["base"]),
        bowl_radial_clearance_mm=float(p["inside"] - extent),
        bounds_px=bounds.tolist(),
        contact=p["contact"].tolist(),
        spoon_tip=hi.tolist(),
        notes="Analytic opaque surfaces. Static contact, not a dynamic stability or fluid solver.",
    )


def propose3(s):
    a = audit3(s)
    if a["ok"]:
        return s
    adjusted = replace(
        s,
        foot=0,
        spoon_lift=0,
        level=min(s.height - 6, max(50, s.level)) if s.level else 0,
        handle=max(21, s.handle),
        spoon_tip=max(s.height + 17, s.spoon_tip),
    )
    for _ in range(14):
        if audit3(adjusted)["ok"]:
            return adjusted
        if adjusted.focal < 910:
            return None
        adjusted = replace(adjusted, focal=adjusted.focal * 0.90)
    return None
