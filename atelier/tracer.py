"""Independent analytic ray intersections for a small still life. No external renderer.
Depth is forward camera distance in mm (not a shading gradient). Supersampling is optional.
"""

from math import ceil
import numpy as np
from .vessel import camera, parts, project3, audit3

DESK, OUTER, RIM, INNER, BOTTOM, TEA, LOOP, BOWL, SHAFT = range(1, 10)
NAMES = (
    "window",
    "table",
    "body",
    "rim",
    "inside",
    "floor",
    "tea",
    "handle",
    "bowl",
    "shaft",
)
INF = 1e9


def norm(v):
    return np.sqrt(np.maximum(1e-30, (v * v).sum(axis=-1)))


def unit(v):
    return v / norm(v)[..., None]


def roots(a, b, c):
    det = b * b - a * c
    h = np.sqrt(np.maximum(0.0, det))
    ok = (det >= 0) & (a > 1e-15)
    inv = 1.0 / np.maximum(1e-20, a)
    return np.where(ok, (-b - h) * inv, INF), np.where(ok, (-b + h) * inv, INF)


def approach(o, d, start, end, radius):
    """Nearest positive intersection with a capsule, including both closed hemispheres."""
    axis = unit(end - start)
    offset = o - start
    length = norm(end - start)
    q = d @ axis
    t = offset @ axis
    v = d - q[:, None] * axis
    w = offset - t * axis if np.ndim(t) == 0 else offset - t[:, None] * axis
    a = (v * v).sum(axis=1)
    b = (w * v).sum(axis=1)
    c = (w * w).sum(axis=-1) - radius * radius
    near, far = roots(a, b, c)

    def onbody(z):
        h = q * z + t
        return (h >= 0) & (h <= length) & (z > 0)

    hit = np.where(onbody(near), near, np.where(onbody(far), far, INF))
    dd = (d * d).sum(axis=1)
    for cap in (start, end):
        oc = o - cap
        k, k2 = roots(
            dd, (d * oc).sum(axis=1), (oc * oc).sum(axis=-1) - radius * radius
        )
        hit = np.minimum(hit, np.where(k > 0, k, np.where(k2 > 0, k2, INF)))
    loc = o + hit[:, None] * d
    nearest = start + np.clip((loc - start) @ axis, 0, length)[:, None] * axis
    return hit, unit(loc - nearest)


def rays(s, rect, n):
    left, top, right, bottom = rect
    origin, basis = camera(s)
    yy, xx = np.mgrid[top:bottom, left:right].astype(float) + 0.5
    x, y = ((arr.ravel() / n - 0.5) * (1024 / s.focal) for arr in (xx, yy))
    return origin, basis[2] + x[:, None] * basis[0] + y[:, None] * basis[1]


def trace(s, rect, n, p=None):
    if p is None:
        p = parts(s)
    o, d = rays(s, rect, n)
    ax, ay, az = d.T
    count = len(d)
    depth = np.full(count, INF)
    ids = np.zeros(count, dtype=np.uint8)
    normals = np.zeros((count, 3))

    def place(t, ok, kind, normal):
        pick = ok & (t > 0) & (t < depth)
        depth[pick] = t[pick]
        ids[pick] = kind
        normals[pick] = normal[pick] if isinstance(normal, np.ndarray) else normal

    cx = p["cx"]
    ox, oy = o[0] - cx, o[1]
    dz = np.where(abs(az) > 1e-10, az, 1e-10)
    up = (0.0, 0.0, 1.0)
    t = -o[2] / dz
    x, y = o[0] + ax * t, o[1] + ay * t
    place(t, (abs(x) <= s.board) & (abs(y) <= s.board), DESK, up)

    def disc(z, r1, r2, code):
        t = (z - o[2]) / dz
        rr = (ox + t * ax) ** 2 + (oy + t * ay) ** 2
        place(t, (rr >= r1 * r1) & (rr <= r2 * r2), code, up)

    top = p["top"]
    ri = p["inside"]
    disc(top, ri, s.radius, RIM)
    disc(p["base"], 0, ri, BOTTOM)
    if s.level > s.floor:
        disc(s.foot + s.level, 0, ri, TEA)
    for r, kind, sign, z0 in [(s.radius, OUTER, 1, s.foot), (ri, INNER, -1, p["base"])]:
        for t in roots(ax * ax + ay * ay, ax * ox + ay * oy, ox * ox + oy * oy - r * r):
            z = o[2] + az * t
            nn = np.stack(
                [sign * (ox + ax * t) / r, sign * (oy + ay * t) / r, t * 0], axis=1
            )
            place(t, (z >= z0) & (z <= top), kind, nn)
    # Screen bounds only accelerate culling; intersections use world coordinates.
    loop = p["loop"]
    pix, z = project3(s, loop, n)
    pad = 1.35 * p["tube"] * s.focal * n / 1024 / (z.min() - p["tube"]) + 2
    x0, y0, x1, y1 = rect
    for j in range(len(loop) - 1):
        a, b = pix[j : j + 2]
        left_bound, r = (
            max(x0, int(min(a[0], b[0]) - pad)),
            min(x1, ceil(max(a[0], b[0]) + pad)),
        )
        v, w = max(y0, int(min(a[1], b[1]) - pad)), min(y1, ceil(max(a[1], b[1]) + pad))
        if left_bound >= r or v >= w:
            continue
        ix = (
            np.arange(v - y0, w - y0)[:, None] * (x1 - x0)
            + np.arange(left_bound - x0, r - x0)
        ).ravel()
        t, nn = approach(o, d[ix], loop[j], loop[j + 1], p["tube"])
        loc = o + t[:, None] * d[ix]
        hit = (t < depth[ix]) & (
            (loc[:, 0] - cx) ** 2 + loc[:, 1] ** 2 >= (s.radius - 0.2) ** 2
        )
        q = ix[hit]
        depth[q] = t[hit]
        ids[q] = LOOP
        normals[q] = nn[hit]
    background = ids.copy()
    z_background = depth.copy()
    # Solid ellipsoid represents the envelope of the immersed bowl. Opaque liquid masks it.
    A = p["axes"] / p["radii"][:, None]
    b = A @ (o - p["bowl"])
    a = d @ A.T
    t, _ = roots((a * a).sum(axis=1), a @ b, b @ b - 1)
    vn = unit((b + a * t[:, None]) @ A)
    place(t, t < INF, BOWL, vn)
    ts, normal = approach(o, d, p["shaft_lo"], p["shaft_hi"], s.shaft)
    place(ts, ts < INF, SHAFT, normal)
    spoon = np.minimum(t, ts)
    return dict(
        id=ids,
        depth=depth,
        normal=normals,
        spoon_z=spoon,
        back_id=background,
        back_z=z_background,
    )


def field(s, size=1024):
    checks = audit3(s)
    if not checks["ok"]:
        raise ValueError(
            "Geometry rejected: "
            + ",".join(k for k, v in checks["checks"].items() if not v)
        )
    if type(size) is not int or not 64 <= size <= 2048:
        raise ValueError("Invalid size")
    p = parts(s)
    maps = {}
    for y in range(0, size, 64):
        end = min(size, y + 64)
        data = trace(s, (0, y, size, end), size, p)
        for key, v in data.items():
            axis = (3,) if v.ndim == 2 else ()
            if key not in maps:
                maps[key] = np.zeros(
                    (size, size, *axis), np.uint8 if v.dtype == np.uint8 else np.float32
                )
            maps[key][y:end] = v.reshape(end - y, size, *axis)
    return maps


def measurements(s, maps):
    ids = maps["id"]
    px = {name: int((ids == j).sum()) for j, name in enumerate(NAMES)}
    isolated = maps["spoon_z"] < INF / 2
    exposed = (ids == BOWL) | (ids == SHAFT)
    mask = isolated & ~exposed
    behind = {name: int((mask & (ids == j)).sum()) for j, name in enumerate(NAMES)}
    should = maps["spoon_z"] < maps["back_z"]
    err = np.abs(maps["spoon_z"] - maps["back_z"])
    bad = int(((should != exposed) & (err > 0.0001)).sum())
    n = maps["normal"][ids > 0]
    maxerr = float(np.max(np.abs(norm(n) - 1)))
    return dict(
        pixels=px,
        isolated_spoon=int(isolated.sum()),
        visible_spoon=int(exposed.sum()),
        hidden_spoon=int(mask.sum()),
        occluders=behind,
        ordering_errors=bad,
        normal_length_error=maxerr,
        geometry=audit3(s),
    )
