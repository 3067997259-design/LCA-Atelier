"""Where could source ink survive the last compositing step?

This diagnostic runs after scoring. It checks the actual proposal, registered
fragments and masks against the input files in each request. At the same raw
prediction it measures the direct contribution of the final paste only. It
cannot attribute or subtract anything learnt through the conditioning path.
"""

import argparse
import shutil
import time

import numpy as np
from PIL import Image

from ..common import verify
from .session import WORK, check, utc, seal, save, read, scoped, digest
from .evidence import artifact
from .register import fit, marks, mesh, paper_draft
from .plates import feather, rgb, quant


def blend(foreground, background, mask):
    """Opaque inputs. The mask is the weight of the foreground."""
    a = mask.astype(np.uint32)[..., None]
    return ((foreground * a + background * (255 - a) + 127) // 255).astype(np.uint8)


def tally(region, mask):
    weights = mask[region]
    check(len(weights) > 0, "Empty region")
    return dict(
        pixels=int(region.sum()),
        locked=int((weights == 0).sum()),
        max_prediction=int((weights == 255).sum()),
        min_prediction=int(weights.min()),
        mean_prediction=float(weights.mean() / 255),
        mean_back_fraction=float(1 - weights.mean() / 255),
    )


def setup():
    d = WORK / "registration"
    g = WORK / "guides/partial"
    verify(d)
    verify(g)
    saved = read(d / "report.json")
    solution, fitted = fit(marks())
    check(fitted["selected_yaw"] == saved["fit"]["selected_yaw"], "Changed orientation")
    ink, trust, _, triangles = mesh(marks(), solution)
    check(len(triangles) == len(saved["triangles"]), "Changed faces")
    r, ground, _, x, y, pin = paper_draft(solution)
    check(np.array_equal(r, np.array(Image.open(d / "region-id.png"))), "Regions drifted")
    check(np.array_equal(trust, np.array(Image.open(d / "transferable.png"))), "Coverage changed")
    allowed = (x > -0.25) & (x < 0.97) & (y > -0.50) & (y < 0.39)
    allowed |= (np.abs(x) < 0.19) & (np.abs(y - solution["frontal"]["lips"][1]) < 0.082)
    allowed |= (x > 0.07) & (x < 0.46) & (y > -0.92) & (y < -0.35)
    allowed &= (r > 0) & (trust > 0)
    survival = feather(allowed, 3) * ink / 255
    strong = survival > 0.20
    check(int(strong.sum()) == saved["surviving_px"], "Changed registered ink")
    fragments = np.asarray(Image.open(d / "fragments.png"))
    check(np.array_equal(fragments[..., 3], quant(survival * 195)), "Saved ink alpha drift")
    paint = quant(ground)
    guide = rgb(Image.open(g / "base.png"))
    check(np.array_equal(guide, blend(fragments[..., :3], paint, fragments[..., 3])), "Guide mismatch")
    mask = np.asarray(Image.open(g / "mask.png").convert("L"))
    ocular = (np.abs(x) < 0.96) & (np.abs(y) < 0.34)
    regions = dict(
        figure=r > 0,
        background=r == 0,
        face=r == 4,
        pin=pin,
        eyes_window=ocular,
        fragment=fragments[..., 3] > 0,
        strong=strong,
        strong_eyes=strong & ocular,
    )
    mids = (
        np.array(saved["origin"])
        + np.mean([solution["frontal"][v] for v in ("L_lash", "R_lash")], axis=0) * saved["pixels_per_unit"]
    )
    return mask, regions, guide, paint, mids


def stats(diff):
    v = diff.reshape(-1)
    return dict(
        changed=int((v > 0).sum()),
        over_8=int((v > 8).sum()),
        over_32=int((v > 32).sum()),
        mean=float(np.mean(v)),
        max=int(v.max()),
    )


def sample(k, mask, regions, guide, ground, mid, sight):
    shot = artifact(k)
    input_dir = shot.parents[1] / "input"
    for f in ("base", "mask", "regions", "depth"):
        check(
            digest(input_dir / (f + ".png")) == digest(WORK / "guides/partial" / (f + ".png")),
            "Different guide",
        )
    actual = np.array(Image.open(shot.parent / "actual_mask_00001_.png").convert("L"))
    offset = actual.astype(np.int16) - mask
    lost = (mask > 0) != (actual > 0)
    check(np.max(np.abs(offset)) <= 1 and not (lost & regions["figure"]).any(), "Mismatch over the figure")
    raw = rgb(Image.open(shot))
    result = rgb(Image.open(WORK / "portraits" / k / "portrait.png"))
    check(np.array_equal(result, blend(raw, guide, mask)), "Not the actual compositor")

    def delta(a, b):
        return np.abs(a.astype(np.int16) - b).max(axis=-1)

    strong = regions["strong"]
    # Evaluate the channel formula only at known fragment support. Do not
    # generate an alternate portrait, score it, or alter any input.
    formula = blend(raw[strong], ground[strong], mask[strong])
    contribution = delta(result[strong], formula)
    q = sight["contour"]
    dx, dy = np.asarray(q["mid"]) - mid
    return dict(
        label=sight["case"],
        reconstructed_mismatch_px=0,
        export_mask_offset_minmax=[int(offset.min()), int(offset.max())],
        support_mismatches=int(lost.sum()),
        mask_level_mismatches=np.unique(mask[lost]).tolist(),
        preview_level_mismatches=np.unique(actual[lost]).tolist(),
        support_mismatches_figure=0,
        raw_vs_final_figure=stats(delta(raw[regions["figure"]], result[regions["figure"]])),
        strong_direct_effect=stats(contribution),
        axis=dict(
            estimate=q["mid"],
            estimate_dx=float(dx),
            estimate_dy=float(dy),
            distance=float(np.hypot(dx, dy)),
            tilt=q["tilt"],
            quality=q["grade"],
        ),
    )


def run(name):
    t = time.monotonic()
    d = scoped(WORK / "review", name)
    d.mkdir(exist_ok=False)
    mask, regions, guide, paint, mid = setup()
    stats0 = {k: tally(v, mask) for k, v in regions.items()}
    readings = read(WORK / "exploration/sight-01/check.json")["rows"]
    batch = {
        k: sample(k, mask, regions, guide, paint, mid, q)
        for k, q in sorted(readings.items())
        if k.startswith(("A2-Q1-", "A2-Q2-"))
    }
    check(len(batch) == 6, "Incomplete control group")
    report = dict(
        at=utc(),
        seconds=time.monotonic() - t,
        claim="Recoverability in final compositor only. No counterfactual inference about synthesis.",
        definition="strong uses the original float support > .20 before 8-bit alpha. Ocular is the existing rectangular eyelid editing window. Mask 255 means raw prediction supplies the entire final pixel.",
        landmarks="Guide uses the two upper-lash anchor points. Output uses the midpoint of estimated lid contours. Not ground-truth landmarks.",
        guide_lid_mid=mid.tolist(),
        weights=stats0,
        cases=batch,
    )
    save(d / "report.json", report)
    shutil.copyfile(__file__, d / "source.py")
    seal(d)
    print(
        {k: v for k, v in stats0.items() if k in ("strong", "strong_eyes", "figure", "pin", "background")}
    )
    for k, v in batch.items():
        print(k, v["strong_direct_effect"], round(v["axis"]["distance"], 1))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("tag")
    run(p.parse_args().tag)
