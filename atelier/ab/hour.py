"""Rebuild exactly the first hour from dated receipts, excluding deadline drift."""

from datetime import datetime
import shutil
from PIL import Image

from .session import WORK, read, check, save, digest, seal, T0, utc
from .ledger import journal
from .blind import board
from .evidence import artifact


def relative(s):
    return round(datetime.fromisoformat(s).timestamp() - T0, 2)


def record():
    snapshot = read(WORK / "t60m.json")
    events = [e for e in journal() if e["stamp"] <= T0 + 3600]
    success = [e for e in events if e["phase"] == "success"]
    attempts = {e["key"]: e["stamp"] - T0 for e in events if e["phase"] == "debit"}
    images = {e["key"]: artifact(e["key"]) for e in success if e["kind"] == "sample"}
    extra = [
        ("original-ink flat", "flat/flat.png", "flat/report.json", "when"),
        ("value", "value/A1-color-1729/value.png", "value/A1-color-1729/report.json", "when"),
        ("front proposal", "guides/partial/base.png", "guides/partial/guide.json", "at"),
        (
            "desk guide only",
            "edits-v3/glance-layers/draft.png",
            "edits-v3/glance-layers/report.json",
            "completed",
        ),
        (
            "front guide only",
            "edits-v3/think-layers/draft.png",
            "edits-v3/think-layers/report.json",
            "completed",
        ),
        ("prop proposal", "scene/proposal.png", "scene/report.json", "at"),
    ]
    material = {}
    for name, p, r, k in extra:
        if p not in snapshot["entries"] or r not in snapshot["entries"]:
            continue
        stamp = relative(read(WORK / r)[k])
        if stamp <= 3600:
            material[name] = dict(seconds=stamp, relative=p)
    ready = {k: Image.open(WORK / v["relative"]) for k, v in material.items()}
    for k, v in images.items():
        check(v.relative_to(WORK).as_posix() in snapshot["entries"], "File not in first hour")
        ready[k] = Image.open(v)
    d = WORK / "first-hour"
    d.mkdir()
    board(d / "proof.png", ready, 4, 284)
    shutil.copyfile(__file__, d / "source.py")
    data = dict(
        written=utc(),
        snapshot=digest(WORK / "t60m.json"),
        observer_delay_s=snapshot["elapsed_s"] - 3600,
        exact_cutoff=T0 + 3600,
        attempts=attempts,
        ready={r["key"]: r["stamp"] - T0 for r in success},
        samples=list(images),
        material=material,
        complete_set=False,
        qualification="Inventory only. First user adoption, complete project and production reuse are not inferred.",
    )
    save(d / "inventory.json", data)
    seal(d)
    print(data["samples"], data["observer_delay_s"], [(k, v["seconds"]) for k, v in material.items()])


if __name__ == "__main__":
    record()
