"""Single-plane study. Dimensions in mm, clockwise degrees, screen origin at top left."""

from copy import deepcopy
from math import ceil, cos, floor, radians, sin

SCENE = {
    "schema": "atelier.desk/1",
    "canvas": [1024, 1024],
    "camera": {"tilt": 22, "distance": 900, "focal_px": 1710, "shift_y": 28},
    "desk": {"w": 480, "h": 390},
    "book": {"cx": 178, "cy": 197.5, "w": 292, "h": 227, "angle": 0},
    "bookmark": {
        "cx": 392,
        "cy": 196,
        "w": 44,
        "h": 170,
        "angle": 0,
        "hole": {"x": 22, "y": 14, "r": 5},
    },
    "side": "right",
}


def sample(side="right"):
    if side not in ("left", "right"):
        raise ValueError("Choose left or right")
    data = deepcopy(SCENE)
    if side == "left":
        data["side"] = side
        for key in ("book", "bookmark"):
            data[key]["cx"] = data["desk"]["w"] - data[key]["cx"]
            data[key]["angle"] *= -1
    return data


def local_xy(obj, x, y):
    dx, dy = x - obj["w"] / 2, y - obj["h"] / 2
    theta = radians(obj["angle"])
    return (
        obj["cx"] + dx * cos(theta) - dy * sin(theta),
        obj["cy"] + dx * sin(theta) + dy * cos(theta),
    )


def rect(obj):
    w, h = obj["w"], obj["h"]
    return [local_xy(obj, x, y) for x, y in [(0, 0), (w, 0), (w, h), (0, h)]]


def project(scene, x, y):
    cam = scene["camera"]
    tilt = radians(cam["tilt"])
    dx = x - scene["desk"]["w"] / 2
    dy = y - scene["desk"]["h"] / 2
    z = cam["distance"] - dy * sin(tilt)
    if z <= 0:
        raise ValueError("Point at or behind the camera")
    scale = cam["focal_px"] / z
    w, h = scene["canvas"]
    return w / 2 + scale * dx, h / 2 + cam["shift_y"] + scale * dy * cos(tilt)


def project_many(scene, points):
    return [project(scene, x, y) for x, y in points]


def bounds(points):
    xs, ys = zip(*points)
    return [floor(min(xs)), floor(min(ys)), ceil(max(xs)), ceil(max(ys))]


def object_boxes(scene):
    return {
        k: bounds(project_many(scene, rect(scene[k]))) for k in ("book", "bookmark")
    }
