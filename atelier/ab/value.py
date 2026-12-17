"""A1: retain only donor value well within a supported lock or sleeve."""

import time
import shutil
import numpy as np
import cv2
from PIL import Image
from .evidence import artifact
from .flat import HAIR, TOP, compose
from .session import source, read, save, WORK, digest, seal, check, utc
from .plates import (
    rgba,
    rgb,
    soften_inner,
    grow,
    save_ora,
    changes,
    diff_plate,
    pixel_sha,
    thumbnail,
    feather,
)


def from_photo(raw):
    spec = read(WORK / "recipes/A1/mapping.json")
    x, y = spec["offset"]
    w, h = spec["fit"]
    return raw.crop((x, y, w + x, y + h)).resize(spec["original"], Image.Resampling.LANCZOS)


def extract_value(model, lab, ink, uncertainty):
    # Do not import pixels from the silhouette, a face, or a new hard edge.
    color = rgb(model).astype(np.float32)
    y = cv2.cvtColor(color, cv2.COLOR_RGB2GRAY)
    blur = cv2.GaussianBlur(y, (0, 0), 1.9)
    g = np.hypot(cv2.Sobel(blur, -1, 1, 0), cv2.Sobel(blur, -1, 0, 1))
    use = (g < 38) & (y > 93) & (y < 252) & (np.ptp(color, axis=2) < 96)
    dark = np.zeros_like(y)
    light = np.zeros_like(y)
    output = {}
    for idx, name in [(HAIR, "hair"), (TOP, "blouse")]:
        source_mask = (lab == idx) & ~uncertainty
        guard = soften_inner(source_mask, 7)
        guard *= np.clip(1 - feather(grow(ink > 128, 1), 1.5), 0, 1)
        reliable = ((guard > 0.75) & use).astype(np.float32)
        weight = feather(reliable, 9)
        accum = cv2.GaussianBlur(reliable * y, (0, 0), 9)
        val = accum / np.maximum(0.001, weight)
        choose = (guard > 0) & (weight > 0.18)
        if np.count_nonzero(choose) < 256:
            output[name] = dict(status="insufficient support")
            continue
        mag = guard * np.clip((weight - 0.18) / 0.30, 0, 1)
        pivot = float(np.percentile(val[choose], 62))
        dv = (val - pivot) * mag
        dark += np.clip(-dv * 0.009, 0, 0.34)
        light += np.clip(dv * 0.017, 0, 0.46)
        output[name] = dict(
            support=int((reliable > 0).sum()),
            eligible=int(choose.sum()),
            pivot=pivot,
            donor_range=[float(val[choose].min()), float(val[choose].max())],
        )
    return dark, light, output


def value_pass(key):
    t = time.monotonic()
    d = WORK / "value" / key
    d.mkdir(exist_ok=False, parents=True)
    shutil.copyfile(__file__, d / "source.py")
    root = WORK / "flat"
    model = from_photo(Image.open(artifact(key)).convert("RGB"))
    model.save(d / "raw-crop.png")
    lab = np.asarray(Image.open(root / "labels.png"))
    unresolved = np.asarray(Image.open(root / "unresolved.png")) > 0
    ink = Image.open(source("ink")).convert("RGBA")
    shade, lite, stats = extract_value(model, lab, np.asarray(ink.getchannel("A")), unresolved)
    value = rgba((118, 91, 105), shade * 255)
    glint = rgba((255, 250, 235), lite * 255)
    stack = compose(
        d,
        Image.open(source("clean")),
        lab,
        ink,
        Image.open(source("blue")),
        np.asarray(Image.open(root / "barrier.png")),
        [("40 · donor low frequency dark", value), ("41 · donor low frequency light", glint)],
    )
    out = save_ora(d, "value", stack)
    base = Image.open(root / "flat.png")
    edited = changes(out, base)
    outside = edited & (~np.isin(lab, [HAIR, TOP]) | unresolved)
    check(not outside.any(), "Donor escaped established materials")
    diff_plate(out, base, 7).save(d / "difference-x7.png")
    Image.fromarray(edited.astype(np.uint8) * 255).save(d / "changed.png")
    thumbnail(out).save(d / "thumbnail.png")
    res = dict(
        when=utc(),
        t=time.monotonic() - t,
        job=key,
        donor=digest(artifact(key)),
        origin=pixel_sha(ink),
        edited=int(edited.sum()),
        outside=int(outside.sum()),
        regions=stats,
    )
    save(d / "report.json", res)
    print(res)
    seal(d)


if __name__ == "__main__":
    import sys

    value_pass(sys.argv[1])
