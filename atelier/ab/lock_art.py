"""Freeze all completed painting branches before revealing the held colour file.

Checks the pictures and scoring decisions actually on disk. Earlier author
and developer exposure to historical references is disclosed separately.
"""

import argparse
import shutil

from ..common import verify
from .session import WORK, ROOT, read, save, scoped, seal, manifest, digest, check, utc

REGISTER = WORK / "post-a-seal.json"
HELD = WORK / "held"
FIXED = (
    "frozen",
    "flat",
    "value",
    "fullcanvas",
    "ink-review",
    "registration",
    "a2-control",
    "donors",
    "portraits",
    "transfer",
    "transfer-rules",
    "decisions",
    "verdict",
    "replay",
    "rehearsal",
    "intermission",
    "exports",
    "feedback-01.json",
    "probe-result.json",
)


def register():
    check(not HELD.exists() and not REGISTER.exists(), "Already froze or revealed")
    check(not read(WORK / "verdict/screening.json")["a"]["expand_hypothesis"], "Review the gate")
    check(read(WORK / "exports/proof-01/summary.json")["checked"] == 333, "Missing portable proof")
    chosen = list(FIXED) + ["exploration/" + p.name for p in (WORK / "exploration").iterdir() if p.is_dir()]
    items = {}
    for k in sorted(chosen):
        folder = scoped(WORK, k)
        check(folder.exists(), "Missing " + k)
        if folder.is_file():
            items[k] = digest(folder)
        elif (folder / "SHA256.json").is_file():
            verify(folder)
            items[k + "/SHA256.json"] = digest(folder / "SHA256.json")
        else:
            for p in sorted(folder.rglob("*")):
                if p.is_file():
                    items[p.relative_to(WORK).as_posix()] = digest(p)
    save(
        REGISTER,
        dict(
            at=utc(),
            entries=items,
            opened_by_trial=False,
            task="freeze raw and development images before in-session comparison to historical colour",
            prior="developer previously saw the author-supplied colour reference in conversation",
            reference_sha256=manifest()["sources"]["painted"]["sha256"],
        ),
    )
    print("frozen", len(items))


def verify_art():
    rows = read(REGISTER)
    for name, expected in rows["entries"].items():
        p = scoped(WORK, name)
        check(digest(p) == expected, "Artwork drift " + name)
        if p.name == "SHA256.json":
            verify(p.parent)
    print("verified", len(rows["entries"]))


def reveal():
    verify_art()
    check(not HELD.exists(), "Reference already present")
    entry = manifest()["sources"]["painted"]
    original = scoped(ROOT, entry["path"])
    check(entry["role"] == "review_only" and digest(original) == entry["sha256"], "Unverified reference")
    HELD.mkdir()
    shutil.copyfile(original, HELD / "painted.jpg")
    check(digest(HELD / "painted.jpg") == entry["sha256"], "Different historical colour file")
    save(
        HELD / "admission.json",
        dict(at=utc(), role="final review only", frozen=digest(REGISTER), reference=entry["sha256"]),
    )
    seal(HELD)
    print("opened only after register", utc())


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["register", "reveal", "verify"])
    args = p.parse_args()
    {"register": register, "reveal": reveal, "verify": verify_art}[args.action]()
