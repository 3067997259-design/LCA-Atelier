"""Post-read local acting study. Same procedure across all A2 portraits.

This script cannot see the later historical answer sheets. Its inputs are
the colored portraits, their roll and hairpin passes and pupil-free lid fits.
All replay data are saved separately from the four scored transfer samples.
"""

import math
from pathlib import Path
import shutil
import time

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from ..common import verify
from .plates import rgb
from .session import WORK, read, check, utc, digest, save, seal, scoped

HOME = WORK / "exploration"


def subjects():
    for part in ("sight-01", "roll-02", "trim-03"):
        verify(HOME / part)
    a = read(HOME / "sight-01/check.json")["rows"]
    b = read(HOME / "roll-02/report.json")["rows"]
    c = read(HOME / "trim-03/report.json")["rows"]
    check(a.keys() == b.keys() == c.keys(), "Different groups")
    for k in sorted(a):
        stats = b[k].get("remeasure", a[k]["contour"])
        path = HOME / "trim-03" / (k + ".png") if c[k]["attempt"] else WORK / c[k]["parent"]
        check(path.is_file(), "Missing drawing")
        yield k, path, stats


def panel(im, stats, d=204):
    cx, cy = stats["mid"]
    scale = stats["distance"] / d
    w, h = int(d * 2.08), int(d * 1.39)
    transform = np.float32([[scale, 0, cx - w / 2 * scale], [0, scale, cy - 0.445 * d * scale]])
    panel = cv2.warpAffine(rgb(im), transform, (w, h), flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP)
    return Image.fromarray(panel)


def matrix(data, ncol=3):
    w, h = next(iter(data.values())).size
    nrow = math.ceil(len(data) / ncol)
    output = Image.new("RGB", (ncol * (w + 10) + 10, nrow * (h + 34) + 10), "#e9e6de")
    p = ImageDraw.Draw(output)
    f = ImageFont.truetype("C:/Windows/Fonts/consolab.ttf", 15)
    for j, (k, img) in enumerate(data.items()):
        x = 10 + (w + 10) * (j % ncol)
        y = 10 + (h + 34) * (j // ncol)
        output.paste(img, (x, y))
        p.text((x + 4, y + h + 1), k, fill="#274844", font=f)
    return output


def baseline():
    out = HOME / "act-source"
    out.mkdir()
    t = time.monotonic()
    samples = {}
    for k, path, stats in subjects():
        samples[k] = panel(Image.open(path), stats)
    matrix(samples).save(out / "base.png")
    save(out / "read.json", dict(at=utc(), elapsed_s=time.monotonic() - t, tier="posthoc, no sampler"))
    shutil.copyfile(__file__, out / "source.py")
    seal(out)


def diagnose(tag):
    from .gaze_fit import initial, inspection

    t = time.monotonic()
    root = scoped(HOME, tag)
    root.mkdir()
    row = {}
    photos = {}
    shutil.copyfile(__file__, root / "launch.py")
    shutil.copyfile(Path(__file__).with_name("gaze_fit.py"), root / "algo.py")
    for key, path, info in subjects():
        im = Image.open(path).convert("RGB")
        fit = initial(im, info)
        row[key] = dict(path=path.relative_to(WORK).as_posix(), digest=digest(path), fit=fit)
        overlay = inspection(im, info, fit)
        photos[key] = panel(overlay, info)
    matrix(photos).save(root / "checks.png")
    save(root / "data.json", dict(at=utc(), elapsed_s=time.monotonic() - t, rows=row, tier="development"))
    seal(root)
