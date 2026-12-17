"""Limited post-hoc access to *static assets only*. No app, runtime,
settings, saved games, scripts or service. Source bundle lock required first.
"""

from pathlib import Path

from PIL import Image

from ..common import verify
from .session import WORK, read, digest, check, scoped, manifest
from .replay import settled
from .blind import reveal


def barrier():
    folder = WORK / "replay"
    verify(folder)
    stamp = read(folder / "seal-b.json")
    check(
        len(stamp["composites"]) == 8
        and stamp["composites"] == settled()
        and all(stamp["composites"].values()),
        "Unsealed B results",
    )
    result = {"sealed": digest(folder / "seal-b.json")}
    for g in ("glance", "think"):
        notes = reveal(g)
        check(len(notes) == 6, "Missing committed image read")
        result[g] = digest(WORK / "decisions" / g / "read.json")
    return result


def static_files():
    barrier()
    items = manifest()["sources"]
    character = Path(items["desk"]["path"]).parent.parent
    retouch = Path(items["desk_crop"]["path"]).parent
    root = scoped(character, "deltas")
    return (
        root,
        scoped(root, "manifest.json"),
        {
            "desk": scoped(retouch, "desk-writing_calm__look-up.png"),
            "front": scoped(retouch, "facing-user_think.png"),
        },
    )


def inspect():
    folder, index, old = static_files()
    for name, p in old.items():
        print(name, p.name, p.is_file())
        if p.is_file():
            with Image.open(p) as img:
                print(img.mode, img.size)
    check(index.is_file(), "No parts manifest")
    v = read(index)
    print("index", type(v), list(v)[:12])
    if isinstance(v, dict):
        for k, a in v.items():
            print(
                k,
                type(a).__name__,
                len(a) if isinstance(a, (list, dict)) else "",
                list(a)[:8] if isinstance(a, dict) else "",
            )


if __name__ == "__main__":
    inspect()
