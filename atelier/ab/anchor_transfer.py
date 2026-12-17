"""How constrained was the first positive result? Read old examples with the same worker."""

import argparse
import hashlib
import json
import shutil

import numpy as np

from ..canvas import read_ora
from ..common import verify
from .session import WORK, check, scoped, digest, read, save, utc, seal
from .level import displacement
from .anchor_trial import HOME, WORKER, run, packet, measure
from .evidence import artifact

RULE = HOME / "transfer-contract"
PREVIOUS = WORK / "exploration/second-take"
UNITS = ("listen", "first", "down", "last", "relief", "small_smile", "reading_smile")


def list_packets():
    verify(RULE)
    contract = read(RULE / "protocol.json")
    check(digest(WORKER) == contract["program"], "Changed worker")
    check(digest(PREVIOUS / "SHA256.json") == contract["cast"], "Changed previous cast")
    ids = {}
    mapping = {}

    def add(k, role, path):
        data = hashlib.sha256(packet(path)).hexdigest()
        ids.setdefault(data, (k, role, path))
        mapping[k, role] = data

    for d in sorted(PREVIOUS.glob("A2-*")):
        for cue in UNITS:
            add(d.name, cue, d / (cue + ".png"))
        add(d.name, "uncorrected", WORK / "portraits" / d.name / "portrait.png")
    for k in contract["inputs"]["negatives"]:
        add(k, "absent", artifact(k))
    check(len(mapping) == 76, "Incomplete transfer inputs")
    return ids, mapping


def lip_site(path):
    size, stack = read_ora(path)
    layer = next(v for v in stack if v.name == "mouth")
    a = np.array(layer.image.getchannel("A"), float)
    check(a.sum() > 0 and size == (1024, 1024), "No registered mouth")
    y, x = np.indices(a.shape)
    return [float(layer.x + (x * a).sum() / a.sum()), float(layer.y + (y * a).sum() / a.sum())]


def interpolate(field, x, y):
    i, j = int(x), int(y)
    u = x - i
    v = y - j
    return float(
        np.sum(
            field[j : j + 2, i : i + 2] * np.array([[(1 - u) * (1 - v), u * (1 - v)], [(1 - u) * v, u * v]])
        )
    )


def invert_roll(data, contour, point):
    if not data["corrected"]:
        return point
    mx, my, proof = displacement((1024, 1024), contour, data["jaw"], data["amplitude"])
    check(proof == data["transform"], "Did not reproduce the original rigid correction")
    return [interpolate(field, *point) for field in (mx, my)]


def score(rawdir, d):
    verify(rawdir)
    ids, mapping = list_packets()
    verify(PREVIOUS)
    rolls = read(WORK / "exploration/roll-02/report.json")["rows"]
    sight = read(WORK / "exploration/sight-01/check.json")["rows"]
    before = read(WORK / "exploration/lip-01/result.json")["observations"]
    trimmed = read(WORK / "exploration/trim-03/report.json")["rows"]
    preds = [json.loads(s) for s in (rawdir / "predictions.jsonl").read_text(encoding="utf8").splitlines()]
    check([v["sha256"] for v in preds] == sorted(ids), "Missing predictions")
    check(digest(rawdir / WORKER.name) == digest(WORKER), "Not the original detector")
    observations = {v["sha256"]: v for v in preds}
    d.mkdir(exist_ok=False)
    references = {}
    positives = []
    absent = []
    for (k, pose), sha in sorted(mapping.items()):
        row = observations[sha]
        found = {m: row[m] for m in ("original", "bracket")}
        if pose == "absent":
            absent.append(dict(head=k, found=found))
            continue
        if k not in references:
            point = lip_site(PREVIOUS / k / "acting.ora")
            expected = [before[k]["cx"], before[k]["cy"]]
            error = float(np.linalg.norm(np.subtract(point, expected)))
            check(error < 0.1, "Mouth layer does not encode the same slot")
            if trimmed[k]["attempt"]:
                from PIL import Image

                clip = np.asarray(
                    Image.open(WORK / "exploration/trim-03" / (k + "-scope.png")).convert("L")
                )
                x, y = [round(z) for z in point]
                check(not clip[y - 18 : y + 19, x - 28 : x + 29].any(), "Clip adjustment and mouth overlap")
            previous = invert_roll(rolls[k], sight[k]["contour"], point)
            references[k] = dict(
                unadjusted=previous,
                rehearsed=point,
                stored_delta=error,
                roll=rolls[k]["corrected"],
                case=sight[k]["case"],
            )
        target = references[k]["unadjusted" if pose == "uncorrected" else "rehearsed"]
        errors = {
            m: None if p is None else float(np.linalg.norm(np.subtract(p, target)))
            for m, p in found.items()
        }
        positives.append(dict(head=k, pose=pose, packet=sha, found=found, target=target, errors=errors))
    groups = dict(
        uncorrected=[v for v in positives if v["pose"] == "uncorrected"],
        previous=[v for v in positives if v["pose"] != "uncorrected"],
        rolled=[v for v in positives if v["pose"] == "uncorrected" and references[v["head"]]["roll"]],
    )
    results = {k: {m: measure(rows, m) for m in ["original", "bracket"]} for k, rows in groups.items()}
    bad = {k: sum(r["found"][k] is not None for r in absent) for k in ("original", "bracket")}
    old = {
        json.loads(v)["sha256"]
        for v in (HOME / "anchor-rgb-01/predictions.jsonl").read_text(encoding="utf8").splitlines()
    }
    save(d / "rows.json", positives)
    report = dict(
        at=utc(),
        rules=digest(RULE / "SHA256.json"),
        packets=len(ids),
        assigned=len(mapping),
        exact_overlap_with_corrected=len(set(ids) & old),
        previous_refs=references,
        wrong_on_negative=bad,
        negatives=absent,
        counts=results,
        elapsed=read(rawdir / "proof.json"),
        limit="Pre-feedback mouth slot made with original lip_data. No new artist landmark. A tilt reference is transported by a known mapping. 63 old poses describe only nine heads. Cues may share identical pixels. Four empty controls use original generated still lifes.",
    )
    save(d / "report.json", report)
    shutil.copyfile(__file__, d / "analysis.py")
    seal(d)
    print(len(mapping), len(ids), report["exact_overlap_with_corrected"], bad)
    for group, methods in results.items():
        for m, v in methods.items():
            print(group, m, v["n"], v["within_2"], v["within_4"], v["over_8"], v["missed"], v["worst"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("trial")
    p.add_argument("score", nargs="?")
    args = p.parse_args()
    source = scoped(HOME, args.trial)
    if args.score:
        score(source, scoped(HOME, args.score))
    else:
        run(source, list_packets()[0], RULE, __file__)
