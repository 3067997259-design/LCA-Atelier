"""Run isolated M2 acceptance batches in a fresh M2.4 program-only copy.

Windows, host Python 3.13 with Pillow, cryptography and Playwright. No existing
workspaces or captured user environments are used. The copied test harnesses
receive only the enumerated edits below. Production code is byte-identical.
"""
from __future__ import annotations

# P07 keeps this historical source for comparison only.
if __name__ == "__main__":
    raise SystemExit("此历史测试依赖旧程序和运行库。P07 已停用此入口，请按 TESTING.md 在新测试目录复核。")


import argparse
import ctypes as c
from ctypes import wintypes as w
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import time
import zipfile

HERE = Path(__file__).resolve()
PRODUCT = HERE.parents[1]
ROOT = PRODUCT.parent.parent
MIB = 1024**2
# Cap each batch below 600 MiB and preserve 1.6 GiB for the rest of the project.
ABORT_BYTES = 546 * MIB
RESERVE = 1638 * MIB
PRIVATE = ".local/atelier-v2/runtime"
BUNDLE = PRIVATE + "/python/python.exe"
HOST = "private+test-packages"
PORTABLE = "private"
SIMPLE = {
    "browser": "browser_accept", "layout": "probe_canvas", "lifecycle": "probe_lifecycle",
    "assets": "probe_assets", "files": "probe_files", "semantics": "probe_semantics",
    "multimodal": "probe_multimodal", "cli": "probe_author3", "client": "probe_client3",
    "models": "probe_models", "policy": "probe_policy", "steps": "probe_model_steps",
    "pending": "probe_model_pending", "modelgui": "probe_model_canvas", "recovery": "probe_model_recovery",
    "isolation": "legacy_isolation", "old": "legacy_old", "native": "legacy_native",
    "public": "legacy_public", "mark": "legacy_mark",
}
PRIVATE_ONLY = {
    "bridge": "test_bridge", "topology": "test_topology", "drawing": "test_drawing",
    "commit": "test_commit", "intake": "test_intake", "panel": "test_panel",
    "faults": "probe_faults", "races": "probe_races", "backup": "probe_backup",
}
SUITES = [*SIMPLE, *PRIVATE_ONLY, "restore", "external", "gbackup", "base", "boundary", "disable",
          "gbase", "gboundary", "gdisable", "upgrade"]
PORTS = tuple(range(19100, 19119))
BROWSER_COPY = {"browser", "layout", "lifecycle", "assets", "files", "semantics"}
BACKUP_COPY = {"backup", "external", "gbackup"}
FAULT_COPY = {"base", "boundary", "disable", "gbase", "gboundary", "gdisable"}
NESTED = BROWSER_COPY | BACKUP_COPY | FAULT_COPY | {"upgrade"}


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def sha(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def safe(path):
    assert path.is_absolute() and path.drive.upper() == "D:" and ".." not in path.parts
    for p in (*path.parents, path):
        assert not p.is_symlink() and not p.is_junction()
    return path


def no_links(tree):
    safe(tree)
    for p in tree.rglob("*"):
        assert not p.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT


def size(tree):
    total = 0
    pending = [tree]
    while pending:
        try:
            with os.scandir(pending.pop()) as files:
                for f in files:
                    try:
                        item = f.stat(follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    # probe_backup deliberately creates a junction in an isolated copy.
                    if item.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                        continue
                    if stat.S_ISDIR(item.st_mode):
                        pending.append(f.path)
                    else:
                        total += item.st_size
        except (FileNotFoundError, PermissionError):
            continue  # short-lived Chrome files
    return total


def available():
    return shutil.disk_usage(ROOT).free


def edits(target, suite, packages):
    """Literal, auditable adaptations in the fresh harness only."""
    changes = []

    def edit(name, old, new):
        path = target / "v2/tests" / (name + ".py")
        source = path.read_text(encoding="utf-8")
        count = source.count(old)
        assert count, (name, old)
        path.write_text(source.replace(old, new), encoding="utf-8")
        changes.append(dict(test=path.name, old=old, new=new, count=count))

    # The packaged Windows Store host can launch grandchildren outside a Job.
    # Run the test and HTTPS peer under the private CPython of the same ABI.
    # Only the copied lab uses the test-only cryptography installation.
    if packages:
        edit("provider_lab", "import sys\n", "import sys\nsys.path.extend(" + repr(packages) + ")\n")

    for script, predicate in (
        ("browser_accept", "4.33 * (1024**3)"), ("probe_canvas", "4.7 * (1024**3)"),
        ("probe_semantics", "5 * 1024**3"), ("probe_backup", "4.32 * (1024**3)"),
        ("probe_action_faults", "4.3 * 1024**3"), ("probe_faults", "4 * 1024 * MIB + 200 * MIB"),
        ("probe_races", "4500 * 1024 ** 2"),
    ):
        prefix = {"probe_action_faults": ".free >= ", "probe_semantics": 'drives["D:/"] > '}.get(script, ".free > ")
        edit(script, prefix + predicate, prefix + "2 * 1024**3")
    edit("probe_action_faults", 'PRODUCT.parent.name == "v2-m2"', 'PRODUCT.parent.name == "v2-m24"')
    edit("probe_action_faults", "18819, 18818", "19109, 19108")
    edit("probe_faults", "18751, 18752", "19111, 19112")
    edit("probe_races", "(18753, 18754)", "(19113, 19114)")
    edit("probe_backup", 'V2.parent.name == "v2-m2"', 'V2.parent.name == "v2-m24"')
    edit("probe_backup", "18817", "19107")
    edit("probe_backup", "18816", "19106")
    # The explicit restore writes a new edition guard in addition to the
    # verified R2 manifest. Defect fixtures derive it only from a fresh home.
    edit("probe_backup", 'assert tree(self.restored) == tree(snap / "atelier-v2")',
         'assert tree(self.restored) == tree(snap / "atelier-v2") | '
         '{"edition.m24": sha(self.src / "edition.m24")}')
    for copy in ('        shutil.copytree(folder / "atelier-v2", home)',
                 '            shutil.copytree(source, home, ignore=exclude)',
                 '                shutil.copytree(old, home)',
                 '                shutil.copytree(old, home, ignore=shutil.ignore_patterns(key + ".bin"))'):
        edit("probe_backup", copy + "\n", copy + "\n" + copy.split("shutil.")[0]
             + 'shutil.copyfile(self.src / "edition.m24", home / "edition.m24")\n')
    edit("model_fixture", 'Lab(args.temp / "lab", args.out / "peer")',
         'Lab(args.temp / "lab", args.out / "peer", port=19101)')
    # Some original suites already make an inner application copy. Avoid
    # staging an additional 130 MiB of binaries for the outer controller.
    if suite in BROWSER_COPY | BACKUP_COPY:
        name, source = ("browser_accept", "SOURCE") if suite in BROWSER_COPY else ("probe_backup", "V2")
        edit(name, f'PRIVATE = {source}.parent / ".local" / "atelier-v2" / "runtime"',
             f'PRIVATE = Path({str(PRODUCT.parent / PRIVATE)!r})')
    if suite in FAULT_COPY:
        edit("probe_action_faults", 'source = plain(PRODUCT.parent / name)',
             f'source = plain(PRODUCT.parent / name if name == "v2" else Path({str(PRODUCT.parent / PRIVATE)!r}))')
    if suite in ("gbase", "gboundary", "gdisable"):
        edit("probe_action_faults", "from model_fixture import Lab, TestStudio",
             "from gemini_fixture import Lab, GeminiStudio as TestStudio")
        edit("probe_action_faults", "studio.start().enroll()",
             'studio.start().enroll(aspect_ratio="1:1", image_size="1K")')
        edit("probe_action_faults", 'peer["request_id"]', '("gem_" + peer["marker"])')
    if suite == "gbackup":
        edit("probe_backup", "from provider_lab import Lab", "from gemini_lab import Lab")
        edit("probe_backup", 'source=sha(V2/"tests/provider_lab.py")', 'source=sha(V2/"tests/gemini_lab.py")')
        edit("probe_backup", "base=self.lab.base, key=self.lab.key, timeout=30",
             'base=self.lab.base, key=self.lab.key, timeout=30, protocol="gemini-v1beta/1"')
        edit("probe_backup", 'modelId="custom-horizon-42", capability="image", sizes=["1536x1024"], qualities=["low"]',
             'modelId="gemini-3.1-flash-image", capability="image", builtin=True')
        edit("probe_backup", 'size="1536x1024", quality="low"', 'aspect_ratio="1:1", image_size="1K"')
        edit("probe_backup", 'acceptCost="count"', 'acceptCost="count", acceptOutput="variable"')
    if suite == "upgrade":
        edit("probe_upgrade", 'PORT = 18815', 'PORT = 19115')
        edit("probe_upgrade", '"v2-m2"', '"v2-m24"')
        edit("probe_upgrade", ".free > 4.22 * 1024**3", ".free > 2 * 1024**3")
        # Both runtime manifests are identical. Source only the two actual
        # install copies from this checked read-only tree, not a third staging copy.
        edit("probe_upgrade", "copy(src / runtime, dst / runtime, runtime=True)",
             f"copy(Path({str(PRODUCT.parent / PRIVATE)!r}), dst / runtime, runtime=True)")
        edit("probe_upgrade", 'tree(copy2) == tree(snap2 / "atelier-v2")',
             'tree(copy2) == tree(snap2 / "atelier-v2") | {"edition.m24": sha(restored / "edition.m24")}')
    return changes


def invocation(suite, temp, report):
    if suite in SIMPLE:
        args = ["--temp", str(temp / "sandbox"), "--out", str(report / "evidence")]
        if suite != "client":
            args += ["--port", "19100"]
        if suite == "cli":
            args += ["--peer-port", "19101"]
        if suite == "browser":
            args += ["--width", "1440", "--height", "900", "--cases", "all"]
        if suite in ("models", "pending"):
            args += ["--seconds", "93"]
        return HOST, "tests/" + SIMPLE[suite] + ".py", args
    if suite == "restore":
        return PORTABLE, "runtime/nt/restore.py", []
    if suite == "upgrade":
        return HOST, "tests/probe_upgrade.py", ["--phase", "all"]
    if suite in PRIVATE_ONLY:
        args = ["-v"] if PRIVATE_ONLY[suite].startswith("test_") else []
        return HOST if suite in NESTED else PORTABLE, "tests/" + PRIVATE_ONLY[suite] + ".py", args
    if suite in ("external", "gbackup"):
        return HOST, "tests/probe_backup.py", ["--external"]
    args = ["--boundary"] if suite.endswith("boundary") else ["--case", "disable_sending"] if suite.endswith("disable") else []
    return HOST, "tests/probe_action_faults.py", args


def clone_m2(temp, report, dest):
    """Verified immutable R2 program zip + matching shipped runtime. Never copy an old home."""
    previous = ROOT / "runs/20261216T133831Z-atelier-v2-dev02-c731"
    delivery, deps = previous / "delivery.json", previous / "runtime.json"
    assert sha(delivery) == "537307e704c3aebb874ee3c938b998fa26576f9f1b58900fc1659fac284d2def"
    assert sha(deps) == "5a013b011502dffca3ced059c4f3bcbe8bd3f44df54a5f29518a8809e3493be3"
    manifest, runtime = json.loads(delivery.read_bytes()), json.loads(deps.read_bytes())
    assert len(manifest) == 105 and len(runtime) == 971
    before = temp / "v2-m2"
    assert not before.exists()
    with zipfile.ZipFile(previous / "delivery.zip") as archive:
        assert len(archive.namelist()) == 105 and set(archive.namelist()) == set(manifest)
        for name, digest in manifest.items():
            file = safe(before / "v2" / name)
            assert file.is_relative_to(before / "v2") and archive.getinfo(name).file_size < 8 * MIB
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(archive.read(name))
            assert sha(file) == digest
    shutil.copytree(dest / PRIVATE, before / PRIVATE)
    assert {f.relative_to(before / PRIVATE).as_posix(): sha(f)
            for f in (before / PRIVATE).rglob("*") if f.is_file()} == runtime
    save(report / "r2.json", dict(program=sha(delivery), runtime=sha(deps), files=105, dependencies=971))


def clone_m1(temp, report):
    """Only read the R1 public manifest, the program files on that list and this release's dependencies."""
    previous = ROOT / "runs/20261216T104048Z-atelier-v2-dev01-e78a"
    delivery, deps = previous / "product.json", previous / "runtime.json"
    assert sha(delivery) == "70d5f39b731f52d24e386bfc9d2c16c607655d7f9e4026452bde15ae20cd15db"
    assert sha(deps) == "295e8e0f6aec829ffc765ea007880e2bec665ee039fe8b8cb6490043f8bbaa6c"
    manifest, runtime = json.loads(delivery.read_bytes()), json.loads(deps.read_bytes())
    assert len(manifest) == 79 and len(runtime) == 971
    dest = temp / "v2"
    assert not dest.exists()
    for name, digest in manifest.items():
        source = safe(ROOT / "v2" / name)
        assert source.is_relative_to(ROOT / "v2") and sha(source) == digest
        item = safe(dest / name)
        item.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, item)
        assert sha(item) == digest
    private = PRODUCT.parent / PRIVATE
    no_links(private)
    assert {f.relative_to(private).as_posix(): sha(f) for f in private.rglob("*") if f.is_file()} == runtime
    save(report / "r1.json", dict(program=sha(delivery), runtime=sha(deps), files=79, dependencies=971))


def winapi(name, ret, *args):
    fn = getattr(c.WinDLL("kernel32", use_last_error=True), name)
    fn.argtypes, fn.restype = args, ret
    return fn


class Job:
    """Contain and track this test child and descendants only. Never terminate a PID by name."""
    def __init__(self):
        self.members = {}
        self.identities = set()
        self.remaining = []
        self.handle = winapi("CreateJobObjectW", w.HANDLE, w.LPVOID, w.LPCWSTR)(None, None)
        assert self.handle
        # JOBOBJECT_EXTENDED_LIMIT_INFORMATION on Win64, with no nonzero values
        # except BasicLimitInformation.LimitFlags = KILL_ON_JOB_CLOSE.
        assert c.sizeof(c.c_size_t) == 8
        data = (w.DWORD * 36)()
        data[4] = 0x2000
        set_info = winapi("SetInformationJobObject", w.BOOL, w.HANDLE, c.c_int, w.LPVOID, w.DWORD)
        if not set_info(self.handle, 9, data, c.sizeof(data)):
            raise c.WinError(c.get_last_error())
        self.close_handle = winapi("CloseHandle", w.BOOL, w.HANDLE)
        self.query = winapi("QueryInformationJobObject", w.BOOL, w.HANDLE, c.c_int, w.LPVOID,
                            w.DWORD, c.POINTER(w.DWORD))
        self.open = winapi("OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
        self.times = winapi("GetProcessTimes", w.BOOL, w.HANDLE, *([c.POINTER(c.c_ulonglong)] * 4))

    def attach(self, process):
        assign = winapi("AssignProcessToJobObject", w.BOOL, w.HANDLE, w.HANDLE)
        if not assign(self.handle, int(process._handle)):
            raise c.WinError(c.get_last_error())

    def sample(self):
        data = (c.c_size_t * 257)()
        if not self.query(self.handle, 3, data, c.sizeof(data), None):
            raise c.WinError(c.get_last_error())
        self.remaining = list(data[1:1 + (data[0] >> 32)])
        for pid in self.remaining:
            handle = self.open(0x1000, 0, pid)
            if handle:
                try:
                    row = [c.c_ulonglong() for _ in range(4)]
                    if self.times(handle, *(c.byref(v) for v in row)):
                        self.members.setdefault(pid, row[0].value)
                        self.identities.add((pid, row[0].value))
                finally:
                    self.close_handle(handle)

    def accounting(self):
        # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION (Win64)
        data = (w.DWORD * 12)()
        if not self.query(self.handle, 1, data, c.sizeof(data), None):
            raise c.WinError(c.get_last_error())
        return dict(total=data[9], active=data[10], terminatedByLimit=data[11],
                    sampledIdentities=sorted(self.identities))

    def close(self):
        self.close_handle(self.handle)


def ports_free():
    for port in PORTS:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", port))


def run(suite, temp, report, record):
    assert sys.flags.optimize == 0 and sys.flags.dont_write_bytecode and sys.platform == "win32"
    assert PRODUCT.parent.name == "v2-m24" and PRODUCT.name == "v2"
    assert available() > 2250 * MIB
    ports_free()
    dest = temp / "v2-m24"
    existing = size(report.parent)
    record.update(priorEvidence=existing)
    src = PRODUCT.parent
    if record["baseline"]:
        src = safe(temp.parents[1] / "baseline/v2-m24")
        assert src.name == "v2-m24" and src.is_dir()
    for rel in (("v2",) if suite in NESTED else ("v2", PRIVATE)):
        source = src / rel
        no_links(source)
        skip = ["__pycache__", "*.pyc"] + (["tests"] if rel == "v2" else [])
        shutil.copytree(source, dest / rel, ignore=shutil.ignore_patterns(*skip))
    no_links(PRODUCT / "tests")
    shutil.copytree(PRODUCT / "tests", dest / "v2/tests", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    files = {p.relative_to(dest).as_posix(): sha(p) for p in sorted(dest.rglob("*")) if p.is_file()}
    if suite in NESTED:
        private = PRODUCT.parent / PRIVATE
        no_links(private)
        files.update({f.relative_to(PRODUCT.parent).as_posix(): sha(f)
                      for f in sorted(private.rglob("*")) if f.is_file()})
    save(report / "copy.json", files)
    if suite in ("isolation", "old"):
        clone_m2(temp, report, dest)
    if suite == "upgrade":
        clone_m1(temp, report)
    program, script, args = invocation(suite, temp, report)
    packages = []
    if program == HOST:
        assert sys.version_info[:2] == (3, 13)
        for name in ("playwright", "cryptography", "greenlet", "_cffi_backend"):
            spec = importlib.util.find_spec(name)
            assert spec and spec.origin, name
            folder = Path(spec.origin).parent
            if folder.name == name:
                folder = folder.parent
            assert folder.name == "site-packages"
            if str(folder) not in packages:
                packages.append(str(folder))
    changes = edits(dest, suite, packages)
    save(report / "harness-changes.json", changes)
    save(report / "harness-modified.json", {name: sha(dest / "v2/tests" / name)
                                            for name in sorted({c["test"] for c in changes})})
    test = dest / "v2" / script
    assert test.is_file()
    runtime = str((PRODUCT.parent if suite in NESTED else dest) / BUNDLE)
    record.update(program=program, script=script, args=args, modifiedTestSha=sha(test))
    gate = temp / ("launch-" + secrets.token_hex(4))
    wait = (
        "import pathlib,runpy,sys,time;sys.argv.pop(0);g=pathlib.Path(sys.argv.pop(0));d=time.monotonic()+15\n"
        "while not g.is_file() and time.monotonic()<d: time.sleep(.01)\n"
        f"assert g.is_file();sys.path.extend({packages!r});runpy.run_path(sys.argv[0],run_name='__main__')"
    )
    cmd = [runtime, "-B", "-I", "-X", "utf8", "-c", wait, str(gate), str(test), *args]
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE", "PATHEXT",
                                      "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA",
                                      "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE") if k in os.environ}
    env.update(PATH=env["SYSTEMROOT"] + r"\System32;" + env["SYSTEMROOT"] + r"\System32\WindowsPowerShell\v1.0",
               TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp))
    if suite in BACKUP_COPY:
        pwsh = shutil.which("pwsh")
        if pwsh:
            env["PATH"] += ";" + str(Path(pwsh).parent)
    job = Job()
    started = time.monotonic()
    child = None
    log = temp / "output.log"
    try:
        with log.open("xb") as stream:
            child = subprocess.Popen(cmd, cwd=temp, env=env, stdin=subprocess.DEVNULL,
                                     stdout=stream, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
            job.attach(child)
            record.update(pid=child.pid, peakBytes=0, minFree=available(), samples=0)
            gate.touch(exist_ok=False)
            while True:
                job.sample()
                free, occupied = available(), size(temp) + size(report)
                record.update(minFree=min(record["minFree"], free), peakBytes=max(occupied, record["peakBytes"]),
                              samples=record["samples"] + 1)
                if (free < RESERVE or occupied > ABORT_BYTES or occupied + existing > 580 * MIB
                        or time.monotonic() - started > 1100):
                    raise RuntimeError("batch stopped by disk or deadline guard")
                if child.poll() is not None:
                    break
                time.sleep(.35)
        until = time.monotonic() + 10
        while job.remaining and time.monotonic() < until:
            time.sleep(.1)
            job.sample()
        accounting = job.accounting()
        record.update(exit=child.returncode, jobEmpty=not job.remaining and not accounting["active"],
                      job=accounting)
    finally:
        record.update(membersCreatedFileTime=job.members, activeAtClose=job.remaining)
        job.close()
        if child is not None:
            child.wait(timeout=20)
        if log.exists():
            raw = log.read_bytes().decode("utf-8", "replace").replace("\r\n", "\n")
            safe_log = re.sub(r"(?i)lab-[a-f0-9]{32}|(?:sk-|AIza|AQ\.)[A-Za-z0-9_.-]{15,}"
                              r"|(?:Bearer\s+|x-goog-api-key:\s*)[A-Za-z0-9+_.=/~-]{8,}", "[redacted]", raw)
            (report / "console.log").write_text(safe_log, encoding="utf-8")
            print(safe_log[-900:], flush=True)
    ports_free()
    record["portsReleased"] = list(PORTS)
    for base in (temp, dest):
        src = base / "runs"
        if src.is_dir():
            no_links(src)
            shutil.copytree(src, report / "evidence")
    for name, digest in files.items():
        if name.startswith("v2/tests/"):
            continue
        source = PRODUCT.parent if suite in NESTED and name.startswith(PRIVATE + "/") else dest
        assert sha(source / name) == digest, (name, "source copy changed")
    record["sourceMatches"] = True
    assert child.returncode == 0 and record["jobEmpty"], "test case failed or leaked processes"
    assert not any(p.suffix.lower() in (".pem", ".key", ".sqlite") for p in report.rglob("*"))
    record["ok"] = True


def main():
    if not __debug__ or not sys.flags.dont_write_bytecode:
        raise RuntimeError("Use -B, without -O")
    args = argparse.ArgumentParser()
    args.add_argument("--group", required=True)
    args.add_argument("--tag", required=True)
    args.add_argument("--suite", choices=SUITES, required=True)
    args.add_argument("--baseline", action="store_true", help="opt-in frozen M2.4 candidate; exploratory batches only")
    opt = args.parse_args()
    assert re.fullmatch(r"\d{8}T\d{6}Z-atelier-v2-(?:dev03|review)-[a-z0-9]{4,12}", opt.group)
    assert re.fullmatch("[a-z][a-z0-9-]{0,15}", opt.tag)
    temp, report = (safe(ROOT / area / opt.group / "legacy" / opt.tag) for area in (".local", "runs"))
    assert temp.parent.is_dir() and report.parent.is_dir() and not temp.exists() and not report.exists()
    temp.mkdir()
    report.mkdir()
    record = dict(suite=opt.suite, tag=opt.tag, started=utc(), ok=False, runner=sha(HERE), baseline=opt.baseline,
                  totalLimit=ABORT_BYTES, reserve=RESERVE)
    try:
        run(opt.suite, temp, report, record)
    finally:
        record.update(ended=utc(), retainedBytes=size(report))
        save(report / "batch.json", record)
        print(opt.suite, opt.tag, record["ok"], "peak", record.get("peakBytes"), "bytes", flush=True)


if __name__ == "__main__":
    main()
