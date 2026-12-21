"""Lose the acknowledgment of an actual SQLite intake without touching the author's files.

Use the private Windows python.exe -I -B -X utf8 v2/tests/test_intake.py.
Use --group only to append a new, unique evidence directory to an existing test group.
All database writes belong to Studio. The fault injector only reads rows and raises.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_commit as harness  # noqa: E402
from atelier2 import VERSION, journal, studio  # noqa: E402
from atelier2.common import Fault, RUNTIME  # noqa: E402

GROUP = None
BODY = {"request": "栈桥尽头的红灯 5307"}
DRAFT = {"flow": "sample", "rev": 1}


def attempt(fn, *args, **kwargs):
    """Record only public fields. Status comes from Studio or Fault, without an HTTP layer."""
    try:
        value = fn(*args, **kwargs)
    except Fault as exc:
        out = {"status": exc.status, "code": exc.code}
        if "run" in exc.body:
            out["run"] = exc.body["run"]
        return out
    except sqlite3.Error as exc:
        return {"unhandled": type(exc).__name__}
    if isinstance(value, tuple):
        return {"status": value[0], **harness.fields(value[1])}
    if isinstance(value, bytes):
        return {"status": 200, "sha256": harness.digest(value)}
    return {"status": 200, **harness.fields(value)}


def records(tx, after=0):
    return [dict(r) for r in tx.execute(
        "SELECT rowid,id,job,mode,state FROM runs WHERE rowid>? ORDER BY rowid", (after,))]


def rows(app, after=0):
    with app.db.tx(False) as tx:
        return records(tx, after)


class IntakeFault:
    """Only the intake caller is faulted. Neither job start nor any worker commit is patched."""

    def __init__(self, app, kind, mode, *, old=None):
        self.db = app.db
        self.original = app.db.tx
        self.kind, self.mode, self.old = kind, mode, old
        self.baseline = rows(app)[-1]["rowid"]
        self.caller = threading.get_ident()
        self.hit, self.blocked = None, 0

    @contextmanager
    def transaction(self, write=True):
        caller = threading.get_ident() == self.caller
        if caller and self.hit and (self.mode == "unreadable" or (write and self.mode == "unwritable")):
            self.blocked += 1
            raise sqlite3.OperationalError("injected receipt check failure")
        armed = False
        with self.original(write) as tx:
            yield tx
            if caller and not self.hit:
                staged = records(tx, self.baseline)
                if self.old:
                    if staged:
                        raise AssertionError("duplicate key created a new row")
                    staged = [dict(tx.execute("SELECT rowid,id,job,mode,state FROM runs WHERE id=?",
                                              (self.old,)).fetchone())]
                if staged:
                    if len(staged) != 1 or staged[0]["mode"] != self.kind:
                        raise AssertionError("unexpected intake transaction")
                    self.hit = staged[0]
                    if self.mode == "rollback":
                        raise sqlite3.OperationalError("injected before commit")
                    armed = True
        if armed:
            raise sqlite3.OperationalError("injected after successful commit")

    def installed(self):
        return patch.object(self.db, "tx", self.transaction)


def submit(app, kind, key, approval):
    if kind == "api":
        return attempt(app.render, key, BODY)
    if kind == "preview":
        return attempt(app.preview, {**DRAFT, **BODY})
    if kind == "check":
        return attempt(app.publish, approval)
    raise ValueError("unsupported test kind")


class IntakeTests(unittest.TestCase):
    @classmethod
    def note(cls, event, **fields):
        line = json.dumps(dict(utc=harness.utc(), event=event, **fields), ensure_ascii=False, sort_keys=True)
        if re.search(r'(?i)bearer |"(?:token|owner_proof|proof|ticket|authorization|approval)"\s*:|"[\w-]{43}"', line):
            raise AssertionError("unexpected private data in receipt")
        with cls.log.open("a", encoding="utf-8") as output:
            output.write(line + "\n")

    @classmethod
    def setUpClass(cls):
        root = harness.local(harness.ROOT)
        if not (sys.flags.isolated and sys.flags.dont_write_bytecode and sys.flags.utf8_mode
                and Path(sys.executable) == RUNTIME / "python" / "python.exe"):
            raise AssertionError("use the private python.exe -I -B -X utf8")
        tag = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + secrets.token_hex(4)
        group = GROUP or tag[:16] + "-atelier-v2-intake-" + tag[-8:]
        if not re.fullmatch(r"\d{8}T\d{6}Z-atelier-v2-[a-z0-9-]{1,48}", group):
            raise ValueError("invalid group")
        cls.home = harness.local(root / ".local" / group / harness.QA / "intake" / ("受理 副本-" + tag))
        out = harness.local(root / "runs" / group / harness.QA / "intake" / tag)
        if GROUP and not out.parent.parent.is_dir():
            raise ValueError("use an existing group or omit --group")
        cls.home.mkdir(parents=True)
        out.mkdir(parents=True)
        cls.log = out / "events.jsonl"
        env = patch.dict(os.environ, {k: str(cls.home) for k in ("TEMP", "TMP", "TMPDIR", "ATELIER_V2_HOME")})
        env.start()
        cls.addClassCleanup(env.stop)
        cls.counter = harness.CounterHook()
        sys.addaudithook(cls.counter)
        cls.addClassCleanup(setattr, cls.counter, "active", False)
        files = [Path(__file__), Path(harness.__file__), Path(studio.__file__), Path(journal.__file__),
                 Path(studio.engine.__file__), Path(harness.bridge.__file__)]
        print("受理测试记录", out, flush=True)
        cls.note("begin", product=VERSION, python=sys.version.split()[0], sqlite=sqlite3.sqlite_version,
                 hashes={p.name: harness.digest(p.read_bytes()) for p in files},
                 nodeLock=harness.bridge.LOCK_SHA256, home=cls.home.name)

    @classmethod
    def tearDownClass(cls):
        cls.note("closed", dispatches=len(cls.counter.dispatches), nodeLaunches=len(cls.counter.launches),
                 bytes=sum(f.stat().st_size for f in cls.home.rglob("*") if f.is_file()))

    def test_intake(self):
        for kind in ("api", "preview", "check"):
            for mode in ("ack", "rollback"):
                with self.subTest(kind=kind, mode=mode):
                    self.exercise(kind, mode)
        for mode in ("unwritable", "unreadable"):
            with self.subTest(kind="api", mode=mode):
                self.exercise("api", mode)

    def exercise(self, kind, mode):
        key = "intake-" + kind + "-" + mode
        committed = mode != "rollback"
        api = kind == "api"
        with harness.session(self.home) as (app, tasks):
            approval = harness.plan(app) if kind == "check" else None
            before = harness.route(app)
            mark = self.counter.mark()
            fault = IntakeFault(app, kind, mode)
            with fault.installed():
                reply = submit(app, kind, key, approval)
            self.assertIsNotNone(fault.hit)
            run = fault.hit["id"]
            staged = rows(app, fault.baseline)
            record = harness.sql_state(app, run) if staged else None
            seen = attempt(app.status, run)
            public = attempt(app.status, run, public=True)
            image = attempt(app.image, run)
            listed = [harness.fields(r) for r in app.runs()["runs"] if r["id"] == run]
            checks = {}
            if api and committed:
                checks["same"] = [attempt(app.render, key, BODY) for _ in range(3)]
                checks["changed"] = attempt(app.render, key, {"request": "从未提交过的正文"})
            if mode in ("unreadable", "unwritable"):
                checks["writable"] = attempt(app.db.writable) if app.db.unconfirmed else {"status": 200}
            after = harness.route(app)
            counter = self.counter.since(mark)
            submitted = len(tasks)
            self.note("fault", kind=kind, mode=mode, staged=fault.hit, blocked=fault.blocked,
                      reply=reply, record=record, seen=seen, public=public, image=image, listed=listed,
                      checks=checks, before=before, after=after, counter=counter, submitted=submitted)
            # A proven rollback has no row. The caller can retry with the original key.
            if not committed and api:
                retry = attempt(app.render, key, BODY)
                if tasks:
                    tasks[-1].result(timeout=100)
                replay = attempt(app.render, key, BODY)
                retry_count = self.counter.since(mark)
                self.note("retry", kind=kind, mode=mode, reply=retry, replay=replay,
                          counter=retry_count, actual=rows(app, fault.baseline))
        reopen = self.counter.mark()
        with harness.session(self.home) as (app, tasks):
            recovered = attempt(app.status, run)
            disk = harness.sql_state(app, run) if staged else None
            restored = attempt(app.render, key, BODY) if api else None
            current = harness.route(app)
            recheck = self.counter.since(reopen)
            self.note("reopened", kind=kind, mode=mode, seen=recovered, record=disk, current=current,
                      replay=restored, counter=recheck, submitted=len(tasks))
        self.assertEqual((before, after), (current, current))
        self.assertEqual((counter["dispatch"], submitted), ([], 0))
        # Publication reads the graph through one real verify-only NodeTool process.
        self.assertEqual(len(counter["nodeThreads"]), 1 if kind == "check" else 0)
        self.assertEqual(recheck, {"dispatch": [], "nodeThreads": []})
        self.assertEqual(len(staged), int(committed))
        if committed:
            self.assertEqual((record["job"], disk["job"]), (fault.hit["job"], fault.hit["job"]))
            self.assertEqual((record["events"]["accepted"], disk["events"]["accepted"]), (1, 1))
            self.assertNotIn("dispatch", disk["events"])
            self.assertEqual(image.get("status"), 409)
            self.assertEqual(recovered.get("state"), "unknown")
            self.assertEqual((disk["state"], disk["events"].get("unknown")), ("unknown", 1))
            if api:
                self.assertEqual(checks["same"], [public] * 3)
                self.assertEqual(checks["changed"], {"status": 409, "code": "key_conflict"})
                self.assertEqual((restored["id"], restored["state"]), (run, "unknown"))
            else:
                self.assertEqual(public.get("status"), 404)
            self.assertEqual(len(listed), 1)
            if mode in ("unreadable", "unwritable"):
                self.assertGreater(fault.blocked, 0)
            if mode == "ack":
                self.assertEqual(record["state"], "unknown")
            else:
                self.assertEqual(checks["writable"].get("status"), 503)
            for result in [seen, *listed] + ([public] if api else []):
                self.assertEqual((result["id"], result["state"], result["pending"], result["ready"]),
                                 (run, "unknown", False, False))
            self.assertEqual(reply.get("run"), run)
        else:
            self.assertEqual((seen.get("status"), recovered.get("status"), listed), (404, 404, []))
            self.assertFalse(reply.get("run"))
            if api:
                self.assertEqual((retry.get("status"), replay.get("status"), replay.get("state")),
                                 (202, 200, "delivered"))
                self.assertEqual(replay, restored)
                self.assertNotEqual(run, retry["id"])
                self.assertEqual([r["id"] for r in retry_count["dispatch"]], [retry["id"]])
                self.assertEqual(len(retry_count["nodeThreads"]), 1)
        self.assertEqual((reply.get("status"), reply.get("code")), (503, "intake"))

    def test_replay_with_worker(self):
        for stage in ("queued", "running"):
            with self.subTest(stage=stage):
                self.overlap(stage)

    def overlap(self, stage):
        key = "overlap-" + stage
        joined, proceed = threading.Event(), threading.Event()
        with harness.session(self.home) as (app, tasks):
            original = app.db.start

            def pause(run):
                if stage == "running":
                    item = original(run)
                joined.set()
                if not proceed.wait(30):
                    raise TimeoutError("worker was not released")
                return item if stage == "running" else original(run)

            mark = self.counter.mark()
            with patch.object(app.db, "start", pause):
                first = attempt(app.render, key, BODY)
                try:
                    self.assertTrue(joined.wait(10))
                    run = first["id"]
                    before = harness.sql_state(app, run)
                    fault = IntakeFault(app, "api", "ack", old=run)
                    with fault.installed():
                        result = attempt(app.render, key, BODY)
                    same = attempt(app.render, key, BODY)
                    after = harness.sql_state(app, run)
                    pending = attempt(app.status, run, public=True)
                finally:
                    proceed.set()
                tasks[0].result(timeout=100)
            final = attempt(app.render, key, BODY)
            image = attempt(app.image, run, public=True)
            end = harness.sql_state(app, run)
            counter = self.counter.since(mark)
            self.note("overlap", stage=stage, first=first, fault=fault.hit, reply=result,
                      before=before, after=after, replay=same, pending=pending, final=final, image=image,
                      record=end, counter=counter, submitted=len(tasks))
        self.assertIsNotNone(fault.hit)
        self.assertEqual(before, after)
        self.assertEqual((before["state"], same, pending["state"]), (stage, pending, stage))
        self.assertEqual((len(tasks), end["events"].get("dispatch"), end["events"].get("delivered")), (1, 1, 1))
        self.assertEqual([(r["id"], r["job"]) for r in counter["dispatch"]], [(run, end["job"])])
        self.assertEqual(len(counter["nodeThreads"]), 1)
        self.assertEqual((final["id"], final["state"], final["sha256"]), (run, "delivered", image["sha256"]))
        self.assertIn(result.get("status"), (200, 503))
        if result["status"] == 200:
            self.assertEqual(result, pending)


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--group":
        GROUP = sys.argv[2]
        del sys.argv[1:3]
    unittest.main(verbosity=2)
