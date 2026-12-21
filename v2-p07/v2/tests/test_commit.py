"""Isolated Windows SQLite commit and rollback regression against the real local Studio.

Run with the bundled python.exe -I -B -X utf8. An optional --group names an existing
acceptance group. Never accepts an author path, accesses a running service or edits SQL.
Faults are injected into this test instance only. The original journal owns every write.
"""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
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

PRODUCT = Path(__file__).resolve().parents[1]
ROOT = PRODUCT.parents[1]
QA_TAG = os.environ.get("ATELIER_QA_TAG", "unit")
if not re.fullmatch(r"[A-Za-z0-9_-]{1,36}", QA_TAG):
    raise ValueError("Invalid P07 QA tag")
QA = Path("qa") / QA_TAG
sys.path.insert(0, str(PRODUCT))

from atelier2 import VERSION, bridge, journal, studio  # noqa: E402
from atelier2.common import Fault, RUNTIME, plain  # noqa: E402
from atelier2.identity import Exclusive, Identity  # noqa: E402

GROUP = None
FIXTURE = {"request": "海岸的红船，核对事务 4718"}


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def local(path):
    if not path.is_absolute() or path.drive.upper() != "D:" or ".." in path.parts:
        raise ValueError("仅可在 D 盘新建隔离项目")
    for p in (*reversed(path.parents), path):
        plain(p)
    return path


def fields(row):
    return {key: row[key] for key in ("id", "job", "release", "state", "code", "pending", "can_retry",
                                     "step", "ready", "sha256", "counts", "active", "epoch", "unknown")
            if key in row}


def attempt(fn, *args, **kwargs):
    """Keep expected failures as data. Never include exception text or identity details."""
    try:
        value = fn(*args, **kwargs)
    except Fault as error:
        return {"status": error.status, "code": error.code, "pending": error.body.get("pending")}
    except sqlite3.Error as error:
        return {"unhandled": type(error).__name__}
    if isinstance(value, tuple):
        return {"status": value[0], **fields(value[1])}
    if isinstance(value, bytes):
        return {"status": 200, "sha256": digest(value)}
    return {"status": 200, **fields(value)}


class Injection:
    """Tag start/finish on the worker thread. Raise inside the real tx to force its ROLLBACK,
    or immediately outside the tx to lose the acknowledgment after a successful COMMIT.
    Persistent faults also prevent the one compensating receipt write.
    """

    def __init__(self, db, point, mode):
        self.db = db
        self.point, self.mode = point, mode
        self.calls = []
        self.hit = self.block_writes = False
        self.original_tx = db.tx
        self.context = threading.local()

    def tag(self, name):
        original = getattr(self.db, name)

        def invoke(run_id, *args):
            entry = {"method": name, "id": run_id, "thread": threading.get_native_id(),
                     "state": args[0]["state"] if name == "finish" else None}
            self.calls.append(entry)
            self.context.call = entry
            try:
                return original(run_id, *args)
            finally:
                self.context.call = None
        return invoke

    @contextmanager
    def transaction(self, write=True):
        call = getattr(self.context, "call", None)
        first = write and call and call["method"] == self.point and not self.hit
        with self.original_tx(write) as tx:
            yield tx
            if first:
                self.hit = True
                self.block_writes = self.mode == "persistent"
            if write and (self.block_writes or (first and self.mode == "once")):
                if call:
                    call["error"] = "before_commit"
                raise sqlite3.OperationalError("injected rollback")
        if first and self.mode == "ack":
            call["error"] = "after_commit"
            raise sqlite3.OperationalError("injected acknowledgment loss")

    @contextmanager
    def installed(self):
        with patch.object(self.db, "tx", self.transaction), patch.object(self.db, "start", self.tag("start")), \
                patch.object(self.db, "finish", self.tag("finish")):
            yield self


class NoWriteLease:
    """Simulate BEGIN IMMEDIATE failing, below the journal's paused-state checks."""
    def __init__(self, connection):
        self.connection = connection

    def __getattr__(self, key):
        return getattr(self.connection, key)

    def execute(self, sql, *args):
        if sql == "BEGIN IMMEDIATE":
            raise sqlite3.OperationalError("injected write lease failure")
        return self.connection.execute(sql, *args)


class CounterHook:
    """Observe actual business dispatches separately from SQL events and child starts."""
    active = True

    def __init__(self):
        self.dispatches, self.launches = [], []

    def __call__(self, event, args):
        if not self.active:
            return
        if event == "atelier.dispatch":
            self.dispatches.append(dict(id=args[0], job=args[1], thread=threading.get_native_id()))
        elif (event == "subprocess.Popen" and str(bridge.RUNTIME / "node.exe") in args[1]
              and args[2] and Path(args[2]) == bridge.RUNTIME):
            self.launches.append(threading.get_native_id())

    def mark(self):
        return len(self.dispatches), len(self.launches)

    def since(self, mark):
        return {"dispatch": self.dispatches[mark[0]:], "nodeThreads": self.launches[mark[1]:]}


@contextmanager
def session(home):
    with Exclusive(home):
        app = studio.Studio(home, Identity(home).stamp)
        original = app.queue.submit
        futures = []

        def submit(*args, **kwargs):
            future = original(*args, **kwargs)
            futures.append(future)
            return future

        try:
            with patch.object(app.queue, "submit", submit):
                yield app, futures
        finally:
            app.close()


def sql_state(app, run_id):
    """Read the actual persisted state separately from Studio's in-memory view."""
    with app.db.tx(False) as tx:
        record = dict(tx.execute("SELECT id,job,state,release FROM runs WHERE id=?", (run_id,)).fetchone())
        record["events"] = dict(Counter(r[0] for r in tx.execute(
            "SELECT event FROM events WHERE run=? ORDER BY seq", (run_id,))))
        record["total"] = tx.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
    return record


def plan(app):
    data = app.plan({"flow": "sample", "rev": 1})
    return {k: data[k] for k in ("flow", "rev", "approval", "epoch")}


def route(app):
    return app.db.route()[0]


class CommitTests(unittest.TestCase):
    @classmethod
    def note(cls, event, **record):
        row = json.dumps(dict(utc=utc(), event=event, **record), ensure_ascii=False, sort_keys=True)
        if re.search(r'(?i)bearer |"(?:token|owner_proof|proof|ticket|authorization|approval)"\s*:|"[\w-]{43}"', row):
            raise AssertionError("回执包含不应落盘的数据")
        with cls.log.open("a", encoding="utf-8") as log:
            log.write(row + "\n")

    @classmethod
    def setUpClass(cls):
        local(ROOT)
        if not (sys.flags.isolated and sys.flags.dont_write_bytecode and sys.flags.utf8_mode
                and Path(sys.executable) == RUNTIME / "python" / "python.exe"):
            raise AssertionError("使用私有 python.exe -I -B -X utf8")
        tag = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + secrets.token_hex(3)
        group = GROUP or tag[:16] + "-atelier-v2-commit-" + tag[-6:]
        if not re.fullmatch(r"\d{8}T\d{6}Z-atelier-v2-[a-z0-9-]{1,48}", group):
            raise ValueError("测试记录名称无效")
        cls.home = local(ROOT / ".local" / group / QA / "commit" / ("独立 事务-" + tag))
        report = local(ROOT / "runs" / group / QA / "commit" / tag)
        if GROUP and not report.parent.parent.is_dir():
            raise ValueError("请使用已有开发记录或省略 --group")
        cls.home.mkdir(parents=True)
        report.mkdir(parents=True)
        cls.log = report / "events.jsonl"
        env = patch.dict(os.environ, {k: str(cls.home) for k in ("TMP", "TEMP", "TMPDIR", "ATELIER_V2_HOME")})
        env.start()
        cls.addClassCleanup(env.stop)
        cls.counter = CounterHook()
        sys.addaudithook(cls.counter)
        cls.addClassCleanup(setattr, cls.counter, "active", False)
        hashes = {p.name: digest(p.read_bytes()) for p in
                  [Path(__file__), Path(journal.__file__), Path(studio.__file__), Path(studio.engine.__file__),
                   Path(studio.graph.__file__), Path(bridge.__file__)]}
        print("独立测试记录", report, flush=True)
        cls.note("begin", product=VERSION, python=sys.version.split()[0], sqlite=sqlite3.sqlite_version,
                 hashes=hashes, snapshot=Path(studio.__file__).parent != PRODUCT / "atelier2",
                 nodeLock=bridge.LOCK_SHA256, home=cls.home.name)

    @classmethod
    def tearDownClass(cls):
        cls.note("closed", dispatches=len(cls.counter.dispatches), nodeLaunches=len(cls.counter.launches),
                 bytes=sum(f.stat().st_size for f in cls.home.rglob("*") if f.is_file()))

    def test_activate_requires_original_probe(self):
        with session(self.home) as (app, _):
            v1 = route(app)
            self.assertEqual(v1["active"], "V1")
            if "direct" not in [f["id"] for f in app.state()["flows"]]:
                app.author_post("/api/new", {"id": "direct", "name": "不同校验图", "template": "direct"})
            pre = app.plan({"flow": "direct", "rev": 1})
            new = app.publish({k: pre[k] for k in ("flow", "rev", "approval", "epoch")})
            current = new["active"]
            old_id = app.db.route(v1["active"])[1]["probe"]
            old_image, other = app.image(old_id), app.image(new["probe"])
            self.assertNotEqual(digest(old_image), digest(other))
            loc = local(app.archive.path(digest(old_image)))
            if not loc.is_relative_to(self.home / "objects") or loc.stat().st_nlink != 1:
                raise AssertionError("仅允许自有隔离副本的校验图")
            for code, replacement in [("file_missing", None), ("file_mismatch", other)]:
                with self.subTest(code=code):
                    before, mark = route(app), self.counter.mark()
                    backup = self.home / ("original-" + code)
                    loc.rename(backup)
                    try:
                        if replacement is not None:
                            with loc.open("xb") as stream:
                                stream.write(replacement)
                        outcome = attempt(app.activate, {"release": v1["active"], "epoch": before["epoch"]})
                        after = route(app)
                        count = self.counter.since(mark)
                        self.note("activation", expectedCode=code, before=before, after=after, outcome=outcome,
                                  probe=old_id, original=digest(old_image), replacement=digest(other) if replacement else None,
                                  dispatch=count["dispatch"])
                    finally:
                        if loc.exists():
                            loc.rename(self.home / ("displaced-" + code))
                        backup.rename(loc)
                        if route(app)["active"] != current:
                            app.activate({"release": current, "epoch": route(app)["epoch"]})
                    self.assertEqual((outcome.get("status"), outcome.get("code"), after, count["dispatch"]),
                                     (409, code, before, []))
            confirmed = app.activate({"release": v1["active"], "epoch": route(app)["epoch"]})
            self.assertEqual((confirmed["active"], app.image(old_id)), ("V1", old_image))
            self.note("activation-restored", route=route(app), probe=old_id, sha256=digest(old_image))

    def test_transaction_recovery(self):
        for point in ("start", "finish"):
            for mode in ("once", "persistent", "ack"):
                with self.subTest(point=point, mode=mode):
                    self.exercise(point, mode)

    def exercise(self, point, mode):
        key = f"commit-{point}-{mode}"
        persistent = mode == "persistent"
        committed = point == "finish" and mode == "ack"
        state = "delivered" if committed else "unknown"
        code = None if committed else ("storage" if persistent else "commit")
        with session(self.home) as (app, tasks):
            publish = plan(app)
            before = route(app)
            mark = self.counter.mark()
            with Injection(app.db, point, mode).installed() as fault:
                accepted = attempt(app.render, key, FIXTURE)
                run_id = accepted["id"]
                worker = attempt(tasks[0].result, timeout=90)
                raw = sql_state(app, run_id)
                owner = attempt(app.status, run_id)
                public = attempt(app.status, run_id, public=True)
                listed = fields(next(r for r in app.runs()["runs"] if r["id"] == run_id))
                image = attempt(app.image, run_id, public=True)
                original = [attempt(app.render, key, FIXTURE) for _ in range(3)]
                conflict = attempt(app.render, key, {"request": "另一个正文"})
                counter = self.counter.since(mark)
                after = sql_state(app, run_id)
                task_count = len(tasks)
                paused = {}
                if persistent:
                    paused["diagnosis"] = attempt(app.diagnostics)
                    paused["new"] = attempt(app.render, key + "-during", FIXTURE)
                    paused["publish"] = attempt(app.publish, publish)
                    paused["preview"] = attempt(app.preview, dict(flow="sample", rev=1, **FIXTURE))
                    with patch.object(app.db, "db", NoWriteLease(app.db.db)):
                        paused["blocked-begin-new"] = attempt(app.render, key + "-begin", FIXTURE)
                        paused["blocked-begin-preview"] = attempt(app.preview, dict(flow="sample", rev=1, **FIXTURE))
                        paused["blocked-begin-publish"] = attempt(app.publish, publish)
            if persistent:
                paused["after-fault-before-restart"] = attempt(app.render, key + "-still", FIXTURE)
            still = route(app)
            self.note("injected", point=point, mode=mode, accepted=accepted, worker=worker, dbCalls=fault.calls,
                      raw=raw, owner=owner, public=public, listed=listed, image=image, replay=original,
                      conflict=conflict, after=after, tasks=task_count, counter=counter, paused=paused,
                      before=before, routeAfter=still)
        restart = self.counter.mark()
        with session(self.home) as (app, tasks):
            recovered = attempt(app.render, key, FIXTURE)
            recovered_owner = attempt(app.status, run_id)
            disk = sql_state(app, run_id)
            counters = self.counter.since(restart)
            fresh = attempt(app.render, key + "-after", FIXTURE)
            finished = attempt(tasks[-1].result, timeout=90)
            next_id = fresh["id"]
            next_order = attempt(app.status, next_id)
            self.note("reopened", point=point, mode=mode, recovered=recovered, owner=recovered_owner,
                      raw=disk, counter=counters,
                      fresh=fresh, finished=finished, newOrder=next_order)
        # Make all observations, including recovery, before reporting a regression.
        self.assertTrue(fault.hit)
        self.assertEqual(accepted["status"], 202)
        self.assertEqual((worker.get("state"), worker.get("code")), (state, code))
        self.assertEqual(task_count, 1)
        self.assertEqual(after, raw)
        self.assertEqual(raw["state"], ("queued" if point == "start" else "running") if persistent else state)
        self.assertEqual(raw["events"]["accepted"], 1)
        expected = int(point == "finish")
        self.assertEqual(len(counter["nodeThreads"]), expected)
        self.assertEqual([(d["id"], d["job"]) for d in counter["dispatch"]], [(run_id, raw["job"])] * expected)
        self.assertEqual(len({r["thread"] for r in fault.calls}), 1)
        expected_calls = ["start"] + ["finish"] * (2 if point == "finish" and not committed else 1)
        self.assertEqual([c["method"] for c in fault.calls], expected_calls)
        if not committed:
            self.assertEqual(fault.calls[-1]["state"], "unknown")
        self.assertEqual(original, [public] * 3)
        self.assertEqual((conflict["status"], conflict["code"]), (409, "key_conflict"))
        # The RC1 caller gets a neutral pending_review. Author diagnostics retain the detailed code.
        public_code = None if committed else "pending_review"
        for seen, reason in [(owner, code), (listed, code), (public, public_code)]:
            self.assertEqual((seen["id"], seen["state"], seen.get("code"), seen["ready"], seen["pending"],
                              seen["can_retry"]), (run_id, state, reason, committed, False, False))
        self.assertEqual(image["status"], 200 if committed else 409)
        if committed:
            self.assertEqual(image["sha256"], public["sha256"])
        self.assertEqual(before, still)
        self.assertEqual(counters, {"dispatch": [], "nodeThreads": []})
        self.assertEqual((recovered["status"], recovered["id"], recovered["state"], recovered.get("code")),
                         (200, run_id, state, public_code))
        self.assertEqual((recovered_owner["status"], recovered_owner["id"], recovered_owner["state"],
                          recovered_owner.get("code")),
                         (200, run_id, state, "interrupted" if persistent else code))
        self.assertEqual((disk["job"], disk["state"], disk["events"].get(state)), (raw["job"], state, 1))
        self.assertEqual((fresh["status"], finished["state"], next_order["state"]), (202, "delivered", "delivered"))
        self.assertNotEqual(next_order["job"], raw["job"])
        for action, result in paused.items():
            with self.subTest(while_paused=action):
                self.assertEqual((result.get("status"), result.get("code")), (503, "storage"))


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--group":
        GROUP = sys.argv[2]
        del sys.argv[1:3]
    unittest.main(verbosity=2)
