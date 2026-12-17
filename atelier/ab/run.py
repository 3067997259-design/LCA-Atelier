"""Submit an allowlisted, frozen local task to a short-lived, isolated worker."""

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import time
from types import SimpleNamespace
import uuid

from ..common import ROOT, LOCAL, read, save, digest, verify, seal, scoped
from ..moss_run import Sampler, backend, execute, accept_text, accept_image
from .session import WORK, FROZEN, CUTOFF, check, gates, utc
from . import ledger as book
from .graphs import encode, lookup, build, cond_name, codes, validate_fixed, graph_data, sources_in

CACHE = WORK / "cache"
R = WORK / "recipes"


def space():
    folders = [WORK] + list((LOCAL / "sessions").glob("ab01-*"))
    return sum(p.stat().st_size for root in folders for p in root.rglob("*") if p.is_file())


def prereqs():
    book.available()
    verify(FROZEN)
    verify(R)
    check(read(R / "locked.json") == graph_data(), "Compiled graph differs from locked protocol")
    for x in read(WORK / "model-check.json"):
        f = scoped(LOCAL / "comfy/models", x["file"])
        check(
            f.stat().st_size == x["bytes"]
            and (f.stat().st_mtime_ns == x["mtime_ns"] or digest(f) == x["sha256"]),
            "Changed model file",
        )
    machine = gates()
    used = space()
    book.append("preflight", machine=machine, workspace_bytes=used)
    check(used < 3920 * 1024**2, "Workspace budget without 176 MiB reserve")
    check(machine["ready"], "Insufficient preflight margin")
    print("Preflight", machine, "work MiB", round(used / 1048576, 1), flush=True)
    return machine


def sampling_plan(key):
    job = lookup(key)
    cap = read(WORK / "vision.json")
    vision = cap["passed"]
    if job["group"] == "A2" and vision:
        vision = "portrait" in book.finished()
    maps = True
    if job["group"] != "P" and "masked" in job["needs"]:
        probe = read(WORK / "probe-result.json")
        check(probe["masked"], "Masked denoising not verified")
        maps = probe["passed"]
    if job["arm"] == "Q2":
        check(maps, "Map displacement failed")
    graph = build(job, vision, maps)
    validate_fixed(graph, job)
    if job["group"] == "P":
        src = R / job["arm"]
    elif job["group"] == "A1":
        src = R / "A1"
    elif job["arm"] == "Q0":
        src = R
    else:
        where = "partial" if job["arm"] in {"Q1", "Q2"} else key
        if job["group"] in ("glance", "think"):
            where = "v3-" + key
        src = scoped(WORK / "guides", where)
        verify(src)
        info = read(src / "guide.json")
        check(info["ready"] and key in info["for_jobs"], "Unavailable guide")
    for code in codes(job, vision):
        check(code in book.finished(), "Condition not ready: " + code)
        check(
            digest(CACHE / "output" / cond_name(code)) == book.finished()[code]["sha256"], "Cache mismatch"
        )
    return graph, src


def prepare(kind, key, retry):
    if kind == "sample":
        graph, src = sampling_plan(key)
    else:
        graph, src = encode(key), R
    files = {n: scoped(src, n) for n in sources_in(graph)}
    digest_map = {n: digest(p) for n, p in files.items()}
    hashes = {
        n: digest(CACHE / "output" / graph[n]["inputs"]["conditioning_name"])
        for n in ["6", "7"]
        if kind == "sample"
    }
    data = dict(graph=graph, files=digest_map, cache=hashes)
    sha = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    book.check_start(key, kind, sha, retry=retry, seconds=960 if kind == "sample" else 270)
    return dict(key=key, graph=graph, files=files, sha=sha, digest_map=digest_map, cache=hashes)


def accepted_graph(g, call, out):
    specs = {}
    for cls in sorted({n["class_type"] for n in g.values()}):
        ports = call("object_info/" + cls)[cls]["input"]
        specs[cls] = ports
    for n in g.values():
        cls = n["class_type"]
        missing = set(specs[cls]["required"]) - set(n["inputs"])
        if cls == "TextEncodeMOSSImageEdit" and "images.image_0" in n["inputs"]:
            missing.discard("images")
        check(not missing, "Missing ports " + str(missing))
    return specs


def transmit(api, mon, out, item, kind, retry):
    key, sha = item["key"], item["sha"]
    attempt = out.name + "-" + key
    answer = {}
    call, ws, cid, alive = api
    book.append(
        "prepared",
        attempt=attempt,
        folder=out.name,
        key=key,
        kind=kind,
        sha=sha,
        files=item["digest_map"],
        cache=item["cache"],
    )
    for n, f in item["files"].items():
        dest = scoped(out / "input", n)
        if not dest.exists():
            shutil.copyfile(f, dest)
        check(digest(dest) == item["digest_map"][n], "Unverified input")
    ports = accepted_graph(item["graph"], call, out)
    save(out / (key + ".ports.json"), ports)

    def guard():
        alive()
        book.available(seconds=0)
        check(mon.thread.is_alive() and not mon.stop.is_set(), "No resource monitoring")

    def post(path, data=None):
        if path == "prompt":
            guard()
            check(data["prompt"] == item["graph"], "Altered request")
            check((out / f"{key}.intent.json").is_file(), "Missing intent")
            book.debit(key, kind, sha, attempt, retry=retry)
            answer["charged"] = True
            resp = call(path, data)
            answer["id"] = resp["prompt_id"]
            book.append("accepted", attempt=attempt, key=key, prompt_id=answer["id"])
            return resp
        return call(path, data)

    try:
        outputs, stats = execute((post, ws, cid, guard), mon, out, key, item["graph"])
        events = read(out / (key + ".events.json"))
        check(any(e["event"] == "execution_success" for e in events), "No success event")
        check(
            not any(e["event"] in ("execution_interrupted", "execution_error") for e in events),
            "Execution error",
        )
        if kind == "sample":
            accept_image(out, outputs, stats)
            check(stats["filename"] == f"ab_{key}_00001_.png", "Output mismatch")
            from .tensors import sample_audit

            stats["audit"] = sample_audit(out, item["graph"], CACHE, stats["filename"])
        else:
            accept_text(key, out, outputs, stats)
            from .tensors import report

            stats["tensors"] = report(out / "output" / stats["filename"])
            stats["fresh_encoding"] = any(e["node"] == "6" and e["event"] == "executing" for e in events)
            check(stats["fresh_encoding"], "Encoding was not executed")
            (CACHE / "output").mkdir(exist_ok=True, parents=True)
            target = CACHE / "output" / stats["filename"]
            check(not target.exists(), "Duplicate conditioning")
            shutil.copyfile(out / "output" / stats["filename"], target)
        save(out / f"{key}.result.json", stats)
        book.append(
            "success",
            attempt=attempt,
            key=key,
            kind=kind,
            folder=out.name,
            filename=stats["filename"],
            sha256=stats["sha256"],
            elapsed=stats["elapsed_s"],
        )
        print("Accepted", key, stats["elapsed_s"], stats["sha256"], flush=True)
        return stats
    except BaseException as exc:
        events = read(out / f"{key}.events.json") if (out / f"{key}.events.json").exists() else []
        definite = mon.panic.is_set() or any(
            e["event"] in {"execution_error", "execution_interrupted"} for e in events
        )
        any_out = list((out / "output").glob(("ab_" if kind == "sample" else "cond_") + key + "_*"))
        # Unknown acceptance or an artifact on disk always needs reconciliation, never an auto-redraw.
        safe = bool(
            answer.get("id")
            and definite
            and not any_out
            and not any(e["event"] == "execution_success" for e in events)
        )
        book.append(
            "failure",
            key=key,
            attempt=attempt,
            kind=kind,
            reason=str(exc)[:900],
            folder=out.name,
            resource_stop=mon.panic.is_set(),
            retry_safe=safe,
            accepted=answer.get("id"),
        )
        raise


@contextmanager
def service(kind, items, machine):
    tag = "ab01-" + items[0]["key"] + "-" + uuid.uuid4().hex[:12]
    out = WORK / "attempts" / tag
    out.mkdir(exist_ok=False, parents=True)
    (out / "src").mkdir()
    for p in [
        *Path(__file__).parent.glob("*.py"),
        ROOT / "atelier/moss_run.py",
        ROOT / "atelier/recipes.py",
        ROOT / "atelier/prompting.py",
    ]:
        shutil.copyfile(p, out / "src" / p.name)
    info = dict(
        status="opening",
        when=utc(),
        machine=machine,
        pid=os.getpid(),
        jobs=[i["key"] for i in items],
        results=[],
    )
    mon = Sampler(out, system_reserve=2304)
    args = SimpleNamespace(headroom=4.5)
    cache = CACHE if kind == "sample" else None
    ttl = 960 if kind == "sample" else 360 + 400 * len(items)
    limit = time.monotonic() + min(ttl, CUTOFF - time.time())
    session = LOCAL / "sessions" / tag
    print("WORKER", out, flush=True)
    try:
        time.sleep(0.7)
        info["pre"] = mon.stats()
        with backend(out, mon, info, args, cache, limit) as api:
            info.update(worker=mon.proc.pid, status="running")
            book.append("worker", pid=mon.proc.pid, folder=tag, jobs=info["jobs"])
            yield out, mon, api, info
            info["status"] = "complete"
    except BaseException as exc:
        info.update(status="failed", error=repr(exc)[:1200])
        raise
    finally:
        mon.end()
        info.update(
            seconds=mon.elapsed(),
            exitcode=mon.proc.poll() if mon.proc else None,
            closed=utc(),
            end=mon.stats(),
            min_system_mib=mon.min_system_free,
            evictions=mon.evictions,
        )
        if (session / "backend.log").exists():
            shutil.copyfile(session / "backend.log", out / "backend.log")
        save(out / "summary.json", info)
        seal(out)
        book.append(
            "closed",
            folder=tag,
            status=info["status"],
            total=info["seconds"],
            guard=mon.panic.is_set(),
            sha256=digest(out / "SHA256.json"),
            files=verify(out),
        )
        print("CLOSED", tag, info["status"], info["seconds"], flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=["sample", "encode"])
    parser.add_argument("keys", nargs="+")
    parser.add_argument("--go", action="store_true")
    parser.add_argument("--technical-retry", action="store_true")
    args = parser.parse_args()
    check(len(args.keys) == len(set(args.keys)), "Duplicate job")
    check(args.kind == "encode" or len(args.keys) == 1, "Single shot only")
    with book.exclusive():
        jobs = [prepare(args.kind, k, args.technical_retry) for k in args.keys]
        print("Planned", [(j["key"], j["sha"]) for j in jobs], flush=True)
        if not args.go:
            return
        m = prereqs()
        with service(args.kind, jobs, m) as (out, mon, api, info):
            for item in jobs:
                book.available(seconds=0)
                check(
                    mon.rows[-1][8]
                    >= (1600 if info["results"] else 3850 if args.kind == "encode" else 4650)
                    and mon.rows[-1][7] >= 1280,
                    "Worker memory admission",
                )
                info["results"].append(transmit(api, mon, out, item, args.kind, args.technical_retry))


if __name__ == "__main__":
    main()
