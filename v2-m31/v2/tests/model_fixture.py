"""Dedicated test rig. Never selects an existing workspace or production key."""

from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import argparse
import hashlib
import http.client
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from PIL import Image, ImageDraw

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "tests"), str(V)]
from provider_lab import Lab  # noqa: E402
from atelier2 import control, graph  # noqa: E402
from atelier2.common import Fault, encode, utc  # noqa: E402
from atelier2.identity import owner_token, _load  # noqa: E402

HEX = lambda: secrets.token_hex(6)  # noqa: E731


def sha(data):
    return hashlib.sha256(data).hexdigest()


def draw(k, color):
    img = Image.new("RGB", (260, 180), color)
    brush = ImageDraw.Draw(img)
    brush.polygon([(38, 145), (113, 24), (201, 95), (192, 156)], fill="gold")
    brush.text((40, 130), k, fill="black", font_size=19)
    buf = BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def process_record(pid):
    """Read identity for an already known fixture PID only, without its command line."""
    import ctypes as ct
    from datetime import datetime, timezone
    from ctypes import wintypes as win

    lib = ct.WinDLL("kernel32", use_last_error=True)
    lib.OpenProcess.argtypes = [win.DWORD, win.BOOL, win.DWORD]
    lib.OpenProcess.restype = win.HANDLE
    lib.GetProcessTimes.argtypes = [win.HANDLE] + [ct.POINTER(ct.c_uint64)] * 4
    lib.GetExitCodeProcess.argtypes = [win.HANDLE, ct.POINTER(win.DWORD)]
    lib.CloseHandle.argtypes = [win.HANDLE]
    job = lib.OpenProcess(0x1000, False, int(pid))
    if not job:
        if ct.get_last_error() == 87:  # The process object has already gone away.
            return None
        raise ct.WinError(ct.get_last_error())
    try:
        clocks = [ct.c_uint64(0) for _ in range(4)]
        if not lib.GetProcessTimes(job, *(ct.byref(item) for item in clocks)):
            raise ct.WinError(ct.get_last_error())
        code = win.DWORD()
        if not lib.GetExitCodeProcess(job, ct.byref(code)):
            raise ct.WinError(ct.get_last_error())
        birth = clocks[0].value
        start = datetime.fromtimestamp(birth / 10**7 - 11644473600, timezone.utc)
        return dict(pid=pid, started_utc=start.isoformat(), ticks=birth, alive=not clocks[1].value)
    finally:
        lib.CloseHandle(job)


def check_fresh(args):
    args.out = args.out.resolve()
    args.temp = args.temp.resolve()
    for path in (args.temp, args.out):
        assert path != path.parent and not path.exists(), "Fresh private paths required"
        path.mkdir(parents=True)


def options(parser=None):
    parser = parser or argparse.ArgumentParser()
    parser.add_argument("--temp", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    assert 1024 < args.port < 65535 and sys.flags.optimize == 0
    check_fresh(args)
    return args


@contextmanager
def rig(args, *, invalid=False):
    with Lab(args.temp / "lab", args.out / "peer") as lab:
        studio = TestStudio(args, lab, invalid=invalid)
        try:
            yield studio
        finally:
            studio.stop()
            studio.write("counts.json", lab.counts())
            studio.scan()


class TestStudio:
    def __init__(self, args, lab, *, invalid=False):
        self.args, self.lab, self.out, self.temp = args, lab, args.out, args.temp
        self.home = self.temp / "workspace"
        assert not self.home.exists()
        self.keys = [lab.key]
        self.env = {
            k: os.environ[k]
            for k in ("SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE", "PATHEXT")
            if k in os.environ
        }
        self.env.update(
            TEMP=str(self.temp),
            TMP=str(self.temp),
            ATELIER_V2_HOME=str(self.home),
            ATELIER_V2_PORT=str(args.port),
            ATELIER_TEST_CA=str(lab.bad_ca if invalid else lab.ca),
        )
        self.log = []
        self.pid = None

    def export(self, name, raw):
        assert not any(k.encode() in raw for k in self.keys)
        (self.out / name).write_bytes(raw)

    def write(self, name, data):
        self.export(name, json.dumps(data, ensure_ascii=False, indent=2).encode())

    def record(self, title, **kw):
        row = dict(time=utc(), test=title, received=self.n, **kw)
        self.log.append(row)
        self.write("checks.json", self.log)
        print(title, self.n, flush=True)

    @property
    def n(self):
        return self.lab.counts()["received"]

    def cmd(self, name, *args, timeout=200, check=True, input=None):
        out = subprocess.run(
            [str(V / name), *args, "--json"],
            cwd=self.temp,
            env=self.env,
            capture_output=True,
            input=input,
            timeout=timeout,
        )
        assert all(k.encode() not in out.stdout + out.stderr for k in self.keys)
        if not out.stdout:
            raise AssertionError((name, out.returncode, out.stderr[:180]))
        data = json.loads(out.stdout)
        if check and out.returncode != 0:
            raise AssertionError((name, data.get("code"), data.get("error")))
        return data

    def start(self):
        item = self.cmd("Start-Atelier.cmd", "--no-browser")
        self.pid, self.port = item["pid"], int(item["url"].rsplit(":", 1)[1])
        assert self.args.port == self.port
        self.entry = Path(item["entry"])
        assert self.api("providers")["test"] == bool(self.env.get("ATELIER_TEST_CA"))
        self.identity = process_record(self.pid)
        assert self.identity and self.identity["alive"]
        self.record("start", server=self.pid, port=self.port, provider=self.lab.pid,
                    server_process=self.identity, peer_process=process_record(self.lab.pid),
                    peer_port=self.lab.port)
        return self

    def stop(self):
        if self.pid is not None:
            # Crash-recovery fixtures can inject a replacement server, bypassing start().
            identity = process_record(self.pid)
            assert identity and identity["alive"]
            if identity != getattr(self, "identity", None):
                self.identity = identity
                self.record("adopt injected test server", server=self.pid, port=self.port, server_process=identity)
            result = self.cmd("Stop-Atelier.cmd")
            assert result["ok"] and not (self.home / "instance.json").exists()
            deadline = time.monotonic() + 12
            while True:
                current = process_record(self.pid)
                if not current or current["ticks"] != self.identity["ticks"] or not current["alive"]:
                    break
                assert time.monotonic() < deadline, "Test server failed to exit"
                time.sleep(0.05)
            self.record("stop", pid=self.pid, ticks=self.identity["ticks"], exited=True)
            self.pid = None

    def scan(self):
        def inspect(p):
            raw = p.read_bytes()
            return not any(
                key.encode(charset) in raw
                for key in self.keys
                for charset in ("ascii", "utf-16-le", "utf-16-be")
            )

        files = [p for root in (self.home, self.out) for p in root.rglob("*") if p.is_file()]
        assert all(inspect(p) for p in files), "Secret canary escaped"
        self.write("canary.json", dict(files=len(files), markers=len(self.keys), found=0))

    def api(self, path, body=None):
        reply = control.visit(self.home, "/api/" + path, body)
        assert all(key not in encode(reply) for key in self.keys)
        return reply

    def http(self, path, data=None, key=None, *, owner=False):
        token = owner_token(self.home) if owner else _load(self.home, "render")
        headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
        if key:
            headers.update({"Idempotency-Key": key})
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=25)
        try:
            conn.request(
                "GET" if data is None else "POST",
                path,
                None if data is None else encode(data).encode(),
                headers=headers,
            )
            res = conn.getresponse()
            body = res.read()
            assert not any(k.encode() in body for k in self.keys)
            return res.status, json.loads(body) if "json" in res.getheader("Content-Type", "") else body
        finally:
            conn.close()

    def change(self, kind, config_id, rev=0, **data):
        return self.api("provider/change", dict(kind=kind, id=config_id, rev=rev, **data))

    def connect(self, name="light", **options):
        return self.change("connection", name, base=self.lab.base, key=self.lab.key, **options)

    def model(self, kind="image", ref="ink", profile="normal", model="m-unknown", connection="light", **data):
        self.change(
            "model",
            ref,
            connection=connection,
            modelId=model,
            capability=kind,
            sizes=["", "auto", "1024x1024", "1536x1024", "1024x1536"],
            qualities=["", "auto", "low", "medium", "high"],
        )
        return self.change("preset", profile, model=ref, **data)

    def enroll(self):
        self.api(
            "provider/change",
            dict(id="light", kind="connection", rev=0, base=self.lab.base, name="隔离首图", key=self.lab.key),
        )
        self.model(size="1024x1024", quality="medium")

    def create(self, flow="demo", template="model", **nodes):
        g = graph.template(template)
        for node in g["nodes"]:
            if node["id"] in nodes:
                node["data"].update(nodes[node["id"]])
        return self.api("new", dict(name="测试 · " + flow, id=flow, graph=g))

    def deny(self, path, data, *codes):
        try:
            self.api(path, data)
        except Fault as e:
            assert e.code in codes, (path, e.code, str(e), codes)
            assert all(key not in str(e.body) for key in self.keys)
            return e.body
        raise AssertionError((path, "unexpected success"))

    def wait(self, item, expected="delivered", *, timeout=35):
        key = item["id"] if isinstance(item, dict) else item
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            state = self.api("runs/" + key)
            if not state["pending"]:
                if expected:
                    assert state["state"] == expected, (
                        expected,
                        state["state"],
                        state.get("code"),
                        state.get("error"),
                    )
                return state
            time.sleep(0.13)
        raise AssertionError("run timed out")

    def approved(self, data):
        est = self.api("estimate", data)
        return dict(data, approval=est["approval"], acceptCost="count")

    def preview(self, data, **kw):
        return self.wait(self.api("preview", self.approved(data)), **kw)

    def plan(self, trial):
        p = dict(flow=trial["flow"], rev=trial["rev"], probeRun=trial["id"])
        result = self.api("plan", p)
        return dict(p, epoch=result["epoch"], approval=result["approval"])

    def publish(self, trial, cap=6, parallel=2):
        return self.api(
            "publish",
            dict(self.plan(trial), grant=dict(cap=cap, parallel=parallel, acceptCost="count", hours=1)),
        )

    def activate(self, target):
        return self.api("activate", dict(release=target, epoch=self.api("state")["epoch"]))

    def send(self, key, text="现场新稿", **kw):
        return self.http("/v1/renders", dict(request=text, **kw), key)

    def race(self, keys, text):
        with ThreadPoolExecutor(max_workers=len(keys)) as pool:
            return list(pool.map(lambda k: self.send(k, text), keys))

    def claim(self, run, title, *, public=False):
        action = next(x for x in run["actions"] if x["kind"] != "text")
        status, raw = self.http("/api/originals/" + action["id"], owner=True)
        assert status == 200 and sha(raw) == action["original"]
        path = ("/v1/renders/" if public else "/api/runs/") + run["id"] + "/image"
        status, image = self.http(path, owner=not public)
        assert status == 200 and sha(image) == run["sha256"]
        assert Image.open(BytesIO(image)).size == (run["width"], run["height"])
        assert self.http("/api/originals/" + action["id"])[0] == 403
        if not public:
            assert self.http("/v1/renders/" + run["id"])[0] == 404
        self.write(title + ".json", run)
        self.export(title + "-raw." + action["receipt"]["format"].lower(), raw)
        self.export(title + ".png", image)
        return action
