"""Reusable full-colour outputs. All alpha operations refer to the original pixel grid."""

import hashlib
import time

import cv2
import numpy as np
from PIL import Image

from ..canvas import Layer, read_ora, render, write_ora
from .session import WORK, check, save, seal, digest, utc

cv2.setNumThreads(1)


def rgb(a):
    return np.array(a.convert("RGB")) if isinstance(a, Image.Image) else np.asarray(a)[:, :, :3]


def gray(a):
    return np.array(a.convert("L")) if isinstance(a, Image.Image) else np.asarray(a)


def quant(data):
    return np.rint(data).clip(0, 255).astype(np.uint8)


def rgba(color, alpha):
    a = quant(alpha)
    if np.asarray(color).ndim == 1:
        im = Image.new("RGB", a.shape[::-1], tuple(color))
    else:
        im = Image.fromarray(quant(color)).convert("RGB")
    im.putalpha(Image.fromarray(a))
    return im


def pixel_sha(im):
    return hashlib.sha256(im.convert("RGBA").tobytes()).hexdigest()


def changes(a, b):
    check(a.size == b.size, "Different source frames")
    return np.any(np.asarray(a.convert("RGBA")) != np.asarray(b.convert("RGBA")), axis=2)


def combine(base, patch, alpha):
    return Image.composite(patch.convert("RGBA"), base.convert("RGBA"), Image.fromarray(quant(alpha)))


def save_ora(folder, name, stack, *, full_extent=()):
    """Input in bottom-to-top order. Check layers as well as flattened RGBA."""
    t = time.monotonic()
    layers = []
    entries = []
    size = stack[0][1].size
    for group in stack:
        label, im = group[:2]
        display = True if len(group) == 2 else group[2]
        check(im.size == size, "Registration differs")
        im = im.convert("RGBA")
        r = (0, 0, *size) if label in full_extent else im.getchannel("A").getbbox()
        if r is None:
            continue
        item = Layer(label, im.crop(r), r[0], r[1], visible=display)
        entries.append(dict(name=label, box=r, visible=display, sha256=pixel_sha(item.image)))
        layers.append(item)
    target = folder / (name + ".ora")
    out = write_ora(target, size, layers[::-1])
    out.save(folder / (name + ".png"))
    checksize, loaded = read_ora(target)
    check(checksize == size and len(loaded) == len(layers), "Bad ORA geometry")
    for x, y in zip(layers, loaded[::-1], strict=True):
        check(
            (x.name, x.x, x.y, x.visible) == (y.name, y.x, y.y, y.visible)
            and pixel_sha(x.image) == pixel_sha(y.image),
            "Bad ORA layer",
        )
    reopened = render(checksize, loaded)
    check(pixel_sha(out) == pixel_sha(reopened), "Layer replay drift")
    save(
        folder / (name + ".ora.json"),
        dict(
            at=utc(),
            layers=entries,
            stack="bottom first",
            size=size,
            rgba_sha256=pixel_sha(out),
            file_sha256=digest(target),
            reopen_diff_px=0,
            seconds=round(time.monotonic() - t, 4),
        ),
    )
    return out


def get_guide(key, folder, files, info):
    p = WORK / "guides" / folder
    p.mkdir(parents=True, exist_ok=False)
    for k, v in files.items():
        check(v.size == (1024, 1024), "Guide must match model frame")
        v.save(p / (k + ".png"))
    save(p / "guide.json", dict(ready=True, at=utc(), for_jobs=key, **info))
    seal(p)
    return p


def diff_plate(a, b, factor=3.0):
    return Image.fromarray(quant(np.abs(rgb(a).astype(np.float32) - rgb(b)) * factor))


def ellipse(k):
    r = max(0, int(round(k)))
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (r * 2 + 1, r * 2 + 1))


def grow(mask, r):
    return cv2.dilate(mask.astype(np.uint8), ellipse(r)) > 0


def shrink(mask, r):
    return cv2.erode(mask.astype(np.uint8), ellipse(r)) > 0


def feather(mask, r, inside_only=False):
    if r <= 0:
        return mask.astype(np.float32)
    w = cv2.GaussianBlur(mask.astype(np.float32), (0, 0), r)
    return np.clip(w, 0, 1) * mask if inside_only else np.clip(w, 0, 1)


def soften_inner(mask, r):
    d = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 5)
    v = np.clip(d / max(r, 0.001), 0, 1)
    return v * v * (3 - 2 * v)


def thumbnail(im, n=256):
    x = im.copy()
    x.thumbnail((n, n), Image.Resampling.LANCZOS)
    return x
