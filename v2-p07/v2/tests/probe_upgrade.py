"""Upgrade a private, synthetic v1 backup. Run only from this side-by-side Windows checkout.

The old fixture is made by the old launchers, including a real worker crash after
the journal's dispatch marker. No caller token, launch grant or database is copied
into the report. The data under each test root always starts out empty.
"""
from __future__ import annotations

# P07 keeps this historical source for comparison only.
if __name__ == "__main__":
    raise SystemExit("此历史测试依赖旧程序和运行库。P07 已停用此入口，请按 TESTING.md 在新测试目录复核。")


import argparse
from contextlib import closing
from datetime import datetime, timezone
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

V2 = Path(__file__).resolve().parents[1]
ROOT = V2.parent.parent
PORT = 18815
TABLES = ("meta", "drafts", "revisions", "releases", "routes", "runs", "events")
SAFE = ("ok", "code", "active", "epoch", "id", "state", "release", "rev", "sha256",
        "http", "pid", "runs", "objects", "files", "stopped", "schema", "applied")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def sha(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def signature(value):
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def safe(path):
    assert path.is_absolute() and path.drive.upper() == "D:" and ".." not in path.parts
    for part in (*reversed(path.parents), path):
        assert not part.is_symlink() and not part.is_junction()
    return path


def tree(folder):
    return {f.relative_to(folder).as_posix(): sha(safe(f)) for f in sorted(folder.rglob("*")) if f.is_file()}


def copy(src, dst, *, runtime=False):
    assert safe(src).is_dir() and not safe(dst).exists()
    assert not any(f.is_symlink() or f.is_junction() for f in src.rglob("*"))
    assert shutil.disk_usage(ROOT).free > 4.22 * 1024**3
    shutil.copytree(src, dst, ignore=None if runtime else shutil.ignore_patterns("tests", "__pycache__"))


def describe(home):
    """Compare every old row including signatures. Only open a closed disposable database."""
    path = safe(home / "atelier.sqlite")
    assert path.is_file() and not list(home.glob("atelier.sqlite-*"))
    summary = {}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert db.execute("PRAGMA foreign_key_check").fetchone() is None
        for table in TABLES:
            where = " WHERE k IN ('identity', 'space') OR k LIKE 'archive:%'" if table == "meta" else ""
            data = db.execute(f"SELECT * FROM {table}{where} ORDER BY rowid").fetchall()
            summary[table] = [len(data), signature(data)]
        summary["unknown"] = db.execute("SELECT count(*) FROM runs WHERE state='unknown'").fetchone()[0]
        summary["shelved"] = db.execute("SELECT count(*) FROM meta WHERE k LIKE 'archive:%'").fetchone()[0]
        summary["active"] = db.execute("SELECT release FROM routes ORDER BY epoch DESC LIMIT 1").fetchone()[0]
        schema = db.execute("PRAGMA user_version").fetchone()[0]
    summary["objects"] = tree(home / "objects")
    summary["sameIdentity"] = signature([sha(home / "credentials" / (p + ".dpapi"))
                                         for p in ("owner", "render")])
    summary["workspace"] = sha(home / "workspace.json")
    return schema, summary


class Trial:
    def __init__(self, group, source):
        assert sys.platform == "win32" and sys.flags.optimize == 0
        assert V2.parent.name == "v2-m2" and (ROOT / "v2" / "atelier.py").is_file()
        if group:
            assert re.fullmatch(r"\d{8}T\d{6}Z-atelier-v2-dev02-[a-z0-9]+", group)
            assert (ROOT / "runs" / group / "STATUS.md").is_file()
            assert (ROOT / ".local" / group).is_dir()
        else:
            assert source is None
            group = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-atelier-v2-upgrade-") + secrets.token_hex(3)
        self.tag = secrets.token_hex(4)
        self.tmp, self.evidence = [safe(ROOT / d / group / "migration" / self.tag) for d in (".local", "runs")]
        self.tmp.mkdir(parents=True)
        self.evidence.mkdir(parents=True)
        self.seed = source or self.tag
        assert re.fullmatch("[a-f0-9]{8}", self.seed)
        fixture = safe(self.tmp.parent / self.seed)
        self.old = fixture / "before"
        self.new = self.tmp / "v2-m2"
        self.source = fixture / "首版 历史"
        self.shell = self.tmp / "独立终端"
        self.shell.mkdir()
        self.service = None
        self.env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "SystemDrive", "ProgramFiles",
                    "ProgramFiles(x86)", "COMSPEC", "PROGRAMDATA", "PATHEXT") if k in os.environ}
        self.env.update(PATH=self.env["SystemRoot"] + r"\System32", TEMP=str(self.tmp), TMP=str(self.tmp),
                        ATELIER_V2_PORT=str(PORT))
        self.events = []
        self.event("begin", tag=self.tag, source=self.seed, port=PORT, test=sha(Path(__file__)))
        with socket.socket() as check:
            check.bind(("127.0.0.1", PORT))

    def event(self, kind, **fields):
        item = dict(kind=kind, utc=now(), **fields)
        self.events.append(item)
        with (self.evidence / "events.jsonl").open("a", encoding="utf-8") as out:
            out.write(json.dumps(item, ensure_ascii=False) + "\n")
        print(kind, fields.get("test", ""), fields.get("code", ""), flush=True)

    def install(self, src, dst):
        runtime = ".local/atelier-v2/runtime"
        copy(src / "v2", dst / "v2")
        copy(src / runtime, dst / runtime, runtime=True)
        (self.evidence / (dst.name + ".json")).write_text(json.dumps(tree(dst), indent=2), encoding="utf-8")
        self.event("copy", test=dst.name, product=signature(tree(dst / "v2")),
                   runtime=signature(tree(dst / runtime)))

    def command(self, base, home, app, *args, rc=0):
        assert base in (self.old, self.new) and safe(home).is_relative_to(self.tmp) and home != self.tmp
        command = [str(base / "v2" / (app + ".cmd")), *args, "--json"]
        proc = subprocess.run(command, env=dict(self.env, ATELIER_V2_HOME=str(home)), cwd=self.shell,
                              capture_output=True, timeout=150, encoding="utf-8")
        assert proc.stdout, (app, proc.returncode)
        body = json.loads(proc.stdout)
        report = {k: body[k] for k in SAFE if k in body and type(body[k]) in (str, int, bool)}
        test = app + (" " + " ".join(args[:2]) if app == "atelier" else "")
        self.event("cmd", test=test, edition=base.name, home=home.name, rc=proc.returncode, **report)
        assert proc.returncode == rc and bool(body["ok"]) == (rc == 0), report
        return body

    def start(self, base, home):
        assert self.service is None
        result = self.command(base, home, "Start-Atelier", "--no-browser")
        self.service = base, home
        assert not result["reused"] and result["url"] == f"http://127.0.0.1:{PORT}"
        assert Path(result["entry"]).is_relative_to(home / "launch")

    def stop(self):
        if self.service is None:
            return
        assert self.command(*self.service, "Stop-Atelier")["stopped"]
        self.service = None
        with socket.socket() as sock:
            sock.settimeout(0.4)
            assert sock.connect_ex(("127.0.0.1", PORT)) != 0
        self.event("closed", port=PORT)

    def cli(self, *args, rc=0):
        return self.command(*self.service, "atelier", *args, rc=rc)

    def request(self, order):
        return self.command(*self.service, "Render", "寄给海岸的灯塔明信片 " + self.seed,
                            "--key", self.seed + "-" + order, rc=5 if order == "paused" else 0)

    def render(self, order, release, fresh=False):
        r = self.request(order)
        assert r["http"] == (202 if fresh else 200) and r["release"] == release
        file = Path(r["path"])
        assert file.is_relative_to(self.service[1] / "exports") and sha(file) == r["sha256"]
        assert file.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
        if fresh:
            shutil.copyfile(file, self.evidence / (order + ".png"))
        return r["id"], r["sha256"]

    def crash(self):
        # Only this disposable process exits. Use the old production API and stop
        # after the durable running marker, before the execution engine launches.
        assert self.service is None and self.source.is_relative_to(self.tmp)
        script = """
import sys, os, threading
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from atelier2.identity import Identity, Exclusive
from atelier2.studio import Studio
def interrupt(event,args):
    if event=='atelier.dispatch':
        os._exit(86)
home = Path(os.environ["ATELIER_V2_HOME"])
with Exclusive(home):
    studio = Studio(home, Identity(home).stamp)
    sys.addaudithook(interrupt)
    studio.render(sys.argv[2]+'-paused', {'request':'寄给海岸的灯塔明信片 '+sys.argv[2]})
    threading.Event().wait(5)
"""
        cmd = [str(self.old / ".local/atelier-v2/runtime/python/python.exe"), "-I", "-B", "-X", "utf8",
               "-c", script, str(self.old / "v2"), self.seed]
        result = subprocess.run(cmd, env=dict(self.env, ATELIER_V2_HOME=str(self.source)), cwd=self.shell,
                                capture_output=True, timeout=60)
        assert result.returncode == 86
        self.event("dispatch_crash", rc=result.returncode, scope="synthetic v1 Studio worker")

    def verify_orders(self):
        assert self.request("paused")["state"] == "unknown"
        first = self.render("initial", "V1")
        second = self.render("personal", "V2")
        assert first[1] != second[1]
        flows = self.cli("flow", "list")
        assert (flows["epoch"], flows["active"]) == (3, "V1")
        assert any(f["id"] == "shelved" and f["archived"] for f in flows["flows"])
        assert self.cli("flow", "show", "custom")["rev"] == 3
        previous = self.cli("release", "list")
        assert {v["id"] for v in previous["releases"]} == {"V1", "V2"}
        if self.service[0] == self.new:
            assert all(v["legacy"] and not v["external"] for v in previous["releases"])
        count = self.cli("run", "list")["total"]
        self.event("history", test=self.service[1].name, count=count, oldKeys=True, archived=True,
                   firstId=first[0], secondId=second[0], firstSha=first[1], secondSha=second[1])
        return count

    def prepare(self):
        assert self.seed == self.tag
        self.install(ROOT, self.old)
        self.start(self.old, self.source)
        one = self.render("initial", "V1", True)
        self.cli("flow", "new", "灯塔的信 " + self.seed, "--id", "custom", "--template", "sample")
        self.cli("node", "set", "custom", "frame", "color=ink", "width=27", "--expect", "1")
        result = self.cli("release", "publish", "custom", "--expect", "2", "--epoch", "1")
        assert result["active"] == "V2"
        two = self.render("personal", "V2", True)
        assert one[1] != two[1]
        self.cli("flow", "new", "另存草稿", "--id", "shelved", "--source", "custom", "--expect", "2")
        self.cli("flow", "archive", "shelved", "--expect", "1")
        self.cli("node", "set", "custom", "frame", "color=coral", "width=32", "--expect", "2")
        preview = self.cli("run", "preview", "jury", "海风中的图书馆 " + self.seed, "--wait")
        self.cli("run", "rereview", preview["id"], "--profile", "color", "--wait")
        self.cli("release", "rollback", "V1", "--epoch", "2")
        self.stop()
        self.crash()
        self.start(self.old, self.source)
        assert self.command(*self.service, "Diagnose")["unknown"] == 1
        count = self.verify_orders()
        self.stop()
        result = self.command(self.old, self.source, "Backup-Atelier")
        snapshot = Path(result["path"])
        assert snapshot.parent == self.source / "backups" and snapshot.name.startswith("Atelier-")
        snapshot_home = snapshot / "atelier-v2"
        assert result["manifestSha256"] == sha(snapshot / "manifest.json")
        listing = json.loads((snapshot / "manifest.json").read_bytes())
        assert listing["files"] == tree(snapshot_home)
        assert listing["format"] == "atelier-workspace-1"
        schema, before = describe(snapshot_home)
        assert schema == 1 and before == describe(self.source)[1]
        assert before["drafts"][0] == 5 and before["revisions"][0] == 7
        assert before["shelved"] == before["unknown"] == 1
        assert before["runs"][0] == count and before["routes"][0] == 3 and before["active"] == "V1"
        self.event("fixture", tag=self.tag, schema=schema, manifest=result["manifestSha256"],
                   rows={k: before[k][0] for k in TABLES}, images=len(before["objects"]), unknown=1, shelved=1,
                   active="V1", logical=signature(before), sourcePristine=True)

    def restore(self, snapshot, target, *, apply=False, pin=None, expect=None):
        assert target.is_relative_to(self.tmp)
        args = [str(self.new / ".local/atelier-v2/runtime/python/python.exe"), "-I", "-B", "-X", "utf8",
                str(self.new / "v2/atelier2/migration.py"), "--backup", str(snapshot), "--to", str(target), "--json"]
        if apply:
            args += ["--apply"]
        if pin:
            args += ["--sha256", pin]
        p = subprocess.run(args, cwd=self.shell, env=self.env, capture_output=True, timeout=120, encoding="utf-8")
        assert p.stdout, p.returncode
        assert p.stdout.isascii(), "The JSON pipe must preserve Unicode in both legacy and UTF-8 PowerShell"
        result = json.loads(p.stdout)
        report = {k: result[k] for k in SAFE if k in result}
        self.event("cmd", test="restore" if apply else "preflight", rc=p.returncode, dest=target.name, **report)
        assert result["ok"] == (expect is None) and p.returncode == (0 if expect is None else 1), report
        if expect:
            assert result["code"] == expect, report
        else:
            assert result["applied"] == apply and result["schema"] == 2 and not result["providerCredentialsCopied"]
            assert target.exists() == apply and Path(result["destination"]) == target
        return result

    def interrupt(self, snapshot, target, before):
        # Select only the disposable stage opened for the real upgrade. A hard
        # process exit after user_version=2 tests atomicity of *all* DDL changes.
        script = """
from pathlib import Path
import os, sqlite3, sys
sys.path.insert(0,sys.argv[1])
from atelier2 import migration
connect = sqlite3.connect
class Interrupted(sqlite3.Connection):
    def execute(self, sql, *args):
        result = super().execute(sql, *args)
        if sql == 'PRAGMA user_version=2':
            assert self.in_transaction
            assert super().execute("SELECT count(*) FROM provider_settings").fetchone()[0] == 0
            os._exit(87)
        return result
def wrapped(file, **kw):
    if str(file).endswith('atelier.sqlite?mode=rw') and '.partial-restore-' in str(file):
        connection = connect(file, **kw, factory=Interrupted)
        connection.execute("PRAGMA cache_size=2")
        return connection
    return connect(file, **kw)
sqlite3.connect = wrapped
migration.restore(Path(sys.argv[2]),Path(sys.argv[3]),apply=True)
"""
        args = [str(self.new / ".local/atelier-v2/runtime/python/python.exe"), "-I", "-B", "-X", "utf8",
                "-c", script, str(self.new / "v2"), str(snapshot), str(target)]
        p = subprocess.run(args, cwd=self.shell, env=self.env, capture_output=True, timeout=120)
        assert p.returncode == 87 and not target.exists(), p.returncode
        (partial,) = self.tmp.glob(".partial-restore-*")
        # This is a crash-inspection copy. Never use the incomplete stage as a restored workspace.
        with closing(sqlite3.connect(safe(partial / "atelier.sqlite"))) as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == 1
            assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name='provider_settings'").fetchone()
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        assert describe(partial) == (1, before)
        self.event("migration_crash", test="immediately before COMMIT", rc=p.returncode, noDestination=True,
                   rolledBackSchema=1, preservedOldRows=True, logical=signature(before))

    def explicit_upgrade(self, restored, before):
        self.start(self.new, restored)
        count = self.verify_orders()
        assert count == before["runs"][0]
        diagnosis = self.command(*self.service, "Diagnose", rc=1)
        assert diagnosis["code"] == "legacy_release"
        refusal = self.command(*self.service, "Render", "尚未确认重新发布", "--key", self.seed + "-early", rc=4)
        assert refusal["http"] == 409 and "path" not in refusal
        assert "重新发布" in refusal["error"] and "旧单" in refusal["error"]
        self.event("legacy_guidance", test="new-order refusal", message=refusal["error"])
        assert self.cli("run", "list")["total"] == count
        self.stop()
        assert describe(restored) == (2, before)
        self.start(self.new, restored)
        assert self.verify_orders() == count
        self.stop()
        assert describe(restored) == (2, before)
        self.event("reopened", test="two cold starts", separateOrders=False, oldKeys=True,
                   refusedBeforeRepublish=True, logical=signature(before))

        self.start(self.new, restored)
        plan = self.cli("flow", "plan", "custom", "--expect", "3")
        assert self.cli("release", "list")["epoch"] == 3
        assert self.cli("run", "list")["total"] == count
        published = self.cli("release", "publish", "custom", "--expect", "3", "--epoch", "3",
                             "--approval", plan["approval"])
        assert published["active"] == "V3" and published["epoch"] == 4
        incompatible = self.cli("release", "rollback", "V2", "--epoch", "4", rc=2)
        assert incompatible["code"] == "legacy_release"
        assert self.cli("release", "list")["epoch"] == 4
        order = self.render("migrated", "V3", True)
        self.render("initial", "V1")
        self.render("personal", "V2")
        assert self.request("paused")["state"] == "unknown"
        assert self.cli("run", "list")["total"] == count + 2
        self.stop()
        self.event("republished", test="manual flow plan and publish", active="V3", epoch=4,
                   newId=order[0], newSha=order[1], increasedByProbeAndOneOrder=True, previousKeysPreserved=True)

    def exercise(self, offline_only=False):
        self.install(V2.parent, self.new)
        (snap,) = self.source.glob("backups/Atelier-*")
        before = tree(self.source)
        original = snap / "atelier-v2"
        schema, content = describe(original)
        pin = sha(snap / "manifest.json")
        assert schema == 1 and content["unknown"] == 1 and content["active"] == "V1"
        prepared = self.evidence.parent / self.seed / "events.jsonl"
        logged = [e for line in prepared.read_text(encoding="utf-8").splitlines()
                  if (e := json.loads(line))["kind"] == "fixture"]
        assert len(logged) == 1 and logged[0]["manifest"] == pin and logged[0]["logical"] == signature(content)
        restored = self.tmp / "新版 复核"
        preview = self.restore(snap, restored)
        assert preview["manifestSha256"] == pin and preview["sourceSchema"] == 1
        self.restore(snap, restored, apply=True, pin="0"*64, expect="restore_changed")
        assert not restored.exists() and tree(self.source) == before
        self.restore(snap, self.shell, apply=True, expect="restore_exists")
        assert not any(self.shell.iterdir())
        bad = self.tmp / "不完整备份"
        copy(snap, bad)
        manifest = json.loads((bad / "manifest.json").read_bytes())
        manifest["files"]["../unregistered"] = "a" * 64
        (bad / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        self.restore(bad, restored, apply=True, expect="restore_manifest")
        assert not restored.exists() and not (self.tmp / "unregistered").exists()
        self.restore(snap, bad / "atelier-v2" / "nested", apply=True, expect="restore_path")
        image = next((bad / "atelier-v2/objects").glob("*/*.png"))
        raw = image.read_bytes()
        image.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
        self.restore(bad, restored, apply=True, expect="file_mismatch")
        assert not restored.exists()
        self.event("negative", test="wrong hash, existing root, manifest path, nested workspace, damaged original",
                   noDestination=True)
        self.interrupt(snap, restored, content)
        assert tree(self.source) == before
        rollback = self.tmp / "回到旧版"
        copy(original, rollback)
        assert tree(rollback) == tree(original)
        self.start(self.old, rollback)
        assert self.verify_orders() == content["runs"][0]
        self.render("v1new", "V1", True)
        self.stop()
        assert describe(rollback)[0] == 1 and tree(self.source) == before
        self.event("rollback", test="cold old launch from matched v1 backup", recoveredUnknown=True,
                   oldKeys=True, newOrder="V1", savedBackupPristine=True)
        self.restore(snap, restored, apply=True, pin=pin)
        assert describe(restored) == (2, content) and not (restored / "provider-vault").exists()
        self.event("upgraded", schema=2, logical=signature(content), allRows=True, allImages=True, sameIdentity=True)
        if not offline_only:
            protected = self.tmp / "data" / "atelier-v2"
            copy(original, protected)
            pristine = tree(protected)
            refusal = self.command(self.new, protected, "Start-Atelier", "--no-browser", rc=1)
            assert refusal["code"] == "legacy_home" and tree(protected) == pristine
            refusal = self.command(self.new, protected, "Render", "不能发给首版", "--key", self.seed, rc=2)
            assert refusal["code"] == "legacy_home" and tree(protected) == pristine
            self.event("reserved_path", test="synthetic old default location", beforeServiceLaunch=True,
                       originalUntouched=True)
            old_copy = self.tmp / "禁止直接旧库"
            copy(original, old_copy)
            wrong = self.command(self.new, old_copy, "Start-Atelier", "--no-browser", rc=1)
            assert wrong["code"] == "legacy_home" and describe(old_copy) == (1, content)
            new_copy = self.tmp / "禁止直接新库"
            copy(restored, new_copy)
            wrong = self.command(self.old, new_copy, "Start-Atelier", "--no-browser", rc=1)
            assert wrong["code"] == "schema" and describe(new_copy) == (2, content)
            self.event("edition_mismatch", test="old with new and new with old", refusedBoth=True)
            self.explicit_upgrade(restored, content)

        latest = self.command(self.new, restored, "Backup-Atelier")
        copy2 = self.tmp / "再开备份"
        snap2 = Path(latest["path"])
        self.restore(snap2, copy2, apply=True, pin=latest["manifestSha256"])
        assert tree(copy2) == tree(snap2 / "atelier-v2") and describe(copy2) == describe(restored)
        if not offline_only:
            self.start(self.new, copy2)
            assert self.command(*self.service, "Diagnose")["active"] == "V3"
            self.render("migrated", "V3")
            self.render("initial", "V1")
            self.render("personal", "V2")
            assert self.request("paused")["state"] == "unknown"
            self.stop()
        assert tree(self.source) == before
        assert all(not (base / "data").exists() for base in (self.new, self.old))
        self.event("restored", test="M2 snapshot", legacyPristine=True, exactBytes=True, credentialsExcluded=True,
                   newServiceTested=not offline_only, noAuthorWorkspace=True)

    def report(self, ok, phase):
        summary = dict(ok=ok, utc=now(), phase=phase, source=self.seed,
                       cases=[x for x in self.events if x["kind"] != "cmd"],
                       commands=sum(x["kind"] == "cmd" for x in self.events))
        (self.evidence / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                                    encoding="utf-8")
        sums = "".join(f"{sha(f)}  {f.name}\n" for f in sorted(self.evidence.iterdir()) if f.is_file())
        (self.evidence / "SHA256SUMS").write_text(sums, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--group")
    parser.add_argument("--source")
    parser.add_argument("--phase", choices=("prepare", "exercise", "offline", "all"), default="all")
    args = parser.parse_args()
    assert (args.source is not None) == (args.phase in ("exercise", "offline"))
    trial = Trial(args.group, args.source)
    print("Evidence", trial.evidence, flush=True)
    ok = False
    try:
        if args.phase in ("prepare", "all"):
            trial.prepare()
        if args.phase != "prepare":
            trial.exercise(args.phase == "offline")
        ok = True
    finally:
        trial.stop()
        trial.report(ok, args.phase)
    print("PASS", args.phase)


if __name__ == "__main__":
    main()
