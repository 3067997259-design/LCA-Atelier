"""A confound check, outside the registered 8-shot trial.

Ask what a flat editor would do if it also had the motion solver. No inference.
Audit the exact input pair, and separately measure the CPU path to the *next*
guide with cold re-detection, a disk ORA bundle, and the same open parts.
"""

import gc
import shutil
import statistics
import time
import sys

import numpy as np
from PIL import Image

from ..common import verify
from . import archive
from .session import source, WORK, check, save, seal, utc, manifest
from .parts import features, labels_for
from .plates import pixel_sha, changes, quant
from .blind import reveal
from .edits import fixed_mask
from .motion import allowed, warp
from .replay import settled


def from_bitmap(stem):
    base = Image.open(source(stem)).convert("RGBA")
    crop = Image.open(source(stem + "_crop")).convert("RGB")
    roi = manifest()["crop_xywh"][stem + "_crop"]
    face = features(crop)
    masks = labels_for(crop, face)
    return base, crop, dict(roi=roi), face, masks


def same_edit(bundle, task):
    base, crop, parent, face, mats = bundle
    cap = allowed(crop, face, mats, task)
    draft, params = warp(crop, face, mats, task, cap)
    noise = Image.fromarray(quant(255 * fixed_mask(cap, mats, True, task)))
    material = (
        draft.resize((1024, 1024), Image.Resampling.LANCZOS),
        noise.resize((1024, 1024), Image.Resampling.BILINEAR),
    )
    return dict(
        crop=crop,
        draft=draft,
        scope=Image.fromarray(cap.astype(np.uint8) * 255),
        actual_input=material[0],
        actual_mask=material[1],
        stats=params,
    )


def compare(group, stem, output):
    tic = time.perf_counter()
    layers = archive.load(stem)
    cached_cost = time.perf_counter() - tic
    fromdisk = same_edit(layers, group)
    fresh = same_edit(from_bitmap(stem), group)
    desk = WORK / "edits-v3" / (group + "-layers")
    guides = WORK / "guides" / ("v3-" + group + "-layers-1729")
    verify(desk)
    verify(guides)
    correspondence = {
        "crop": desk / "crop.png",
        "draft": desk / "draft.png",
        "scope": desk / "cap.png",
        "actual_input": guides / "base.png",
        "actual_mask": guides / "mask.png",
    }
    metrics = {}
    for piece, path in correspondence.items():
        expected = Image.open(path)
        metrics[piece] = dict(
            source=str(path.relative_to(WORK).as_posix()),
            ORA_vs_original=int(changes(fromdisk[piece], expected).sum()),
            flat_vs_original=int(changes(fresh[piece], expected).sum()),
            ORA_vs_flat=int(changes(fromdisk[piece], fresh[piece]).sum()),
        )
    for k, state in [("fresh", fresh), ("cached", fromdisk)]:
        state["draft"].save(output / (group + "-" + k + ".png"))
    return dict(group=group, source=stem, cache_read_s=cached_cost, tools=metrics, warp=fresh["stats"])


def timings(group, stem, repeats):
    """File system likely warm. No encoder, model or compositing in these timings."""
    tic = time.perf_counter()
    loaded = archive.load(stem)
    read_once = time.perf_counter() - tic

    def cold():
        return same_edit(from_bitmap(stem), group)

    def disk():
        return same_edit(archive.load(stem), group)

    def ram():
        return same_edit(loaded, group)

    choices = dict(recompute=cold, reopen=disk, resident=ram)
    results = {k: [] for k in choices}
    # Rotate the order and include both directions. Warm up first.
    target = ram()
    h = pixel_sha(target["actual_input"])
    for fn in choices.values():
        fn()
    for i in range(repeats):
        order = list(choices)
        order = order[i % 3 :] + order[: i % 3]
        if i % 2:
            order.reverse()
        for k in order:
            gc.collect()
            start = time.perf_counter_ns()
            data = choices[k]()
            dt = (time.perf_counter_ns() - start) * 1.0e-9
            check(h == pixel_sha(data["actual_input"]), "Changed during CPU timing")
            results[k].append(dt)

    def stats(a):
        return dict(median=statistics.median(a), minimum=min(a), maximum=max(a), times=a)

    return dict(
        at=utc(),
        group=group,
        cache_load_s=read_once,
        times={k: stats(v) for k, v in results.items()},
        scope="same motion guide only, warm OS cache. File decode included where appropriate. No model, no ORA write.",
    )


def process(speed=False):
    imprints = settled()
    verify(WORK / "replay")
    for group in ["glance", "think"]:
        reveal(group)
    target = WORK / "exploration" / ("cpu-times" if speed else "cpu-inputs")
    target.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(__file__, target / "reference.py")
    started = time.monotonic()
    rows = {}
    for g, stem in [("glance", "desk"), ("think", "front")]:
        note = timings(g, stem, 12) if speed else compare(g, stem, target)
        rows[g] = note
        if speed:
            print(g, {k: round(v["median"], 3) for k, v in note["times"].items()})
        else:
            print(g, [(k, v["ORA_vs_flat"], v["flat_vs_original"]) for k, v in note["tools"].items()])
    save(
        target / "result.json",
        dict(
            at=utc(),
            seconds=time.monotonic() - started,
            model_calls=0,
            posthoc=True,
            pairs=imprints,
            rows=rows,
        ),
    )
    seal(target)


if __name__ == "__main__":
    check(sys.argv[1:] in ([], ["--timings"]), "Expected no flags or --timings")
    process(bool(sys.argv[1:]))
