"""Two bounded editing workflows on a locked parent. The flat worker receives
only its base, crop and action. The package worker receives only its ORA bundle.
"""

import argparse
import shutil
import time
from pathlib import Path

import numpy as np
from PIL import Image

from . import archive
from .motion import allowed as allow, warp as draw_pose
from .session import source, WORK, save, seal, read, check, manifest, utc, digest
from .plates import quant, grow, changes, feather, pixel_sha, get_guide
from .parts import features, labels_for
from ..common import verify

ACTIONS = {"glance": "desk", "think": "front"}


def fixed_mask(cap, mats, layered, action):
    if not layered:
        return feather(grow(cap, 1), 1.25)
    # Keep more of the precisely cut lines, while allowing shading and
    # genuinely exposed pixels in and around the aperture to be repainted.
    pigment = mats["lid0"] | mats["lid1"] | mats["iris0"] | mats["iris1"]
    use = feather(cap, 1.8) * (0.99 - 0.22 * feather(pigment, 1.3))
    return use


def arm(action, which):
    start = time.monotonic()
    tic = utc()
    key = ACTIONS[action]
    d = WORK / "edits-v3" / f"{action}-{which}"
    d.mkdir(parents=True)
    layered = which == "layers"
    if layered:
        base, crop, parent, face, mats = archive.load(key)
        roi = parent["roi"]
        input_source = "immutable part bundle"
    else:
        base = Image.open(source(key)).convert("RGBA")
        crop = Image.open(source(key + "_crop")).convert("RGB")
        roi = manifest()["crop_xywh"][key + "_crop"]
        face = features(crop)
        mats = labels_for(crop, face)
        input_source = "parent + unedited crop"
    read_time = time.monotonic() - start
    cap = allow(crop, face, mats, action)
    if layered:
        draft, changes_requested = draw_pose(crop, face, mats, action, cap)
    else:
        draft, changes_requested = crop, []
    brush = fixed_mask(cap, mats, layered, action)
    mask = Image.fromarray(quant(brush * 255))
    inference_input = {
        "base": draft.resize((1024, 1024), Image.Resampling.LANCZOS),
        "mask": mask.resize((1024, 1024), Image.Resampling.BILINEAR),
    }
    tim = time.monotonic() - start
    Image.fromarray(cap.astype(np.uint8) * 255).save(d / "cap.png")
    mask.save(d / "noise.png")
    draft.save(d / "draft.png")
    crop.save(d / "crop.png")
    xy = face["eyes"]
    check(int(cap.sum()) > 0 and not (cap & mats["mouth"]).any(), "Editing scope")
    for e in xy:
        x, y = np.rint(e["pupil"]).astype(int)
        check(cap[y, x], "Pupil not editable")
    meta = dict(
        opened=tic,
        completed=utc(),
        guide_s=tim,
        load_detect_s=read_time,
        key=key,
        parent=pixel_sha(base),
        input=input_source,
        roi=roi,
        editable=int(cap.sum()),
        changes=changes_requested,
        draft_delta=int(changes(draft, crop).sum()),
        source=digest(__file__),
    )
    save(d / "report.json", meta)
    shutil.copyfile(__file__, d / "source.py")
    shutil.copyfile(Path(__file__).with_name("motion.py"), d / "motion.py")
    seal(d)
    for seed in (1729, 2718):
        shot = f"{action}-{which}-{seed}"
        get_guide([shot], "v3-" + shot, inference_input, dict(arm=which, action=action, details=meta))
    print(action, which, meta)


def check_pairs():
    for action in ACTIONS:
        flat_dir, r = [WORK / "edits-v3" / (action + "-" + k) for k in ("flat", "layers")]
        for d in (flat_dir, r):
            verify(d)
        for name in ("crop.png", "cap.png"):
            check(digest(flat_dir / name) == digest(r / name), "Different starting inputs or allowed masks")
        earlier = read(archive.LIB / ACTIONS[action] / "parent.json")
        check(earlier["end"] <= read(flat_dir / "report.json")["opened"], "Parent bundle was not locked")
        print(action, "paired and source-locked")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=[*ACTIONS, "check"])
    p.add_argument("method", choices=["flat", "layers"], nargs="?")
    a = p.parse_args()
    if a.action == "check":
        check_pairs()
    else:
        check(a.method, "Expected a specific arm")
        arm(a.action, a.method)
