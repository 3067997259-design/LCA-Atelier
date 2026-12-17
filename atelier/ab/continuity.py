"""Reuse an existing mouth after replay. Deliberately no inference imports.

Historical crops and the small manifest of same-parent offline patches are
accessible only from import_slots(), after committed B reads. The replay
side receives only the existing ORAs and the verified, limited slot pack.
"""

import argparse
import shutil
import time
from pathlib import Path
from dataclasses import replace

from PIL import Image
import numpy as np

from ..canvas import read_ora, render
from ..common import verify
from .holdproof import static_files, barrier
from .plates import rgb, rgba, save_ora, changes, pixel_sha, diff_plate
from .session import WORK, check, read, digest, save, seal, utc, source, manifest, scoped
from .replay import Action, compose, blocked, reopen, settled

ROOT = WORK / "continuity"
SLOTS = ROOT / "library"
PAIRS = {"desk": "glance", "front": "think"}
MOUTHS = ("mouth-half", "mouth-open")


def import_slots():
    refs = barrier()
    study = read(WORK / "post-b-seal.json")
    check(all(study[k] == v for k, v in refs.items()), "Unexpected changes before post-hoc comparison")
    for k, v in study["extras"].items():
        check(digest(scoped(WORK / "exploration", k) / "SHA256.json") == v, "Changes to extra controls")
    root, index, history = static_files()
    catalog = read(index)
    started = time.monotonic()
    result = {}
    held = ROOT / "history"
    SLOTS.mkdir(parents=True)
    held.mkdir()
    for stem, group in PAIRS.items():
        p = source(stem)
        base = Image.open(p).convert("RGBA")
        key = Path(manifest()["sources"][stem]["path"]).stem
        roi = read(WORK / "composites" / (group + "-flat-1729") / "receipt.json")
        check(roi["parent"] == pixel_sha(base), "Unrecognised base")
        parents = {}
        available = []
        entry = dict(
            key=key, parent=pixel_sha(base), source_sha=digest(p), slots=parents, available=available
        )
        for item in catalog["patches"]:
            if item["baseKey"] != key:
                continue
            label = item["variant"]
            available.append(label)
            if label not in ("blink", *MOUTHS):
                continue
            check(item["id"] == key + "__" + label, "Wrong file reference")
            check(item["runtime"] == "deltas/" + item["id"] + ".png", "Outside allowed asset set")
            clip = scoped(root, item["id"] + ".png")
            check(digest(clip) == item["runtimeSha256"], "Bad patch hash")
            x, y, w, h = item["rect"]
            pic = Image.open(clip).convert("RGBA")
            check(
                tuple(item["canvas"]) == base.size
                and w > 0
                and h > 0
                and pic.size == (w, h)
                and 0 <= x <= base.width - w
                and 0 <= y <= base.height - h,
                "Unregistered geometry",
            )
            composite = base.copy()
            composite.alpha_composite(pic, (x, y))
            hit = changes(base, composite)
            check(int(hit.sum()) == item["changedPixels"], "Not same-base data")
            payload = rgba(rgb(composite), hit * 255)
            check(
                not changes(composite, Image.alpha_composite(base, payload)).any(), "Cannot trim to deltas"
            )
            place = stem + "-" + label + ".png"
            payload.crop((x, y, x + w, y + h)).save(SLOTS / place)
            parents[label] = dict(
                rect=item["rect"],
                original=digest(clip),
                pixels=int(hit.sum()),
                file=place,
                after=pixel_sha(composite),
                parent=pixel_sha(base),
                slot="eye" if label == "blink" else "mouth",
            )
        result[stem] = entry
        # Separate historical material. Only the crop enters a comparison;
        # absence outside the ROI is measured using the full file.
        image = Image.open(history[stem]).convert("RGBA")
        check(image.size == base.size, "Held-out image size changed")
        from .archive import load

        frozen, crop, data, _, _ = load(stem)
        check(pixel_sha(frozen) == pixel_sha(base), "Misaligned crop source")
        x, y, w, h = data["roi"]
        entry["roi"] = list(data["roi"])
        same = image.crop((x, y, x + w, y + h))
        extract = held / (stem + "-crop.png")
        same.save(extract)
        diff_plate(crop, same, 3.0).save(held / (stem + "-diff.png"))
        total = int(changes(base, image).sum())
        patch = int(changes(crop, same).sum())
        check(total == patch, "Historic correction extends outside crop")
        local = read(WORK / "composites" / (group + "-flat-1729") / "receipt.json")
        mask = np.asarray(Image.open(WORK / "edits-v3" / (group + "-layers") / "cap.png")) > 0
        shifted = changes(crop, same)
        report = dict(
            at=utc(),
            source_name=history[stem].name,
            file_sha=digest(history[stem]),
            reference=pixel_sha(image),
            base=local["parent"],
            visible_crop=pixel_sha(same),
            roi=data["roi"],
            changed=total,
            outside_crop=total - patch,
            changed_outside_our_limit=int((shifted & ~mask).sum()),
            scope="for review only",
        )
        if stem == "desk":
            lookup = next(
                q for q in catalog["patches"] if q["baseKey"] == key and q["variant"] == "look-up"
            )
            check(lookup["sourceSha256"] == report["file_sha"], "Historic gaze mismatch")
        save(held / (stem + ".json"), report)
    save(
        SLOTS / "manifest.json",
        dict(
            at=utc(),
            frozen=refs,
            catalog_sha=digest(index),
            stems=result,
            access="two existing blink slots and two same-base mouth slots where available",
            seconds=time.monotonic() - started,
        ),
    )
    seal(SLOTS)
    seal(held)
    print({k: list(v["slots"]) for k, v in result.items()})


def patch_for(stem, label):
    verify(SLOTS)
    entry = read(SLOTS / "manifest.json")["stems"][stem]
    details = entry["slots"][label]
    x, y, w, h = details["rect"]
    clipped = Image.open(scoped(SLOTS, details["file"])).convert("RGBA")
    check(clipped.size == (w, h) and details["parent"] == entry["parent"], "Rejected patch metadata")
    payload = Image.new("RGBA", (1254, 1254))
    payload.paste(clipped, (x, y))
    return Action(label, entry["parent"], payload, (details["slot"],))


def project(d, base, components, suffix, roi):
    result = compose(base, components)
    reverse = compose(base, list(reversed(components)))
    check(not changes(result, reverse).any(), "Order dependence in disjoint actions")
    stack = [("parent", base)] + [(item.label, item.paint) for item in components]
    out = save_ora(d, suffix, stack)
    check(not changes(result, out).any(), "Stack differs")
    shape, layers = read_ora(d / (suffix + ".ora"))
    after = render(shape, layers)
    start = render(shape, [layers[-1]])
    no_last = render(shape, layers[1:])
    restored = render(shape, layers)
    check(pixel_sha(base) == pixel_sha(start), "Saved parent not reversible")
    check(
        pixel_sha(no_last) == pixel_sha(compose(base, components[:-1])), "Undo did not restore prior edit"
    )
    check(pixel_sha(restored) == pixel_sha(after) == pixel_sha(out), "Save changed the screen")
    if len(components) == 2:
        hit = changes(after, no_last)
        changed_eyes = hit & (np.asarray(components[0].paint.getchannel("A")) > 0)
        check(not changed_eyes.any(), "Gaze changed after mouth swap")
        check(
            np.array_equal(hit, changes(base, compose(base, [components[-1]]))), "Unaccounted mouth change"
        )
    x, y, w, h = roi
    after.crop((x, y, x + w, y + h)).save(d / (suffix + "-crop.png"))
    return dict(
        components=[c.label for c in components],
        output=pixel_sha(after),
        switching_px=int(changes(after, no_last).sum()),
        eye_overlap=0 if len(components) == 2 else None,
        prior=pixel_sha(no_last),
        parent=pixel_sha(start),
        reopen=0,
        undo=0,
        redo=0,
    )


def prove(key):
    t = time.monotonic()
    stem = next(stem for stem, group in PAIRS.items() if key.startswith(group + "-"))
    folder = WORK / "composites" / key
    target = ROOT / key
    target.mkdir()
    verify(folder)
    base, gaze, again = reopen(folder / "edit.ora")
    entry = read(SLOTS / "manifest.json")["stems"][stem]
    check(pixel_sha(base) == entry["parent"], "Unregistered eye parent")
    blink = patch_for(stem, "blink")
    check(
        pixel_sha(compose(base, [blink])) == entry["slots"]["blink"]["after"], "Blink slot reconstruction"
    )
    evidence = {
        "gaze_with_blink": blocked(base, [gaze, blink]),
        "wrong_digest": blocked(base, [replace(blink, parent="0" * 64)]),
        "wrong_camera": blocked(base, [patch_for("front" if stem == "desk" else "desk", "blink")]),
        "wrong_slot_on_same_support": blocked(base, [gaze, replace(blink, occupies=("cheek",))]),
    }
    available = entry["slots"]
    completed = {}
    lips = []
    roi = entry["roi"]
    for label in MOUTHS:
        if label in available:
            lips.append(patch_for(stem, label))
            check(pixel_sha(compose(base, [lips[-1]])) == available[label]["after"], "Bad mouth")
    baseline = time.monotonic() - t
    dispatch = time.monotonic()
    for lip in lips:
        report = project(target, base, [gaze, lip], lip.label, roi)
        check(report["prior"] == pixel_sha(again), "Gaze trace changed")
        completed[lip.label] = report
    controls = {}
    other = time.monotonic()
    if lips:
        evidence["two_mouths"] = blocked(base, lips)
        if key.endswith("-flat-1729"):
            for lip in lips:
                controls[lip.label] = project(target, base, [blink, lip], "blink-" + lip.label, roi)
    else:
        evidence["borrowed_mouth"] = blocked(base, [gaze, patch_for("front", "mouth-half")])
        if key.endswith("-flat-1729"):
            controls["blink"] = project(target, base, [blink], "blink", roi)
    info = dict(
        at=utc(),
        key=key,
        stem=stem,
        checks=evidence,
        control=controls,
        reason=None if completed else "no mouth registered for this base",
        combinations=completed,
        prior_replay_s=baseline,
        apply_and_verify_s=other - dispatch,
        total_s=time.monotonic() - t,
        model_calls=0,
        novel_art=False,
    )
    save(target / "test.json", info)
    seal(target)
    print(key, len(completed), "with existing mouth", len(controls), "controls")
    return info


def run():
    verify(SLOTS)
    verify(ROOT / "history")
    keys = settled()
    reports = {}
    for key in keys:
        folder = ROOT / key
        if (folder / "SHA256.json").exists():
            verify(folder)
            reports[key] = read(folder / "test.json")
        else:
            reports[key] = prove(key)
    save(
        ROOT / "results.json",
        dict(
            at=utc(),
            reports=reports,
            model_calls=0,
            note="New combinations only. Replay, slots and original generation are counted separately.",
        ),
    )
    shutil.copyfile(__file__, ROOT / "source.py")
    seal(ROOT)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["prepare", "run"])
    cmd = p.parse_args()
    (import_slots if cmd.mode == "prepare" else run)()
