"""Visualise how much of a historical edit was inside this trial's budget.

Diagnostic comparison only. Never expose an older correction to a generator,
a part extractor or a motion solve. Thresholds refer to RGB bytes, not a
perceptual distance or a normative target.
"""

import shutil
import time
import numpy as np
from PIL import Image
from ..common import verify
from .plates import rgb, rgba, grow, quant, pixel_sha
from .session import WORK, utc, save, seal, check, read


def layer(a, color, mask, weight):
    a.alpha_composite(rgba(color, quant(weight * mask)))


def evaluate(name, stem, cutoffs, output):
    historical = WORK / "continuity/history"
    original = Image.open(WORK / "anon" / name / "source.png").convert("RGBA")
    legacy = Image.open(historical / (stem + "-crop.png")).convert("RGBA")
    facts = read(historical / (stem + ".json"))
    check(pixel_sha(legacy) == facts["visible_crop"], "Incorrect historical crop")
    mask = np.asarray(Image.open(WORK / "edits-v3" / (name + "-layers") / "cap.png")) > 0
    other = np.asarray(Image.open(WORK / "edits-v3" / (name + "-flat") / "cap.png")) > 0
    check(np.array_equal(mask, other), "Difference in permitted areas")
    error = np.abs(rgb(legacy).astype(np.int16) - rgb(original))
    change = error.max(axis=2)
    gray = original.convert("L").convert("RGBA")
    under = Image.blend(gray, original, 0.54)
    display = Image.blend(under, Image.new("RGBA", under.size, "#ffffff"), 0.22)
    layer(display, (28, 120, 117), mask, 36)
    layer(display, (26, 108, 107), grow(mask, 1) & ~mask, 130)
    layer(display, (52, 117, 135), (change > 8) & mask, 92)
    layer(display, (200, 48, 66), (change > 8) & ~mask, 230)
    display.save(output / (stem + "-regions.png"))
    important = change > 32
    visible = (change > 8) & ~mask
    if visible.any():
        y, x = np.where(visible)
        bounds = [int(x.min()), int(y.min()), int(x.max()), int(y.max())]
    else:
        bounds = None
    # Report near-boundary effects separately from completely missing areas.
    parts = []
    for thresh in cutoffs:
        need = change > thresh
        n = int(need.sum())
        k = int((need & ~mask).sum())
        parts.append(
            dict(
                threshold=thresh,
                count=n,
                outside=k,
                fraction=k / max(n, 1),
                outside_by_gt_3=int((need & ~grow(mask, 3)).sum()),
                outside_by_gt_8=int((need & ~grow(mask, 8)).sum()),
            )
        )
    check(parts[0]["outside"] == facts["changed_outside_our_limit"], "Mismatched test area")
    return dict(
        thresholds=parts,
        bounds=bounds,
        original=pixel_sha(original),
        actual_mask=int(mask.sum()),
        after=pixel_sha(legacy),
        signal_above_32=int(important.sum()),
        reason="review only, the historical output is not a unique target",
    )


def run():
    t = time.monotonic()
    verify(WORK / "continuity")
    out = WORK / "history-coverage"
    out.mkdir()
    shutil.copyfile(__file__, out / "source.py")
    cases = {}
    for key, stem in [("glance", "desk"), ("think", "front")]:
        data = evaluate(key, stem, [0, 8, 32, 64], out)
        print(key, [(q["count"], q["outside"], q["outside_by_gt_8"]) for q in data["thresholds"]])
        cases[key] = data
    save(
        out / "counts.json",
        dict(
            at=utc(),
            elapsed=time.monotonic() - t,
            cases=cases,
            method="max |RGB byte difference|, strictly greater. Coverage only. Not a model metric.",
        ),
    )
    seal(out)


if __name__ == "__main__":
    run()
