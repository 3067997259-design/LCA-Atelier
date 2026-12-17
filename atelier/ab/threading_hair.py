"""Continue hair texture where a small coloured branch was lifted."""

import cv2
import numpy as np

from .plates import grow, quant, rgba
from .motion import smooth
from PIL import Image


def tangents(a, invalid):
    # Local orientation of dominant ink edges in the surrounding hair.
    g = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY).astype(np.float32)
    sm = cv2.GaussianBlur(g, (0, 0), 1.1)
    dx = cv2.Sobel(sm, cv2.CV_32F, 1, 0)
    dy = cv2.Sobel(sm, cv2.CV_32F, 0, 1)
    use = ~grow(invalid, 3)
    xx = np.minimum(dx**2, 3750) * use
    yy = np.minimum(dy**2, 3750) * use
    xy = np.clip(dx * dy, -3750, 3750) * use

    def integral(b):
        return cv2.GaussianBlur(b, (0, 0), 18.0, borderType=cv2.BORDER_CONSTANT)

    theta = 0.5 * np.arctan2(-2.0 * integral(xy), integral(xx - yy))
    return np.clip(theta, -1.0, 1.0)


def extension(frame, hole):
    r, c = np.where(hole)
    box = np.s_[r.min() - 35 : r.max() + 36, c.min() - 35 : c.max() + 36]
    here = hole[box]
    tex = frame[box]
    h, w = here.shape
    y, x = np.nonzero(here)
    tangent = tangents(tex, here)[y, x]
    # Link samples in opposing directions across the gap. Candidate lines
    # should agree at their two ends and follow the local stroke tangent.
    shifts = np.deg2rad(np.array([-28.0, -15.0, -7.0, -3.0, 0.0, 3.0, 7.0, 15.0, 28.0], np.float32))
    angular = tangent[:, None] + shifts[None, :]
    step = np.arange(1, 98, dtype=np.float32)[None, None, :]

    def look(sign):
        vx = sign * np.sin(angular)[:, :, None]
        vy = sign * np.cos(angular)[:, :, None]
        rawx = x[:, None, None] + vx * step
        rawy = y[:, None, None] + vy * step
        X = np.rint(rawx).astype(int).clip(0, w - 1)
        Y = np.rint(rawy).astype(int).clip(0, h - 1)
        first = np.argmax(~here[Y, X], axis=2) + 1
        length = (first + 0.82).astype(np.float32)
        locx = np.float32(x[:, None] + vx[:, :, 0] * length)
        locy = np.float32(y[:, None] + vy[:, :, 0] * length)
        value = cv2.remap(tex, locx, locy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        return value.astype(np.float32), length

    upper, sd = look(-1)
    lower, nd = look(+1)
    total = np.maximum(sd + nd, 1.0)
    value = (upper * nd[:, :, None] + lower * sd[:, :, None]) / total[:, :, None]
    diff = np.abs(upper - lower).mean(axis=2)
    # If both sides carry a thin outline in an otherwise bright field,
    # prefer that continuation. Unsupported dark smudges get no advantage.
    stroke = np.clip((204.0 - np.maximum(upper, lower).mean(axis=2)) / 95.0, 0.0, 1.0)
    energy = np.minimum(diff, 91.0) / 19.0 + 0.056 * total + (shifts[None, :] / 0.203) ** 2 - 1.74 * stroke
    blend = np.exp(-energy + energy.min(axis=1, keepdims=True))
    blend = blend / np.maximum(1e-6, blend.sum(axis=1, keepdims=True))
    out = frame.copy()
    out[box][y, x] = quant((value * blend[:, :, None]).sum(axis=1))
    return out


def repair(a, mask, axis, d):
    y, x = np.mgrid[: a.shape[0], : a.shape[1]].astype(np.float32)
    m, n = axis["center"]
    phi = np.deg2rad(axis["orientation"])
    tang = (x - m) * np.cos(phi) + (y - n) * np.sin(phi)
    orth = (y - n) * np.cos(phi) - (x - m) * np.sin(phi)
    r = axis["half_width"]
    length = axis["length"]
    tip = np.maximum(0.0, abs(tang) - length * 0.5 + 0.35 * r)
    perp = np.hypot(orth, tip)
    branch = mask & (perp > r + 1.0)
    # A single outlying pigment flake near a rounded tip should not
    # authorize painting the other end of the fastener.
    _, labels, boxes, _ = cv2.connectedComponentsWithStats(branch.astype(np.uint8))
    branch = labels == (1 + np.argmax(boxes[1:, 4]))
    allowed = grow(branch, max(4, 0.029 * d))
    hole = grow(mask, round(0.037 * d))
    texture = extension(a, hole)
    # Find the existing material at each normal offset from the main axis.
    # Use a robust median of the visible part to carry its rim through a
    # crossbar. Keep unrelated pixels intact.
    healthy = (abs(tang) < length * 0.41) & (abs(orth) < r + 5) & ~grow(branch, 3)
    bins = np.arange(0.0, r + 6, 0.25)
    pigment = []
    for offset in bins:
        sample = healthy & (np.abs(np.abs(orth) - offset) < 0.47)
        if sample.sum() >= 2:
            pigment.append(np.percentile(a[sample], 25 if offset > r - 0.25 else 50, axis=0))
        else:
            pigment.append(pigment[-1] if pigment else np.median(a[mask], axis=0))
    pigment = np.asarray(pigment, np.float32)
    strip = np.stack([np.interp(perp, bins, pigment[:, i]) for i in range(3)], axis=2)
    # Estimate the dark rim directly from the radial colour profile.
    value = pigment.mean(axis=1)
    possible = (bins > r - 0.82) & (bins < r + 3.8)
    rim = bins[possible][np.argmin(value[possible])]
    dark = healthy & (np.abs(np.abs(orth) - rim) < 1.4)
    ink = np.percentile(a[dark], 8, axis=0)
    contour = smooth((1.04 - np.abs(perp - rim)) / 0.88)
    strip = strip + (ink - strip) * contour[:, :, None] * 0.68
    soft = 1.0 - smooth((perp - rim - 0.20) / 1.08)
    combined = texture + (strip - texture) * soft[:, :, None]
    alpha = smooth((perp - r + 1.84) / 1.26) * allowed
    patch = rgba(quant(combined), quant(255 * alpha))
    after = Image.alpha_composite(Image.fromarray(a).convert("RGBA"), patch)
    return after, patch, allowed
