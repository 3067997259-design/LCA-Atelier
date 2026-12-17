"""Build a parent-only asset package before providing any edit instruction."""

from pathlib import Path
import time
import shutil
import numpy as np
from PIL import Image

from ..canvas import read_ora, render
from ..common import verify
from .session import WORK, source, check, utc, manifest, read, save, seal, digest
from .parts import features, labels_for
from .plates import save_ora, pixel_sha, changes, rgba

LIB = WORK / "library"


def layers_for(base, roi, bands):
    x, y, w, h = roi
    used = np.zeros((h, w), bool)
    res = []
    crop = base.crop((x, y, x + w, y + h)).convert("RGBA")
    for name in ["mouth", "brow0", "brow1", "iris0", "iris1", "lid0", "lid1", "white0", "white1", "hair"]:
        area = bands[name] & ~used
        used |= area
        if not area.any():
            continue
        lay = Image.new("RGBA", base.size)
        part = crop.copy()
        part.putalpha(Image.fromarray(area.astype(np.uint8) * 255))
        lay.paste(part, (x, y))
        res.append((name, lay))
    parent = base.convert("RGBA")
    parent.paste((0, 0, 0, 0), (x, y, x + w, y + h), Image.fromarray(used.astype(np.uint8) * 255))
    return [("base · unassigned pixels", parent), *res]


def export(key):
    start = time.monotonic()
    t = utc()
    code = key + "_crop"
    roi = manifest()["crop_xywh"][code]
    x, y, w, h = roi
    base = Image.open(source(key)).convert("RGBA")
    crop = Image.open(source(code)).convert("RGB")
    check(pixel_sha(base.crop((x, y, x + w, y + h))) == pixel_sha(crop), "Crop differs")
    d = LIB / key
    d.mkdir(parents=True, exist_ok=False)
    face = features(crop)
    masks = labels_for(crop, face)
    check(
        all(e["pupil_px"] > 0 for e in face["eyes"])
        and all(
            masks[k].any()
            for k in (
                "iris0",
                "iris1",
                "lid0",
                "lid1",
                "mouth",
                "white0",
                "white1",
                "edit_eye",
                "edit_brow",
            )
        ),
        "Missing face-part evidence",
    )
    detect_s = time.monotonic() - start
    np.savez_compressed(d / "regions.npz", **masks)
    save(d / "geometry.json", face)
    stack = layers_for(base, roi, masks)
    rebuilt = save_ora(d, "parts", stack)
    check(changes(rebuilt, base).sum() == 0, "Rebuilt a different source")
    overlay = crop.convert("RGBA")
    for k, mat in masks.items():
        hue = {
            "brow": (20, 198, 60),
            "lid": (23, 123, 255),
            "iris": (196, 56, 115),
            "mouth": (200, 130, 80),
            "white": (150, 225, 200),
        }.get(k.rstrip("01"))
        if hue:
            overlay.alpha_composite(rgba(hue, mat * 142))
    overlay.save(d / "assignment.png")
    for s in ("archive", "parts", "plates"):
        shutil.copyfile(Path(__file__).with_name(s + ".py"), d / (s + ".py"))
    info = dict(
        start=t,
        end=utc(),
        key=key,
        source_sha=digest(source(key)),
        rgba=pixel_sha(base),
        roi=roi,
        layers=[x[0] for x in stack],
        mask_sizes={m: int(a.sum()) for m, a in masks.items()},
        seconds=time.monotonic() - start,
        detect_s=detect_s,
        changed_after_reopen=0,
        limits="calibrated on base images, approximate ownership near overlapping bangs, no hidden surfaces invented",
    )
    save(d / "parent.json", info)
    seal(d)
    print(key, info["seconds"], info["changed_after_reopen"], info["layers"])


def load(key):
    d = LIB / key
    verify(d)
    parent = read(d / "parent.json")
    size, layers = read_ora(d / "parts.ora")
    base = render(size, layers)
    check(pixel_sha(base) == parent["rgba"], "Reopened project differs")
    with np.load(d / "regions.npz", allow_pickle=False) as f:
        mats = {k: f[k] for k in f.files}
    x, y, w, h = parent["roi"]
    return (base, base.crop((x, y, x + w, y + h)).convert("RGB"), parent, read(d / "geometry.json"), mats)


if __name__ == "__main__":
    export("desk")
    export("front")
