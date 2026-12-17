"""Round-trip a disposable workspace through the real Windows backup launcher and the author's guide.

Run the bundled python.exe -I -B -X utf8 v2/tests/probe_backup.py [--group ...].
The optional group must already be a current Atelier v2 development acceptance group.
Everything runs in isolated copies, never the default author workspace.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys

V2 = Path(__file__).resolve().parents[1]
ROOT = V2.parent
PRIVATE = ROOT / ".local" / "atelier-v2" / "runtime"
SAFE_REPORT = {
    "id",
    "http",
    "state",
    "active",
    "release",
    "epoch",
    "rev",
    "sha256",
    "stopped",
    "code",
    "runs",
    "files",
    "objects",
    "drafts",
    "revisions",
    "bytes",
    "pid",
    "ok",
    "width",
    "height",
}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def sha(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def tree(folder):
    return {
        file.relative_to(folder).as_posix(): sha(file) for file in sorted(folder.rglob("*")) if file.is_file()
    }


def check_path(path):
    assert path.is_absolute() and path.drive.upper() == "D:" and ".." not in path.parts
    for part in (*reversed(path.parents), path):
        assert not part.is_junction() and not part.is_symlink(), "Isolated test paths must not be redirects"
    return path


def allocate(group):
    tag = secrets.token_hex(4)
    if group:
        assert re.fullmatch(r"\d{8}T\d{6}Z-atelier-v2-dev01-[a-z0-9]+", group)
        assert (ROOT / "runs" / group / "STATUS.md").is_file()
        assert (ROOT / ".local" / group).is_dir()
    else:
        group = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-atelier-v2-backup-") + tag
    tmp, evid = [check_path(ROOT / folder / group / "backup" / tag) for folder in (".local", "runs")]
    assert not tmp.exists() and not evid.exists()
    assert shutil.disk_usage(ROOT).free > 5.07 * (1024**3)
    tmp.mkdir(parents=True)
    evid.mkdir(parents=True)
    return tmp, evid


class Trial:
    def __init__(self, tmp, evid):
        self.tmp, self.evid = tmp, evid
        self.events = []
        self.process = None
        self.base = tmp / "离线 副本"
        self.product = self.base / "v2"
        self.src = tmp / "旧 工作区"
        self.restored = tmp / "恢复 新" / "atelier-v2"
        self.launch = tmp / "独立终端"
        self.launch.mkdir()
        for source in (V2, PRIVATE):
            assert all(not f.is_symlink() and not f.is_junction() for f in source.rglob("*"))
        shutil.copytree(V2, self.product, ignore=shutil.ignore_patterns("tests", "__pycache__"))
        shutil.copytree(PRIVATE, self.base / ".local/atelier-v2/runtime")
        self.py = self.base / ".local/atelier-v2/runtime/python/python.exe"
        self.env = {
            k: os.environ[k]
            for k in (
                "SystemRoot",
                "WINDIR",
                "SystemDrive",
                "ProgramFiles",
                "ProgramFiles(x86)",
                "COMSPEC",
                "PROGRAMDATA",
                "PATHEXT",
            )
            if k in os.environ
        }
        self.env.update(
            PATH=self.env["SystemRoot"] + r"\System32", TEMP=str(tmp), TMP=str(tmp), ATELIER_V2_PORT="18760"
        )
        self.event("copy", test_source=sha(Path(__file__)), product_files=tree(self.product), port=18760)

    def event(self, kind, **fields):
        item = dict(kind=kind, utc=now(), **fields)
        self.events.append(item)
        with (self.evid / "events.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
        print(kind, fields.get("test", ""), fields.get("code", ""), flush=True)

    def command(self, home, name, *args, expect=None):
        assert home.is_relative_to(self.tmp) and home != self.tmp
        env = dict(self.env, ATELIER_V2_HOME=str(home))
        result = subprocess.run(
            [str(self.product / (name + ".cmd")), *args, "--json"],
            cwd=self.launch,
            env=env,
            capture_output=True,
            timeout=150,
            encoding="utf-8",
        )
        body = json.loads(result.stdout)
        safe = {k: v for k, v in body.items() if k in SAFE_REPORT and type(v) in (int, str, bool)}
        self.event("cmd", test=name, home=home.name, rc=result.returncode, **safe)
        assert bool(body["ok"]) == (expect is None) and (result.returncode == 0) == (expect is None), safe
        if expect is not None:
            assert body["code"] == expect, safe
        return body

    def start(self, home):
        answer = self.command(home, "Start-Atelier", "--no-browser")
        self.process = home
        assert not answer["reused"] and answer["url"] == "http://127.0.0.1:18760"
        assert Path(answer["entry"]).is_relative_to(home / "launch")

    def stop(self):
        if self.process is None:
            return
        assert self.command(self.process, "Stop-Atelier")["stopped"]
        self.process = None
        with socket.socket() as sock:
            sock.settimeout(0.4)
            assert sock.connect_ex(("127.0.0.1", 18760)) != 0
        self.event("port_closed", port=18760)

    def cli(self, *args):
        assert self.process
        return self.command(self.process, "atelier", *args)

    def render(self, line, key, release, label, first):
        receipt = self.command(self.process, "Render", line, "--key", key)
        file = Path(receipt["path"])
        assert receipt["release"] == release and receipt["http"] == (202 if first else 200)
        assert file.is_relative_to(self.process / "exports")
        assert file.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" and sha(file) == receipt["sha256"]
        shutil.copyfile(file, self.evid / (label + ".png"))
        return receipt["id"], receipt["sha256"]

    def guide(self, snap, good=True):
        # Execute the guide's exact read-only PowerShell check with only its two user paths set here.
        text = (self.product / "BACKUP.md").read_text(encoding="utf-8")
        block = text.split("```powershell\n")[1].split("\n```")[0].splitlines()[2:]
        ps = shutil.which("pwsh") or shutil.which("powershell")
        assert ps
        env = dict(self.env, S=str(snap), D=str(self.restored))
        command = "\n".join(
            ["$ErrorActionPreference = 'Stop'", "$Snapshot=$env:S", "$Restored=$env:D", *block]
        )
        proc = subprocess.run(
            [ps, "-NoProfile", "-NonInteractive", "-Command", command],
            cwd=self.launch,
            env=env,
            capture_output=True,
            timeout=60,
        )
        assert (proc.returncode == 0) == good
        self.event("guide", test="original" if good else "changed_after_use", rc=proc.returncode)

    def conflict(self, folder):
        # Force an actual existing directory name. No database or file operation is mocked.
        code = """import os,sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,os.environ["V2_TEST"])
from atelier2 import backup as mod
from atelier2.common import Fault
with patch.object(mod,"_name",return_value=os.environ["COLLIDE"]):
    try:
        mod.backup(Path(os.environ["SPACE"]))
    except Fault as e:
        assert e.code=="backup_conflict"
    else:
        raise AssertionError("overwrite")
"""
        env = dict(self.env, V2_TEST=str(self.product), SPACE=str(self.src), COLLIDE=folder.name)
        q = subprocess.run(
            [str(self.py), "-I", "-B", "-X", "utf8", "-c", code],
            cwd=self.launch,
            env=env,
            capture_output=True,
            timeout=60,
        )
        assert q.returncode == 0
        self.event("rejected", test="name collision")

    def interrupted(self, snapshot):
        # Raise after one whole file and the first bytes of the next. Keep the old backup intact.
        code = """import os,sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,os.environ["V2_TEST"])
from atelier2 import backup as mod
from atelier2.common import Fault
copy = mod.shutil.copyfileobj
def inject(old,new):
    if Path(old.name).name == 'atelier.sqlite':
        new.write(old.read(10))
        raise OSError("injected")
    return copy(old,new)
with patch.object(mod.shutil,"copyfileobj",side_effect=inject):
    try:
        mod.backup(Path(os.environ["SPACE"]))
    except Fault as e:
        assert e.code=="backup_io"
    else:
        raise AssertionError("must fail")
"""
        env = dict(self.env, V2_TEST=str(self.product), SPACE=str(self.src))
        previous = tree(snapshot)
        q = subprocess.run(
            [str(self.py), "-I", "-B", "-X", "utf8", "-c", code],
            cwd=self.launch,
            env=env,
            capture_output=True,
            timeout=60,
        )
        assert q.returncode == 0
        assert list(snapshot.parent.glob("Atelier-*")) == [snapshot] and previous == tree(snapshot)
        (partial,) = snapshot.parent.glob(".partial-*")
        assert not (partial / "manifest.json").exists()
        assert (partial / "atelier-v2/atelier.sqlite").stat().st_size == 10
        self.event("rejected", test="injected partial copy", previous_unchanged=True, partial_bytes=10)

    def redirect(self, folder):
        home = self.tmp / "case-redirect"
        to = self.tmp / "redirect-target"
        to.mkdir()
        shutil.copytree(folder / "atelier-v2", home)
        script = r"""
$ErrorActionPreference='Stop'
$Link=Join-Path $env:ATELIER_V2_HOME 'backups'
$Target=(Resolve-Path -LiteralPath $env:OWNED).Path
if ((Split-Path -Parent $env:ATELIER_V2_HOME) -ne (Split-Path -Parent $Target)) { throw 'path' }
$J=New-Item -ItemType Junction -Path $Link -Target $Target
try {
    $Answer= & $env:BACKUP_CMD --json | ConvertFrom-Json
    if ($Answer.code -ne 'unsafe_path' -or $Answer.ok -or $LASTEXITCODE -ne 1) { throw 'wrong result' }
    if ((Get-ChildItem -LiteralPath $Target -Force)) { throw 'redirect touched' }
} finally {
    if ((Get-Item -LiteralPath $Link -Force).LinkType -ne 'Junction') { throw 'not our junction' }
    Remove-Item -LiteralPath $Link -ErrorAction Stop
}
"""
        ps = shutil.which("pwsh")
        if not ps:
            self.event("unverified", test="junction", reason="PowerShell 7 not installed")
            return
        env = dict(
            self.env,
            ATELIER_V2_HOME=str(home),
            OWNED=str(to),
            BACKUP_CMD=str(self.product / "Backup-Atelier.cmd"),
        )
        q = subprocess.run(
            [ps, "-NoProfile", "-NonInteractive", "-Command", script],
            cwd=self.launch,
            env=env,
            capture_output=True,
            timeout=60,
        )
        assert q.returncode == 0 and not (home / "backups").exists() and to.is_dir() and not any(to.iterdir())
        self.event("rejected", test="backups directory junction", code="unsafe_path", target_empty=True)

    def defects(self, folder, unselected):
        source = folder / "atelier-v2"
        photo = source / "objects" / unselected[:2] / (unselected + ".png")
        assert photo.is_file()
        cases = [
            ("missing", "backup_missing"),
            ("swapped", "file_mismatch"),
            ("link", "unsafe_path"),
            ("wal", "backup_unclean"),
            ("credential", "backup_missing"),
        ]
        for test, code in cases:
            home = self.tmp / ("case-" + test)
            neglected = (
                photo
                if test in {"missing", "swapped", "link"}
                else source / "credentials/render.dpapi"
                if test == "credential"
                else None
            )

            def exclude(path, names):
                return [name for name in names if Path(path) / name == neglected]

            shutil.copytree(source, home, ignore=exclude)
            dst = home / photo.relative_to(source)
            if test == "swapped":
                raw = photo.read_bytes()
                dst.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
            if test == "link":
                clone = home / "unused.png"
                shutil.copyfile(photo, clone)
                os.link(clone, dst)
            if test == "wal":
                (home / "atelier.sqlite-wal").write_bytes(b"uncheckpointed-test-double")
            before = tree(home)
            self.command(home, "Backup-Atelier", expect=code)
            assert not (home / "backups").exists()
            assert all(sha(home / name) == expected for name, expected in before.items())
            self.event("rejected", test=test, code=code)

    def run(self):
        self.command(self.src, "Backup-Atelier", expect="backup_missing")
        assert not self.src.exists()
        self.start(self.src)
        self.command(self.src, "Backup-Atelier", expect="backup_busy")
        assert not (self.src / "backups").exists()
        nonce = secrets.token_hex(3).upper()
        line = "海边的灯塔与明信片 " + nonce
        keys = [secrets.token_hex(10) for _ in range(3)]
        v1 = self.render(line, keys[0], "V1", "before-V1", True)
        flow = self.cli("flow", "new", "复核画册 " + nonce, "--template", "sample")["id"]
        self.cli("node", "set", flow, "frame", "color=ink", "width=27", "--expect", "1")
        publication = self.cli("release", "publish", flow, "--expect", "2", "--epoch", "1")
        assert publication["active"] == "V2"
        v2 = self.render(line, keys[1], "V2", "before-V2", True)
        assert v1[1] != v2[1]
        self.cli("node", "set", flow, "frame", "color=coral", "width=32", "--expect", "2")
        draft = self.cli("flow", "show", flow)
        assert draft["rev"] == 3
        previous = self.cli("release", "list")
        trial = self.cli("run", "preview", "jury", "桃子在图书馆书架间看到晴汐 " + nonce, "--wait")
        full = self.cli("run", "show", trial["id"])
        batch = next(s["outputs"]["batch"] for s in full["trace"] if s["type"].endswith(".Paint"))
        unpicked = next(i["sha256"] for i in batch["items"] if i["sha256"] != full["sha256"])
        count = self.cli("run", "list")["total"]
        self.stop()

        # Include tempting but out-of-scope files to verify the explicit allowlist.
        for leaf in (
            "unknown.txt",
            "tmp/filler",
            "launch/entry-placeholder.html",
            "credentials/unknown",
            "objects/a1/" + ("a1" * 32) + ".png",
        ):
            file = self.src / leaf
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(b"isolated auxiliary test file")
        before = tree(self.src)
        result = self.command(self.src, "Backup-Atelier")
        snap = Path(result["path"])
        assert snap.parent == self.src / "backups" and snap.name.startswith("Atelier-")
        copy = snap / "atelier-v2"
        manifest = json.loads((snap / "manifest.json").read_bytes())
        assert sha(snap / "manifest.json") == result["manifestSha256"]
        assert sorted(p.name for p in snap.iterdir()) == ["atelier-v2", "manifest.json"]
        assert set(manifest["releaseLocks"]) == {"V1", "V2"}
        assert manifest["summary"]["runs"] == count and manifest["summary"]["active"] == "V2"
        assert result["objects"] >= 7 and result["files"] == result["objects"] + 4
        expected = {
            k: v
            for k, v in before.items()
            if k
            in {"atelier.sqlite", "workspace.json", "credentials/owner.dpapi", "credentials/render.dpapi"}
            or (k.startswith("objects/") and k.endswith("/" + v + ".png"))
        }
        assert manifest["files"] == tree(copy) == expected
        assert all(sha(self.src / k) == v for k, v in before.items())
        archived = tree(snap)
        self.event(
            "inventory",
            test="only registered records",
            objects=result["objects"],
            exact_database=True,
            cipher_pair_copied=True,
            auxiliary_files_ignored=True,
        )
        self.conflict(snap)
        self.interrupted(snap)
        self.redirect(snap)
        second = self.command(self.src, "Backup-Atelier")
        assert Path(second["path"]) != snap and tree(snap) == archived
        assert tree(Path(second["path"]) / "atelier-v2") == expected
        self.defects(snap, unpicked)

        shutil.copytree(copy, self.restored)
        self.guide(snap)
        self.start(self.restored)
        assert self.command(self.restored, "Diagnose")["active"] == "V2"
        assert self.cli("flow", "show", flow) == draft
        assert self.cli("release", "list") == previous
        assert self.cli("run", "show", trial["id"]) == full
        assert self.render(line, keys[0], "V1", "after-V1", False) == v1
        assert self.render(line, keys[1], "V2", "after-V2", False) == v2
        assert self.cli("run", "list")["total"] == count
        fresh = self.render(line, keys[2], "V2", "new-V2", True)
        assert fresh[0] != v2[0] and fresh[1] == v2[1]
        child = self.cli("run", "rereview", trial["id"], "--profile", "color", "--wait")
        assert child["counts"] == {"draws": 0, "judges": 3, "aggregations": 1}
        assert all(sha(self.src / k) == v for k, v in before.items())
        self.event(
            "restored",
            test="old IDs and new order",
            revision=draft["rev"],
            active="V2",
            previous_count=count,
            old_v1=v1[0],
            old_v2=v2[0],
            new_v2=fresh[0],
            rereview=child["counts"],
            source_data_unchanged=True,
        )
        self.stop()
        assert tree(snap) == archived
        assert not (self.base / "data").exists()
        self.guide(snap, good=False)
        self.event("verified", test="working copy diverged, backup untouched", backup_unchanged=True)


def main():
    assert sys.platform == "win32" and sys.flags.optimize == 0
    p = argparse.ArgumentParser()
    p.add_argument("--group")
    tmp, evid = allocate(p.parse_args().group)
    print("Evidence", evid, flush=True)
    t = Trial(tmp, evid)
    ok = False
    try:
        t.run()
        ok = True
    finally:
        t.stop()
        summary = dict(
            ok=ok,
            utc=now(),
            cases=[e for e in t.events if e["kind"] not in {"copy", "cmd"}],
            commands=sum(e["kind"] == "cmd" for e in t.events),
        )
        (evid / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        manifest = "".join(f"{sha(file)}  {file.name}\n" for file in sorted(evid.iterdir()) if file.is_file())
        (evid / "SHA256SUMS").write_text(manifest, encoding="utf-8")
    print("Backup PASS")


if __name__ == "__main__":
    main()
