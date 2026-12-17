"""Transfer tests. The two image workers have no access to previous variants."""

import argparse
import time
import shutil
from pathlib import Path
import numpy as np
from PIL import Image

from ..canvas import read_ora, render
from ..common import verify
from .session import WORK, read, save, seal, check, utc, digest
from .facemap import register, provisional, face_parts, native
from .acting import pose, limits
from .plates import (
    save_ora,
    pixel_sha,
    get_guide,
    rgb,
    quant,
    rgba,
    feather,
    soften_inner,
    combine,
    changes,
    thumbnail,
    diff_plate,
    grow,
)
from .graphs import lookup

T = WORK / "transfer"
PARENT = T / "parent"
PACK = T / "library"


def backproject(a, geo, im):
    return native(a.astype(np.uint8), geo, im.size, True) > 0


def parts_layers(parent, geo, regions):
    # Support planes partition the original. They do not hallucinate occluded
    # skin or hidden strands. Those must be solved during an actual expression.
    pixels = rgb(parent)
    vis = np.ones(pixels.shape[:2], bool)
    layers = []
    for key in (
        "mouth",
        "gold",
        "brow0",
        "brow1",
        "iris0",
        "iris1",
        "lid0",
        "lid1",
        "cheek0",
        "cheek1",
        "window0",
        "window1",
        "hair",
        "skin",
    ):
        keep = backproject(regions[key], geo, parent) & vis
        if keep.any():
            layers.append((key, rgba(pixels, keep * 255)))
            vis &= ~keep
    return [("residual", rgba(pixels, vis * 255)), *layers]


def build_parent():
    from .blind import select

    t = time.monotonic()
    k, kind, path = select()
    if k is None:
        print("No eligible parent")
        return
    verify(path.parent)
    parent = Image.open(path).convert("RGBA")
    PARENT.mkdir(parents=True)
    parent.save(PARENT / "parent.png")
    desc = dict(
        at=utc(),
        source=path.relative_to(WORK).as_posix(),
        name=k,
        kind=kind,
        slant=kind != "front",
        origin=digest(path),
        parent=pixel_sha(parent),
        user_adoption=None,
        editing_eligibility_only=True,
    )
    save(PARENT / "receipt.json", desc)
    seal(PARENT)
    geo = register(parent, desc["slant"])
    a = provisional(parent, geo)
    details, mat = face_parts(a, geo)
    PACK.mkdir(parents=True)
    np.savez_compressed(PACK / "parts.npz", **mat)
    for name in ("facemap", "transfer", "acting", "motion", "graphite", "parts", "frontcheck"):
        shutil.copyfile(Path(__file__).with_name(name + ".py"), PACK / (name + ".py"))
    rebuilt = save_ora(PACK, "parts", parts_layers(parent, geo, mat))
    check(pixel_sha(rebuilt) == desc["parent"], "Parent was not recovered from layer payloads")
    display = Image.fromarray(a).convert("RGBA")
    for color, fields in [
        ((79, 139, 172), ("brow0", "brow1")),
        ((185, 78, 67), ("iris0", "iris1")),
        ((76, 143, 125), ("mouth", "lid0", "lid1")),
        ((204, 129, 31), ("gold",)),
    ]:
        for label in fields:
            display.alpha_composite(rgba(color, 165 * mat[label]))
    display.save(PACK / "locator.png")
    Image.fromarray(a).save(PACK / "normalized.png")
    save(
        PACK / "meta.json",
        dict(
            at=utc(), parent=pixel_sha(parent), details=details, geometry=geo, wall_s=time.monotonic() - t
        ),
    )
    seal(PACK)
    print(k, kind, "parts ready")


def from_bundle():
    verify(PACK)
    meta = read(PACK / "meta.json")
    size, parts = read_ora(PACK / "parts.ora")
    parent = render(size, parts)
    check(meta["parent"] == pixel_sha(parent), "Parent bundle drift")
    with np.load(PACK / "parts.npz", allow_pickle=False) as f:
        mat = {k: f[k] for k in f.files}
    a = provisional(parent, meta["geometry"])
    check(
        pixel_sha(Image.fromarray(a)) == pixel_sha(Image.open(PACK / "normalized.png")),
        "Coordinate mismatch",
    )
    return parent, meta["geometry"], a, meta["details"], mat


def from_flat():
    verify(PARENT)
    parent = Image.open(PARENT / "parent.png").convert("RGBA")
    record = read(PARENT / "receipt.json")
    geo = register(parent, record["slant"])
    a = provisional(parent, geo)
    details, mat = face_parts(a, geo)
    return parent, geo, a, details, mat


def key_for(action, arm):
    check(action in ("eyes", "relief") and arm in ("flat", "layers"), "Wrong variant")
    return f"{action}-{arm}-3141"


def guide(action, arm):
    k = key_for(action, arm)
    t = time.monotonic()
    parent, geo, a, details, mat = from_bundle() if arm == "layers" else from_flat()
    load_s = time.monotonic() - t
    cap = limits(mat, action)
    if arm == "layers":
        draft, details_used = pose(a, mat, details, geo, action)
    else:
        draft, details_used = a, {}
    mask = feather(grow(cap, 6), 4.2)
    alpha = soften_inner(cap, 7.3)
    if arm == "layers":
        # Let the sampler shade the gesture rather than erase its full structure.
        mask *= 1.0 - 0.18 * feather(cap, 5.2)
    check((mask > 0.53).sum() > 780 and not (cap & mat["gold"]).any(), "Insufficient edit surface")
    if action == "eyes":
        check(not (cap & mat["mouth"]).any(), "Gaze must leave mouth unchanged")
    valid = backproject(cap, geo, parent)
    guard = backproject(mat["gold"], geo, parent)
    mouth = backproject(mat["mouth"], geo, parent)
    check(not (valid & guard).any(), "Clip intersects edit surface")
    preview = combine(parent, Image.fromarray(native(draft, geo, parent.size)), quant(valid * 255))
    material = dict(
        base=Image.fromarray(draft),
        mask=Image.fromarray(quant(mask * 255)),
        alpha=Image.fromarray(quant(alpha * 255)),
        scope=Image.fromarray(quant(cap * 255)),
    )
    info = dict(
        arm=arm,
        task=action,
        source="bundle" if arm == "layers" else "plain",
        parent=pixel_sha(parent),
        parent_size=parent.size,
        geometry=geo,
        details=details_used,
        load_s=load_s,
        build_s=time.monotonic() - t,
    )
    area = T / "prepared" / k
    area.mkdir(parents=True)
    preview.save(area / "proposed.png")
    for name, m in (("scope", valid), ("pin", guard), ("mouth", mouth)):
        Image.fromarray(quant(m * 255)).save(area / (name + ".png"))
    save(area / "request.json", info)
    seal(area)
    get_guide([k], k, material, info)
    print(k, "editable", int(valid.sum()), "duration", round(time.monotonic() - t, 3))


def check_guides():
    verify(PACK)
    results = []
    for action in ("eyes", "relief"):
        src = []
        for arm in ("flat", "layers"):
            k = key_for(action, arm)
            p = T / "prepared" / k
            g = WORK / "guides" / k
            verify(p)
            verify(g)
            q = read(p / "request.json")
            src.append([q["parent"], q["geometry"], digest(p / "scope.png"), digest(g / "alpha.png")])
            check(
                read(g / "guide.json")["at"] >= read(PACK / "meta.json")["at"], "Prior packaging required"
            )
        check(src[0] == src[1], "Unmatched scopes")
        results.append(dict(action=action, scope=src[0][2], parent=src[0][0]))
    save(T / "pair-check.json", dict(at=utc(), matches=results))
    print("paired")


def composite(k):
    from .evidence import artifact

    j = lookup(k)
    check(k == key_for(j["group"], j["arm"]), "Unexpected trial")
    g = WORK / "guides" / k
    p = T / "prepared" / k
    for folder in (g, p, PARENT):
        verify(folder)
    c = read(p / "request.json")
    check(read(T / "pair-check.json")["matches"][0]["parent"] == c["parent"], "Parent mismatch")
    t = time.monotonic()
    base = Image.open(PARENT / "parent.png").convert("RGBA")
    check(c["parent"] == pixel_sha(base), "Wrong parent")
    # Mapping only the change avoids a second interpolation of the native
    # background. Use the exact same alpha cap and projection in both arms.
    raw = rgb(Image.open(artifact(k)))
    geo = c["geometry"]
    projected = native(raw, geo, base.size)
    delta = backproject(np.asarray(Image.open(g / "scope.png")) > 0, geo, base)
    cap = np.asarray(Image.open(p / "scope.png")) > 0
    check(np.array_equal(cap, delta), "Mask reprojection changed")
    alpha = native(np.asarray(Image.open(g / "alpha.png")), geo, base.size)
    alpha[~cap] = 0
    draft = Image.open(p / "proposed.png").convert("RGBA")
    box = Image.fromarray(quant(cap * 255)).getbbox()
    d = T / k
    d.mkdir()
    stack = [
        ("parent", base),
        ("expression guide", draft, False),
        ("requested edit", rgba(projected, alpha)),
    ]
    out = save_ora(d, "edit", stack)
    changed = changes(out, base)
    pin = np.asarray(Image.open(p / "pin.png")) > 0
    mouth = np.asarray(Image.open(p / "mouth.png")) > 0
    check(not (changed & ~cap).any() and not (changed & pin).any(), "Change outside authorized area")
    if j["group"] == "eyes":
        check(not (changed & mouth).any(), "Unrequested mouth change")
    diff_plate(out, base, 3).save(d / "delta-x3.png")
    thumbnail(out, 390).save(d / "thumbnail.png")
    info = dict(
        at=utc(),
        execution_s=time.monotonic() - t,
        key=k,
        receipt=digest(artifact(k)),
        parent=pixel_sha(base),
        final=pixel_sha(out),
        bounds=box,
        edit=int(changed.sum()),
        outside=int((changed & ~cap).sum()),
        pin_change=int((changed & pin).sum()) if pin.any() else None,
        pin_support_px=int(pin.sum()),
        mouth_change=int((changed & mouth).sum()),
        allowed=int(cap.sum()),
        changed_from_guide=int(changes(out, draft).sum()),
    )
    save(d / "report.json", info)
    seal(d)
    print(k, "changed", info["edit"], "outside", info["outside"])


def undo():
    from .replay import retry_pair

    result = {}
    for arm in ("flat", "layers"):
        paths = [T / key_for(task, arm) / "edit.ora" for task in ("eyes", "relief")]
        if not all(p.exists() for p in paths):
            result[arm] = None
            continue
        for p in paths:
            verify(p.parent)
        data = retry_pair(*paths)
        for p, member in zip(paths, ("initial", "after"), strict=True):
            check(data[member] == read(p.parent / "report.json")["final"], "Playback differs")
        result[arm] = data
    save(T / "switch.json", dict(at=utc(), model_calls=0, arms=result))
    print(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["pack", "arm", "check", "composite", "undo"])
    parser.add_argument("items", nargs="*")
    args = parser.parse_args()
    if args.mode == "pack":
        build_parent()
    elif args.mode == "arm":
        guide(*args.items)
    elif args.mode == "check":
        check_guides()
    elif args.mode == "composite":
        for key in args.items:
            composite(key)
    else:
        undo()
