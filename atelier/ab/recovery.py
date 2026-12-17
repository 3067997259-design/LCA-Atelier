"""Two counterexamples, processed from damaged inputs only in a separate run."""

import argparse
import shutil
import numpy as np
from PIL import Image
import cv2

from .session import WORK, source, check, save, read, seal, utc
from .plates import rgb, changes, grow, quant
from ..common import verify

ROOT = WORK / "counterexamples"


def prepare():
    folders = ROOT / "inputs"
    folders.mkdir(parents=True)
    im = Image.open(source("front_crop")).convert("RGBA")
    with np.load(WORK / "library/front/regions.npz", allow_pickle=False) as regions:
        eye = grow(regions["edit_eye"] | regions["edit_brow"], 7)
        other = regions["hair"] & ~grow(eye, 7)
    check(eye.sum() > 1000 and other.sum() > 1000, "Empty fault injection")
    for name, mask in (("first", eye), ("different", other), ("same", grow(eye, 7))):
        damaged = im.copy()
        empty = Image.fromarray(quant(mask * 255))
        damaged.paste((0, 0, 0, 0), (0, 0, *im.size), empty)
        damaged.save(folders / (name + ".png"))
    seal(folders)
    print("faults", int(eye.sum()), int(other.sum()))


def reconstruct(a, b):
    keep_a = a[:, :, 3] == 255
    keep_b = b[:, :, 3] == 255
    unknown = ~(keep_a | keep_b)
    conflict = keep_a & keep_b & np.any(a != b, axis=2)
    result = np.where(keep_a[:, :, None], a, b)
    result[unknown | conflict] = 0
    return result, unknown, conflict


def repair():
    inputs = ROOT / "inputs"
    out = ROOT / "restored"
    verify(inputs)
    out.mkdir()
    a = np.array(Image.open(inputs / "first.png"))
    for name in ("different", "same"):
        b = np.array(Image.open(inputs / (name + ".png")))
        result, unknown, conflict = reconstruct(a, b)
        Image.fromarray(result).save(out / (name + ".png"))
        save(
            out / (name + ".json"),
            dict(
                when=utc(),
                unknown=int(unknown.sum()),
                conflicts=int(conflict.sum()),
                complete=not (unknown | conflict).any().item(),
            ),
        )
    shutil.copyfile(__file__, out / "procedure.py")
    seal(out)


def clip_test(mask, expected, occluder):
    n, _, boxes, centers = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    active = [centers[i, 0] for i in range(1, n) if boxes[i, 4] > 64]
    if len(active) > 1:
        return "duplicate"
    if not active:
        return "occluded" if expected.any() and np.all(occluder[expected]) else "unknown"
    return "wrong" if active[0] < mask.shape[1] / 2 else "present"


def compare():
    im = Image.open(source("front_crop")).convert("RGBA")
    d = ROOT / "restored"
    verify(d)
    report = {}
    for name in ("different", "same"):
        restored = Image.open(d / (name + ".png"))
        info = read(d / (name + ".json"))
        diff = changes(im, restored)
        info.update(
            diff=int(diff.sum()),
            mismatch_on_supported=int((diff & (np.array(restored)[:, :, 3] == 255)).sum()),
        )
        check(
            info["mismatch_on_supported"] == 0
            and info["diff"] == info["unknown"]
            and info["complete"] == (name == "different"),
            "Unsupported completions",
        )
        report[name] = info
    reg = np.array(Image.open(WORK / "registration/region-id.png"))
    clip = reg == 7
    blank = np.zeros_like(clip)
    cards = ROOT / "side"
    cards.mkdir()
    cases = {
        "present": (clip, blank),
        "wrong": (clip[:, ::-1], blank),
        "duplicate": (clip | clip[:, ::-1], blank),
        "occluded": (blank, grow(clip, 14)),
        "unknown": (blank, blank),
    }
    base = Image.open(WORK / "guides/partial/base.png").convert("RGB")
    arr = rgb(base)
    orig = cv2.inpaint(arr, quant(grow(clip, 6) * 255), 8, cv2.INPAINT_TELEA)
    for name, (visible, occluder) in cases.items():
        predicted = clip_test(visible, clip, occluder)
        check(predicted == name, "Incorrect side inference on masks")
        q = orig.copy()
        q[visible] = [244, 204, 91]
        q[occluder] = [144, 138, 172]
        Image.fromarray(q).save(cards / (name + ".png"))
        report[name] = dict(predicted=predicted, mask_only=True)
    seal(cards)
    save(ROOT / "results.json", report)
    print(report)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("stage", choices=["prepare", "repair", "compare"])
    a = p.parse_args()
    {"prepare": prepare, "repair": repair, "compare": compare}[a.stage]()
