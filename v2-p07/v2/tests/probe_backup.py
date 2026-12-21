"""Round-trip a disposable workspace through the real Windows backup launcher and the author's guide.

Run the bundled python.exe -I -B -X utf8 v2/tests/probe_backup.py [--group ...].
For --external use the test host's python -B -P -X utf8 with cryptography and Pillow.
The external test only talks to the disposable loopback peer and a copied service.
The optional group must already be a current Atelier v2 development acceptance group.
Everything runs in isolated copies, never the default author workspace.
"""

from __future__ import annotations

# P07 keeps this historical source for comparison only.
if __name__ == "__main__":
    raise SystemExit("此历史注入器依赖自复制程序、运行库或旧端口。P07 已停用此入口，请按 TESTING.md 在新测试目录复核。")


import argparse
import base64
from datetime import datetime, timezone
import hashlib
import http.client
from io import BytesIO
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

V2 = Path(__file__).resolve().parents[1]
PRIVATE = V2.parent / ".local" / "atelier-v2" / "runtime"
ROOT = V2.parent.parent if V2.parent.name == "v2-m2" else V2.parent
PORT = 18817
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
        assert re.fullmatch(r"\d{8}T\d{6}Z-atelier-v2-dev02-[a-z0-9]+", group)
        assert (ROOT / "runs" / group / "STATUS.md").is_file()
        assert (ROOT / ".local" / group).is_dir()
    else:
        group = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-atelier-v2-backup-") + tag
    tmp, evid = [check_path(ROOT / folder / group / "migration" / "backup" / tag) for folder in (".local", "runs")]
    assert not tmp.exists() and not evid.exists()
    assert shutil.disk_usage(ROOT).free > 4.32 * (1024**3)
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
            PATH=self.env["SystemRoot"] + r"\System32", TEMP=str(tmp), TMP=str(tmp), ATELIER_V2_PORT=str(PORT)
        )
        tested = tree(self.base)
        (evid / "tested.json").write_text(json.dumps(tested, indent=2), encoding="utf-8")
        self.event("copy", test_source=sha(Path(__file__)), product_files=tree(self.product), port=PORT)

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
        if hasattr(self, "lab"):
            assert self.lab.key not in result.stdout and self.lab.key not in result.stderr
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
        assert not answer["reused"] and answer["url"] == f"http://127.0.0.1:{PORT}"
        assert Path(answer["entry"]).is_relative_to(home / "launch")

    def stop(self):
        if self.process is None:
            return
        assert self.command(self.process, "Stop-Atelier")["stopped"]
        self.process = None
        with socket.socket() as sock:
            sock.settimeout(0.4)
            assert sock.connect_ex(("127.0.0.1", PORT)) != 0
        self.event("port_closed", port=PORT)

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

    def _guide(self, snap, block, good, *, ps=None):
        ps = ps or shutil.which("pwsh") or shutil.which("powershell")
        assert ps
        env = dict(self.env, S=str(snap), D=str(self.restored))
        command = "\n".join(
            ["$ErrorActionPreference = 'Stop'", "$Snapshot=$env:S", "$Restored=$env:D", *block]
        )
        proc = subprocess.run(
            [ps, "-NoProfile", "-NonInteractive", "-Command", command],
            cwd=self.product,
            env=env,
            capture_output=True,
            timeout=60,
        )
        assert (proc.returncode == 0) == good, (Path(ps).name, proc.returncode, good)

    def restore(self, snap):
        # Execute the author's actual commands. Only the two path variables differ.
        text = (self.product / "BACKUP.md").read_text(encoding="utf-8")
        blocks = [part.split("\n```")[0].splitlines() for part in text.split("```powershell\n")[1:]]
        self.restored.parent.mkdir()
        for ps in (shutil.which("powershell"), shutil.which("pwsh")):
            if ps:
                test = ["if ($Preview.destination -cne $Restored -or $Preview.applied) { throw 'bad preview' }"]
                self._guide(snap, blocks[0][2:] + test, True, ps=ps)
                assert not self.restored.exists()
                self.event("preview", test=Path(ps).name, exactUnicodeDestination=True, targetAbsent=True)
        self._guide(snap, blocks[0][2:] + blocks[1], True)
        assert tree(self.restored) == tree(snap / "atelier-v2")
        self.event("restore", test="documented preflight, pin and apply", exact_copy=True)

    def guide(self, snap, good=True):
        # Verify the optional read-only comparison as well.
        text = (self.product / "BACKUP.md").read_text(encoding="utf-8").split("<!-- verify-v2 -->")[1]
        block = text.split("```powershell\n")[1].split("\n```")[0].splitlines()[2:]
        for ps in (shutil.which("powershell"), shutil.which("pwsh")):
            if ps:
                self._guide(snap, block, good, ps=ps)
        self.event("guide", test="original" if good else "changed_after_use", expected_pass=good)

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
            "originals/ab/" + ("ab" * 32) + ".bin",
            "provider-vault/auxiliary.dpapi",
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
        assert manifest["format"] == "atelier-workspace-2" and manifest["summary"]["originals"] == 0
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
        assert not (copy / "provider-vault").exists() and not any((copy / "originals").rglob("*.bin"))
        assert all(sha(self.src / k) == v for k, v in before.items())
        archived = tree(snap)
        self.event(
            "inventory",
            test="only registered records",
            objects=result["objects"],
            exact_database=True,
            cipher_pair_copied=True,
            provider_credentials_excluded=True,
            auxiliary_files_ignored=True,
        )
        self.conflict(snap)
        self.interrupted(snap)
        self.redirect(snap)
        second = self.command(self.src, "Backup-Atelier")
        assert Path(second["path"]) != snap and tree(snap) == archived
        assert tree(Path(second["path"]) / "atelier-v2") == expected
        self.defects(snap, unpicked)

        self.restore(snap)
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


class ProviderTrial(Trial):
    """Real issuer, grant and recovery paths. All generations go to a local test double."""

    def request(self, path, data=None, *, render=False, expected=(200, 202)):
        from atelier2.identity import _load, proof

        assert self.process and self.process.is_relative_to(self.tmp)
        assert path.startswith("/api/") and "?" not in path
        caller = "render" if render else "owner"
        secret = _load(self.process, caller)
        info = json.loads((self.process / "instance.json").read_bytes())
        assert info["port"] == PORT
        nonce = secrets.token_hex(24)
        conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=90)
        try:
            conn.connect()
            conn.auto_open = False
            conn.request("GET", "/health?challenge=" + nonce)
            response = conn.getresponse()
            challenge = json.loads(response.read(16384))
            assert response.status == 200 and conn.sock is not None
            assert (challenge["pid"], challenge["instance"]) == (info["pid"], info["instance"])
            assert secrets.compare_digest(challenge["proof" if render else "owner_proof"],
                                          proof(secret, nonce, owner=not render))
            headers = {"Authorization": "Bearer " + secret, "Connection": "close"}
            raw = None
            if data is not None:
                headers["Content-Type"] = "application/json"
                raw = json.dumps(data, ensure_ascii=False).encode()
            conn.request("GET" if raw is None else "POST", path, raw, headers)
            response = conn.getresponse()
            payload = response.read(16 * 1024**2 + 1)
            assert len(payload) <= 16 * 1024**2
            assert self.lab.key.encode() not in payload and secret.encode() not in payload
            result = json.loads(payload) if response.headers.get_content_type() == "application/json" else payload
            code = result.get("code", "") if type(result) is dict else ""
            assert response.status in expected, (path, response.status, code)
            return result
        finally:
            conn.close()

    def counts(self, received):
        values = self.lab.counts()
        assert values["received"] == values["accepted"] == values["generations"] == received, values
        return values

    def cfg(self):
        cfg = self.request("/api/providers")
        assert cfg["test"]
        return cfg

    def grant(self, target="V2"):
        (row,) = [g for g in self.cfg()["grants"] if g["scope"] == "api" and g["target"] == target]
        return {k: row[k] for k in ("status", "cap", "remaining", "unused", "confirmed", "reserved", "unknown")}

    def configure(self):
        from PIL import Image

        assert self.cfg()["connections"] == []
        self.request("/api/provider/change", dict(kind="connection", id="local", rev=0, name="恢复测试",
                     base=self.lab.base, key=self.lab.key, timeout=30))
        self.request("/api/provider/change", dict(kind="model", id="blue", rev=0, connection="local",
                     modelId="custom-horizon-42", capability="image", sizes=["1536x1024"], qualities=["low"]))
        self.request("/api/provider/change", dict(kind="preset", id="sky", rev=0, model="blue",
                     size="1536x1024", quality="low"))
        self.materials = []
        for rev, fmt in enumerate(("PNG", "JPEG")):
            buf = BytesIO()
            Image.new("RGB", (73, 41), "#aa5b29" if rev else "#1d445b").save(buf, format=fmt)
            original = buf.getvalue()
            imported = self.request("/api/material/import", dict(id="sea", version=rev, label="海色",
                                    purpose="wide", data=base64.b64encode(original).decode()))
            assert imported["version"] == rev + 1
            assert imported["image"]["original"] == hashlib.sha256(original).hexdigest()
            self.materials.append(imported["image"])
        self.request("/api/provider/change", dict(kind="permission", rev=0, connection="local",
                     material="sea", version=1, enabled=True, connectionRev=1))
        self.cli("flow", "new", "海岸线", "--template", "model", "--id", "horizon")
        self.cli("node", "set", "horizon", "paint", "preset=sky", "--expect", "1")
        export = self.shell_export = self.launch / "export.json"
        self.cli("flow", "show", "horizon", "--out", str(export))
        assert self.lab.base not in export.read_text(encoding="utf-8") and self.lab.key.encode() not in export.read_bytes()
        assert "sky" in export.read_text(encoding="utf-8")
        self.event("setup", test="connection, declared model, preset, 2 asset versions and explicit permission",
                   counts=self.counts(0), noSecretInExport=True)

    def raw_check(self, job, row):
        detail = self.request("/api/runs/" + job)
        (action,) = detail["actions"]
        assert action["state"] == "confirmed" and detail["state"] == "delivered"
        assert action["original"] == row["image_sha256"]
        assert action["raw_size"] == row["image_bytes"]
        raw = self.request("/api/originals/" + action["id"])
        assert hashlib.sha256(raw).hexdigest() == row["image_sha256"]
        assert raw == (self.lab.out / row["image"]).read_bytes()
        assert action["image"]["sha256"] == detail["sha256"] != row["image_sha256"]
        self.request("/api/originals/" + action["id"], render=True, expected=(403,))
        return action["original"]

    def publish(self, target, epoch, cap, received):
        self.lab.set(mode="jpeg")
        flow = dict(flow="horizon", rev=2)
        body = dict(flow, request="一张海岸明信片 " + target)
        plan = self.request("/api/estimate", body)
        assert plan["count"] == plan["images"] == 1
        self.counts(received)
        pending = self.request("/api/preview", dict(body, approval=plan["approval"], acceptCost="count"))
        run = pending["id"]
        deadline = time.monotonic() + 100
        while time.monotonic() < deadline:
            current = self.request("/api/runs/" + run)
            if current["state"] not in ("queued", "running"):
                break
            time.sleep(.1)
        assert current["state"] == "delivered", (current["state"], current.get("code"))
        self.counts(received + 1)
        source_sha = self.raw_check(run, self.lab.rows()[-1])
        plan = self.request("/api/plan", dict(flow, probeRun=run))
        assert plan["canPublish"] and plan["external"]
        result = self.request("/api/publish", dict(flow, epoch=epoch, approval=plan["approval"], probeRun=run,
                              grant=dict(cap=cap, parallel=1, hours=1, acceptCost="count")))
        assert result["active"] == target and result["epoch"] == epoch + 1
        self.event("published", test="explicit preview only, no request on publication", active=target,
                   counts=self.counts(received + 1), preview=run, original=source_sha, grant=self.grant(target))
        return run

    def refused(self, label, status, received):
        result = self.command(self.process, "Render", "未批准的复核请求", "--key", secrets.token_hex(12),
                              expect=f"http_{status}")
        assert result["http"] == status and "path" not in result
        self.event("refused", test=label, http=status, counts=self.counts(received))

    def expire(self):
        # Only the provider subsystem in this disposable process sees a synthetic clock.
        # No wall-clock setting or production file is changed.
        code = """
import sys,time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from atelier2 import providers, server
class Clock:
    def time(self): return time.time()+3601
    def __getattr__(self, item): return getattr(time, item)
providers.time = Clock()
server.serve(Path(sys.argv[2]),int(sys.argv[3]))
"""
        assert self.process is None and not (self.src / "instance.json").exists()
        p = subprocess.Popen([str(self.py), "-I", "-B", "-X", "utf8", "-c", code, str(self.product),
                              str(self.src), str(PORT)], env=dict(self.env, ATELIER_V2_HOME=str(self.src)),
                             cwd=self.launch, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline = time.monotonic() + 60
            while not (self.src / "instance.json").is_file() and time.monotonic() < deadline:
                assert p.poll() is None
                time.sleep(.05)
            info = json.loads((self.src / "instance.json").read_bytes())
            assert (info["pid"], info["port"]) == (p.pid, PORT)
            self.process = self.src
            grant = self.grant()
            assert grant["status"] == "expired" and grant["unused"] == 1 and grant["remaining"] == 0
            self.refused("synthetic clock +3601 seconds", 409, 3)
            self.event("expiry", pid=p.pid, grant=grant, injectedTimeOffsetSeconds=3601, systemTimeChanged=False)
        finally:
            if self.process:
                self.stop()
            if p.poll() is None and not (self.src / "instance.json").exists():
                try:
                    p.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    p.terminate()
            assert p.wait(timeout=10) == 0

    def defects_external(self, snapshot, key):
        old = snapshot / "atelier-v2"
        name = f"originals/{key[:2]}/{key}.bin"
        saved = (old / name).read_bytes()
        for ix, issue in enumerate(("backup_missing", "file_mismatch", "archive_mismatch")):
            home = self.tmp / f"external-{ix}"
            if ix == 2:
                shutil.copytree(old, home)
                with sqlite3.connect(home / "atelier.sqlite") as db:
                    db.execute("UPDATE provider_grants SET cap=cap+1 WHERE scope='api'")
                db.close()
            else:
                shutil.copytree(old, home, ignore=shutil.ignore_patterns(key + ".bin"))
                if ix == 1:
                    (home / name).write_bytes(saved[:-1] + bytes([saved[-1] ^ 1]))
            self.command(home, "Backup-Atelier", expect=issue)
            assert not (home / "backups").exists()
            self.event("rejected", test=("missing original", "altered original", "tampered grant")[ix], code=issue)

    def scan(self, roots):
        key = self.lab.key
        markers = [key.encode(), key.encode("utf-16le"), key.encode("utf-16be"), base64.b64encode(key.encode())]
        checked = 0
        for file in [self.shell_export, *(f for root in roots for f in root.rglob("*") if f.is_file())]:
            raw = file.read_bytes()
            assert not any(v in raw for v in markers)
            assert key not in file.name
            checked += 1
        self.event("scan", test="UTF8, UTF16 LE/BE, Base64, names", files=checked, hits=0)

    def stale_ledger(self, snapshot, lost_key):
        """Negative-only fault. Simulate reverting just the DB under the still-current local vault.

        Use the disposable fixture after both snapshots have been validated and
        the real service has stopped. The ordinary restore below is separate.
        """
        assert self.process is None and self.src.parent == self.tmp
        assert not (self.src / "instance.json").exists() and not list(self.src.glob("atelier.sqlite-*"))
        current = self.command(self.src, "Backup-Atelier")
        assert current["external_actions"] == 4
        latest = check_path(Path(current["path"]) / "atelier-v2/atelier.sqlite")
        previous = check_path(snapshot / "atelier-v2/atelier.sqlite")
        target = check_path(self.src / "atelier.sqlite")
        assert all(f.is_relative_to(self.tmp) and f.stat().st_nlink == 1 for f in (latest, previous, target))
        assert sha(target) == sha(latest) != sha(previous)
        local = tree(self.src / "provider-vault")
        assert local and not (snapshot / "atelier-v2/provider-vault").exists()
        shutil.copyfile(previous, target)
        assert sha(target) == sha(previous) and tree(self.src / "provider-vault") == local
        self.start(self.src)
        assert not self.cfg()["connections"][0]["configured"]
        assert self.grant()["status"] == "unbound" and self.grant()["remaining"] == 0
        stale = self.command(self.process, "Render", "原工作区最后一次授权", "--key", lost_key, expect="http_409")
        assert "path" not in stale and self.grant()["unknown"] == 1
        self.event("stale_ledger", test="same-path synthetic DB rollback, newer private vault retained",
                   priorGrantUnbound=True, missingNewerOrderBlocked=True, counts=self.counts(4))
        self.stop()

    def exercise(self):
        self.start(self.src)
        self.configure()
        preview = self.publish("V2", 1, 3, 0)
        self.lab.set(mode="rgba")
        line = "海风吹过黄色的屋檐"
        key, paused = secrets.token_hex(12), secrets.token_hex(12)
        before = self.render(line, key, "V2", "before-external", True)
        self.raw_check(before[0], self.lab.rows()[1])
        self.lab.set(mode="drop")
        waiting = self.command(self.src, "Render", line, "--key", paused, expect="unknown")
        assert waiting["state"] == "unknown" and waiting["http"] == 202
        grant = self.grant()
        assert grant == dict(status="active", cap=3, remaining=1, unused=1, confirmed=1, reserved=0, unknown=1)
        self.stop()
        result = self.command(self.src, "Backup-Atelier")
        snapshot = Path(result["path"])
        root = snapshot / "atelier-v2"
        assert result["active"] == "V2" and result["external_actions"] == 3
        assert result["materials"] == 2 and result["originals"] == 4
        assert result["files"] == 4 + result["objects"] + result["originals"]
        assert not (root / "provider-vault").exists() and (self.src / "provider-vault").is_dir()
        assert sha(root / "atelier.sqlite") == sha(self.src / "atelier.sqlite")
        originals = {row["image_sha256"] for row in self.lab.rows()[:2]}
        originals.update(m["original"] for m in self.materials)
        assert originals == {f.stem for f in (root / "originals").glob("*/*.bin")}
        self.event("snapshot", test="all original bytes, both unused asset versions, no vault",
                   originals=sorted(originals), manifest=result["manifestSha256"], grant=grant, counts=self.counts(3))
        pristine = tree(snapshot)
        self.defects_external(snapshot, self.lab.rows()[0]["image_sha256"])
        self.expire()
        self.lab.set(mode="ok")
        self.start(self.src)
        lost_key = secrets.token_hex(12)
        self.render("原工作区最后一次授权", lost_key, "V2", "after-snapshot", True)
        assert self.grant()["remaining"] == 0
        self.refused("original allowance exhausted after snapshot", 429, 4)
        self.stop()
        self.stale_ledger(snapshot, lost_key)
        self.restore(snapshot)
        self.guide(snapshot)
        self.start(self.restored)
        assert not self.cfg()["connections"][0]["configured"]
        assert self.grant() == dict(grant, status="unbound", remaining=0)
        self.refused("recovered without vault", 409, 4)
        assert self.render(line, key, "V2", "after-external", False) == before
        unknown = self.command(self.restored, "Render", line, "--key", paused, expect="unknown")
        assert unknown["id"] == waiting["id"] and unknown["http"] == 200
        self.raw_check(preview, self.lab.rows()[0])
        self.raw_check(before[0], self.lab.rows()[1])
        for version, image in enumerate(self.materials, 1):
            restored = self.request(f"/api/materials/sea/{version}")
            assert hashlib.sha256(restored).hexdigest() == image["sha256"]
        self.request("/api/provider/change", dict(kind="connection", id="local", rev=1, key=self.lab.key))
        assert self.cfg()["connections"][0]["configured"] and self.grant()["status"] == "unbound"
        self.refused("same secret re-bound without a fresh grant", 409, 4)
        self.event("history", test="raw and PNG author retrieval, public PNG, old unknown and both material versions",
                   originalPublicDenied=True, unknown=unknown["id"], grant=self.grant(), counts=self.counts(4))
        self.publish("V3", 2, 1, 4)
        self.lab.set(mode="ok")
        self.render("仅批准全新的一次", secrets.token_hex(12), "V3", "after-consent", True)
        self.refused("new grant limit", 429, 6)
        assert self.grant()["status"] == "unbound" and self.grant("V3")["remaining"] == 0
        self.request("/api/provider/change", dict(kind="connection", id="local", rev=2, forget=True))
        assert not self.cfg()["connections"][0]["configured"]
        self.raw_check(preview, self.lab.rows()[0])
        self.stop()
        self.command(self.restored, "Backup-Atelier")
        assert tree(snapshot) == pristine and not (self.base / "data").exists()
        self.scan([self.src, self.restored, self.evid])
        self.event("verified", test="stale backup cannot replay or replenish; new consent works",
                   counts=self.counts(6), oldBackupUnchanged=True, historicalReadableAfterForget=True)

    def run(self):
        sys.path.insert(0, str(V2 / "tests"))
        sys.path.insert(0, str(self.product))
        from provider_lab import Lab

        with Lab(temp=self.tmp / "peer", out=self.evid / "peer", port=18816) as lab:
            self.lab = lab
            self.env["ATELIER_TEST_CA"] = str(lab.ca)
            self.event("lab", pid=lab.pid, port=lab.port, test="disposable HTTPS peer", source=sha(V2/"tests/provider_lab.py"))
            try:
                self.exercise()
            finally:
                self.stop()
        self.event("lab_closed", port=lab.port, counts=lab.counts())


def main():
    assert sys.platform == "win32" and sys.flags.optimize == 0
    p = argparse.ArgumentParser()
    p.add_argument("--group")
    p.add_argument("--external", action="store_true")
    args = p.parse_args()
    tmp, evid = allocate(args.group)
    print("Evidence", evid, flush=True)
    t = (ProviderTrial if args.external else Trial)(tmp, evid)
    ok = False
    try:
        t.run()
        ok = True
    finally:
        t.stop()
        summary = dict(
            ok=ok,
            external=args.external,
            utc=now(),
            cases=[e for e in t.events if e["kind"] not in {"copy", "cmd"}],
            commands=sum(e["kind"] == "cmd" for e in t.events),
        )
        (evid / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        manifest = "".join(f"{sha(file)}  {file.relative_to(evid).as_posix()}\n"
                           for file in sorted(evid.rglob("*")) if file.is_file())
        (evid / "SHA256SUMS").write_text(manifest, encoding="utf-8")
    print("Backup PASS")


if __name__ == "__main__":
    main()
