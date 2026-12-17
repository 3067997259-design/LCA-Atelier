"""Separate latent masking, codec drift, sampler bleed and editorial paste-back."""

import time
import shutil

from PIL import Image
import numpy as np

from .session import WORK, check, save, seal, utc
from .ledger import finished
from .evidence import artifact, result
from .plates import rgb


def compare(a, b, area):
    delta = np.max(np.abs(a.astype(np.int16) - b.astype(np.int16)), axis=2)[area]
    if not delta.size:
        return dict(pixels=0, changed=0)
    return dict(
        pixels=int(delta.size),
        changed=int((delta > 0).sum()),
        mean=float(delta.mean()),
        ge8=int((delta >= 8).sum()),
        ge32=int((delta >= 32).sum()),
        max=int(delta.max()),
        p99=float(np.percentile(delta, 99)),
    )


def inspect(key):
    p = artifact(key)
    stage = p.parents[1]
    audit = result(key)["audit"]
    src = stage / "input"
    if not (src / "mask.png").is_file():
        return dict(masked=False)
    base = rgb(Image.open(src / "base.png"))
    raw = rgb(Image.open(p))
    mask = np.asarray(Image.open(src / "mask.png").convert("L"))
    codec = rgb(Image.open(p.parent / "codec_00001_.png"))
    outside = mask == 0
    summary = dict(
        masked=True,
        latent=audit["masked_delta"],
        pixel_raw_vs_codec=compare(raw, codec, outside),
        pixel_raw_vs_base=compare(raw, base, outside),
        compression=compare(codec, base, outside),
    )
    check(
        summary["pixel_raw_vs_codec"]["changed"] == audit["changed_outside_mask_vs_codec"],
        "Recheck differs",
    )
    if key.startswith(("glance-", "think-")):
        d = WORK / "composites" / key
        mode = key.rsplit("-", 1)[0]
        prep = WORK / "edits-v3" / mode
        if d.is_dir():
            cap = np.asarray(Image.open(prep / "cap.png")) > 0

            def read_crop(path):
                return rgb(Image.open(path))

            final = read_crop(d / "crop.png")
            original = read_crop(prep / "crop.png")
            summary["crop_raw_vs_codec"] = compare(
                read_crop(d / "raw.png"), read_crop(d / "codec.png"), ~cap
            )
            summary["crop_raw_vs_original"] = compare(read_crop(d / "raw.png"), original, ~cap)
            summary["crop_final_vs_original"] = compare(final, original, ~cap)
            summary["crop_final_inside_vs_original"] = compare(final, original, cap)
            check(not summary["crop_final_vs_original"]["changed"], "Changes in protected region")
    return summary


def conclude():
    t = time.monotonic()
    rows = {}
    for k, r in finished().items():
        if r["kind"] == "sample":
            rows[k] = inspect(k)
    d = WORK / "boundary-review"
    d.mkdir()
    save(
        d / "report.json",
        dict(
            at=utc(),
            seconds=time.monotonic() - t,
            jobs=rows,
            metric="Maximum absolute channel difference on 8-bit RGB. Source alpha verified by native editor. Mask==0 at 1024 or complement of native 300 cap.",
        ),
    )
    shutil.copyfile(__file__, d / "source.py")
    seal(d)
    print(len(rows), "all completed samples checked")


if __name__ == "__main__":
    conclude()
