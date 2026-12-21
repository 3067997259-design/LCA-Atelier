"""Isolated P07 test harness. Uses the installed launchers and public clients only."""
from __future__ import annotations

import argparse
import ctypes as ct
import hashlib
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from threading import Thread

ROOT = Path(__file__).resolve().parents[3]
PRODUCT = Path(__file__).resolve().parents[1]
PY = PRODUCT.parent / ".local" / "atelier-v2" / "runtime" / "python" / "python.exe"
FLAGS = ["-I", "-B", "-X", "utf8"]
HOST = "127.0.0.1"


def require(test, reason):
    if not test:
        raise AssertionError(reason)


def wire(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def utc():
    return datetime.now(timezone.utc).isoformat()


def write(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(data, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.write("\n")


def instance_start(pid):
    """Process creation time (Windows FILETIME). A reused PID is not the same server."""
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [ct.c_uint32, ct.c_int, ct.c_uint32]
    kernel.OpenProcess.restype = ct.c_void_p
    kernel.CloseHandle.argtypes = [ct.c_void_p]
    kernel.GetProcessTimes.argtypes = [ct.c_void_p] + [ct.POINTER(ct.c_uint64)] * 4
    kernel.WaitForSingleObject.argtypes = [ct.c_void_p, ct.c_uint32]
    handle = kernel.OpenProcess(0x00101000, False, pid)
    if not handle:
        require(ct.get_last_error() == 87, "Could not verify process")
        return None
    try:
        if kernel.WaitForSingleObject(handle, 0) == 0:
            return None
        parts = [ct.c_uint64() for _ in range(4)]
        require(kernel.GetProcessTimes(handle, *[ct.byref(p) for p in parts]), "GetProcessTimes")
        return parts[0].value
    finally:
        kernel.CloseHandle(handle)


def owned_paths(path):
    require(path.is_absolute() and path.resolve() == path and path.is_relative_to(ROOT), "Path escaped")
    for parent in [path, *path.parents]:
        require(not parent.is_symlink() and not parent.is_junction(), "Reparse point")


def hash_program(source):
    files = {}
    for item in sorted(source.rglob("*")):
        if item.is_file() and item.relative_to(source).parts[0] not in ("tests", "guide") and item.suffix != ".md":
            files[item.relative_to(source).as_posix()] = sha(item.read_bytes())
    return files


def guarded_network():
    """Limit this independent Python client to the assigned numeric loopback range."""
    def audit(event, args):
        if event in ("socket.connect", "socket.bind", "socket.getaddrinfo", "socket.sendto"):
            dest = args[:2] if event == "socket.getaddrinfo" else args[-1]
            if not (isinstance(dest, tuple) and len(dest) == 2 and dest[0] == HOST and
                    type(dest[1]) is int and 19360 <= dest[1] <= 19399):
                raise PermissionError("Only this test's loopback ports are permitted")
        if event in ("socket.gethostbyname", "socket.gethostbyaddr"):
            raise PermissionError("No DNS calls")
    sys.addaudithook(audit)


def port_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as channel:
        channel.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        channel.bind((HOST, port))


def preflight(port):
    guarded_network()
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        require(not os.environ.get(key), "Proxy environment")
    blocked = []
    for name, host, p in (("non-loopback", "192.0.2.1", 19364), ("name", "offline.invalid", port),
                          ("unassigned", HOST, 80)):
        try:
            # Emit the audit event only. The negative control opens no socket.
            sys.audit("socket.connect", None, (host, p))
        except PermissionError:
            blocked.append(name)
    require(len(blocked) == 3, "Unexpected network guard")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        srv.bind((HOST, port))
        srv.listen(1)
        srv.settimeout(5)
        accepted = []

        def accept_one():
            conn, peer = srv.accept()
            with conn:
                conn.settimeout(5)
                req = conn.recv(2048)
                accepted.append(peer[0] == HOST and req.startswith(b"GET /local-only HTTP/1.1"))
                conn.sendall(b"HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n")

        thread = Thread(target=accept_one, daemon=True)
        thread.start()
        client = http.client.HTTPConnection(HOST, port, timeout=4)
        try:
            client.request("GET", "/local-only")
            resp = client.getresponse()
            resp.read()
        finally:
            client.close()
        thread.join(5)
        require(resp.status == 204 and accepted == [True], "Local preflight failed")
    print(json.dumps({"ok": True, "pid": os.getpid(), "accepted": accepted, "status": 204, "port": port,
                      "guard_negative_controls": blocked, "proxy_vars_absent": True,
                      "negative_mode": "sys.audit only, no non-local socket opened"}))


def options():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--port", type=int, default=19360)
    parser.add_argument("--snapshot", action="store_true")
    return parser


class Lab:
    def __init__(self, args):
        require(re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-atelier-v2-p07-[0-9a-f]{8}", args.run), "Unexpected run")
        require(re.fullmatch(r"[a-zA-Z0-9_-]{1,36}", args.tag), "Unexpected test tag")
        require(19360 <= args.port <= 19396, "Port assignment")
        self.run = args.run
        self.port = args.port
        self.start = time.monotonic()
        self.root = ROOT / ".local" / args.run / "qa" / args.tag
        self.proof = ROOT / "runs" / args.run / "qa" / args.tag
        self.prog = PRODUCT.parent / ".check-qa" if args.snapshot else PRODUCT
        for path in (self.root, self.proof, self.prog, PY):
            owned_paths(path)
        require(shutil.disk_usage(ROOT).free > 3 * 1024 ** 3, "Low disk space")
        require(PY.is_file() and (self.prog / "atelier.py").is_file(), "No P07 interpreter or product")
        require(b"edition.p07" in (self.prog / "atelier.py").read_bytes(), "P07 identity missing")
        self.root.mkdir()
        self.proof.mkdir()
        (self.root / "tmp").mkdir()
        self.home = self.root / "work"
        self.mock = self.root / "mock"
        self.desc = None
        self.events = self.proof / "events.jsonl"
        self.history = []
        self.env = {key: v for key, v in os.environ.items()
                    if key.upper() in ("SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE",
                                       "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE")}
        self.env.update(TEMP=str(self.root / "tmp"), TMP=str(self.root / "tmp"),
                        NO_PROXY="*", ATELIER_V2_HOME=str(self.home), ATELIER_V2_PORT=str(self.port))
        self.product_files = hash_program(self.prog)
        write(self.proof / "program.json", {"files": self.product_files, "sha256": sha(wire(self.product_files))})
        self.log("init", utc=utc(), tag=args.tag, snapshot=args.snapshot, port=self.port, caller=os.getpid(),
                 runtime_sha=sha(PY.read_bytes()), product_sha=sha(wire(self.product_files)),
                 free_d=shutil.disk_usage(ROOT).free)

    def log(self, event, **data):
        row = {"event": event, "elapsed": round(time.monotonic() - self.start, 3), **data}
        self.history.append(row)
        with self.events.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(wire(row).decode("utf-8") + "\n")

    def preflight(self):
        p = subprocess.run([str(PY), *FLAGS, str(Path(__file__).resolve()), str(self.port + 1)],
                           stdin=subprocess.DEVNULL, capture_output=True, env=self.env, timeout=20, cwd=self.root)
        require(not p.returncode, ("Preflight failed", p.stderr[-300:]))
        self.log("preflight", **json.loads(p.stdout))
        port_free(self.port)

    def child(self, script, argv, *, payload=None, expected=(0,), timeout=90,
              env=None, allow_empty=False, cmd=False):
        start = time.monotonic()
        binpath = self.prog / script
        require(binpath.parent == self.prog and binpath.is_file(), "Unexpected client path")
        command = [str(binpath)] if cmd else [str(PY), *FLAGS, str(binpath)]
        command.extend(str(part) for part in argv)
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              cwd=self.prog, env=env or self.env, shell=False,
                              creationflags=subprocess.CREATE_NO_WINDOW) as proc:
            raw, err = proc.communicate(input=payload, timeout=timeout)
        try:
            doc = json.loads(raw)
        except (ValueError, UnicodeError):
            doc = {}
        self.last = {"script": script, "pid": proc.pid, "exit": proc.returncode,
                     "ms": round(1000 * (time.monotonic() - start), 2),
                     "code": doc.get("code"), "cause": doc.get("cause"), "stderr": bool(err)}
        if proc.returncode not in expected or not (doc or allow_empty):
            self.log("command_error", **self.last)
            raise AssertionError((script, argv[:2], proc.returncode, doc.get("error", "")[:160],
                                  err[-180:] if not doc else ""))
        return doc

    def owner(self, *args, **kwargs):
        return self.child("atelier.py", [*args, "--json"], **kwargs)

    def render(self, *args, **kwargs):
        return self.child("render.py", [*args, "--json"], **kwargs)

    def mock_call(self, *args, cli=False, **kwargs):
        argv = ["--state", self.mock, "--atelier-home", self.home]
        if cli:
            argv.append("--use-cli")
        return self.child("lca_sim.py", [*argv, *args], **kwargs)

    def descriptor(self):
        path = self.home / "instance.json"
        owned_paths(path)
        require((self.home / "edition.p07").read_bytes() == b"atelier-p07-v1\n", "Unexpected workspace")
        info = json.loads(path.read_bytes())
        require(info["port"] == self.port and type(info["pid"]) is int and info["pid"] > 0, "Wrong endpoint")
        return {key: info[key] for key in ("pid", "port", "instance")}

    def start_service(self, slow_ms=None):
        require(not self.desc, "Already running")
        port_free(self.port)
        env = dict(self.env)
        if slow_ms is not None:
            env["ATELIER_TEST_SLOW_MS"] = str(slow_ms)
        started = self.child("Start-Atelier.cmd", ["--no-browser", "--json"], timeout=160, env=env, cmd=True)
        self.desc = self.descriptor()
        self.created = instance_start(self.desc["pid"])
        require(self.created and self.desc["pid"] == started["pid"] and not started["reused"] and
                started["url"] == f"http://{HOST}:{self.port}" and not started["opened"], "Launch mismatch")
        self.log("started", service=self.desc["pid"], created=self.created, port=self.port,
                 slow_ms=slow_ms, **self.last)
        return started

    def stop(self):
        if self.desc is None:
            return
        require(self.descriptor() == self.desc and instance_start(self.desc["pid"]) == self.created,
                "Refuse to stop unrelated instance")
        result = self.child("Stop-Atelier.cmd", ["--json"], timeout=170, cmd=True)
        require(result.get("pid") == self.desc["pid"] and result["stopped"], "Stop mismatch")
        limit = time.monotonic() + 15
        while instance_start(self.desc["pid"]) == self.created and time.monotonic() < limit:
            time.sleep(.1)
        require(instance_start(self.desc["pid"]) != self.created and not (self.home / "instance.json").exists(),
                "Server still alive")
        port_free(self.port)
        self.log("stopped", service=self.desc["pid"], created=self.created, processExited=True,
                 descriptorRemoved=True, portReleased=True, **self.last)
        self.desc = None

    def finish(self):
        self.stop()
        current = hash_program(self.prog)
        self.log("finish", utc=utc(), unchanged=current == self.product_files, free_d=shutil.disk_usage(ROOT).free)
        require(current == self.product_files, "Product changed during check")


if __name__ == "__main__":
    preflight(int(sys.argv[1]))
