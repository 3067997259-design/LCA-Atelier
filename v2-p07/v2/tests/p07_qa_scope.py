"""Guards for P07 inherited test clients. No product or provider imports."""
from __future__ import annotations

import ctypes as ct
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[3]


def ensure(test, reason):
    if not test:
        raise RuntimeError(reason)


def area():
    group = os.getenv("ATELIER_QA_RUN", "")
    tag = os.getenv("ATELIER_QA_TAG", "")
    ensure(re.fullmatch(r"\d{8}T\d{6}Z-atelier-v2-p07-[0-9a-f]{8}", group) and
           re.fullmatch(r"[A-Za-z0-9_-]{1,36}", tag), "Use p07_qa_probes.py with a fresh P07 workspace.")
    base = ROOT / ".local" / group / "qa" / tag
    ensure(base.is_dir() and base.resolve() == base and base.drive.upper() == "D:", "Unverified scratch directory")
    return base


def scoped(path):
    base = area()
    p = Path(path)
    ensure(p.is_absolute() and p.is_relative_to(base) and p != base and p.resolve() == p,
           "Use the isolated test tag only.")
    for node in (p, *p.parents):
        ensure(not node.is_symlink() and not node.is_junction(), "Reparse point in test path")
    return p


def public_test(home, destination):
    ensure(scoped(home) == area() / "work" and not scoped(destination).exists(), "Invalid test location")
    ensure(scoped(home / "edition.p07").read_bytes() == b"atelier-p07-v1\n", "Invalid edition")
    info = json.loads(scoped(home / "instance.json").read_bytes())
    port = int(os.environ["ATELIER_V2_PORT"])
    pid = int(os.environ["ATELIER_QA_PID"])
    ensure(pid > 0 and pid == info["pid"] and port == info["port"] and 19360 <= port <= 19399,
           "Unexpected service")
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [ct.c_uint32, ct.c_int, ct.c_uint32]
    kernel.OpenProcess.restype = ct.c_void_p
    kernel.GetProcessTimes.argtypes = [ct.c_void_p] + [ct.POINTER(ct.c_uint64)] * 4
    kernel.CloseHandle.argtypes = [ct.c_void_p]
    handle = kernel.OpenProcess(0x1000, False, pid)
    ensure(handle, "No test service")
    try:
        clock = [ct.c_uint64() for _ in range(4)]
        ensure(kernel.GetProcessTimes(handle, *[ct.byref(part) for part in clock]) and not clock[1].value
               and clock[0].value == int(os.environ["ATELIER_QA_CREATED"]), "Service identity changed")
    finally:
        kernel.CloseHandle(handle)


def peer_env(temp):
    ensure(scoped(temp).is_dir(), "Missing peer scratch")
    config = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "ATELIER_QA_RUN", "ATELIER_QA_TAG",
                                         "P07_TEST_SITE", "ATELIER_QA_PEER_PORT")}
    config.update(TEMP=str(temp), TMP=str(temp), NO_PROXY="*")
    if os.environ.get("P07_QA_SPLIT_PEERS") == "1":
        root = area() / "sandbox"
        ensure(temp in (root / "writer", root / "painter"), "Unexpected local receiver")
        offset = 1 if temp.name == "writer" else 2
        port = int(os.environ["ATELIER_V2_PORT"]) + offset
        ensure(19360 <= port <= 19399, "Split peer port outside assignment")
        config["ATELIER_QA_PEER_PORT"] = str(port)
    return config


def peer_only():
    site = Path(os.environ["P07_TEST_SITE"])
    ensure(site.is_absolute() and site.parts[-5:] == (
        "PythonSoftwareFoundation.Python.3.13_qbz5n2kfra8p0", "LocalCache", "local-packages", "Python313",
        "site-packages") and site.resolve() == site, "Only the local test dependency is allowed")
    ensure(Path.cwd() == scoped(os.environ["TEMP"]) and sys.flags.isolated and sys.flags.dont_write_bytecode,
           "Unverified peer")
    sys.path.append(str(site))
    def audit(event, args):
        if event == "socket.bind":
            target = args[-1]
            ensure(target == ("127.0.0.1", int(os.environ["ATELIER_QA_PEER_PORT"])) and
                   19360 <= target[1] <= 19399, "Unexpected test peer")
        if event in ("socket.connect", "socket.sendto", "socket.getaddrinfo",
                     "socket.gethostbyname", "socket.gethostbyaddr"):
            raise PermissionError("Receiver cannot originate traffic")
    sys.addaudithook(audit)

