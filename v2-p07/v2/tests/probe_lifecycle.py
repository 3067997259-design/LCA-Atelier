"""Independent launcher clients, pressure on the local queue and a concurrent restart.

Requires a new private test copy on D:. Never runs against an existing home.
Uses the CLI and only the public client module for web requests.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse
import hashlib
import json
import socket
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_accept import Walk  # noqa: E402


def free(port):
    with socket.socket() as sock:
        sock.settimeout(0.25)
        return sock.connect_ex(("127.0.0.1", port)) != 0


def run(w):
    assert free(w.port), "test port in use"
    home = w.root / "data" / "atelier-v2"
    sys.path.insert(0, str(w.product))
    try:
        from render import Client, Problem, verify_png
    finally:
        sys.path.pop(0)
    assert not home.exists()
    # All four .cmds start with the same empty directory, same port and no PATH to system Python.
    w.started = True
    with ThreadPoolExecutor(max_workers=4) as pool:
        grants = list(pool.map(lambda _: w.cmd("Start-Atelier", "--no-browser"), range(4)))
    assert len({v["pid"] for v in grants}) == 1
    assert len({v["entry"] for v in grants}) == 4
    assert sum(not v["reused"] for v in grants) == 1
    assert all(v["url"] == w.origin for v in grants)
    first = grants[0]["pid"]
    assert w.cli("run", "list")["total"] == 1
    assert w.cmd("Diagnose")["active"] == "V1"
    w.event("cold_start", name="4 callers", first=first, launches=4, daemons=1, grants=4)
    # Only within this empty test copy. A lost instance.json must neither fake
    # a stopped service nor strand it out of reach of the launcher.
    descriptor = home / "instance.json"
    original = descriptor.read_bytes()
    for name in ("Diagnose", "Start-Atelier"):
        descriptor.rename(w.t / (name + "-held.json"))
        response = w.cmd(name, *(["--no-browser"] if name == "Start-Atelier" else []))
        assert response["pid"] == first and response.get("running", response.get("reused"))
        assert descriptor.read_bytes() == original
        w.event("recovered-descriptor", name=name, pid=first, same_bytes=True)
    client = Client(home, time.monotonic() + 145)
    barrier = threading.Barrier(24)
    path = "/v1/renders"

    def post(i, rendezvous=False):
        body = json.dumps(
            {
                "request": f"海风实验室 {w.tag} · {i:02d} 号信笺",
                "context": {"encounter": i + 1, "place": "coast"},
            },
            ensure_ascii=False,
        ).encode()
        if rendezvous:
            barrier.wait(timeout=10)
        try:
            return client.get_or_submit(path, body=body, key=f"load-{w.tag}-{i}")
        except Problem as err:
            if err.http == 429:
                return 429, {}
            raise

    with ThreadPoolExecutor(max_workers=24) as pool:
        received = list(pool.map(lambda i: post(i, True), range(24)))
    accepted = {i: row for i, (status, row) in enumerate(received) if status == 202}
    rejected = [i for i, (status, row) in enumerate(received) if status == 429]
    assert 16 <= len(accepted) < 24 and rejected and len(accepted) + len(rejected) == 24
    assert all(r["release"] == "V1" and r["pending"] for r in accepted.values())
    assert len({r["id"] for r in accepted.values()}) == len(accepted)
    idx = max(accepted)
    status, same = post(idx)
    assert status == 200 and same["id"] == accepted[idx]["id"]
    for i, r in accepted.items():
        w.event("accept", name=str(i), run=r["id"], state=r["state"])
    w.event(
        "pressure",
        name="24 distinct keys",
        accepted=len(accepted),
        busy=len(rejected),
        previous=200,
        rejected_indices=rejected,
    )
    # Stop the listener and issue a fresh launch while the worker pool still owns the Windows lock.
    begin = time.monotonic()
    with ThreadPoolExecutor(max_workers=2) as pool:
        stopping = pool.submit(w.cmd, "Stop-Atelier")
        while not free(w.port) and time.monotonic() - begin < 5:
            time.sleep(0.045)
        assert free(w.port) and (home / "instance.json").exists() and not stopping.done()
        w.event("restart_during_drain", name="port closed, original descriptor present")
        booting = pool.submit(w.cmd, "Start-Atelier", "--no-browser")
        stopped = stopping.result(timeout=160)
        next_server = booting.result(timeout=150)
    elapsed = round(time.monotonic() - begin, 3)
    assert elapsed < 90 and stopped["pid"] == first and next_server["pid"] != first
    assert next_server["url"] == w.origin and not next_server["reused"]
    w.event("new_server", name="after drain", elapsed=elapsed, pid=next_server["pid"])
    diag = w.cmd("Diagnose")
    assert diag["unknown"] == 0 and diag["active"] == "V1"
    list1 = w.cli("run", "list")
    assert list1["total"] == len(accepted) + 1
    assert len({v["job"] for v in list1["runs"]}) == list1["total"]
    pngs = set()
    for i, original in accepted.items():
        status, job = post(i)
        assert status == 200 and job["state"] == "delivered" and job["id"] == original["id"]
        assert job["release"] == "V1"
        status, raw = client.get_or_submit(job["image_url"], image=True)
        assert status == 200
        verify_png(job, raw)
        digest = hashlib.sha256(raw).hexdigest()
        assert job["sha256"] == digest
        pngs.add(digest)
        if i in (min(accepted), idx):
            (w.out / f"item-{i:02d}.png").write_bytes(raw)
            record = w.detail(job["id"], f"item-{i:02d}")
            assert record["context"]["encounter"] == i + 1
        w.event("recovered", name=str(i), run=job["id"], sha256=digest)
    assert len(pngs) == len(accepted)
    assert w.cli("run", "list")["total"] == list1["total"]
    # A 429 was never bound. The caller, not the service, elects to submit one of them now.
    index = rejected[0]
    status, job = post(index)
    assert status == 202
    result = w.cli("run", "show", job["id"], "--wait", "35")
    assert result["state"] == "delivered" and w.cli("run", "list")["total"] == list1["total"] + 1
    assert len(list(home.glob("atelier.sqlite"))) == 1
    # P07 seals its archives separately. A third local file is expected, never duplicated on restart.
    assert {p.name for p in home.glob("credentials/*.dpapi")} == {
        "owner.dpapi", "render.dpapi", "archive.dpapi"
    }
    w.event(
        "pressure_recovered",
        name="post-stop delivery",
        restored=len(pngs),
        new_calls=1,
        unknown=diag["unknown"],
        call_after_busy=202,
        previous_reposts_executed=0,
    )
    descriptor.rename(w.t / "Stop-Atelier-held.json")
    w.stop()
    assert not descriptor.exists() and free(w.port)
    w.event("lost-descriptor-stop", name="Stopped even when discovery was missing")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--temp", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--port", type=int, default=18763)
    args = p.parse_args()
    args.cases = "lifecycle"
    args.width = args.height = 0
    w = Walk(args)
    success = False
    try:
        run(w)
        success = True
    finally:
        w.finish(success)


if __name__ == "__main__":
    main()
