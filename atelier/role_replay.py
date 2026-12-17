"""One-command offline assembly for the calibrated sketch only. No new model calls."""

from pathlib import Path
from time import perf_counter
import argparse
import shutil
from .common import new_run, read, save, digest, seal, verify
from .c_measure import evidence, need
from .roles import (
    intake,
    body,
    design,
    portrait,
    turn,
    study,
    motion_test,
    sheet,
    collect,
)

REFERENCE = "20261214T142636Z-02d-origin-c19b75569a"
PROOF = "20261214T145154Z-02d-first-89135e9d52"
FROZEN = "20261214T151456Z-02d-package-42da1f25bb"


def keep_first(wardrobe):
    # Preserve the actual pre-correction image. It is copied only into the review package.
    old = evidence(PROOF, "02d-first")
    info = read(old / "study.json")
    previous = evidence(info["wardrobe"], "02d-wardrobe")
    a, b = [read(f / "design.json") for f in (wardrobe, previous)]
    for data in [a, b]:
        for key in ("body", "intake", "script"):
            data.pop(key)
    need(a == b, "Historical drawing mismatch")
    proof = new_run("02d-first")
    for name in ("first.png", "first.svg"):
        shutil.copyfile(old / name, proof / name)
        need(digest(old / name) == digest(proof / name), "Proof copy")
    save(
        proof / "study.json",
        dict(
            wardrobe=wardrobe.name,
            original=old.name,
            issues=info["issues"],
            use="Historical copy for review only",
        ),
    )
    seal(proof)
    return proof


def check(name):
    run = evidence(name, "02d-package")
    manifest = collect.reopen(run)
    need(digest(run / "Qingxi.zip") == read(run / "receipt.json")["zip"], "ZIP changed")
    print("Verified members", collect.check_zip(run / "Qingxi.zip", manifest))
    return run


def rebuild():
    if not motion_test.KRITA.is_file():
        raise RuntimeError("Check local Krita installation")
    baseline = evidence(FROZEN, "02d-package")
    begin = perf_counter()
    stages = []

    def run(part, fn, *args):
        start = perf_counter()
        out = fn(*args)
        count = verify(out)
        stages.append(
            dict(
                stage=part,
                run=out.name,
                files=count,
                seconds=round(perf_counter() - start, 3),
            )
        )
        return out

    a = run("A", intake.build, REFERENCE, True)
    b = run("B", body.build, a.name)
    c = run("C", design.build, b.name)
    prior = run("history", keep_first, c)
    d = run("D", portrait.build, c.name, prior.name)
    e = run("E", turn.build, d.name)
    h = run("F-extra", study.build, e.name)
    f = run("F", motion_test.build, e.name)
    s = run("G-sheet", sheet.build, f.name)
    pack = run("G", collect.build, s.name, h.name)
    candidates = {}
    for ext in (".png", ".svg", ".jpg"):

        def keys(path):
            return sorted(f.name for f in path.glob("*" + ext))

        names = keys(baseline)
        need(names and names == keys(pack), "Missing output")
        for name in names:
            need(
                digest(pack / name) == digest(baseline / name),
                "Reassembly mismatch " + name,
            )
        candidates[ext] = len(names)
    report = new_run("02d-replay")
    save(
        report / "result.json",
        dict(
            reference=FROZEN,
            repeat=pack.name,
            verified=candidates,
            notes="first.png is copied by design. PNG, SVG and JPEG bytes including sheet, portrait, scene are compared. Metadata, native project files and archive bytes may vary.",
            stages=stages,
            seconds=round(perf_counter() - begin, 3),
            script=digest(Path(__file__)),
        ),
    )
    seal(report)
    print("REPRODUCED", report.name, verify(report))
    return report


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument(
        "--rebuild",
        action="store_true",
        help="Run the local renderer and isolated Krita batch exports",
    )
    if a.parse_args().rebuild:
        rebuild()
    else:
        check(FROZEN)
