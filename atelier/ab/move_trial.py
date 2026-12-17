"""Check whether aligned flat deltas survive two actual kinds of face revision.

Reuses sealed pictures. Each isolated reader gets old actions and the two
neutral frames as RGBA bytes, and reports displacements before the comparison
step sees target actions. Report numeric errors only. No new picture files.
"""

from collections import defaultdict
import argparse
import json
import shutil
from statistics import median
import subprocess
import sys
import tempfile
import time
from zipfile import ZipFile

import cv2
import numpy as np
from PIL import Image

from ..common import verify
from . import move_probe as engine
from .parts_player import Project
from .session import WORK, check, digest, save, read, seal, utc, scoped

HOME = WORK / "revision-test"
LOCK = HOME / "move-contract"
OLD = WORK / "exploration/second-take"
NEW = WORK / "exploration/cast-01"
KIT = WORK / "exports/kit-01"
BOOK = HOME / "contract/protocol.json"
COMPARE = WORK / "exports/proof-01/trial.json"
DOMAINS = ("face", "iris")
METHODS = ("idle", "copy", "add", "move_copy", "move_add")


def freeze():
    check(not LOCK.exists(), "Protocol present")
    LOCK.mkdir()
    shutil.copyfile(engine.__file__, LOCK / "locate.py")
    shutil.copyfile(__file__, LOCK / "score.py")
    save(
        LOCK / "protocol.json",
        dict(
            at=utc(),
            labels=read(BOOK)["label"],
            probe=digest(LOCK / "locate.py"),
            score=digest(LOCK / "score.py"),
            inputs={
                p.relative_to(WORK).as_posix(): digest(p)
                for p in (OLD / "SHA256.json", NEW / "SHA256.json", BOOK, KIT / "qingxi.zip", COMPARE)
            },
            question="Can the same flat-picture controller reuse its archived expression patches on an updated neutral alone? Compare every non-neutral shared cue, on the same 9 identified candidates. Post-hoc inspection of two real, non-blind editions.",
            treatments=dict(
                face="Earlier unguided shape to the revised face. Six former cues per parent, neutral excluded. The eyelid, sight, mouth and rendering rules also changed. This is not an ablation of geometry.",
                iris="Same corrected parent to its released default iris tint. Eleven non-neutral cues. The tint is active only while the eye is visible.",
            ),
            boundaries="New process with a denied-file audit hook per domain and candidate. Only two neutral frames and source exposures. Derive coordinates solely from visible deltas and template correlation. Store all decisions before scoring. No ORA, angle, names, masks, target expressions, landmarks or target hashes provided to the reader.",
            locked_methods=list(METHODS),
            method="No-op control, old action RGB replacement only at changed pixels, or add signed RGBA change to new neutral, saturate bytes. Both applied at identical coordinates and registered per component. 1% radius joins nearby differences, 0.8% margin for the old neutral template. Match within 10% of image size. Use integer translation only when correlation >=0.4 and gain >0.02. A collision between moved fragments invalidates that result.",
            evidence="Exact equality. Count errors >8. Sum maximum absolute channel errors relative to the unedited target parent, ratio median by family and action. Also count any update inside designated fixed hair, chin and pin pixels. Zero difference vs the unchanged target cannot count as acting. No interpretation as a quality or adoption score.",
            note="The new gestures were authored before this check. A failure to reconstruct a changed drawing rule is not evidence that a pose is unreadable. No fresh authored cue, training or sampler use.",
        ),
    )
    seal(LOCK)
    print("registered", digest(LOCK / "SHA256.json"))


def plan():
    cv2.setNumThreads(1)
    cv2.ocl.setUseOpenCL(False)
    verify(LOCK)
    params = read(LOCK / "protocol.json")
    check(
        digest(engine.__file__) == params["probe"] and digest(__file__) == params["score"],
        "Controller changed",
    )
    for path, sha in params["inputs"].items():
        check(digest(scoped(WORK, path)) == sha, "Changed inputs")
    return params["labels"]


def archive(z, key):
    spec = json.loads(z.read("sheet.json"))["plates"][key]
    return Project(z.read("plates/" + key + ".ora"), spec)


def image(folder, cue):
    with Image.open(folder / (cue + ".png")) as im:
        raw = np.asarray(im.convert("RGBA"))
    check(engine.digest(raw) == read(folder / "cast.json")["steps"][cue]["rendered"], "Different exposure")
    return raw


def frames(domain, k, label, package):
    check(domain in DOMAINS, "Unknown comparison")
    before = (OLD if domain == "face" else NEW) / k
    original = image(before, "listen")
    next_face = (
        image(NEW / k, "listen") if domain == "face" else np.asarray(archive(package, label).pose("listen"))
    )
    check(not np.array_equal(original, next_face), "Missing revision")
    cues = [name for name in read(before / "cast.json")["steps"] if name != "listen"]
    check(len(cues) == (6 if domain == "face" else 11), "Missing gesture")
    return before, original, next_face, cues


def packet(inputs, temp):
    before, src, dest, cues = inputs
    h, w = src.shape[:2]
    blob = bytearray((json.dumps([2 + len(cues), h, w]) + "\n").encode())
    blob.extend(src.tobytes())
    blob.extend(dest.tobytes())
    for cue in cues:
        blob.extend(image(before, cue).tobytes())
    call = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", str(LOCK / "locate.py")],
        input=blob,
        cwd=temp,
        capture_output=True,
        timeout=90,
    )
    end = time.time()
    check(call.returncode == 0, call.stderr[-580:].decode("utf8", "replace"))
    r = json.loads(call.stdout)
    check(r["guard"] == "blocked" and len(r["rows"]) == len(cues), "Packet mismatch")
    return dict(**r, finished=end, exit=call.returncode, order=cues)


def submit(tag):
    t = time.monotonic()
    labels = plan()
    out = scoped(HOME, tag)
    out.mkdir()
    workers = {}
    with ZipFile(KIT / "qingxi.zip") as z, tempfile.TemporaryDirectory(prefix="replay-coord-") as tmp:
        for domain in DOMAINS:
            for k, label in labels.items():
                name = domain + "-" + label
                r = packet(frames(domain, k, label, z), tmp)
                save(out / (name + ".json"), r)
                workers[name] = {f: r[f] for f in ("pid", "exit", "guard", "finished")}
            print(domain, len(workers), flush=True)
    save(
        out / "receipt.json",
        dict(at=utc(), rule=digest(LOCK / "SHA256.json"), seconds=time.monotonic() - t, workers=workers),
    )
    seal(out)


def points(before, after, gesture, offsets):
    check(
        engine.digest(before) == offsets["source"]
        and engine.digest(after) == offsets["next"]
        and engine.digest(gesture) == offsets["action"],
        "Reference mismatch",
    )
    diff = engine.difference(before, gesture)
    check(int(diff.sum()) == offsets["pixels"] > 0, "Missing source delta")
    all_sites = []
    for (y, x), row in zip(engine.masks(diff), offsets["parts"], strict=True):
        check(len(y) == row["n"], "Mask mismatch")
        dx, dy = row["offset"]
        all_sites.append((y, x, y + dy, x + dx))
    y, x, yy, xx = (np.concatenate(v) for v in zip(*all_sites, strict=True))
    h, w = diff.shape
    check(0 <= yy.min() and yy.max() < h and 0 <= xx.min() and xx.max() < w, "Out of frame")
    return y, x, yy, xx


def compute(before, after, gesture, sites, target, protected):
    y, x, yy, xx = sites
    height, width = before.shape[:2]
    collision = np.unique(yy * width + xx).size != len(yy)
    target_change = engine.difference(target, after)
    check(target_change.any(), "Target action missing")
    check(not np.any(target_change & protected), "Reference changed protected regions")
    ty, tx = np.where(target_change)
    # All omitted sites are analytically unchanged for all five controls.
    union = np.unique(np.concatenate((y * width + x, yy * width + xx, ty * width + tx)))
    oy, ox = np.divmod(union, width)
    check(oy.max() < height, "Bad coordinates")
    parent = after[oy, ox]
    expected = target[oy, ox].astype(np.int16)
    lock = protected[oy, ox]
    signed = gesture[y, x].astype(np.int16) - before[y, x]
    check(np.array_equal(before[y, x] + signed, gesture[y, x]), "Source recovery drift")
    outcome = {}
    for method in METHODS:
        shift = method.startswith("move_")
        if shift and collision:
            outcome[method] = None
            continue
        d = np.searchsorted(union, (yy * width + xx) if shift else (y * width + x))
        proposal = parent.copy()
        if method.endswith("copy"):
            proposal[d] = gesture[y, x]
        elif method.endswith("add"):
            proposal[d] = np.clip(parent[d] + signed, 0, 255)
        else:
            check(method == "idle", "Unregistered prediction")
        error = np.abs(proposal - expected).max(axis=1)
        total = int(error.sum())
        delta = np.any(proposal != parent, axis=1)
        outcome[method] = dict(
            wrong=int(np.sum(error > 0)),
            over_8=int(np.sum(error > 8)),
            error=total,
            ratio=(1.0 if method == "idle" else total / outcome["idle"]["error"]),
            protected=int(np.sum(delta & lock)),
            edited=int(delta.sum()),
        )
    return outcome


def summary(records):
    result = {}
    for m in METHODS:
        v = [r[m] for r in records if r[m] is not None]
        result[m] = dict(
            n=len(records),
            valid=len(v),
            exact=sum(i["wrong"] == 0 for i in v),
            lock_fail=sum(i["protected"] > 0 for i in v),
            lock_total=sum(i["protected"] for i in v),
            median_wrong=median(i["wrong"] for i in v) if v else None,
            median_over_8=median(i["over_8"] for i in v) if v else None,
            better=sum(i["ratio"] < 1 for i in v),
            lower_half=sum(i["ratio"] < 0.5 for i in v),
            median_ratio=median(i["ratio"] for i in v) if v else None,
        )
    return result


def grade(tag, result):
    t = time.monotonic()
    labels = plan()
    src = scoped(HOME, tag)
    verify(src)
    meta = read(src / "receipt.json")
    check(meta["rule"] == digest(LOCK / "SHA256.json"), "Different contract")
    out = scoped(HOME, result)
    out.mkdir()
    refs = {s["key"]: s["hashes"] for s in read(COMPARE)["rows"]}
    rows = {}
    counts = {}
    with ZipFile(KIT / "qingxi.zip") as z:
        for domain in DOMAINS:
            by_cue = defaultdict(list)
            for k, label in labels.items():
                folder, a, b, cues = frames(domain, k, label, z)
                project = archive(z, label) if domain == "iris" else None
                lock = np.zeros(a.shape[:2], bool)
                for region in ("chin", "hair", "pin"):
                    with Image.open(NEW / k / ("scope-" + region + ".png")) as im:
                        lock |= np.asarray(im) > 0
                name = domain + "-" + label
                decisions = read(src / (name + ".json"))
                check(cues == decisions["order"], "Sequence drift")
                rows[name] = {}
                for cue, proposal in zip(cues, decisions["rows"], strict=True):
                    current = image(folder, cue)
                    sites = points(a, b, current, proposal)
                    target = image(NEW / k, cue) if domain == "face" else np.asarray(project.pose(cue))
                    check(
                        engine.digest(target) == refs[label][cue]["source" if domain == "face" else "iris"],
                        "Different cue",
                    )
                    record = compute(a, b, current, sites, target, lock)
                    rows[name][cue] = record
                    by_cue[cue].append(record)
            counts[domain] = dict(
                all=summary([r for v in by_cue.values() for r in v]),
                cues={k: summary(v) for k, v in by_cue.items()},
            )
            print(
                domain,
                {
                    m: [
                        r["exact"],
                        r["valid"],
                        round(r["median_ratio"], 4) if r["median_ratio"] is not None else None,
                        r["lock_fail"],
                    ]
                    for m, r in counts[domain]["all"].items()
                },
                flush=True,
            )
    save(out / "details.json", rows)
    save(
        out / "report.json",
        dict(
            at=utc(),
            protocol=digest(LOCK / "SHA256.json"),
            proposals=digest(src / "SHA256.json"),
            counts=counts,
            seconds_grade=time.monotonic() - t,
            seconds_submit=meta["seconds"],
        ),
    )
    seal(out)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=("freeze", "submit", "grade"))
    p.add_argument("tag", nargs="?", default="move-raw-01")
    p.add_argument("--result", default="move-check-01")
    options = p.parse_args()
    if options.action == "freeze":
        freeze()
    elif options.action == "submit":
        submit(options.tag)
    else:
        grade(options.tag, options.result)
