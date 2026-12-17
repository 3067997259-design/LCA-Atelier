"""Local supersampled prop drawing. Curves are construction for a new
hand-and-book fixture, never landmarks traced on any of the portraits."""

from math import cos, sin, radians
import re

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageColor

from .plates import quant, rgba, feather

FRAME = 1024
SS = 3


def color(value):
    if isinstance(value, str):
        return ImageColor.getcolor(value if value.startswith("#") else "#" + value, "RGBA")
    return tuple(int(x) for x in value)


def path(s):
    if not isinstance(s, str):
        return np.asarray(s, np.float32)
    seq = re.findall(r"[MLQCZ]|-?(?:\d*\.)?\d+", s)
    ret = []
    i = 0
    cmd = "M"
    while i < len(seq):
        if seq[i] in ("M", "L", "Q", "C", "Z"):
            cmd = seq[i]
            i += 1
        if cmd == "Z":
            ret.append(ret[0])
            break
        length = {"M": 2, "L": 2, "Q": 4, "C": 6}[cmd]
        v = np.array(seq[i : i + length], np.float32).reshape((-1, 2))
        i += length
        if cmd in ("M", "L"):
            ret.append(v[0])
            cmd = "L"
            continue
        pts = np.vstack((ret[-1], v))
        n = int(np.clip(np.sum(np.linalg.norm(np.diff(pts, axis=0), axis=1)) / 3, 9, 190))
        t = np.linspace(0, 1, n + 1, dtype=np.float32)[1:, None]
        u = 1 - t
        if cmd == "C":
            ret.extend(u**3 * pts[0] + 3 * u * u * t * pts[1] + 3 * u * t * t * pts[2] + t**3 * pts[3])
        else:
            ret.extend(u**2 * pts[0] + 2 * u * t * pts[1] + t * t * pts[2])
    return np.asarray(ret, np.float32)


def turn(coords, angle, origin, offset=(0, 0)):
    a = radians(angle)
    m = np.array([[cos(a), sin(a)], [-sin(a), cos(a)]], np.float32)
    return (path(coords) - origin) @ m + origin + offset


def oval(x, y, rx, ry=None, angle=0):
    t = np.linspace(0, 2 * np.pi, 96)
    v = np.column_stack((x + rx * np.cos(t), y + (ry or rx) * np.sin(t)))
    return turn(v, angle, (x, y))


class Paper:
    def __init__(self, size=(FRAME, FRAME), supersample=SS):
        self.s = supersample
        self.size = size
        self.im = Image.new("RGBA", tuple(x * self.s for x in size))
        self.pen = ImageDraw.Draw(self.im)

    def coords(self, points):
        return list(map(tuple, np.rint(path(points) * self.s).astype(np.int32).tolist()))

    def line(self, points, hue, width=1.32):
        xy = self.coords(points)
        self.pen.line(xy, fill=color(hue), width=max(1, round(width * self.s)), joint="curve")
        return self

    def shape(self, points, base, outline=None, width=1.38):
        xy = self.coords(points)
        self.pen.polygon(xy, fill=color(base))
        if outline is not None:
            self.pen.line(
                xy + [xy[0]], fill=color(outline), width=max(1, round(width * self.s)), joint="curve"
            )
        return self

    def finish(self):
        out = self.im.resize(self.size, Image.Resampling.LANCZOS)
        self.im.close()
        return out


def overlay(*layers):
    x = layers[0].convert("RGBA")
    for a in layers[1:]:
        x.alpha_composite(a)
    return x


def aplane(img):
    return np.asarray(img.getchannel("A"), np.float32) / 255.0


def shadow(img, dx, dy, blur, amount, tint=(97, 57, 57), clip=None):
    a = cv2.warpAffine(aplane(img), np.float32([[1, 0, dx], [0, 1, dy]]), img.size)
    a = feather(a, blur) * amount
    if clip is not None:
        a *= np.clip(clip, 0, 1)
    return rgba(tint, a * 255)


def graded(image, field, tint=0.0):
    """Field is desired luminance delta, optional cool shadows."""
    a = np.asarray(image)
    k = np.broadcast_to(np.asarray(field, np.float32), a.shape[:2])
    weight = np.asarray([1 + tint, 1.0, 1 - tint], np.float32)
    return rgba(quant(a[:, :, :3] + k[:, :, None] * weight), a[:, :, 3])
