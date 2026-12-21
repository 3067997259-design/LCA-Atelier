"""Crash and I/O injection on one disposable Windows copy, with an independent HTTPS peer.

Run via python -B -P -X utf8 v2/tests/probe_action_faults.py [--group ...].
Only test subprocesses are instrumented. No changes to the real product, system
clock, database rows, proxy, trust store or provider environment are required.
"""
from __future__ import annotations

# P07 keeps this historical source for comparison only.
if __name__ == "__main__":
    raise SystemExit("此历史注入器依赖自复制程序、运行库或旧端口。P07 已停用此入口，请按 TESTING.md 在新测试目录复核。")


import argparse
from datetime import datetime, timezone
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
from types import SimpleNamespace

PRODUCT = Path(__file__).resolve().parents[1]
PORT, PEER = 18819, 18818
# fault -> (additional HTTP requests, terminal order, terminal action, raw registered, normalized registered)
CASES = {
    "dispatch_exit": (0, "unknown", "released", False, False),
    "sending_exit": (0, "unknown", "unknown", False, False),
    "reply_exit": (1, "unknown", "unknown", False, False),
    "raw_full": (1, "unknown", "unknown", False, False),
    "raw_sql": (1, "unknown", "unknown", False, False),
    "png_full": (1, "unknown", "unknown", True, False),
    "image_exit": (1, "unknown", "confirmed", True, True),
    "frame_failure": (1, "failed", "confirmed", True, True),
    "receipt_rollback": (1, "unknown", "confirmed", True, True),
    "receipt_ack_lost": (1, "delivered", "confirmed", True, True),
    "storage_down": (1, "unknown", "confirmed", True, True),
}
CRASH = {"dispatch_exit": 80, "sending_exit": 81, "reply_exit": 82, "image_exit": 83}
BASE_CASES = tuple(CASES)
BOUNDARY = {"cancel_reserved": "atelier.dispatch", "cancel_sending": "atelier.external_send",
            "stop_sending": "atelier.external_send", "expiry_sending": "atelier.external_send",
            "cancel_reply": "atelier.external_reply",
            "revoke_sending": "atelier.external_send"}
CASES.update({mode: (0, "failed", "released", False, False) for mode in BOUNDARY})
CASES["cancel_reply"] = (1, "failed", "confirmed", True, True)
CASES["disable_sending"] = (0, "failed", "released", False, False)
INTERVENTIONS = dict(BOUNDARY, disable_sending="atelier.external_send")


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def plain(path):
    assert path.is_absolute() and path.drive.upper() == "D:" and ".." not in path.parts
    assert all(not p.is_symlink() and not p.is_junction() for p in (*path.parents, path))
    return path


def injected(mode):
    """Private subprocess. Faults only apply in a bundle inside a generated fault fixture."""
    assert sys.flags.isolated and sys.flags.optimize == 0 and mode in CASES
    temp = plain(PRODUCT.parent.parent)
    assert re.fullmatch("[0-9a-f]{8}", temp.name) and temp.parent.name == "faults"
    assert [p.name for p in temp.parents][1] == "migration"
    assert temp.parents[3].name == ".local"
    assert Path(sys.executable).resolve() == PRODUCT.parent / ".local/atelier-v2/runtime/python/python.exe"
    home = plain(temp / "workspace")
    assert str(home) == os.environ["ATELIER_V2_HOME"] and (home / "workspace.json").is_file()
    assert int(os.environ["ATELIER_V2_PORT"]) == PORT
    assert Path(os.environ["ATELIER_TEST_CA"]) == plain(temp / "lab/test-ca.pem")
    sys.path.insert(0, str(PRODUCT))
    from atelier2 import common, engine, providers, server
    from atelier2.catalog import PREFIX

    observed = {}
    signal = temp / (mode + ".json")
    assert not signal.exists()

    def mark(point, **info):
        row = dict(mode=mode, point=point, at=utc(), pid=os.getpid(), **info, **observed)
        with signal.open("x", encoding="utf-8") as out:
            json.dump(row, out)

    def hold(point):
        mark(point)
        # A soft rendezvous lets the caller observe the durable in-flight state
        # before this process dies, even at the earliest dispatch point.
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            if (temp / (mode + ".continue")).is_file():
                if mode in CRASH:
                    os._exit(CRASH[mode])
                return
            time.sleep(.01)
        os._exit(97)

    class Disk:
        def __init__(self):
            self.calls = 0

        def __getattr__(self, name):
            return getattr(os, name)

        def fsync(self, descriptor):
            self.calls += 1
            if self.calls == (1 if mode == "raw_full" else 2):
                mark("fsync", fsyncCall=self.calls, bytes=os.fstat(descriptor).st_size)
                raise OSError(errno.ENOSPC, "synthetic volume full")
            os.fsync(descriptor)

    def audit(name, args):
        if name == "atelier.dispatch":
            observed.update(run=args[0], job=args[1])
            if mode == "dispatch_exit":
                hold(name)
        if name == "atelier.external_send":
            observed.update(action=args[1])
            if mode == "sending_exit":
                hold(name)
        if name == "atelier.external_reply":
            assert observed["action"] == args[1]
            if mode == "reply_exit":
                hold(name)
            if mode in ("raw_full", "png_full"):
                # Fail only common.atomic after the verified provider reply.
                common.os = Disk()
        if name == INTERVENTIONS.get(mode):
            hold(name)
            if mode == "expiry_sending":
                # Only this disposable provider module advances past its approved hour.
                class Clock:
                    def time(self):
                        return time.time() + 3601

                    def __getattr__(self, item):
                        return getattr(time, item)

                providers.time = Clock()

    class Database(sqlite3.Connection):
        awaiting_ack = False

        def execute(self, statement, parameters=()):
            answer = super().execute(statement, parameters)
            text = " ".join(statement.upper().split())
            if mode == "raw_sql" and text.startswith("UPDATE EXTERNAL_ACTIONS SET") and "ORIGINAL=" in text:
                assert self.in_transaction
                mark("raw metadata update before commit")
                raise sqlite3.OperationalError("synthetic interrupted raw row")
            if text.startswith("UPDATE RUNS SET STATE=?") and "RESULT=" in text:
                if mode == "receipt_rollback" and parameters[0] == "delivered":
                    assert self.in_transaction
                    mark("delivery row before commit")
                    raise sqlite3.OperationalError("synthetic interrupted delivery")
                if mode == "storage_down":
                    assert self.in_transaction
                    if not signal.exists():
                        mark("delivery and reconciliation both fail")
                    raise sqlite3.OperationalError("synthetic sustained storage failure")
                if mode == "receipt_ack_lost" and parameters[0] == "delivered":
                    self.awaiting_ack = True
            if text == "COMMIT" and self.awaiting_ack:
                self.awaiting_ack = False
                assert not self.in_transaction
                mark("commit persisted before acknowledgement")
                raise sqlite3.OperationalError("synthetic lost acknowledgement")
            return answer

    def bad_frame(ctx, settings, inputs):
        assert ctx.current == "border" and inputs["image"]["action"] == observed["action"]
        mark("Frame after confirmed provider output")
        common.fail("模拟本地装裱中止。", "test_frame", 409)

    if mode in ("raw_sql", "receipt_rollback", "receipt_ack_lost", "storage_down"):
        connect = sqlite3.connect

        def local_db(name, *args, **kwargs):
            if name == home / "atelier.sqlite":
                kwargs["factory"] = Database
            return connect(name, *args, **kwargs)

        sqlite3.connect = local_db
    if mode == "frame_failure":
        engine.TOOLS[PREFIX + "Frame"] = bad_frame
    if mode == "image_exit":
        commit = providers.Providers._finish_action

        def confirmed(self, key, state, **fields):
            result = commit(self, key, state, **fields)
            if state == "confirmed" and fields.get("image"):
                hold("confirmed image before node receipt")
            return result

        providers.Providers._finish_action = confirmed
    sys.addaudithook(audit)
    server.serve(home, PORT)


def allocate(group):
    root = PRODUCT.parent.parent
    assert sys.platform == "win32" and sys.flags.optimize == 0 and PRODUCT.parent.name == "v2-m2"
    tag = secrets.token_hex(4)
    if group:
        assert re.fullmatch(r"\d{8}T\d{6}Z-atelier-v2-dev02-[a-z0-9]+", group)
        assert (root / "runs" / group / "STATUS.md").is_file() and (root / ".local" / group).is_dir()
    else:
        group = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-atelier-v2-faults-") + tag
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", PORT))
    assert shutil.disk_usage(root).free >= 4.3 * 1024**3
    temp, out = [plain(root / d / group / "migration" / "faults" / tag) for d in (".local", "runs")]
    temp.mkdir(parents=True)
    out.mkdir(parents=True)
    print("Evidence", out, flush=True)
    edition = temp / "edition"
    for name in ("v2", ".local/atelier-v2/runtime"):
        source = plain(PRODUCT.parent / name)
        assert not any(p.is_symlink() or p.is_junction() for p in source.rglob("*"))
        shutil.copytree(source, edition / name, ignore=shutil.ignore_patterns("__pycache__"))
    files = {p.relative_to(edition).as_posix(): sha(p.read_bytes())
             for p in sorted(edition.rglob("*")) if p.is_file()}
    (out / "tested.json").write_text(json.dumps(files, indent=2), encoding="utf-8")
    return SimpleNamespace(temp=temp, out=out, port=PORT)


def wait_for_file(file, proc):
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        if file.is_file():
            try:
                return json.loads(file.read_bytes())
            except json.JSONDecodeError:
                pass
        assert proc.poll() is None, proc.returncode
        time.sleep(.025)
    raise AssertionError(("missing signal", file.name))


def usage(studio):
    config = studio.api("providers")
    (grant,) = [g for g in config["grants"] if g["scope"] == "api" and g["target"] == "V2"]
    return {k: grant[k] for k in ("cap", "confirmed", "reserved", "unknown", "released", "remaining", "unused", "status")}


def inspect_images(studio, detail, raw, normalized, peer):
    (action,) = detail["actions"]
    original = "/api/originals/" + action["id"]
    status, received = studio.http(original, owner=True)
    if raw:
        assert status == 200 and sha(received) == peer["image_sha256"] == action["original"]
        assert action["receipt"]["requestId"] == peer["request_id"] and action["receipt"]["usage"]
        assert studio.http(original)[0] == 403
    else:
        assert status == 404 and not action["original"]
    if normalized:
        png = action["image"]["sha256"]
        file = studio.home / "objects" / png[:2] / (png + ".png")
        assert sha(file.read_bytes()) == png
        if any(step["id"] == "paint" and step["status"] == "completed" for step in detail["trace"]):
            status, image = studio.http(f"/api/runs/{detail['id']}/artifacts/{png}", owner=True)
            assert status == 200 and sha(image) == png
    else:
        assert not action["image"]
    http, public = studio.http("/v1/renders/" + detail["id"] + "/image")
    if detail["state"] == "delivered":
        assert http == 200 and sha(public) == detail["sha256"]
    else:
        assert http == 409


def check_order(studio, mode, key, text, order, expected):
    count = studio.n
    detail = studio.wait(order, expected)
    public = studio.cmd("Render.cmd", text, "--key", key, "--submit-only", check=False)
    assert public["http"] == 200 and public["id"] == order["id"] and public["state"] == expected, mode
    assert studio.send(key, text + "修改")[0] == 409
    code, state = studio.http("/v1/renders/" + order["id"])
    assert code == 200 and state["state"] == expected and not state["can_retry"]
    assert state["ready"] == (expected == "delivered")
    assert not {"actions", "receipt", "trace", "model", "raw", "original"}.intersection(state)
    assert studio.n == count
    return detail


def intervene(studio, mode, order, marker, proc, baseline, received):
    pending = studio.api("runs/" + order["id"])
    (active,) = pending["actions"]
    assert pending["state"] == "running" and studio.n == baseline + received
    if mode == "stop_sending":
        assert studio.api("stop", {})["stopping"]
    elif mode == "disable_sending":
        assert not studio.change("connection", "light", rev=1, enabled=False)["enabled"]
    elif mode == "expiry_sending":
        studio.record("clock injection scheduled in isolated provider process", addedSeconds=3601)
    else:
        op = "revoke" if mode == "revoke_sending" else "cancel"
        target = active["grant_id"] if op == "revoke" else order["id"]
        control = studio.api("provider/control", dict(op=op, id=target))
        assert control["ok"]
    assert studio.n == baseline + received
    point = "after successful response" if received else "before HTTP bytes"
    studio.record("intervention " + point, case=mode, initial=active["state"], signal=marker["point"])
    (studio.temp / (mode + ".continue")).touch(exist_ok=False)
    if mode == "stop_sending":
        assert proc.wait(timeout=30) == 0 and not (studio.home / "instance.json").exists()
        studio.pid = None
        studio.record("clean stop after intervention", case=mode, newRequests=studio.n - baseline)
    else:
        current = studio.wait(order, None)
        studio.record("continued after intervention", case=mode, state=current["state"],
                      code=current.get("code"), action=current["actions"][0]["state"],
                      newRequests=studio.n - baseline, usage=usage(studio))


def exercise(studio, mode, records):
    received, terminal, settled, raw, normalized = CASES[mode]
    tmp = studio.temp
    program = tmp / "edition/.local/atelier-v2/runtime/python/python.exe"
    driver = tmp / "edition/v2/tests/probe_action_faults.py"
    marker = tmp / (mode + ".json")
    assert not marker.exists() and not (studio.home / "instance.json").exists() and studio.pid is None
    baseline = studio.n
    proc = subprocess.Popen([str(program), "-I", "-B", "-X", "utf8", str(driver), "--child", mode],
                            env=studio.env, cwd=tmp, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        info = wait_for_file(studio.home / "instance.json", proc)
        assert info["pid"] == proc.pid and info["port"] == PORT
        studio.pid, studio.port = proc.pid, PORT
        before = usage(studio)
        start_count = studio.api("runs")["total"]
        assert before["reserved"] == 0 and before["remaining"] > 0
        key = secrets.token_hex(16)
        text = "合成故障验证 " + mode
        order = studio.cmd("Render.cmd", text, "--key", key, "--submit-only")
        assert order["http"] == 202 and order["release"] == "V2"
        mark = wait_for_file(marker, proc)
        assert mark["run"] == order["id"] and mark["pid"] == proc.pid and mark["mode"] == mode
        studio.record("injected", marker=mark)
        if mode in INTERVENTIONS:
            intervene(studio, mode, order, mark, proc, baseline, received)
        if mode in CRASH:
            pending = studio.api("runs/" + order["id"])
            assert pending["state"] == "running"
            expected = {"dispatch_exit": "reserved", "image_exit": "confirmed"}.get(mode, "sending")
            assert pending["actions"][0]["state"] == expected
            assert studio.n == baseline + received
            studio.record("before process exit", case=mode, inFlight=expected, usage=usage(studio))
            (tmp / (mode + ".continue")).touch(exist_ok=False)
            assert proc.wait(timeout=15) == CRASH[mode]
            studio.pid = None
            studio.record("forced exit", pid=proc.pid, case=mode, exitCode=proc.returncode)
        elif mode != "stop_sending":
            first = check_order(studio, mode, key, text, order, terminal)
            if mode == "storage_down":
                denied, result = studio.send(secrets.token_hex(12), "暂停写入时不接新单")
                assert denied == 503 and result["code"] == "storage"
                assert first["code"] == "storage"
                studio.record("new submissions suspended until restart", http=denied, code=result["code"])
            if mode == "frame_failure":
                assert first["code"] == "test_frame" and first["errorNode"] == "border"
            if mode == "receipt_rollback":
                assert first["code"] == "commit"
            assert studio.n == baseline + received
            studio.record("before restart", case=mode, state=first["state"], code=first.get("code"))
            studio.stop()
            assert proc.wait(timeout=10) == 0
    finally:
        if proc.poll() is None:
            # Release a failed rendezvous. Never look up or signal a process by PID.
            if (mode in CRASH or mode in INTERVENTIONS) and marker.exists():
                (tmp / (mode + ".continue")).touch()
            if mode not in CRASH:
                studio.stop()
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=10)
        studio.pid = None
    studio.start()
    detail = check_order(studio, mode, key, text, order, terminal)
    (action,) = detail["actions"]
    assert detail["job"] == mark["job"] and action["state"] == settled, (mode, action["state"])
    assert action["id"] == mark.get("action", action["id"])
    peer = studio.lab.rows()[-1] if received else None
    if received:
        assert peer["accepted"] and peer["auth"] and peer["prompt"] == text
    inspect_images(studio, detail, raw, normalized, peer)
    if mode in ("raw_full", "raw_sql", "png_full"):
        (paint,) = [s for s in detail["trace"] if s["id"] == "paint"]
        receipt = paint["detail"]["receipt"]
        assert receipt["requestId"] == peer["request_id"] and receipt["usage"]
        studio.record("provider receipt retained in node record", case=mode, requestId=receipt["requestId"],
                      usage=receipt["usage"])
    after = usage(studio)
    assert after["reserved"] == 0 and after["unused"] == before["unused"] - int(settled != "released")
    if mode == "revoke_sending":
        assert after["remaining"] == 0 and after["status"] == "revoked"
    elif mode == "disable_sending":
        assert after["remaining"] == 0 and after["status"] == "blocked"
        assert after["unused"] == before["unused"]
    else:
        assert after["remaining"] == after["unused"]
    for k in ("confirmed", "unknown", "released"):
        assert after[k] == before[k] + int(k == settled), (mode, k, before, after)
    assert studio.api("runs")["total"] == start_count + 1 and studio.n == baseline + received
    if mode in ("raw_full", "png_full"):
        assert mark["bytes"] > 0 and not list(studio.home.rglob("*.part"))
    record = dict(case=mode, run=order["id"], job=detail["job"], action=action["id"],
                  order=detail["state"], code=detail.get("code"), providerState=action["state"],
                  addedRequests=received, raw=action["original"], png=(action["image"] or {}).get("sha256"),
                  receiptId=(action["receipt"] or {}).get("requestId"), peerId=peer["request_id"] if peer else None,
                  peerSha=peer["image_sha256"] if peer else None, usage=after, replayAdded=0)
    records.append(record)
    studio.write("cases.json", records)
    studio.record("verified after cold start", **record)
    studio.stop()


def run(studio, cases, records):
    studio.start().enroll()
    studio.cmd("atelier.cmd", "flow", "new", "故障复核", "--template", "model", "--id", "checks")
    studio.cmd("atelier.cmd", "node", "set", "checks", "paint", "preset=normal", "--expect", "1")
    studio.cmd("atelier.cmd", "edge", "insert", "checks", "e2", "Frame", "--id", "border", "--expect", "2")
    preview = studio.preview(dict(flow="checks", rev=3, request="合成校验单"))
    cap = max(1, sum(CASES[c][2] != "released" for c in cases) + int(any(c in INTERVENTIONS for c in cases)))
    assert studio.publish(preview, cap=cap, parallel=1)["active"] == "V2" and studio.n == 1
    studio.record("published", usage=usage(studio), peerPort=PEER, cases=cases)
    studio.stop()
    for mode in cases:
        exercise(studio, mode, records)
    studio.start()
    before = usage(studio)
    count = studio.n
    if "reply_exit" in cases:
        row = next(r for r in records if r["case"] == "reply_exit")
        body = dict(op="ack", id=row["action"], note="独立测试接收器核对原动作，保留占用")
        studio.api("provider/control", body)
        studio.deny("provider/control", body, "settled")
        result = studio.api("runs/" + row["run"])
        assert result["state"] == "unknown" and result["actions"][0]["state"] == "acknowledged"
        after = usage(studio)
        assert before["remaining"] == after["remaining"] and after["unknown"] == before["unknown"] - 1
        assert after["confirmed"] == before["confirmed"] + 1
        studio.record("manual reconciliation", earlier=before, after=after, noImageClaimed=True)
    if not before["remaining"]:
        http, body = studio.send(secrets.token_hex(10), "额度验证")
        studio.record("denied new submission", http=http, code=body.get("code"), status=before["status"])
        expected = {
            "revoked": (409, "not_authorized"),
            "expired": (409, "not_authorized"),
            "blocked": (409, "disabled"),
            "active": (429, "budget"),
        }
        assert (http, body.get("code")) == expected[before["status"]]
    assert studio.n == count == 1 + sum(CASES[c][0] for c in cases)
    studio.stop()
    backup = studio.cmd("Backup-Atelier.cmd")
    root = Path(backup["path"]) / "atelier-v2"
    assert root.is_relative_to(studio.home / "backups") and not (root / "provider-vault").exists()
    originals = {f.stem for f in (root / "originals").rglob("*.bin")}
    expected = {r["raw"] for r in records if r["raw"]} | {preview["actions"][0]["original"]}
    assert originals == expected
    pngs = {f.stem for f in (root / "objects").rglob("*.png")}
    assert all(r["png"] in pngs for r in records if r["png"])
    assert studio.n == count
    studio.record("closed backup", expectedRegisteredOriginals=len(expected), pngs=len(pngs),
                  noUnregisteredOriginals=True, noRetry=True, manifest=backup["manifestSha256"])


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--group")
    p.add_argument("--case", action="append", choices=CASES)
    p.add_argument("--boundary", action="store_true", help="Test cancellation, revocation, stop and expiration")
    args = p.parse_args()
    cases = args.case or list(BOUNDARY if args.boundary else BASE_CASES)
    assert len(cases) == len(set(cases))
    assert not {"disable_sending", "revoke_sending"}.intersection(cases[:-1])
    dirs = allocate(args.group)
    sys.path.insert(0, str(dirs.temp / "edition/v2/tests"))
    from model_fixture import Lab, TestStudio

    records, ok = [], False
    lab = Lab(dirs.temp / "lab", dirs.out / "peer", port=PEER)
    try:
        with lab:
            studio = TestStudio(dirs, lab)
            try:
                run(studio, cases, records)
            finally:
                studio.stop()
                studio.scan()
        assert not (dirs.temp / "edition/data").exists()
        for port in (PORT, PEER):
            with socket.socket() as probe:
                probe.settimeout(.5)
                assert probe.connect_ex(("127.0.0.1", port)) != 0
        ok = True
    finally:
        summary = dict(ok=ok, utc=utc(), requested=cases, verified=len(records), counts=lab.counts(),
                       test="isolated process faults and loopback TLS", providerPort=PEER, studioPort=PORT)
        (dirs.out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        manifest = "".join(f"{sha(f.read_bytes())}  {f.relative_to(dirs.out).as_posix()}\n"
                           for f in sorted(dirs.out.rglob("*")) if f.is_file())
        (dirs.out / "SHA256SUMS").write_text(manifest, encoding="utf-8")
    print("PASS", len(records), "cases", lab.counts())


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        injected(sys.argv[2])
    else:
        main()
