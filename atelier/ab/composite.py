"""One compositor for both B arms. Frozen before any B sample."""

import sys
import time
import shutil
import numpy as np
import cv2
from PIL import Image

from ..common import verify
from .session import WORK, source, read, check, save, utc, digest, seal
from .evidence import artifact
from .graphs import lookup
from .archive import load
from .plates import pixel_sha, rgb, rgba, quant, soften_inner, save_ora, changes, diff_plate, thumbnail


def small(frame):
    return Image.open(frame).convert("RGB").resize((300, 300), Image.Resampling.LANCZOS)


def preserve_paint(draft, raw, codec, cap):
    """A separate ablation: keep guide geometry and reapply only weak tone."""
    a, b, c = [rgb(q).astype(np.float32) for q in (draft, raw, codec)]
    resid = b - c
    v = cv2.GaussianBlur(resid, (0, 0), 1.8)
    gate = soften_inner(cap, 5) * np.clip((55.0 - np.abs(v).mean(axis=2)) / 36.0, 0, 1)
    # Keep large new shapes out. This version cannot invent a new gaze.
    return Image.fromarray(quant(a + 0.5 * gate[:, :, None] * v))


def reconstruct(key):
    job = lookup(key)
    arm = job["arm"]
    group = job["group"]
    t = time.monotonic()
    d = WORK / "composites" / key
    d.mkdir(parents=True, exist_ok=False)
    src = WORK / "edits-v3" / f"{group}-{arm}"
    verify(src)
    desc = read(src / "report.json")
    name = desc["key"]
    x, y, w, h = desc["roi"]
    rect = (x, y, x + w, y + h)
    if arm == "layers":
        base, crop, _, _, mats = load(name)
    else:
        base = Image.open(source(name)).convert("RGBA")
        crop = Image.open(source(name + "_crop")).convert("RGB")
        mats = {}
    check(pixel_sha(base) == desc["parent"], "Wrong parent")
    cap = np.array(Image.open(src / "cap.png")) > 0
    draft = Image.open(src / "draft.png").convert("RGB")
    shot = artifact(key)
    raw = small(shot)
    codec = small(shot.parent / "codec_00001_.png")
    # Identical direct compositor on the two arms. All unmerged evidence stays visible.
    alpha = soften_inner(cap, 3.9)
    patch = rgba(rgb(raw), alpha * 255)
    placed = Image.new("RGBA", base.size)
    placed.paste(patch, (x, y))
    draft_full = base.copy()
    draft_full.paste(draft, (x, y))
    stack = [("parent", base), ("motion guide · diagnostic", draft_full, False), ("requested edit", placed)]
    out = save_ora(d, "edit", stack)
    final = out.crop(rect)
    delta = changes(base, out)
    inside = np.zeros_like(delta)
    inside[y : y + h, x : x + w] = cap
    check(not (delta & ~inside).any(), "Changed pixels outside permitted edit")
    check(not (changes(crop, final) & mats.get("mouth", np.zeros_like(cap))).any(), "Mouth moved")
    toned = preserve_paint(draft, raw, codec, cap)
    check(not (changes(crop, toned) & ~cap).any(), "Tone escaped scope")
    toned.save(d / "tone-only.png")
    final.save(d / "crop.png")
    raw.save(d / "raw.png")
    codec.save(d / "codec.png")
    thumbnail(out, 440).save(d / "thumbnail.png")
    diff_plate(crop, final).save(d / "delta-x3.png")
    diff_plate(codec, raw).save(d / "raw-delta-x3.png")
    shutil.copyfile(__file__, d / "procedure.py")
    info = dict(
        at=utc(),
        job=key,
        elapsed_s=time.monotonic() - t,
        arm=arm,
        group=group,
        parent=desc["parent"],
        guide=digest(src / "SHA256.json"),
        model=digest(shot),
        pixels=pixel_sha(out),
        image_size=base.size,
        authorized_px=int(inside.sum()),
        edit_px=int(delta.sum()),
        outside_px=int((delta & ~inside).sum()),
        changed_vs_draft=int(changes(draft, final).sum()),
        raw_outside_vs_codec_px=int((changes(raw, codec) & ~cap).sum()),
        raw_outside_vs_original_px=int((changes(raw, crop) & ~cap).sum()),
        tone_edit_px=int(changes(toned, crop).sum()),
        coverage=float(delta.sum() / inside.sum()),
    )
    save(d / "receipt.json", info)
    seal(d)
    print(
        key,
        "changed",
        info["edit_px"],
        "outside",
        info["outside_px"],
        "raw_vs_codec_outside",
        info["raw_outside_vs_codec_px"],
    )


if __name__ == "__main__":
    for key in sys.argv[1:]:
        reconstruct(key)
