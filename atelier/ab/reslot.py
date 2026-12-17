"""Reassign exclusive, opaque ink between layers of a verified ORA, in memory.

The saved item is a reversible list of edits to ownership plus preconditions.
The old archival ORA and every visible pixel stay unchanged. This is a small
example of what a versioned correction should carry across engine restarts.
"""

from dataclasses import replace
from io import BytesIO
from hashlib import sha256
import json
import argparse
import time
import shutil
import numpy as np
from ..canvas import read_ora, write_ora, render
from ..common import verify
from .session import WORK, scoped, digest, check, save, read, seal, utc

BASE = "base · unassigned pixels"
MOUTH = "mouth"


def stamp(size, layers):
    check(len({plane.name for plane in layers}) == len(layers), "Ambiguous layer name")
    body = [
        list(size),
        [
            [
                plane.name,
                plane.x,
                plane.y,
                plane.visible,
                float(plane.opacity),
                plane.image.mode,
                list(plane.image.size),
                sha256(plane.image.tobytes()).hexdigest(),
            ]
            for plane in layers
        ],
    ]
    return sha256(json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf8")).hexdigest()


def pixel(layer, x, y):
    if 0 <= x - layer.x < layer.image.width and 0 <= y - layer.y < layer.image.height:
        return layer.image.getpixel((x - layer.x, y - layer.y))
    return None


def change(size, layers, edits, back=False):
    """Validate the whole transaction before copying any touched plane."""
    active = {plane.name: plane for plane in layers}
    check(len(active) == len(layers) and len(edits), "Ambiguous layers or no edits")
    check(
        all(plane.image.mode == "RGBA" and plane.visible and plane.opacity == 1.0 for plane in layers),
        "Need visible RGBA layers",
    )
    before, after = ("after", "before") if back else ("before", "after")
    occupied = set()
    names = set()
    for op in edits:
        x, y = op["xy"]
        check(type(x) is int and type(y) is int and 0 <= x < size[0] and 0 <= y < size[1], "Point outside")
        check((x, y) not in occupied, "Duplicate point")
        occupied.add((x, y))
        refs = op[before]
        move = op[after]
        check(set(refs) == set(move) == {BASE, MOUTH} and set(refs) <= set(active), "Wrong assignment")
        for name in refs:
            check(tuple(refs[name]) == pixel(active[name], x, y), "Unexpected source sample")
        unrelated = [pixel(plane, x, y) for plane in layers if plane.name not in refs]
        check(not any(v and v[-1] for v in unrelated), "Occlusion conflict")
        for key in refs:
            check(
                len(move[key]) == 4 and all(type(a) is int and 0 <= a < 256 for a in move[key]), "Bad RGBA"
            )
            check(refs[key][3] in (0, 255) and refs[key][3] + move[key][3] == 255, "Not an opaque handover")
        visible = [refs[n] for n in refs if refs[n][3]]
        target = [move[n] for n in move if move[n][3]]
        check(len(visible) == 1 and visible == target, "Would recolor the picture")
        names.update(refs)
    fresh = {n: replace(active[n], image=active[n].image.copy()) for n in names}
    for op in edits:
        x, y = op["xy"]
        for key, item in op[after].items():
            plane = fresh[key]
            plane.image.putpixel((x - plane.x, y - plane.y), tuple(item))
    return [fresh.get(v.name, v) for v in layers]


def apply(size, layers, patch, back=False):
    previous, next_key = ("to", "from") if back else ("from", "to")
    check(stamp(size, layers) == patch[previous], "Not the expected project revision")
    result = change(size, layers, patch["edits"], back)
    check(stamp(size, result) == patch[next_key], "Altered transaction")
    return result


def build(art, props, origin):
    size, layers = read_ora(art)
    active = {plane.name: plane for plane in layers}
    edits = []
    for key, n in [("reject", MOUTH), ("recover", BASE)]:
        target = BASE if n == MOUTH else MOUTH
        for u, v in props[key]:
            x, y = origin[0] + u, origin[1] + v
            before = {k: list(pixel(active[k], x, y)) for k in [MOUTH, BASE]}
            after = {n: before[n][:3] + [0], target: before[n]}
            edits.append(dict(xy=[x, y], before=before, after=after))
    result = change(size, layers, edits)
    return {
        "version": 1,
        "source_sha256": digest(art),
        "edits": edits,
        "from": stamp(size, layers),
        "to": stamp(size, result),
    }


def roundtrip(size, ls):
    raw = BytesIO()
    flat = write_ora(raw, size, ls)
    raw.seek(0)
    sz, out = read_ora(raw)
    check(size == sz and stamp(size, out) == stamp(size, ls), "Encoding changed a layer")
    return out, flat


def diff(left, right):
    check(left.size == right.size, "Geometry drift")
    return int(np.any(np.asarray(left) != np.asarray(right), axis=2).sum())


def prove(name):
    started = time.monotonic()
    plan = WORK / "revision-test/strokes-01"
    root = WORK / "library/desk"
    verify(plan)
    verify(root)
    d = scoped(WORK / "revision-test", name)
    d.mkdir(exist_ok=False)
    art = root / "parts.ora"
    tag = read(plan / "report.json")["views"]["desk"]
    raw = build(art, tag, read(root / "parent.json")["roi"][:2])
    save(d / "desk.delta.json", raw)
    patch = read(d / "desk.delta.json")
    check(patch["source_sha256"] == digest(art), "Different source")
    sz, previous = read_ora(art)
    ref = render(sz, previous)
    altered = apply(sz, previous, patch)
    reopened, flat = roundtrip(sz, altered)
    after = render(sz, reopened)
    restored = apply(sz, reopened, patch, True)
    returned, flat2 = roundtrip(sz, restored)
    mismatch = [diff(ref, v) for v in [flat, after, flat2, render(sz, returned)]]
    check(max(mismatch) == 0 and stamp(sz, returned) == stamp(sz, previous), "Original was not recovered")
    counts = {p.name: diff(p.image, q.image) for p, q in zip(previous, reopened, strict=True)}
    check(sum(counts.values()) == 12 and counts[MOUTH] == counts[BASE] == 6, "Unexpected changes")
    extra = {
        plane.name: plane.image.getchannel("A").histogram()[255]
        for plane in reopened
        if plane.name == MOUTH
    }
    check(extra[MOUTH] == tag["proposed"], "Unexpected ownership count")
    bad = read(d / "desk.delta.json")
    bad["edits"][0]["after"][BASE][0] ^= 1
    other = read_ora(WORK / "library/front/parts.ora")
    rejected = []
    for kind, canvas, ls, delta, reverse in [
        ("other camera", other[0], other[1], patch, False),
        ("second application", sz, reopened, patch, False),
        ("reverse before correction", sz, previous, patch, True),
        ("colour substitution", sz, previous, bad, False),
    ]:
        try:
            apply(canvas, ls, delta, reverse)
        except RuntimeError as exc:
            rejected.append([kind, str(exc)])
        else:
            raise RuntimeError("Failed to refuse " + kind)
    check(
        stamp(sz, previous) == patch["from"] and digest(art) == patch["source_sha256"],
        "Archive was mutated",
    )
    save(
        d / "report.json",
        dict(
            at=utc(),
            seconds=time.monotonic() - started,
            source=art.relative_to(WORK).as_posix(),
            method="Preconditioned reassignment of 6 sites between two exclusive layers. Two in-memory ORA save/loads. Original files untouched.",
            difference=mismatch,
            layers=counts,
            restored_all_rgba=True,
            rejections=rejected,
            edited_positions=len(patch["edits"]),
            sites=extra,
            archive_unchanged=True,
        ),
    )
    shutil.copyfile(__file__, d / "reslot.py")
    seal(d)
    print(counts, mismatch, rejected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("tag")
    prove(parser.parse_args().tag)
