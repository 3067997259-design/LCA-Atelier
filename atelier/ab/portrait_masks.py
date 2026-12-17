"""Editable windows on each corrected head. No change of registration during acting.

These are development protections on new, explicitly corrected drawings.
They are not the earlier formal masks, and they do not prove that a hair
detector found every strand.
"""

from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

from .session import check
from .gaze_fit import X0, Y0, base_axes, extract, gray, blur
from .gaze_move import remap, project
from .fold import fold, strand_paths
from .edge_lock import pos
from .tender import native_brows, ease_cheek
from .plates import rgba, rgb, grow, changes


@dataclass
class Masks:
    eye: np.ndarray
    lip: np.ndarray
    brow: np.ndarray
    cheek: np.ndarray
    hair: np.ndarray
    chin: np.ndarray
    pin: np.ndarray

    def scope(self, name):
        if name.startswith("lip "):
            return self.lip
        if name == "release brow":
            return self.brow
        if name == "soft cheek":
            return self.cheek
        return self.eye

    def areas(self):
        return {k: int(v.sum()) for k, v in vars(self).items()}


def glass(im, s, fit, parts, props):
    """Map the actual silhouette and high-confidence foreground lines once."""
    mx, my = props["mx"], props["my"]
    y, x = np.mgrid[: im.height, : im.width].astype(np.float32)
    mid = s["mid"][0]
    d = s["distance"]
    u = np.abs((x - mid) / d)
    v = (y - s["mid"][1]) / d
    hair = np.zeros(x.shape, bool)
    panel = np.zeros_like(hair)
    cheek = np.zeros_like(hair)
    brow = np.zeros_like(hair)
    markers = []
    for i, e in enumerate(fit):
        cx, cy, side, scale = base_axes(s, i)
        xx = (mx - cx) * side / scale + X0
        yy = (my - cy) / scale + Y0
        q = parts["bounds"]["eyes"][i]["edge"]
        check(q["present"], "Uncertain side hair")
        corner = pos(q, np.clip(yy, 54.0, 189.0))
        room = corner - xx
        # Look for fringe crossings from the clean separation, at the
        # same coordinates as the fitted cold fold.
        paper = extract(parts["blank"], s, i)
        info, _, _ = fold(paper, e)
        path = strand_paths(paper, info)
        keep = cv2.remap(path, xx, yy, cv2.INTER_LINEAR)
        darkness = cv2.remap(gray(paper), xx, yy, cv2.INTER_LINEAR, borderValue=255.0)
        over = (keep > 0.49) & (darkness < 194.0) & (yy < 93.0)
        sideband = (x - mid) * side > 0.054 * d
        side_hair = (room < 1.58) & (yy < 230.0) & (yy > -53.0) & (room > -0.29 * d)
        hair |= sideband & (over | side_hair)
        # Pack only the recorded face neighbourhood. Permit the new lid
        # to meet the exact corner but never travel into a neighbouring lock.
        allowed = sideband & (room > 1.17) & (u < 0.945)
        panel |= allowed & (yy > 38.0) & (yy < 215.0)
        cheek |= allowed & (yy > 157.0) & (yy < 229.0) & (room > 5.0) & (u > 0.185)
        brow |= allowed & (yy > -53.0) & (yy < 70.0) & (room > 6.0) & (u > 0.127)
        markers.append(dict(hair=int(over.sum()), outer_boundary=int((sideband & side_hair).sum())))
    # The entire neck and observed chin turn are protected. Front fringe
    # strokes that are strongly vertical also stay still during brow edits.
    j = props["jaw"]
    edge = np.interp(mx, j["x"], j["y"]).astype(np.float32)
    lo = abs(mx - j["peak_x"]) < 0.41 * d
    chin = ((my >= edge - 0.109 * d) & lo) | (my >= j["peak_y"] + 0.026 * d)
    pin = props["pin"]
    grey = gray(rgb(props["im"]))
    dx = blur(abs(cv2.Sobel(grey, cv2.CV_32F, 1, 0)), 1.0)
    dy = blur(abs(cv2.Sobel(grey, cv2.CV_32F, 0, 1)), 1.0)
    strong = (dx > 1.4 * dy + 13.0) & (v < -0.086)
    hair |= grow(strong, 1) & (brow | panel)
    guard = pin | hair | chin
    lip = props["lip"]
    mouth = (abs(x - lip["cx"]) < 0.223 * d) & (abs(y - lip["cy"]) < 0.121 * d)
    zones = Masks(
        panel & ~guard & ~mouth,
        mouth & ~guard,
        brow & ~guard & ~mouth,
        cheek & ~guard & ~mouth,
        hair,
        chin,
        pin,
    )
    check(not (zones.eye & zones.lip).any(), "Mouth belongs to eye")
    return zones, markers


def through(layer, mask):
    a = np.array(layer.convert("RGBA"))
    a[~mask] = 0
    return Image.fromarray(a)


def image_change(before, after, mask=None):
    active = changes(before, after)
    if mask is not None:
        active &= mask
    a = np.array(after.convert("RGBA"))
    a[~active] = 0
    return Image.fromarray(a)


def mapped_stroke(src, props):
    """Transfer premultiplied colour, keeping contact lines clean."""
    mx, my = props["mx"], props["my"]
    a = np.asarray(src, dtype=np.float32)
    mask = a[:, :, 3] / 255.0
    target = remap(a[:, :, :3] * mask[..., None], mx, my)
    alpha = remap(mask, mx, my)
    return rgba(target / np.maximum(alpha[..., None], 1e-6), np.clip(alpha, 0, 1) * 255.0)


def extra(im, s, fit, parts, props):
    arch, tops = native_brows(im, s, fit, 0.86)
    _, warm, data = project(parts["blank"], s, fit, ease_cheek, 0.89)
    return mapped_stroke(arch, props), mapped_stroke(warm, props), dict(brows=tops, cheeks=data)
