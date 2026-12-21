"""P07 inherited regressions. Always use a new synthetic test tag. See TESTING.md."""
from __future__ import annotations

from collections import Counter
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_qa_lab import FLAGS, HOST, PRODUCT, PY, ROOT, Lab, options, owned_paths, port_free, require, sha, write

CORE = ("test_bridge", "test_topology", "test_drawing", "test_gemini", "test_transport", "test_v25_backend",
        "test_m26_review_regressions")
RECEIPTS = ("test_panel", "test_commit", "test_intake")
LOOP = ("test_local_proxy", "test_m26_integration")
CHOICES = {"core": CORE, "receipts": RECEIPTS, "loop": LOOP, "offline": CORE + RECEIPTS}
TESTS = CORE + RECEIPTS + LOOP
PROBES = ("test_provider_lab", "probe_gemwire", "provider_lab", "gemini_lab", "model_fixture", "gemini_fixture",
          "probe_public", "probe_cli", "probe_client3", "probe_action_faults", "p07_qa_scope")
RUN = re.compile(r"[0-9]{8}T[0-9]{6}Z-atelier-v2-p07-[0-9a-f]{8}\Z")
TAG = re.compile(r"[a-zA-Z0-9_-]{1,36}\Z")


def source(name, snapshot):
    require(name in (*TESTS, *PROBES), "Only audited suites")
    directory = (PRODUCT.parent / ".check-qa" if snapshot else PRODUCT) / "tests"
    path = directory / (name + ".py")
    owned_paths(path)
    return path


def site_packages():
    logical = Path.home() / ("AppData/Local/Packages/PythonSoftwareFoundation.Python.3.13_qbz5n2kfra8p0/"
                             "LocalCache/local-packages/Python313/site-packages")
    # Windows may provision Store Python on the other local volume via LocalCache.
    canonical = logical.resolve(strict=True)
    require(canonical.parts[-5:] == logical.parts[-5:] and canonical.drive.upper() in ("C:", "D:"),
            "Unexpected location of local Python 3.13 developer packages")
    return canonical


def bounded(a, b, group, tag, online):
    """For this test interpreter, refuse non-local networking and out-of-run file mutations."""
    roots = (a, b)
    actual = Counter()

    def safe(path):
        if isinstance(path, int):
            return
        value = os.fsdecode(path)
        if value in ("nul", "NUL", ":memory:", ""):
            return
        path = Path(value)
        if ".." in path.parts or not path.is_absolute():
            path = Path(os.path.abspath(path))
        if not any(path.is_relative_to(root) for root in roots):
            raise PermissionError("Unexpected file mutation outside isolated QA tag")

    def audit(event, args):
        if event in ("socket.connect", "socket.bind", "socket.getaddrinfo", "socket.sendto"):
            dest = args[:2] if event == "socket.getaddrinfo" else args[-1]
            if not (online and isinstance(dest, tuple) and len(dest) == 2 and dest[0] == HOST and
                    type(dest[1]) is int and 19360 <= dest[1] <= 19399):
                raise PermissionError("Test socket blocked")
            actual[event] += 1
        if event in ("socket.gethostbyname", "socket.gethostbyaddr"):
            raise PermissionError("Test DNS blocked")
        if event == "open":
            path, mode, flags = args
            if flags & (os.O_APPEND | os.O_CREAT | os.O_TRUNC | os.O_WRONLY | os.O_RDWR):
                safe(path)
        if event in ("os.mkdir", "os.remove", "os.rmdir", "sqlite3.connect"):
            safe(args[0])
        if event in ("os.rename", "os.replace"):
            safe(args[0])
            safe(args[1])
    require(RUN.fullmatch(group) and TAG.fullmatch(tag) and
            a == ROOT / ".local" / group / "qa" / tag and b == ROOT / "runs" / group / "qa" / tag,
            "Test root mismatch")
    sys.addaudithook(audit)
    import atexit

    @atexit.register
    def record_network():
        print("P07_NETWORK=" + json.dumps(actual), flush=True)


def run_case(name, group, tag, snapshot):
    require(name in TESTS and RUN.fullmatch(group) and TAG.fullmatch(tag), "Unrecognized child")
    test = source(name, snapshot)
    here = ROOT / ".local" / group / "qa" / tag
    evidence = ROOT / "runs" / group / "qa" / tag
    require(Path.cwd() == here / "tmp" and Path(os.environ["TEMP"]) == Path.cwd()
            and all(not os.environ.get(k) for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")),
            "Use p07_qa_legacy.py --suite")
    require(Path(sys.executable) == PY and sys.flags.isolated and sys.flags.utf8_mode and not sys.flags.optimize
            and sys.flags.dont_write_bytecode and "ATELIER_TEST_CA" not in os.environ, "Interpreter or trust")
    for folder in (here, evidence, test):
        owned_paths(folder)
    bounded(here, evidence, group, tag, name in LOOP)
    if name == "test_local_proxy":
        import importlib.metadata
        package_dir = Path(os.environ["P07_TEST_SITE"])
        require(package_dir.is_absolute() and package_dir.parts[-5:] == (
            "PythonSoftwareFoundation.Python.3.13_qbz5n2kfra8p0", "LocalCache", "local-packages", "Python313",
            "site-packages"), "Only local Python 3.13 test dependency")
        sys.path.append(str(package_dir))
        print("P07_TLS_PACKAGE=" + importlib.metadata.version("cryptography"), flush=True)
    sys.path.insert(0, str(test.parent))
    args = ["--group", group] if name in RECEIPTS else []
    sys.argv[:] = [str(test), *args, "-v"]
    runpy.run_path(str(test), run_name="__main__")


def stage(lab, names, snapshot):
    manifest = {}
    required = list(names)
    if "test_local_proxy" in names:
        required.extend(["provider_lab", "test_gemini"])
    if "test_intake" in names:
        required.append("test_commit")
    for name in dict.fromkeys(required):
        src = source(name, False)
        dest = source(name, snapshot)
        content = src.read_bytes()
        if src != dest:
            dest.parent.mkdir(exist_ok=True)
            if not dest.exists() or dest.read_bytes() != content:
                dest.write_bytes(content)
        require(dest.read_bytes() == content, "Inherited fixture copy")
        manifest[name] = sha(content)
    write(lab.proof / "tests.json", manifest)


def case(lab, args, name):
    started = time.monotonic()
    lab.log("unit_begin", name=name, free_d=shutil.disk_usage(ROOT).free)
    env = dict(lab.env, ATELIER_QA_TAG=args.tag, ATELIER_QA_SERVER_PORT=str(args.port))
    if name in LOOP:
        port_free(args.port)
        env["ATELIER_M26_LOOPBACK"] = "1"
    if name == "test_local_proxy":
        env["P07_TEST_SITE"] = str(site_packages())
    cmd = [str(PY), *FLAGS, str(Path(__file__).resolve()), "_case", name, args.run, args.tag,
           "snapshot" if args.snapshot else "product"]
    proc = subprocess.run(cmd, cwd=lab.root / "tmp", env=env, stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=900, creationflags=subprocess.CREATE_NO_WINDOW)
    out = (proc.stdout + b"\n" + proc.stderr).decode("utf-8", "replace").replace("\r\n", "\n")
    (lab.root / (name + ".txt")).write_text(out, encoding="utf-8")
    counts = re.search(r"Ran (\d+) tests? in ", out)
    total = int(counts[1]) if counts else 0
    states = re.findall(r"^(test_[A-Za-z0-9_]+) \([^\n]+\)(?:\n[^\n]*)? \.\.\. (ok|FAIL|ERROR|skipped)\b", out, re.M)
    status = "ok" if (proc.returncode == 0 and total and len(states) == total and
                      all(state == "ok" for _, state in states)) else "failed"
    network = re.search(r"^P07_NETWORK=(\{.*?\})$", out, re.M)
    package = re.search(r"^P07_TLS_PACKAGE=([0-9.]+)", out, re.M)
    item = {"name": name, "status": status, "total": total, "exit": proc.returncode,
            "duration": round(time.monotonic() - started, 3), "results": states,
            "cryptography": package[1] if package else None,
            "network": json.loads(network[1]) if network else None, "output_sha256": sha(out.encode())}
    require(network or status == "failed", "Missing network evidence")
    if name in LOOP:
        port_free(args.port)
    if name in CORE + RECEIPTS:
        require(not item["network"], "Socket use in an offline test")
    lab.log("unit_end", **item)
    print(name, status, total, item["duration"], flush=True)
    return item


def main():
    if len(sys.argv) == 6 and sys.argv[1] == "_case":
        return run_case(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5] == "snapshot")
    parser = options()
    parser.add_argument("--suite", choices=sorted((*CHOICES, *TESTS)), required=True)
    args = parser.parse_args()
    lab = Lab(args)
    names = CHOICES.get(args.suite, (args.suite,))
    try:
        stage(lab, names, args.snapshot)
        if set(names) & set(LOOP):
            lab.preflight()
        results = [case(lab, args, name) for name in names]
        summary = {"suite": args.suite, "total": sum(r["total"] for r in results),
                   "ok": all(r["status"] == "ok" for r in results), "results": results}
        write(lab.proof / "inherited.json", summary)
        print("suite", args.suite, "total", summary["total"], "ok", summary["ok"])
    finally:
        lab.finish()
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

