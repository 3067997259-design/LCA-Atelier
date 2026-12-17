"""Inputs, operating limits and the passive Windows resource log for A+B."""

import argparse
import ctypes
import datetime as dt
import json
import os
from pathlib import Path
import shutil
import time

from ..common import ROOT, RUNS, LOCAL, scoped, digest, read, save, seal

NAME = "20261215T062222Z-02d-ab-517f63ab01"
WORK = RUNS / NAME
T0 = dt.datetime.fromisoformat("2026-12-15T06:22:22+00:00").timestamp()
END = T0 + 12 * 3600
CUTOFF = END - 3600
FROZEN = WORK / "frozen"
MIB = 1024**2


def utc():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def line(path, data):
    data = dict(at=utc(), stamp=time.time(), **data)
    with path.open("a", encoding="utf8", newline="\n") as stream:
        stream.write(json.dumps(data, ensure_ascii=False, allow_nan=False) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    return data


def gates():
    mem = (ctypes.c_uint64 * 8)()
    mem[0] = 64
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
        raise RuntimeError("Unable to read system memory")
    m = dict(
        commit_KiB=mem[4] // 1024,
        ram_KiB=mem[2] // 1024,
        C_MiB=shutil.disk_usage(os.environ["SYSTEMROOT"]).free // MIB,
        D_MiB=shutil.disk_usage(WORK).free // MIB,
    )
    m["ready"] = (
        m["commit_KiB"] >= 7040000 and m["ram_KiB"] >= 5170000 and m["C_MiB"] >= 3072 and m["D_MiB"] >= 8192
    )
    return m


def check(ok, why):
    if not ok:
        raise RuntimeError(why)


def manifest():
    return read(FROZEN / "plan.json")


def source(key):
    item = manifest()["sources"][key]
    check(item["role"] != "review_only", "Review material is not an input")
    p = scoped(FROZEN, "inputs/" + key + Path(item["path"]).suffix)
    check(digest(p) == item["sha256"], "Wrong frozen file " + key)
    return p


def start():
    WORK.mkdir(exist_ok=False)
    (FROZEN / "inputs").mkdir(parents=True)
    for ext in ("json", "md"):
        shutil.copyfile(ROOT / f"docs/02d-ab-persist-01.{ext}", FROZEN / f"plan.{ext}")
    initial = dict(
        original_start=T0,
        deadline=END,
        sample_cutoff=CUTOFF,
        open=utc(),
        machine=gates(),
        process=os.getpid(),
        cloud=False,
        training=False,
        lca_runtime=False,
        isolation="local process with allowlisted inputs, no human intervention; developer has seen references",
    )
    save(FROZEN / "open.json", initial)
    print(initial, flush=True)
    for key, x in manifest()["sources"].items():
        src = (ROOT / x["path"]).resolve()
        check(digest(src) == x["sha256"], "Source mismatch: " + key)
        if x["role"] != "review_only":
            shutil.copyfile(src, FROZEN / "inputs" / (key + src.suffix))
            source(key)
    seal(FROZEN)


def verify_models():
    check(not (WORK / "STOP").exists(), "Stopped")
    files = read(source("base_lock"))["files"] + [read(source("control_lock"))]
    rows = []
    for x in files:
        path = scoped(LOCAL / "comfy/models", x["file"])
        t0 = time.monotonic()
        actual = digest(path)
        check(actual == x["sha256"] and path.stat().st_size == x["bytes"], "Model mismatch: " + x["file"])
        rows.append(
            dict(
                file=x["file"],
                bytes=path.stat().st_size,
                sha256=actual,
                mtime_ns=path.stat().st_mtime_ns,
                seconds=round(time.monotonic() - t0, 2),
            )
        )
        print(rows[-1], flush=True)
    save(WORK / "model-check.json", rows)


def heartbeat():
    # The request is thread-local. Windows restores normal idle behaviour on exit.
    es = ctypes.windll.kernel32.SetThreadExecutionState
    awake = bool(es(0x80000001))
    path = WORK / "machine.jsonl"
    print("Observer", os.getpid(), awake, flush=True)
    initial = time.time()
    marks = [600, 1800, 3600]
    try:
        while time.time() < END and not any((WORK / m).exists() for m in ("STOP", "END")):
            now = time.time()
            m = dict(pid=os.getpid(), awake=awake, **gates())
            line(path, m)
            for t in marks:
                dst = WORK / f"t{t // 60}m.json"
                if now >= t + T0 and not dst.exists():
                    entries = {
                        p.relative_to(WORK).as_posix(): p.stat().st_size
                        for p in WORK.rglob("*")
                        if p.is_file()
                    }
                    save(
                        dst,
                        dict(
                            when=utc(),
                            elapsed_s=now - T0,
                            observer_s=now - initial,
                            machine=m,
                            entries=entries,
                        ),
                    )
            time.sleep(12)
    finally:
        es(0x80000000)
        line(path, dict(pid=os.getpid(), closed=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("start", "verify", "observe", "status"))
    args = parser.parse_args()
    {"start": start, "verify": verify_models, "observe": heartbeat, "status": lambda: print(gates())}[
        args.action
    ]()
