"""Shuffle sealed pictures into anonymous boards before inspecting model trials.

The reader has development context. Concealing labels never makes the reader
independent. The order is drawn just once, then stored with the images.
"""

import random
import shutil
import time
import argparse

from PIL import Image, ImageDraw, ImageFont

from ..common import verify
from .session import WORK, manifest, read, check, utc, digest, save, seal, source
from .plates import thumbnail, pixel_sha, changes
from .ledger import journal, finished
from .archive import load
from .motion import allowed, warp

BASE = WORK / "anon"
TRIAL = "developer visual read, shuffled labels, no independent rater or author adoption"


def board(dst, items, cols=3, size=300, labels=None):
    gap = 14
    rows = (len(items) + cols - 1) // cols
    w = cols * (size + gap) + gap
    h = rows * (size + gap + 30) + gap
    a = Image.new("RGB", (w, h), (237, 235, 228))
    draw = ImageDraw.Draw(a)
    f = ImageFont.truetype("C:/Windows/Fonts/consolab.ttf", 18)
    for i, (key, img) in enumerate(items.items()):
        x, y = gap + (i % cols) * (size + gap), gap + (i // cols) * (size + gap + 30)
        shot = thumbnail(img.convert("RGB"), size)
        u, v = shot.size
        a.paste(shot, (x + (size - u) // 2, y + (size - v) // 2))
        draw.text((x + 3, y + size + 2), labels[key] if labels else key, font=f, fill=(30, 69, 69))
    a.save(dst)


def collect(group):
    rows = journal()
    root = BASE / group
    jobs = [x["id"] for x in manifest()["jobs"] if x["group"] == group]
    done = finished()
    missing = [
        x
        for x in jobs
        if x not in done and not any(r.get("key") == x and r["phase"] in ("skip", "failure") for r in rows)
    ]
    check(not missing, "Unsettled jobs " + str(missing))
    root.mkdir(parents=True)
    methods = {}
    full = {}
    if group == "A2":
        control = Image.open(source("clean"))
        for k in jobs:
            if k in done:
                s = WORK / "portraits" / k
                verify(s)
                methods[k] = Image.open(s / "portrait.png")
        size = 256
        views = 4
    elif group == "A1":
        control = Image.open(source("clean"))
        for k in jobs:
            if k in done:
                s = WORK / "value" / k
                verify(s)
                methods[k + "/direct"] = Image.open(s / "raw-crop.png")
                methods[k + "/value"] = Image.open(s / "value.png")
        methods["flat"] = Image.open(WORK / "flat/flat.png")
        size = 360
        views = 3
    elif group in ("glance", "think"):
        stem = "desk" if group == "glance" else "front"
        base, control, parent, geo, masks = load(stem)
        other = "think" if group == "glance" else "glance"
        cap = allowed(control, geo, masks, other)
        alternate, flow = warp(control, geo, masks, other, cap)
        methods["control/same"] = control
        methods["control/other"] = alternate
        x, y, w, h = parent["roi"]
        second = base.copy()
        second.paste(alternate, (x, y))
        full.update({"control/same": base, "control/other": second})
        save(
            root / "counterfactual.json",
            dict(
                at=utc(),
                other=other,
                flow=flow,
                changed=int(changes(control, alternate).sum()),
                pre_existing_reference=False,
            ),
        )
        for k in jobs:
            if k in done:
                s = WORK / "composites" / k
                verify(s)
                methods[k] = Image.open(s / "crop.png")
                full[k] = Image.open(s / "edit.png")
        size = 300
        views = 3
    elif group in ("eyes", "relief"):
        control = Image.open(WORK / "transfer/parent/parent.png")
        for k in jobs:
            if k in done:
                s = WORK / "transfer" / k
                verify(s)
                methods[k] = Image.open(s / "edit.png")
        methods["control/same"] = control
        size = 380
        views = 3
    elif group == "insert":
        control = Image.open(WORK / "scene/proposal.png")
        for k in jobs:
            if k in done:
                s = WORK / "scene-results" / k
                verify(s)
                methods[k] = Image.open(s / "scene.png")
        size = 470
        views = 2
    keys = list(methods)
    random.SystemRandom().shuffle(keys)
    record = {}
    brief = {}
    cast = {}
    for i, k in enumerate(keys):
        tag = group[0].upper() + ("C" if group == "A1" else "H" if group == "A2" else "") + f"{i + 1:02}"
        shot = methods[k].convert("RGB")
        brief[tag] = shot
        # Re-encode unlabelled RGB strips. No embedded prompt or path metadata.
        shot.info.clear()
        shot.save(root / (tag + ".png"))
        if k in full:
            copy = full[k].convert("RGB")
            copy.info.clear()
            copy.save(root / (tag + "-scene.png"))
            cast[tag] = copy
        record[tag] = dict(key=k, pixels=pixel_sha(shot))
    control.convert("RGB").save(root / "source.png")
    if brief:
        board(root / "board.png", brief, views, size)
        if cast:
            board(root / "full.png", cast, views, 448)
        if group == "A2":
            portraits = {tag: im.crop((142, 135, 882, 875)) for tag, im in brief.items()}
            for i in range(0, len(brief), 4):
                sub = list(portraits.items())[i : i + 4]
                board(root / f"details-{i // 4 + 1}.png", dict(sub), 2, 740)
    save(root / "answer-key.json", dict(at=utc(), methods=record, review_mode=TRIAL))
    shutil.copyfile(__file__, root / "source.py")
    seal(root)
    print(group, len(brief), "labels hidden")


def lock_read(group, notes):
    """Record prose and a decision per anonymous image before using answer key."""
    folder = BASE / group
    verify(folder)
    ids = sorted(p.stem for p in folder.glob("*.png") if p.stem[-2:].isdecimal() and "-" not in p.stem)
    check(sorted(notes) == ids, "Review must cover all candidates")
    check(
        all(isinstance(x.get("read"), str) and len(x["read"].strip()) >= 5 for x in notes.values()),
        "Evidence needed",
    )
    if group in ("A2", "A1"):
        for r in notes.values():
            check(r["gate"] in ("pass", "reject", "unknown"), "Hard gate")
            check(r["continue"] is False or (r["gate"] == "pass" and r["continue"] is True), "Ineligible")
    else:
        check(all("action" in r and "preserve" in r for r in notes.values()), "Two judgements needed")
    d = WORK / "decisions" / group
    d.mkdir(parents=True)
    save(
        d / "read.json",
        dict(
            at=utc(),
            trial=TRIAL,
            author=None,
            images=digest(folder / "SHA256.json"),
            recorded=time.time(),
            notes=notes,
        ),
    )
    seal(d)


def reveal(group):
    d = WORK / "decisions" / group
    verify(d)
    ann = BASE / group
    verify(ann)
    answers = read(d / "read.json")
    check(digest(ann / "SHA256.json") == answers["images"], "Changed gallery")
    results = {}
    for label, row in read(ann / "answer-key.json")["methods"].items():
        check(pixel_sha(Image.open(ann / (label + ".png"))) == row["pixels"], "Corrupt shuffle")
        results[row["key"]] = dict(label=label, **answers["notes"][label])
    return results


def select():
    """The list itself predates the trial. Only an explicit, provisionally
    eligible image may be used. No comparison of artistic scores between arms."""
    fronts, slants = reveal("A2"), reveal("A1")
    for k in manifest()["parent_order"]:
        if k.startswith("A2-"):
            if k in fronts and fronts[k]["continue"]:
                return k, "front", WORK / "portraits" / k / "portrait.png"
        else:
            # The value version is the prescribed editable paint endpoint.
            if slants.get(k + "/value", {}).get("continue"):
                return k, "slanted-value", WORK / "value" / k / "value.png"
            if slants.get(k + "/direct", {}).get("continue"):
                return k, "slanted-direct", WORK / "value" / k / "raw-crop.png"
    if slants.get("flat", {}).get("continue"):
        return "flat", "slanted-flat", WORK / "flat/flat.png"
    return None, None, None


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("group", nargs="+")
    args = parser.parse_args()
    for group in args.group:
        collect(group)
