"""A deliberately underdetermined two-eye measurement, not a head reconstruction."""

import math
import numpy as np
from .gaze import COLOR

# Manually chosen visible extent of each upper lash in the full color reference.
# The blend into the fringe is uncertain. These are drawing marks, not anatomical canthi.
MARKS = [[561, 867], [675, 815], [735, 681], [951, 641]]


def study(marks=MARKS, angles=(20, 30, 40)):
    points = np.asarray(marks, float)
    if points.shape != (4, 2) or not np.isfinite(points).all():
        raise ValueError("Four visible endpoints required")
    a, b, c, d = points
    v = (c + d - a - b) / 2
    dist = float(np.linalg.norm(v))
    if dist < 1:
        raise ValueError("No baseline")
    far, near = [float(np.dot(q, v / dist)) for q in (b - a, d - c)]
    if not 0 < far <= near < dist:
        raise ValueError("Invalid eye order")
    rows = []
    for deg in angles:
        if not 1 <= deg <= 60:
            raise ValueError("Outside experiment")
        yaw = math.radians(deg)
        curve = math.atan((near - far) / (near + far) / math.tan(yaw))
        space = dist / math.cos(yaw)
        width = (far + near) / 2 / math.cos(yaw) / math.cos(curve)
        if width >= space or curve + yaw >= math.pi / 2:
            raise ValueError("Overlapping or invisible openings")
        reproj = [
            space * math.cos(yaw),
            width * math.cos(yaw + curve),
            width * math.cos(yaw - curve),
        ]
        rows.append(
            dict(
                yaw=deg,
                splay=math.degrees(curve),
                spacing=space,
                width=width,
                gap=space - width,
                error=max(
                    abs(x - y) for x, y in zip(reproj, [dist, far, near], strict=True)
                ),
            )
        )
    return dict(
        marks=(points - COLOR[:2]).tolist(),
        observed=[dist, far, near],
        roll=math.degrees(math.atan2(v[1], v[0])),
        rows=rows,
        units="color-reference pixels, fixed weak-perspective scale",
        limits="Manually chosen upper lash extents. A 1D yaw-only sensitivity example. No pitch, lens or occlusions. Never use as a character measurement.",
    )
