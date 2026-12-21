"""Helpers for synthetic P07 tests. Only private disposable workspaces, no saved accounts."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time

V = Path(__file__).resolve().parents[1]
PY = V.parent / ".local" / "atelier-v2" / "runtime" / "python" / "python.exe"


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def hash_value(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def version():
    index = {str(p.relative_to(V)).replace("\\", "/"): fingerprint(p)
             for folder in ("atelier2", "web", "runtime") for p in sorted((V/folder).rglob("*"))
             if p.is_file() and p.suffix != ".pyc"}
    index["atelier.py"] = fingerprint(V/"atelier.py")
    return hash_value(index)


def write_json(file, content):
    file.write_text(json.dumps(content, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf8")


class App:
    def __init__(self, root, port=19261):
        root = Path(root).resolve()
        assert root.is_dir() and 19240 <= port <= 19299
        self.home = root/("atelier-test-"+secrets.token_hex(6))
        assert not self.home.exists()
        self.port = port
        self.pid = None
        self.env = {k: os.environ[k] for k in ("SystemRoot","WINDIR","PATH","TMP","TEMP","USERPROFILE",
                                               "APPDATA","LOCALAPPDATA","ProgramData","ComSpec","PATHEXT") if k in os.environ}
        self.env.update(ATELIER_V2_HOME=str(self.home),ATELIER_V2_PORT=str(port))
        self.calls = []

    def cli(self, *args, error=None):
        args = list(map(str, args))
        t = time.perf_counter()
        cp = subprocess.run([str(PY),"-I","-B","-X","utf8",str(V/"atelier.py"),*args,"--json"],
                            capture_output=True, env=self.env, timeout=200, cwd=V)
        ms = round(1000*(time.perf_counter()-t))
        try:
            obj = json.loads(cp.stdout)
        except (ValueError, UnicodeError):
            raise AssertionError((args[:2],cp.returncode,cp.stderr.decode("utf8","replace")[-350:]))
        self.calls.append({"command":" ".join(args[:2] if args[0] in ("scene","run","flow","release","node") else args[:1]),
                           "ms":ms,"code":cp.returncode,"error":obj.get("code","")})
        if error:
            assert cp.returncode != 0 and not obj.get("ok") and (
                error is True or obj.get("code") == error), (args[:2], error, str(obj)[:300])
        else:
            assert cp.returncode == 0 and obj.get("ok"), (args[:2], cp.returncode, str(obj)[:400])
        return obj

    def start(self):
        assert not self.pid
        info = self.cli("start","--no-browser")
        self.pid = info["pid"]
        self.info = info
        self.port = int(json.loads((self.home/"instance.json").read_text(encoding="utf8"))["port"])
        self.url = "http://127.0.0.1:"+str(self.port)
        return info

    def stop(self):
        if self.pid:
            p = self.pid
            info = self.cli("stop")
            assert info.get("stopped") and info.get("pid") == p and not (self.home/"instance.json").exists()
            self.pid = None

    def restart(self):
        self.stop()
        return self.start()

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *args):
        self.stop()


@contextlib.contextmanager
def work():
    with tempfile.TemporaryDirectory(prefix="p07-test-") as temp:
        yield Path(temp)


def evidence_arg(argv):
    if len(argv) == 1:
        return None
    assert len(argv) == 3 and argv[1] == "--evidence"
    out = Path(argv[2]).resolve()
    out.mkdir(exist_ok=False)
    return out
