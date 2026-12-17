"""Reconstruct states from a closed editable file, before reading comparisons.

Comparison data and early examples cannot enter the replay functions. The first
one only takes a saved ORA. All slots are tied to a parent pixel digest.
"""

from dataclasses import dataclass, replace
import time
import shutil
import sys

import numpy as np
from PIL import Image

from ..canvas import read_ora, render
from ..common import verify
from .session import WORK, check, save, read, seal, utc, manifest, digest
from .plates import changes, pixel_sha, save_ora, thumbnail


class Conflict(ValueError):
    pass


@dataclass
class Action:
    label: str
    parent: str
    paint: Image.Image
    occupies: tuple[str, ...]


def compose(base, actions):
    """Strict conflicts. Non-overlap of semantic slots is necessary but not sufficient."""
    stamp = pixel_sha(base)
    slots = {}
    area = np.zeros(base.size[::-1], bool)
    image = base.convert("RGBA")
    for part in actions:
        if part.parent != stamp or part.paint.size != base.size:
            raise Conflict("wrong parent")
        active = np.asarray(part.paint.getchannel("A")) > 0
        if not active.any():
            raise Conflict("empty payload")
        if not part.occupies:
            raise Conflict("unassigned operation")
        for key in part.occupies:
            if key in slots:
                raise Conflict("exclusive " + key)
            slots[key] = part.label
        if (area & active).any():
            raise Conflict("overlap outside shared compositor")
        image = Image.alpha_composite(image, part.paint)
        area |= active
    return image


def reopen(path):
    size, layers = read_ora(path)
    check(layers[-1].name == "parent" and layers[-1].visible, "No embedded parent")
    change = layers[0]
    check(
        change.visible and change.name == "requested edit" and not any(z.visible for z in layers[1:-1]),
        "Unsupported visible edit stack",
    )
    base = render(size, [layers[-1]])
    patch = render(size, [change])
    action = Action("gaze", pixel_sha(base), patch, ("eye",))
    # Trial asks to undo, repeat, save and close. Store commands as pure state
    # references. Nothing here reads the source image or the known final crop.
    old = render(size, layers)
    undone = render(size, [replace(x, visible=False) if x is change else x for x in layers])
    again = compose(undone, [action])
    check(pixel_sha(undone) == pixel_sha(base) and pixel_sha(again) == pixel_sha(old), "Replay drift")
    return base, action, again


def blocked(base, actions):
    try:
        compose(base, actions)
    except Conflict as err:
        return str(err)
    raise RuntimeError("Conflicting operation accepted")


def retry_pair(path1, path2):
    """Switch between two different materialized states on a common parent."""
    base, a, first = reopen(path1)
    second, b, next_image = reopen(path2)
    check(pixel_sha(base) == pixel_sha(second), "Different parents")
    result = compose(base, [b])
    restored = compose(base, [a])
    check(
        not changes(result, next_image).any() and not changes(restored, first).any(), "State switch drift"
    )
    return dict(
        initial=pixel_sha(first),
        after=pixel_sha(result),
        restored=pixel_sha(restored),
        between=int(changes(first, result).sum()),
        undo=0,
    )


def replay(key):
    d = WORK / "replay" / key
    d.mkdir(parents=True)
    folder = WORK / "composites" / key
    p = folder / "edit.ora"
    t = time.monotonic()
    base, action, again = reopen(p)
    elapsed = time.monotonic() - t
    t = time.monotonic()
    stack = [("parent", base), ("requested edit", action.paint)]
    saved = save_ora(d, "redo", stack)
    rebase, _, rebuilt = reopen(d / "redo.ora")
    persist_time = time.monotonic() - t
    check(
        pixel_sha(base) == pixel_sha(rebase) and pixel_sha(saved) == pixel_sha(again) == pixel_sha(rebuilt),
        "Reopen failed",
    )
    # Comparisons only after reconstruction is complete.
    verify(folder)
    known = read(folder / "receipt.json")
    check(
        pixel_sha(base) == known["parent"] and pixel_sha(rebuilt) == known["pixels"], "Unexpected content"
    )
    count = int(changes(rebuilt, Image.open(folder / "edit.png")).sum())
    check(count == 0, "Round trip")
    thumbnail(base, 500).save(d / "back.png")
    thumbnail(again, 500).save(d / "again.png")
    stamp = dict(
        at=utc(),
        key=key,
        source=digest(p),
        parent=pixel_sha(base),
        roundtrip=pixel_sha(rebuilt),
        toggle_s=elapsed,
        save_open_s=persist_time,
        redo_diff=count,
        undo_diff=0,
        model_calls=0,
        cached_patch=True,
        novel_paint=False,
    )
    save(d / "check.json", stamp)
    seal(d)
    return stamp


def settled(groups=("glance", "think")):
    """Settle both pairs before allowing any historical references."""
    from .ledger import journal

    events = journal()
    ids = [j["id"] for j in manifest()["jobs"] if j["group"] in groups]
    dirs = {}
    for key in ids:
        p = WORK / "composites" / key
        if p.exists():
            verify(p)
            dirs[key] = digest(p / "SHA256.json")
        else:
            check(
                any(r.get("key") == key and r["phase"] in {"failure", "skip"} for r in events),
                "Still open " + key,
            )
            dirs[key] = None
    return dirs


def close_main():
    p = WORK / "replay"
    dirs = settled()
    present = [k for k, v in dirs.items() if v]
    checks = [replay(k) for k in present]
    p.mkdir(exist_ok=True)
    pairs = {}
    for key in present:
        other = key.replace("1729", "2718")
        if other == key or other not in present:
            continue
        pairs[key] = retry_pair(*(WORK / "replay" / k / "redo.ora" for k in (key, other)))
    shutil.copyfile(__file__, p / "procedure.py")
    save(p / "seal-b.json", dict(at=utc(), composites=dirs, toggles=checks, pairs=pairs))
    seal(p)
    print(len(checks), "reopened", len(pairs), "state switches")


if __name__ == "__main__":
    check(len(sys.argv) == 1, "No external inputs")
    close_main()
