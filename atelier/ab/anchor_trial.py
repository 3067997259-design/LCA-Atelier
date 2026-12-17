"""The parent side of a read-only comparison. Reference is opened after predictions."""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image
from ..canvas import read_ora
from ..common import verify
from .portrait_player import STATES, CLOSED
from .session import WORK, check, utc, save, read, scoped, digest, seal

HOME = WORK / "revision-test"
CAST = WORK / "exploration/cast-01"
CONTRACT = HOME / "anchor-contract"
WORKER = Path(__file__).with_name("anchor_probe.py")


def packet(path):
    with Image.open(path) as im:
        check(im.size == (1024, 1024), "Different canvas")
        return im.convert("RGB").tobytes()


def register():
    verify(CONTRACT)
    protocol = read(CONTRACT / "protocol.json")
    check(digest(CAST / "SHA256.json") == protocol["inputs"]["sha"], "Unexpected source package")
    files = {}
    for d in sorted(CAST.glob("A2-*")):
        for name in protocol["inputs"]["states"]:
            path = d / (name + ".png")
            sha = hashlib.sha256(packet(path)).hexdigest()
            check(sha not in files, "Repeated full-frame input")
            files[sha] = (d.name, name, path)
    check(len(files) == protocol["inputs"]["n"], "Missing input")
    return files


def run(d, files=None, contract=CONTRACT, extra_driver=None, encode=packet):
    t = time.monotonic()
    d.mkdir(exist_ok=False)
    if files is None:
        files = register()
    if extra_driver:
        shutil.copyfile(extra_driver, d / "transfer.py")
    shutil.copyfile(WORKER, d / WORKER.name)
    shutil.copyfile(__file__, d / "driver.py")
    command = [sys.executable, "-I", "-B", "-u", str(WORKER)]
    with (d / "stderr.txt").open("xb") as log, (d / "predictions.jsonl").open("xb") as out:
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log) as job:
            try:
                meta = json.loads(job.stdout.readline())
                check(meta["guard"] == "blocked", "Unrestricted access")
                for sha in sorted(files):
                    _, _, path = files[sha]
                    raw = encode(path)
                    check(hashlib.sha256(raw).hexdigest() == sha, "PNG changed")
                    job.stdin.write(raw)
                    job.stdin.flush()
                    answer = job.stdout.readline()
                    check(json.loads(answer)["sha256"] == sha, "Missing or mismatched observation")
                    out.write(answer)
                    out.flush()
                job.stdin.close()
                check(job.wait(timeout=20) == 0, "Worker exit error")
            finally:
                if job.poll() is None:
                    job.kill()
                    job.wait(timeout=20)
    save(
        d / "proof.json",
        dict(
            at=utc(),
            seconds=time.monotonic() - t,
            worker=meta,
            items=len(files),
            exit=job.returncode,
            send="RGB24, 1024 square, no names",
            frozen=digest(contract / "SHA256.json"),
        ),
    )
    seal(d)
    print(d.name, len(files), job.returncode)


def layer_centre(path):
    (w, h), stack = read_ora(path)
    check(w == h == 1024, "Wrong layer canvas")
    sites = []
    for layer in stack:
        if layer.name.startswith("lip "):
            a = np.asarray(layer.image.getchannel("A"), float)
            check(a.sum() > 0, "Empty lip layer")
            x = (np.arange(a.shape[1]) @ a.sum(axis=0)) / a.sum()
            y = (np.arange(a.shape[0]) @ a.sum(axis=1)) / a.sum()
            sites.append((float(x + layer.x), float(y + layer.y)))
    check(len(sites) == 4, "Missing a lip state")
    target = np.median(sites, axis=0)
    return target, sites, float(np.max(np.linalg.norm(np.asarray(sites) - target, axis=1)))


def measure(rows, method):
    items = [(row["head"], row["pose"], row["errors"][method]) for row in rows]
    found = [v for _, _, v in items if v is not None]
    by_head = {}
    for name, _, value in items:
        by_head.setdefault(name, []).append(value)
    worst = max([(v, h, p) for h, p, v in items if v is not None], default=None)
    ok_heads = [h for h, e in by_head.items() if all(v is not None and v <= 4 for v in e)]
    return dict(
        n=len(rows),
        detected=len(found),
        missed=len(rows) - len(found),
        within_2=sum(v <= 2 for v in found),
        within_4=sum(v <= 4 for v in found),
        over_8=sum(v > 8 for v in found),
        median=float(np.median(found)) if found else None,
        worst=worst,
        max=max(found, default=None),
        parents=len(by_head),
        all_within_4=ok_heads,
    )


def score(rawdir, d):
    started = time.monotonic()
    verify(rawdir)
    files = register()
    verify(CAST)
    d.mkdir(exist_ok=False)
    preds = [json.loads(v) for v in (rawdir / "predictions.jsonl").read_text(encoding="utf8").splitlines()]
    check([q["sha256"] for q in preds] == sorted(files), "Not the same blind observations")
    observations = {files[v["sha256"]][:2]: v for v in preds}
    parents = {}
    rows = []
    for k, pose in sorted(observations):
        if k not in parents:
            root = CAST / k
            target, sites, eps = layer_centre(root / "acting.ora")
            state = read(root / "cast.json")
            reference = state["mouth"]["projected"]
            parents[k] = dict(
                target=target.tolist(),
                sites=sites,
                max_radius=eps,
                carried=reference,
                anchor_delta=float(np.linalg.norm(np.array(reference) - target)),
            )
        ref = parents[k]
        v = observations[k, pose]
        cached = observations[k, "listen"]
        predictions = {m: v[m] for m in ("original", "bracket")}
        predictions.update({"cache_" + m: cached[m] for m in ("original", "bracket")})
        predictions["carried"] = ref["carried"]
        err = {
            m: None if p is None else float(np.linalg.norm(np.array(p) - ref["target"]))
            for m, p in predictions.items()
        }
        shut = bool(set(STATES[pose]) & CLOSED)
        mouth = next((f for f in STATES[pose] if f.startswith("lip ")), "parent")
        rows.append(
            dict(
                head=k,
                pose=pose,
                closed=shut,
                lip=mouth,
                packet=v["sha256"],
                errors=err,
                positions=predictions,
            )
        )
    methods = list(rows[0]["errors"])
    subs = dict(
        full=rows,
        open=[r for r in rows if not r["closed"]],
        closed=[r for r in rows if r["closed"]],
        listen=[r for r in rows if r["pose"] == "listen"],
        changed=[r for r in rows if r["lip"] != "parent"],
    )
    results = {label: {m: measure(items, m) for m in methods} for label, items in subs.items()}
    report = dict(
        at=utc(),
        seconds=time.monotonic() - started,
        protocol=digest(CONTRACT / "SHA256.json"),
        run=digest(rawdir / "SHA256.json"),
        counts=results,
        reference=parents,
        nominal_lips=len(set((r["head"], r["lip"]) for r in rows)),
        definition="Euclidean error vs median of four registered lip alpha centroids in the proper ORA, offset included. Repeated parent slots across poses; carried coordinate is an internal engineering check, not a recognition method.",
        cautions="Post-hoc. No artwork edited. Includes known failures and many nearly identical inputs. The baseline and bracket only saw individual RGB pixels, cache repeats listen on that same parent; neither uses an artist label. Quantifying a registered slot, not the visual correctness or quality of a mouth.",
        elapsed_worker=read(rawdir / "proof.json"),
    )
    save(d / "rows.json", rows)
    save(d / "result.json", report)
    shutil.copyfile(__file__, d / "analysis.py")
    seal(d)
    print(
        "Reference",
        len(parents),
        max(a["max_radius"] for a in parents.values()),
        max(a["anchor_delta"] for a in parents.values()),
    )
    for m, out in results["full"].items():
        print(
            m,
            out["within_2"],
            out["within_4"],
            out["over_8"],
            out["missed"],
            round(out["median"], 3) if out["median"] is not None else None,
            out["worst"],
            len(out["all_within_4"]),
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("trial")
    p.add_argument("score", nargs="?")
    args = p.parse_args()
    raw = scoped(HOME, args.trial)
    if args.score is None:
        run(raw)
    else:
        score(raw, scoped(HOME, args.score))
