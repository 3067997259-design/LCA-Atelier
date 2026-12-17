"""Add optional material and expression-specific iris layers to a frozen project.

Books are read back from the packed layers. No flattened preview is used to
reconstruct an expression. The source hash and RGB evidence are independent
of a particular colour choice or whether the project is adopted by the author.
"""

import argparse
import shutil
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .session import read, save, scoped, digest, check, seal, utc
from .plates import changes, save_ora, pixel_sha
from .tints import ROOT, CAST, ORIGIN, distribution, eye_colour, panel
from .pigment_map import project
from .portrait_player import reconstruct, STATES, READING, CLOSED
from .mixer import EYES, GAZE


def expand(img, xy, size):
    layer = Image.new("RGBA", size)
    layer.paste(img, xy)
    return layer


def colour_checks(eye_reports, reference):
    # Numeric colour proximity only. Same pixels before and after, no
    # claim that a lower distance preserves the character or performance.
    target = np.float32(reference["materials"]["iris"]["stops"])
    goal = np.array([np.interp(0.5, reference["levels"], channel) for channel in target.T])

    def lab(a):
        sample = np.float32(a).reshape((1, -1, 3)) / 255.0
        return cv2.cvtColor(sample, cv2.COLOR_RGB2LAB)[0]

    def measure(side):
        deltas = lab([v[side] for v in eye_reports]) - lab(goal)
        return np.linalg.norm(deltas[:, 1:], axis=1)

    before = measure("before")
    after = measure("after")
    return dict(
        n=len(before),
        goal=goal.tolist(),
        before=float(np.median(before)),
        after=float(np.median(after)),
        closer=int(np.sum(after < before)),
        protected=int(sum(v["refl"] for v in eye_reports)),
    )


def swatch(eyes):
    if set(eyes) & CLOSED:
        return None
    hits = set(eyes) & READING
    return "iris " + (next(iter(hits)) if hits else "listen")


def boil(path, palette, d):
    t = time.monotonic()
    r, book, eyes, paints, areas, stats, tinted = project(path, palette)
    parent, groups = book
    allowed_pigments = list(paints)
    check(len(allowed_pigments) == 3, "Missing material")
    stack = [("parent", parent)]
    # Context pigments remain opt-in where the segmentation is uncertain.
    stack.extend([("wash " + key, layer, False) for key, layer in paints.items()])
    stack.extend([(k, expand(im, xy, parent.size), False) for k, (im, xy) in groups.items()])
    moved = {}
    samples = {}
    expected = {}
    examples = {}
    controls = {}
    area = changes(parent, tinted)
    for k, gaze in zip(GAZE, EYES, strict=True):
        view = reconstruct(book, gaze)
        plate, info = eye_colour(r, eyes, view, gaze, palette, book)
        samples[k] = info
        tag = swatch(gaze)
        if tag:
            check(len(info) == 2 and all(s.get("changed", 0) > 0 for s in info), "Pigment not found")
            moved[tag] = plate
            stack.append((tag, plate, k == "listen"))
        else:
            check(plate.getbbox() is None and not info, "Closed eyes have a green wash")
        full = Image.alpha_composite(view, plate)
        check(not np.any(changes(view, full) & ~eyes), "Unexpected tint")
        if k in {"listen", "down", "warm"}:
            examples[k] = (view.copy(), full.copy())
    check(len(moved) == 4, "Missing gaze")
    tinted_book = (tinted, groups)
    neutral = Image.alpha_composite(parent, moved["iris listen"])
    initial = save_ora(d, "colours", stack)
    check(not changes(initial, neutral).any(), "Default changed")
    areas.save(d / "roles.png")
    combined = Image.alpha_composite(tinted, moved["iris listen"])
    combined.save(d / "all.png")
    Image.alpha_composite(tinted, Image.new("RGBA", parent.size)).save(d / "cloth.png")
    panel([parent, neutral, combined], step=455).save(d / "preview.png")
    # Compare all named states to their original project, and track the
    # selected expression-dependent and independent layers separately.
    for label, tokens in STATES.items():
        neutral_pose = reconstruct(book, tokens)
        check(pixel_sha(neutral_pose) == r["steps"][label]["rendered"], "Different input")
        changed_pose = reconstruct(tinted_book, tokens)
        check(not np.any(changes(neutral_pose, changed_pose) != area), "Unstable context")
        glaze = swatch(tokens)
        selected = neutral_pose.copy()
        if glaze:
            selected.alpha_composite(moved[glaze])
            changed_pose.alpha_composite(moved[glaze])
        check(not (changes(neutral_pose, selected) & ~eyes).any(), "Outside eye")
        if set(tokens) & CLOSED:
            check(not changes(neutral_pose, selected).any(), "Colour changed on closing")
        expected[label] = dict(
            source=pixel_sha(neutral_pose), iris=pixel_sha(selected), complete=pixel_sha(changed_pose)
        )
        controls[label] = dict(gesture=tokens, pigment=glaze)
        if label in {"warm", "relief", "down", "reading_smile"}:
            changed_pose.save(d / (label + ".png"))
    box = Image.fromarray(eyes).getbbox()
    pad = round((box[2] - box[0]) * 0.072)
    box = tuple(a + b * pad for a, b in zip(box, [-1, -1, 1, 1]))
    panel([p for pair in examples.values() for p in pair], box, 268).save(d / "sequence.png")
    rec = dict(
        at=utc(),
        key=path.name,
        parent=r["parent"],
        original=r["archive"],
        source=digest(ORIGIN),
        layers=digest(d / "colours.ora"),
        report=stats,
        context=[f"wash {name}" for name in paints],
        samples=samples,
        context_pixels=int(area.sum()),
        named=expected,
        selections=controls,
        timing=time.monotonic() - t,
    )
    save(d / "project.json", rec)
    seal(d)
    return rec


def run(name):
    timer = time.monotonic()
    dest = scoped(ROOT, name)
    dest.mkdir()
    for script in (
        __file__,
        Path(__file__).with_name("tints.py"),
        Path(__file__).with_name("pigment_map.py"),
    ):
        shutil.copyfile(script, dest / Path(script).name)
    palette = distribution(ORIGIN)
    save(dest / "palette.json", palette)
    files = read(CAST / "project.json")["rows"]
    summaries = {}
    neutral_eyes = []
    reading_eyes = []
    for key in files:
        p = CAST / key
        check(digest(p / "SHA256.json") == files[key]["seal"], "Changed source")
        d = dest / key
        d.mkdir()
        report = boil(p, palette, d)
        summaries[key] = dict(
            seal=digest(d / "SHA256.json"), seconds=report["timing"], colour_layers=report["layers"]
        )
        neutral_eyes.extend(report["samples"]["listen"])
        reading_eyes.extend(s for k in ("first", "down", "last") for s in report["samples"][k])
        print(key, report["context_pixels"], round(report["timing"], 2), flush=True)
    summary = dict(
        at=utc(),
        seconds=time.monotonic() - timer,
        actors=summaries,
        source_label="post-trial application of an assisted palette, no sampling",
        open_eyes=colour_checks(neutral_eyes, palette),
        page_eyes=colour_checks(reading_eyes, palette),
    )
    save(dest / "report.json", summary)
    print(summary["open_eyes"], summary["page_eyes"])
    seal(dest)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    opt = ap.parse_args()
    run(opt.name)
