r"""Windows offline fault acceptance. Run from the product root with its private CPython.

    .\.local\atelier-v2\runtime\python\python.exe -I -B -X utf8 v2\tests\probe_faults.py

Only an exclusive fresh copy under .local/<run>/fault is exercised. No database access,
no dependency downloads and no existing workspace. Keep the evidence in runs/<run>/fault.
The copy, including its own synthetic identity, is temporary and is not evidence to share.
"""
from __future__ import annotations

# P07 keeps this historical source for comparison only.
if __name__ == "__main__":
    raise SystemExit("此历史注入器依赖自复制程序、运行库或旧端口。P07 已停用此入口，请按 TESTING.md 在新测试目录复核。")


import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import copy
import ctypes as ct
from ctypes import wintypes as wt
import datetime as dt
import hashlib
import hmac
import http.client
import http.server
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import socketserver
import stat
import subprocess
import sys
import threading
import time
import traceback


ROOT = Path(__file__).absolute().parents[2]
PRODUCT = ROOT / "v2"
RUNTIME = ROOT / ".local" / "atelier-v2" / "runtime"
PY = RUNTIME / "python" / "python.exe"
HOME = ROOT / "data" / "atelier-v2"
PORT, COUNTER = 18751, 18752
HOST = "127.0.0.1"
RENDER = "/v1/renders"
MIB = 1 << 20


def require(ok, message):
    if not ok:
        raise AssertionError(message)


def utc():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()


def read(path):
    return json.loads(plain(path).read_bytes())


def save(path, data):
    with plain(path).open("xb") as stream:
        stream.write(data)


def plain(path):
    """No junctions, symbolic links or other reparse points in any path component."""
    require(path.is_absolute() and path.drive.upper() == "D:" and ".." not in path.parts, "测试仅用 D 盘绝对路径")
    for item in [*reversed(path.parents), path]:
        try:
            info = item.lstat()
        except FileNotFoundError:
            break
        require(not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT, "测试禁止重解析点")
    return path


def tree(root):
    """Use only a preflighted, bounded tree. Never follow links or copy author data."""
    info = {}
    size = 0
    folders = [plain(root)]
    while folders:
        for child in folders.pop().iterdir():
            item = child.lstat()
            require(not item.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT, "源目录包含链接")
            if child.is_dir():
                folders.append(child)
                continue
            require(child.is_file() and not child.name.endswith((".dpapi", ".sqlite", ".sqlite-wal", ".sqlite-shm")),
                    "源目录中存在非普通文件或工作区内容")
            size += item.st_size
            require(size < 200 * MIB, "源目录超出预估容量")
            info[child.relative_to(root).as_posix()] = fingerprint(child)
    return info, size


def usage(folder):
    return sum(p.stat().st_size for p in plain(folder).rglob("*") if p.is_file())


def system_env(tmp, home):
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "SystemDrive", "ComSpec",
           "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE") if k in os.environ}
    env.update(TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp), USERPROFILE=str(tmp), HOME=str(tmp),
               APPDATA=str(tmp), LOCALAPPDATA=str(tmp), PATH=str(Path(env["SystemRoot"]) / "System32"),
               ATELIER_V2_HOME=str(home), ATELIER_V2_PORT=str(PORT))
    return env


def prepare(run, *, new):
    scratch = plain(ROOT / ".local" / run / "fault")
    reports = plain(ROOT / "runs" / run / "fault")
    if new:
        require(not reports.parent.exists() and not scratch.parent.exists(), "新目录名称冲突")
        reports.parent.mkdir(parents=True)
    require(reports.parent.is_dir(), "请省略 --run 使用全新独立测试目录")
    for folder in (scratch, reports):
        folder.mkdir(exist_ok=True, parents=True)
    require(shutil.disk_usage("D:\\").free > 4 * 1024 * MIB + 200 * MIB, "D 盘空间不足")
    require(usage(scratch) + usage(reports) + 200 * MIB < 650 * MIB, "测试副本空间不足，请先核对旧副本")
    code = secrets.token_hex(5)
    dest, out = scratch / ("验收 副本-" + code), reports / code
    dest.mkdir()
    out.mkdir()
    tmp = dest / "临时 文件"
    tmp.mkdir()
    manifest = {}
    for folder in (PRODUCT, RUNTIME):
        files, size = tree(folder)
        rel = folder.relative_to(ROOT)
        clone = plain(dest / rel)
        shutil.copytree(folder, clone, symlinks=True)
        require(tree(clone) == (files, size), "复制期间源目录已变化，未启动")
        manifest[rel.as_posix()] = dict(sha256=sha(encode(files)), files=files, bytes=size)
    save(out / "files.json", encode(manifest))
    env = system_env(tmp, dest / "data" / "atelier-v2")
    env["ATELIER_ISOLATED_FAULT_TEST"] = secrets.token_hex(20)
    save(dest / ".fresh", env["ATELIER_ISOLATED_FAULT_TEST"].encode())
    command = [str(dest / PY.relative_to(ROOT)), "-I", "-B", "-X", "utf8",
               str(dest / "v2" / "tests" / "probe_faults.py"), "--run", run, "--copy", code]
    print("隔离副本", dest, "\n脱敏证据", out, flush=True)
    return subprocess.run(command, env=env, cwd=tmp, stdin=subprocess.DEVNULL).returncode


def child_guard(run, code):
    require(len(ROOT.parents) >= 4 and re.fullmatch("[a-f0-9]{10}", code), "副本路径或编号无效")
    base = ROOT.parents[3]
    require(ROOT == base / ".local" / run / "fault" / ("验收 副本-" + code), "仅允许新建的隔离副本")
    tmp = plain(ROOT / "临时 文件")
    require(tmp.is_dir() and Path.cwd() == tmp and
            all(Path(os.environ[k]) == tmp for k in ("TMP", "TEMP", "TMPDIR")), "临时目录不匹配")
    require(os.environ["ATELIER_V2_HOME"] == str(HOME) and not plain(HOME.parent).exists(), "已存在作者目录，拒绝")
    nonce = os.environ.pop("ATELIER_ISOLATED_FAULT_TEST", "")
    marker = plain(ROOT / ".fresh")
    require(nonce and marker.read_text() == nonce, "需由父进程创建全新隔离副本")
    marker.rename(ROOT / ".in-use")
    out = plain(base / "runs" / run / "fault" / code)
    require([x.name for x in out.iterdir()] == ["files.json"], "证据目录已有其他文件")
    return out


def api(lib, name, result, *args):
    func = getattr(ct.WinDLL(lib, use_last_error=True), name)
    func.argtypes = args
    func.restype = result
    return func


def unseal(kind):
    """Only the freshly generated local test identity. Never place credentials in argv or logs."""
    class Blob(ct.Structure):
        _fields_ = [("size", wt.DWORD), ("data", ct.c_void_p)]

    require(kind in ("render", "owner"), "身份无效")
    ciphertext = plain(HOME / "credentials" / (kind + ".dpapi")).read_bytes()
    buf = ct.create_string_buffer(ciphertext)
    a, b = Blob(len(ciphertext), ct.addressof(buf)), Blob()
    unprotect = api("crypt32", "CryptUnprotectData", wt.BOOL, ct.POINTER(Blob),
                    *[ct.c_void_p] * 4, wt.DWORD, ct.POINTER(Blob))
    require(unprotect(ct.byref(a), None, None, None, None, 1, ct.byref(b)), "无法打开测试凭据")
    try:
        raw = ct.string_at(b.data, b.size)
        require(re.fullmatch(rb"[A-Za-z0-9_-]{43}", raw), "测试身份格式不正确")
        return raw
    finally:
        ct.memset(b.data, 0, b.size)
        api("kernel32", "LocalFree", ct.c_void_p, ct.c_void_p)(b.data)


# Hold an OS handle across the checks and the interruption. Never kill by PID.
def win(name, result, *args):
    return api("kernel32", name, result, *args)


def filetime():
    return time.time_ns() // 100 + 116444736000000000


class OwnedProcess:
    def __init__(self, pid, exe, earliest, terminate=False):
        self.pid = pid
        self.exe = plain(exe)
        self.earliest = earliest
        self.terminate = terminate
        self.handle = win("OpenProcess", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)(
            0x100000 | 0x1000 | int(terminate), False, pid)
        if not self.handle:
            raise OSError(ct.get_last_error())
        try:
            self.created = self.check()
        except BaseException:
            self.close()
            raise

    def check(self):
        size, buf = wt.DWORD(32768), ct.create_unicode_buffer(32768)
        query = win("QueryFullProcessImageNameW", wt.BOOL, wt.HANDLE, wt.DWORD, wt.LPWSTR, ct.POINTER(wt.DWORD))
        times = [ct.c_ulonglong() for _ in range(4)]
        clock = win("GetProcessTimes", wt.BOOL, wt.HANDLE, *[ct.POINTER(ct.c_ulonglong)] * 4)
        if not (query(self.handle, 0, buf, ct.byref(size)) and clock(self.handle, *(ct.byref(t) for t in times))):
            raise OSError(ct.get_last_error())
        require(Path(buf.value) == self.exe and self.earliest <= times[0].value <= filetime() + 100000,
                "进程路径或创建时间不匹配，拒绝继续")
        return times[0].value

    def exited(self, ms=0):
        code = win("WaitForSingleObject", wt.DWORD, wt.HANDLE, wt.DWORD)(self.handle, ms)
        require(code in (0, 258), "进程状态未知")
        return code == 0

    def interrupt(self):
        require(self.terminate and self.exe == RUNTIME / "python" / "pythonw.exe" and
                not self.exited() and self.check() == self.created, "不属于本次启动的副本服务")
        require(win("TerminateProcess", wt.BOOL, wt.HANDLE, wt.UINT)(self.handle, 91), "无法中断测试进程")
        require(self.exited(10000), "中断未生效")

    def record(self):
        return dict(pid=self.pid, exe=self.exe.relative_to(ROOT).as_posix(), createdFileTime=self.created,
                    createdUtc=dt.datetime.fromtimestamp((self.created - 116444736000000000) / 1e7,
                                                         dt.timezone.utc).isoformat())

    def close(self):
        if self.handle:
            win("CloseHandle", wt.BOOL, wt.HANDLE)(self.handle)
            self.handle = None


class Entry(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("usage", wt.DWORD), ("pid", wt.DWORD), ("heap", ct.c_size_t),
                ("module", wt.DWORD), ("threads", wt.DWORD), ("parent", wt.DWORD),
                ("priority", wt.LONG), ("flags", wt.DWORD), ("name", wt.WCHAR * 260)]


def node_children(server):
    """Keep only matching direct children. Never query unrelated executable paths or arguments."""
    snap = win("CreateToolhelp32Snapshot", wt.HANDLE, wt.DWORD, wt.DWORD)(2, 0)
    require(snap and snap != ct.c_void_p(-1).value, "无法取得子进程列表")
    try:
        item = Entry(ct.sizeof(Entry))
        first, nxt = [win("Process32" + name + "W", wt.BOOL, wt.HANDLE, ct.POINTER(Entry))
                      for name in ("First", "Next")]
        ok = first(snap, ct.byref(item))
        require(ok, "无法枚举测试子进程")
        while ok:
            if item.parent == server.pid and item.name.lower() == "node.exe":
                try:
                    yield OwnedProcess(item.pid, RUNTIME / "nodetool" / "node.exe", server.created)
                except OSError:
                    pass  # A process can exit between the snapshot and OpenProcess.
            ok = nxt(snap, ct.byref(item))
    finally:
        win("CloseHandle", wt.BOOL, wt.HANDLE)(snap)


class Monitor:
    """Independent process sampling. Cross-check with durable API run IDs and traces."""
    def __init__(self, server):
        self.server = server
        self.stop = threading.Event()
        self.nodes = {}
        self.failed = False
        self.samples = 0
        self.thread = threading.Thread(target=self.watch, daemon=True)
        self.thread.start()

    def watch(self):
        try:
            while not self.stop.is_set():
                for node in node_children(self.server):
                    key = (node.pid, node.created)
                    if key in self.nodes:
                        node.close()
                    else:
                        self.nodes[key] = node
                self.samples += 1
                self.stop.wait(.035)
        except Exception:
            self.failed = True

    def finish(self):
        self.stop.set()
        self.thread.join(5)
        require(not self.thread.is_alive() and not self.failed and self.samples, "子进程采样异常")
        result = []
        for node in self.nodes.values():
            result.append(dict(node.record(), exited=node.exited(5000)))
            node.close()
        return dict(nodes=result, samples=self.samples, intervalMs=35)


class Listener(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def server_bind(self):
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        socketserver.TCPServer.server_bind(self)


class CounterHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.log.append(dict(method=self.command,
                                    challenge=bool(re.fullmatch("/health[?]challenge=[a-f0-9]{48}", self.path)),
                                    hasAuthorization="Authorization" in self.headers,
                                    contentLength=self.headers.get("Content-Length", "0")))
        data = encode(self.server.answer)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_POST = do_GET


@contextmanager
def listener(port, descriptor=None):
    require(port in (PORT, COUNTER), "仅用保留的测试端口")
    with Listener((HOST, port), CounterHandler) as server:
        server.log = []
        server.answer = dict(ready=True, service="atelier-v2", pid=os.getpid(), proof="0"*64, owner_proof="0"*64)
        if descriptor:
            server.answer.update({k: descriptor[k] for k in ("pid", "instance")})
        thread = threading.Thread(target=server.serve_forever, args=(.05,), daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join(5)


def positive_control(port):
    conn = http.client.HTTPConnection(HOST, port, timeout=2)
    try:
        conn.request("GET", "/control")
        response = conn.getresponse()
        require(response.status == 200 and json.loads(response.read())["ready"], "回环计数器不可用")
    finally:
        conn.close()


def scrub(value):
    """Only synthetic requests. Omit identity, bootstrap, proof and path fields."""
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items() if k not in
                ("instance", "entry", "proof", "owner_proof", "approval", "path", "token", "ticket",
                 "authorization", "session", "secret")}
    if isinstance(value, list):
        return [scrub(x) for x in value]
    return value


class Probe:
    def __init__(self, run, out):
        self.out = out
        self.run = run
        self.start = utc()
        self.env = system_env(ROOT / "临时 文件", HOME)
        self.instance = HOME / "instance.json"
        self.server = self.monitor = self.descriptor = None
        self.identities = {}
        self.seq = 0
        self.checks = []
        self.lock = threading.Lock()
        self.label = "准备"
        self.key = secrets.token_hex(4)
        self.ports = set()
        self.monitors = []

    def log(self, kind, **detail):
        with self.lock:
            self.seq += 1
            row = encode(dict(n=self.seq, utc=utc(), case=self.label, event=kind, **scrub(detail)))
            require(not any(token in row for token in self.identities.values()), "证据不得包含测试身份")
            with (self.out / "events.jsonl").open("ab") as stream:
                stream.write(row + b"\n")
            return self.seq

    def check(self, ok, message, **detail):
        seq = self.log("assert", ok=bool(ok), expectation=message, **detail)
        self.checks.append(dict(n=seq, ok=bool(ok), case=self.label, expectation=message))
        if not ok:
            print("失败", seq, self.label, message, flush=True)

    def phase(self, name):
        self.label = name
        self.log("case")
        print(utc(), name, flush=True)

    def command(self, exe, *args, rc=0):
        require(exe in ("Start-Atelier", "Stop-Atelier", "Diagnose", "atelier", "Render"), "入口不受支持")
        cmd = [str(PRODUCT / (exe + ".cmd")), *args, "--json"]
        require(all(not re.search(r'["%!\r\n&|<>^]', arg) for arg in cmd), "命令包含特殊字符")
        raw = subprocess.list2cmdline(cmd)
        shell = Path(self.env["SystemRoot"]) / "System32" / "cmd.exe"
        # /d disables any user-level AutoRun. Always start outside the product directory.
        result = subprocess.run(f'"{shell}" /d /v:off /s /c "{raw}"', cwd=self.env["TEMP"], env=self.env,
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=180,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            obj = json.loads(result.stdout.decode("utf-8"))
        except (UnicodeError, ValueError):
            self.log("bad-command-output", exe=exe, exit=result.returncode, stdoutBytes=len(result.stdout),
                     stderrBytes=len(result.stderr))
            raise AssertionError("命令没有返回 UTF-8 JSON") from None
        self.log("command", argv=[exe + ".cmd", *args, "--json"], exit=result.returncode,
                 stderrBytes=len(result.stderr), body=obj)
        self.check(result.returncode == rc and obj.get("ok") == (rc == 0), f"{exe}.cmd 返回预期退出码 {rc}")
        return obj

    def http(self, path, *, actor="owner", body=None, expect=200, key=None, log=True, origin=None):
        info = self.descriptor
        require(self.server and not self.server.exited() and info == read(self.instance), "服务实例已变")
        require(path.startswith("/") and "?" not in path, "仅测试本机固定路径")
        conn = http.client.HTTPConnection(HOST, info["port"], timeout=60)
        role = actor or "owner"
        owner = role == "owner"
        try:
            conn.connect()
            conn.auto_open = False
            nonce = secrets.token_hex(24)
            conn.request("GET", "/health?challenge=" + nonce)
            start = conn.getresponse()
            reply = json.loads(start.read())
            secret = self.identities[role]
            expected = hmac.digest(secret, (b"atelier-owner:" if owner else b"atelier-v2:") + nonce.encode(),
                                   "sha256").hex()
            require(conn.sock and start.status == 200 and reply.get("service") == "atelier-v2" and
                    reply.get("pid") == info["pid"] and reply.get("instance") == info["instance"] and
                    hmac.compare_digest(reply["owner_proof" if owner else "proof"], expected),
                    "回环服务未通过同连接身份校验")
            headers = {"Connection": "close"}
            if actor:
                headers["Authorization"] = b"Bearer " + secret
            if key:
                headers["Idempotency-Key"] = key
            if origin:
                headers["Origin"] = origin
            if body is not None:
                headers["Content-Type"] = "application/json"
            method = "POST" if body is not None else "GET"
            conn.request(method, path, encode(body) if body is not None else None, headers)
            response = conn.getresponse()
            mime = response.headers.get_content_type()
            raw = response.read()
            obj = json.loads(raw) if mime == "application/json" else raw
        finally:
            conn.close()
        if log or response.status != expect:
            self.log("http", method=method, actor=actor, pathOnly=path, origin=origin, request=body,
                     keyHash=sha(key.encode()) if key else None, status=response.status, mime=mime,
                     body=obj if isinstance(obj, dict) else dict(bytes=len(raw), sha256=sha(raw)))
            self.check(response.status == expect, f"{method} {path} 返回 HTTP {expect}")
        return obj

    def launch(self, twin=False):
        require(self.server is None, "已有测试实例")
        earliest = filetime()
        def start():
            return self.command("Start-Atelier", "--no-browser")
        if twin:
            barrier = threading.Barrier(2)
            def race():
                barrier.wait(timeout=10)
                return start()
            with ThreadPoolExecutor(max_workers=2) as pool:
                a, b = [task.result() for task in [pool.submit(race), pool.submit(race)]]
            replies = [a, b]
        else:
            replies = [start()]
        info = read(self.instance)
        require(info["preferred"] == PORT and type(info["port"]) is int and 1024 <= info["port"] <= 65535
                and any(r.get("pid") == info["pid"] and r.get("url") == f"http://{HOST}:{info['port']}"
                        for r in replies), "启动响应与实例记录不符")
        self.server = OwnedProcess(info["pid"], RUNTIME / "python" / "pythonw.exe", earliest, terminate=True)
        self.descriptor = info
        self.monitor = Monitor(self.server)
        self.ports.add(info["port"])
        identities = {role: unseal(role) for role in ("owner", "render")}
        self.check(not self.identities or self.identities == identities, "重开后两种身份保持一致")
        self.identities = identities
        self.log("owned-process", **self.server.record(), bound=info["port"], preferred=info["preferred"],
                 reportedStarted=info["started"])
        self.http("/api/runs")
        self.check(all(r.get("pid") == info["pid"] and r.get("url") == f"http://{HOST}:{info['port']}"
                       and r.get("opened") is False and plain(Path(r["entry"])).parent == HOME / "launch"
                       and Path(r["entry"]).is_file() for r in replies), "各启动命令返回同一服务与有效入口文件")
        if twin:
            self.check(sorted(r.get("reused") for r in replies) == [False, True], "并发冷启动只创建一个有效实例")
        return replies[0]

    def stop(self, *, interrupt=False):
        if not self.server:
            return
        require(self.descriptor == read(self.instance) and self.server.check() == self.server.created,
                "无法确认待停止的进程身份")
        if interrupt:
            self.log("interrupt", **self.server.record(), instanceMatches=True)
            self.server.interrupt()
        else:
            result = self.command("Stop-Atelier")
            require(result.get("stopped") and result.get("pid") == self.server.pid, "停止命令未确认原进程")
        exited = self.server.exited(15000)
        self.check(exited and self.instance.exists() == interrupt, "自有服务已退出，启动记录符合退出方式",
                   pid=self.server.pid, interrupted=interrupt, exited=exited)
        require(exited, "副本服务仍未退出")
        observed = self.monitor.finish()
        self.log("node-samples", server=self.server.pid, **observed)
        self.monitors.append(observed)
        self.check(all(n["exited"] for n in observed["nodes"]), "已观察到的执行器子进程全部退出")
        self.server.close()
        self.server = self.monitor = self.descriptor = None

    def runs(self):
        rows = self.http("/api/runs")
        require(rows.get("total") == len(rows["runs"]), "测试订单已超过第一页")
        return rows["runs"]

    def run_ids(self):
        return [(r["id"], r["job"]) for r in self.runs()]

    def old(self, runid, **kwargs):
        return self.http(RENDER + "/" + runid, actor="render", **kwargs)

    def order(self, key, text, status=202):
        return self.http(RENDER, actor="render", body={"request": text}, key=key, expect=status)

    def show(self, runid, **kwargs):
        return self.http("/api/runs/" + runid, **kwargs)

    def wait(self, runid):
        deadline = time.monotonic() + 80
        while time.monotonic() < deadline:
            result = self.show(runid, log=False)
            if result["state"] not in ("queued", "running"):
                return self.show(runid)
            time.sleep(.14)
        raise AssertionError("等待终态超时")

    def route(self):
        obj = self.command("atelier", "release", "list")
        return obj["active"], obj["epoch"]

    def assert_quiet(self, before, message):
        time.sleep(.35)
        after = self.run_ids()
        self.check(before == (after, len(self.monitor.nodes)), message,
                   jobsBefore=len(before[0]), jobsAfter=len(after),
                   nodesBefore=before[1], nodesAfter=len(self.monitor.nodes))

    def checkpoint(self):
        return self.run_ids(), len(self.monitor.nodes)

    def archive(self, digest):
        require(re.fullmatch("[0-9a-f]{64}", digest), "原件摘要格式错误")
        file = plain(HOME / "objects" / digest[:2] / (digest + ".png"))
        require(sha(file.read_bytes()) == digest, "试验前原件不匹配")
        return file

    @contextmanager
    def perturb(self, file, replacement=None):
        plain(file)
        allowed = (HOME / "objects", PRODUCT / "examples", RUNTIME / "nodetool")
        require(any(folder in file.parents for folder in allowed) and file.is_file() and file.stat().st_nlink == 1,
                "只允许在自有副本中临时移开普通原件")
        original, info = fingerprint(file), file.stat()
        held = plain(ROOT / "临时 文件" / ("held-" + secrets.token_hex(8)))
        file.rename(held)
        try:
            if replacement is not None:
                save(file, replacement)
                os.utime(file, ns=(info.st_atime_ns, info.st_mtime_ns))
            self.log("fault", relative=file.relative_to(ROOT).as_posix(), originalSha=original,
                     bytesBefore=info.st_size, bytesAfter=len(replacement) if replacement is not None else None,
                     sameMtime=replacement is not None and file.stat().st_mtime_ns == info.st_mtime_ns,
                     replacementSha=sha(replacement) if replacement is not None else None)
            yield
            self.check((not file.exists()) if replacement is None else file.read_bytes() == replacement,
                       "故障原件没有被服务重建或覆盖")
        finally:
            if file.exists():
                file.rename(plain(ROOT / "临时 文件" / ("changed-" + secrets.token_hex(8))))
            held.rename(file)
            require(fingerprint(file) == original, "未能还原隔离副本原件")
            self.log("restore", relative=file.relative_to(ROOT).as_posix(), sha256=original)

    def startup(self):
        self.phase("M0-01 · 端口占用与并发冷启动")
        with listener(PORT) as dummy:
            positive_control(PORT)
            response = self.launch(twin=True)
            self.check(response["alternate"] and self.descriptor["port"] != PORT, "端口已占用时改用自选回环端口")
            repeated = self.command("Start-Atelier", "--no-browser")
            self.check(repeated["reused"] and repeated["pid"] == self.server.pid, "再次启动复用原实例")
            route = self.route()
            ids = self.run_ids()
            self.check(len(ids) == 1 and route == ("V1", 1), "仅一次初始发布校验")
            self.stop()
            positive_control(PORT)
            self.check(len(dummy.log) == 2 and all(not row["hasAuthorization"] for row in dummy.log),
                       "被占端口的原服务始终可用，仅收到两次阳性对照", requests=dummy.log)
        self.phase("M0-01 · 正常启动与持久身份")
        self.launch()
        self.check(self.run_ids() == ids and self.route() == route, "重开保持初始单据与路由")
        self.command("Diagnose")
        self.check(len(self.monitor.nodes) >= 1, "采样器观察到了诊断的 NodeTool 正对照")

    def denied(self):
        self.phase("M0-06 · 权限、跨站与无效工作流")
        prior, before = self.route(), self.checkpoint()
        bad = {"flow": "jury", "rev": 1, "epoch": prior[1], "approval": "0"*64}
        blank = {"request": " "}
        self.http(RENDER, actor=None, body=blank, key="missing", expect=401)
        self.http(RENDER, actor="render", body=blank, key="blank", expect=422)
        self.http(RENDER, actor="render", body={"request": "试取", "workflow": "other"}, key="alias", expect=403)
        self.http(RENDER, actor="render", body={"request": "试取", "exit": "paint"}, key="extra", expect=422)
        self.http("/api/publish", actor="render", body=bad, expect=403)
        self.http("/api/publish", body=bad, origin=f"http://{HOST}:{COUNTER}", expect=403)
        self.http("/api/publish", body=bad, expect=409)
        self.command("atelier", "flow", "new", "故障空图", "--id", "empty", "--template", "blank")
        invalid = self.http("/api/publish", body={**bad, "flow": "empty"}, expect=422)
        self.check(invalid.get("code") == "boundary", "空图发布因入口边界无效被拒")
        doc = self.http("/api/flows/jury")
        with listener(COUNTER) as dummy:
            positive_control(COUNTER)
            location = f"http://{HOST}:{COUNTER}/blocked"
            for kind, code in [("unknown", "unknown_node"), ("mismatch", "port_type"), ("hidden", "extra_field"),
                               ("address", "unsafe_field"), ("port", "unknown_port"), ("cycle", "cycle")]:
                graph = copy.deepcopy(doc["graph"])
                nodes = {n["id"]: n for n in graph["nodes"]}
                if kind == "unknown":
                    nodes["paint"]["type"] = "atelier.local.Unsupported"
                elif kind == "hidden":
                    nodes["paint"]["data"]["url"] = location
                elif kind == "address":
                    nodes["shot"]["data"]["pattern"] = location + "{text}"
                else:
                    wire = next(e for e in graph["edges"] if e["target"] == "refs")
                    if kind == "mismatch":
                        wire.update(source="paint", sourceHandle="batch")
                    elif kind == "cycle":
                        wire.update(source="shot", sourceHandle="text")
                    else:
                        wire["targetHandle"] = "undeclared"
                rejected = self.http("/api/save", body={"flow": "jury", "rev": 1, "name": doc["name"],
                                                         "graph": graph}, expect=422)
                self.check(rejected.get("code") == code, "无效图被明确拒绝 · " + kind)
            positive_control(COUNTER)
            self.check(len(dummy.log) == 2, "隐藏地址与未批准图零命中，计数器前后阳性对照各一次", requests=dummy.log)
        self.check(self.http("/api/flows/jury") == doc and self.route() == prior, "错误保存和错误发布不改原图及入口")
        self.assert_quiet(before, "无效请求未产生运行或执行器进程")

    def old_files(self):
        self.phase("M0-06 · 旧交付原件缺失、同路径替换与复原")
        key, text = "original-" + self.key, "旧图，海边白帆 " + self.key
        old = self.command("Render", text, "--key", key)
        new = self.command("Render", "后图，山顶天文台 " + self.key)
        runid = old["id"]
        original = self.archive(old["sha256"])
        other = self.archive(new["sha256"]).read_bytes()
        self.check(old["sha256"] != new["sha256"], "两张订单为不同原件")
        for stem, receipt in [("original", old), ("newer", new)]:
            path = plain(Path(receipt["path"]))
            require(path.parent == HOME / "exports" and sha(path.read_bytes()) == receipt["sha256"], "导出原件不符")
            save(self.out / (stem + ".png"), path.read_bytes())
        damaged = bytearray(original.read_bytes())
        damaged[len(damaged) // 2] ^= 1
        for replacement, code in [(None, "file_missing"), (other, "file_mismatch"), (damaged, "file_mismatch")]:
            before = self.checkpoint()
            with self.perturb(original, replacement):
                if replacement is None:
                    self.stop()
                    self.launch()
                    self.check(not original.exists(), "服务重开后没有重建缺失的原件")
                    before = before[0], 0
                result = self.old(runid)
                self.check(result["state"] == "failed" and result["recordedState"] == "delivered"
                           and not result["ready"] and result["code"] == code, "公开查询报告 " + code)
                replay = self.order(key, text, 200)
                self.check(replay == result, "同键原文只读故障原单")
                for prefix, actor in [(RENDER, "render"), ("/api/runs", "owner")]:
                    failure = self.http(f"{prefix}/{runid}/image", actor=actor, expect=409)
                    self.check(failure.get("code") == code, f"{actor} 取原件明确失败，未交付其他图片")
                shown = self.show(runid)
                self.check(shown["state"] == "failed" and shown["code"] == code and not shown["ready"],
                           "作者详情明确报告 " + code)
                listed = next(row for row in self.runs() if row["id"] == runid)
                self.check(listed.get("ready") is False and listed.get("state") == "failed"
                           and listed.get("recordedState") == "delivered" and listed.get("code") == code,
                           "历史列表未把不可领取的旧图标为已就绪", observedState=listed.get("state"),
                           observedReady=listed.get("ready"))
                receipt = self.command("Render", "--id", runid, rc=5)
                self.check(receipt.get("cause") == code and not receipt.get("path"), "独立客户端退出且不导出假图")
                self.assert_quiet(before, "复领错误原件没有新增运行或执行器")
            restored = self.http(RENDER + "/" + runid + "/image", actor="render")
            self.check(restored == original.read_bytes() and sha(restored) == old["sha256"],
                       "只复原原件即可按原 ID 取回原字节")
        self.early = (key, text, old)

    def jury(self):
        self.phase("M1-4 · 发布三稿图及原件复用正对照")
        previous = self.http("/api/plan", body={"flow": "jury", "rev": 1})
        prior, before = self.route(), self.checkpoint()
        doc = self.command("atelier", "node", "set", "jury", "select", "threshold=0", "--expect", "1")
        self.rev = doc["rev"]
        for rev, code in [(1, "conflict"), (self.rev, "approval")]:
            rejected = self.http("/api/publish", body=dict(flow="jury", rev=rev, epoch=prior[1],
                                 approval=previous["approval"]), expect=409)
            self.check(rejected.get("code") == code and self.route() == prior,
                       "同 ID 改参数后不得复用旧修订或旧批准摘要 · " + code)
        self.assert_quiet(before, "拒绝过期批准不改变发布或发起任务")
        live = self.command("atelier", "release", "publish", "jury", "--expect", str(self.rev),
                            "--epoch", str(prior[1]))
        self.active = live["active"], live["epoch"]
        accepted = self.order("jury-" + self.key, "桃子看到晴汐站在图书馆书架间 " + self.key)
        parent = self.wait(accepted["id"])
        runid = parent["id"]
        self.check(parent["state"] == "delivered" and parent["release"] == live["active"]
                   and parent["counts"] == dict(draws=3, judges=3, aggregations=1), "确有三份候选和三席程序评票")
        votes = next(s for s in parent["trace"] if s["id"] == "select")["inputs"]["ballots"]
        batch = votes["batch"]
        expected = [x["sha256"] for x in batch["items"]]
        require(len(set(expected)) == 3, "三张候选需能区分")
        self.check(batch["job"] == parent["job"] and batch["run"] == runid and parent["sha256"] in expected,
                   "候选作业与交付原图绑定")
        for i, digest in enumerate(expected):
            save(self.out / f"candidate-{i+1}.png", self.archive(digest).read_bytes())
        self.http(RENDER + f"/{runid}/artifacts/{expected[0]}", actor="render", expect=404)
        self.http(f"/api/runs/{runid}/artifacts/{expected[0]}", actor="render", expect=403)
        self.http(f"/api/runs/{runid}/artifacts/{self.early[2]['sha256']}", expect=404)
        self.http("/api/fork", body=dict(id=runid, mode="aggregate", profile="light"), expect=422)
        for mode, args in [("review", {"profile": "color"}), ("aggregate", {"rule": "median"})]:
            item = self.http("/api/fork", body=dict(id=runid, mode=mode, threshold=0, **args), expect=202)
            child = self.wait(item["id"])
            source = child["trace"][0]["outputs"]
            frozen = source["batch"] if mode == "review" else source["ballots"]
            self.check(child["state"] == "delivered" and child["sha256"] in expected
                       and child["parent"] == runid and child["job"] != parent["job"]
                       and frozen == (batch if mode == "review" else votes)
                       and child["counts"] == dict(draws=0, judges=3 if mode == "review" else 0, aggregations=1)
                       and not any(s["type"].rsplit(".", 1)[-1] in ("Agent", "Card", "Paint") for s in child["trace"]),
                       mode + " 严格复用原批次或原票，未调用绘制")
        rejected = self.http("/api/fork", body=dict(id=runid, mode="aggregate", threshold=100), expect=202)
        refused = self.wait(rejected["id"])
        self.check(refused["state"] == "rejected" and not refused["ready"] and "sha256" not in refused
                   and refused["counts"] == dict(draws=0, judges=0, aggregations=1), "全拒无图且未重新评审")
        self.http(f"/api/runs/{refused['id']}/image", expect=409)

        self.phase("M1-4 · 非中选候选缺件或内容不符")
        before = self.checkpoint()
        target = self.archive(next(k for k in expected if k != parent["sha256"]))
        winner = self.archive(parent["sha256"]).read_bytes()
        for replacement, code in [(None, "file_missing"), (winner, "file_mismatch")]:
            with self.perturb(target, replacement):
                self.check(self.http(f"{RENDER}/{runid}/image", actor="render") == winner,
                           "未扰动中选原图，仍能完整领取")
                for mode, cli in [("review", "rereview"), ("aggregate", "aggregate")]:
                    denial = self.http("/api/fork", body=dict(id=runid, mode=mode), expect=409)
                    result = self.command("atelier", "run", cli, runid, "--wait", rc=2)
                    self.check(denial.get("code") == result.get("code") == code and result["status"] == 409,
                               cli + " 在受理前拒绝 " + code)
                self.assert_quiet(before, "复用缺件原批次没有新增运行或执行器")
        self.parent = parent

    def dependencies(self):
        self.phase("M0-06 · 固定发布色卡与运行依赖")
        meta = dict(flow="jury", rev=self.rev)
        plan = self.http("/api/plan", body=meta)
        require({a["id"] for a in plan["assets"]} == {"qingxi-q2", "library-wide"}, "测试图未固定两份色卡")
        approve = dict(**meta, epoch=plan["epoch"], approval=plan["approval"])
        assets = PRODUCT / "examples"
        cases = [(assets / "qingxi-q2.png", (assets / "library-wide.png").read_bytes(), "file_mismatch"),
                 (assets / "library-wide.png", None, "file_missing"),
                 (RUNTIME / "nodetool" / "node.exe", None, "dependency")]
        for i, (file, other, code) in enumerate(cases):
            before = len(self.monitor.nodes)
            with self.perturb(file, other):
                validation = self.http("/api/validate", body=meta, expect=409)
                publication = self.http("/api/publish", body=approve, expect=409)
                diagnosis = self.command("Diagnose", rc=1)
                self.check(validation.get("code") == publication.get("code") == diagnosis.get("code") == code
                           and self.route() == self.active, "拒绝错误依赖并保持发布入口 · " + code)
                key = "dep-" + str(i) + "-" + self.key
                text = "晴汐在图书馆读书 " + self.key
                failed = self.wait(self.order(key, text)["id"])
                replay = self.order(key, text, 200)
                self.check(failed["state"] == "failed" and failed["code"] == code and not failed["trace"]
                           and replay["id"] == failed["id"] and not replay["ready"]
                           and failed["release"] == self.active[0], "当前发布图在执行前停止，不替代素材 · " + code)
                self.http(RENDER + "/" + failed["id"] + "/image", actor="render", expect=409)
            self.check(self.order(key, text, 200) == replay and len(self.monitor.nodes) == before,
                       "恢复依赖后，旧失败单不会自行重画")
            self.command("Diagnose")
        self.check(self.route() == self.active, "依赖复原后入口不变")

    def mismatch(self, runid):
        self.phase("M0-06 · 过期启动记录指向错误服务")
        stale = read(self.instance)
        held = plain(ROOT / "临时 文件" / "stale.json")
        with listener(COUNTER, stale) as dummy:
            positive_control(COUNTER)
            self.instance.rename(held)
            try:
                save(self.instance, encode({**stale, "port": COUNTER}))
                public = self.command("Render", "--id", runid, rc=3)
                author = self.command("atelier", "flow", "list", rc=3)
                stopped = self.command("Stop-Atelier", rc=1)
                self.check((public.get("code"), author.get("code"), stopped.get("code")) ==
                           ("server", "foreign", "not_running"), "三个客户端拒绝表面身份匹配但证明错误的服务")
                positive_control(COUNTER)
                seen = dummy.log
                self.check(len(seen) == 5 and all(r["method"] == "GET" and not r["hasAuthorization"]
                           and r["contentLength"] == "0" for r in seen) and all(r["challenge"] for r in seen[1:-1]),
                           "计数器仅见三次无凭据挑战与前后阳性对照，未收到停止请求", requests=seen)
            finally:
                if self.instance.exists():
                    self.instance.rename(plain(ROOT / "临时 文件" / "fake.json"))
                held.rename(self.instance)
        require(read(self.instance) == stale, "未恢复中断现场")

    def interrupt(self):
        self.phase("M0-06 · 实际绘制中断")
        key, text = "interrupt-" + self.key, "晴汐拿起图书馆的一本诗集 " + self.key
        before = len(self.monitor.nodes)
        runid = self.order(key, text)["id"]
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            running = self.show(runid, log=False)
            if running["state"] == "running" and running["step"] == "paint" and len(self.monitor.nodes) > before:
                break
            require(running["state"] in ("running", "queued"), "未能捕捉绘制中的订单，拒绝中断")
            time.sleep(.015)
        else:
            raise AssertionError("捕捉绘制状态超时")
        self.log("in-flight", body=running, observedNodePids=[pid for pid, _ in list(self.monitor.nodes)[before:]])
        self.stop(interrupt=True)
        self.check(len(self.monitors[-1]["nodes"]) == before + 1 and running["receipt"] is None
                   and running["release"] == self.active[0], "中断前已有执行器进程，订单运行中且未取得回执")
        self.mismatch(runid)
        self.phase("M0-06 · 恢复待核对且不重投")
        self.launch()
        initial = self.checkpoint()
        owner = self.show(runid)
        status = self.old(runid)
        self.check(owner["job"] == running["job"] and owner["state"] == "unknown"
                   and owner["receipt"] is None and owner["trace"][:len(running["trace"])] == running["trace"]
                   and status["state"] == "unknown" and status["code"] == "interrupted"
                   and not any(status[v] for v in ("can_retry", "pending", "ready")),
                   "重启仍是原作业，显示中断待核对，未给出伪交付")
        for _ in range(3):
            self.check(self.order(key, text, 200) == status, "同键原文返回相同待核单")
        self.order(key, text + "变更", 409)
        self.http(RENDER + "/" + runid + "/image", actor="render", expect=409)
        client = self.command("Render", text, "--key", key, rc=5)
        self.check(client["state"] == client["code"] == "unknown" and client["http"] == 200
                   and client["id"] == runid and not client.get("path"), "独立程序按原键退出，未生成新图")
        self.check(self.show(runid) == owner and self.route() == self.active, "无新步骤，发布版本与绑定不变")
        self.assert_quiet(initial, "恢复期间没有新增订单、作业或被采样到的执行器")
        self.check(initial[1] == 0, "从重开就绪到首次复领前没有采样到执行器")
        self.check(self.command("Diagnose")["unknown"] == 1, "诊断显示一笔待核对")
        k, s, old = self.early
        replay = self.command("Render", s, "--key", k)
        self.check(all(replay[n] == old[n] for n in ("sha256", "id", "release")) and replay["http"] == 200,
                   "更早发布的旧图和原调用身份仍有效")
        self.unknown = status

    def drain(self):
        self.phase("M0-01 / M0-06 · 正常停机等待已受理工作")
        key, text = "drain-" + self.key, "停机前最后一张图书馆插画 " + self.key
        fresh = self.order(key, text)
        self.stop()
        self.launch()
        after = self.order(key, text, 200)
        result = self.show(fresh["id"])
        self.check(after["state"] == "delivered" and after["id"] == fresh["id"]
                   and after["release"] == self.active[0] and result["counts"]["draws"] == 3,
                   "正常停止等待新单完成，重开后可以领取")
        self.check(self.old(self.unknown["id"]) == self.unknown, "再次正常停启仍保留同一待核对单")
        png = self.http(RENDER + "/" + fresh["id"] + "/image", actor="render")
        self.check(sha(png) == after["sha256"], "新单可领原件，字节与回执匹配")
        save(self.out / "after-restart.png", png)
        self.stop()
        self.check(self.command("Stop-Atelier").get("already"), "重复停机未误终止其他进程")
        self.check(not self.command("Diagnose")["running"], "停机后可离线校验私有环境")

    def finish(self, error):
        self.phase("清退与复查")
        if self.server:
            self.stop()
        files = read(self.out / "files.json")
        for folder in (PRODUCT, RUNTIME):
            rel = folder.relative_to(ROOT).as_posix()
            self.check(tree(folder)[0] == files[rel]["files"], f"{rel} 测试副本源文件全部恢复原摘要")
        self.check(not self.instance.exists(), "测试服务无残留启动记录")
        disk = dict(copyBytes=usage(ROOT), testAreaBytes=usage(ROOT.parent),
                    freeC=shutil.disk_usage("C:\\").free, freeD=shutil.disk_usage("D:\\").free)
        self.log("end", fatal=error, ports=sorted(self.ports), **disk)
        bad = [r for r in self.checks if not r["ok"]]
        summary = dict(ok=not error and not bad, began=self.start, ended=utc(), count=len(self.checks),
                       failed=bad, error=error, ports=sorted(self.ports),
                       version=getattr(self, "version", None), **disk)
        save(self.out / "results.json", encode(summary))
        text = ["# 二代画室故障与恢复复核", "", f"UTC {self.start} 至 {summary['ended']}",
                f"在隔离副本中完成 {len(self.checks)} 条断言，失败 {len(bad)} 条。"
                + (" 试验提前结束，见末尾异常。" if error else ""), "",
                "画室适配负责启动、认证、固定发布、存储与恢复。NodeTool 负责图调度。"
                "绘图为本地程序，三席评审为程序模拟。未在本脚本中测试 GUI 或真人体验。", "",
                "仅复制 v2 和私有运行环境。端口冲突由产品选择空闲回环端口。"
                "中断只对经过 PID、创建时间、可执行文件路径和双向身份核对的副本服务操作。"
                "未读取或写入数据库。子进程为每 35 毫秒采样，短于间隔的进程可能漏计。"
                "另核对公开回执、原始作业号、步骤和作者运行列表。", "",
                "## 复测", "", "在 D 盘项目根目录运行。每次自动新建独立副本和单独证据目录。",
                "", "~~~powershell",
                r".\.local\atelier-v2\runtime\python\python.exe -I -B -X utf8 v2\tests\probe_faults.py",
                "~~~", "",
                "用 [events.jsonl](events.jsonl) 的 n 查命令、HTTP、故障注入和进程记录。"
                "[files.json](files.json) 是复制时文件和 SHA-256，[results.json](results.json) 为机器可读状态。",
                "", "## 断言", ""]
        for check in self.checks:
            text.append(f"- {check['n']}　{'通过' if check['ok'] else '**失败**'}　{check['case']}　{check['expectation']}")
        if error:
            text.extend(["", "## 中断", "", str(error)])
        save(self.out / "summary.md", ("\n".join(text) + "\n").encode())
        listing = [sha(p.read_bytes()) + "  " + p.name for p in sorted(self.out.iterdir()) if p.is_file()]
        save(self.out / "SHA256SUMS", ("\n".join(listing) + "\n").encode())
        print(json.dumps(summary, ensure_ascii=False), flush=True)
        return 0 if summary["ok"] else 1

    def execute(self):
        error = None
        try:
            lock = read(PRODUCT / "runtime" / "nt" / "lock.json")
            build = (PRODUCT / "atelier2" / "__init__.py").read_text(encoding="utf-8")
            self.version = dict(product=re.search(r'VERSION\s*=\s*"([^"]+)"', build).group(1),
                                cp=sys.version, node=lock["node"]["version"],
                                packages={p["name"]: p["version"] for p in lock["packages"]})
            self.log("begin", version=self.version, command="Start-Atelier.cmd --no-browser --json",
                     scratch=ROOT.name, cwd=Path.cwd().name, standalone=True,
                     freeC=shutil.disk_usage("C:\\").free, freeD=shutil.disk_usage("D:\\").free)
            self.startup()
            self.denied()
            self.old_files()
            self.jury()
            self.dependencies()
            self.interrupt()
            self.drain()
        except BaseException as exc:
            error = dict(kind=type(exc).__name__, lines=[t.lineno for t in traceback.extract_tb(exc.__traceback__)],
                         message=str(exc) if isinstance(exc, AssertionError) else None,
                         osError=getattr(exc, "winerror", None))
            self.log("fatal", problem=error)
            print("试验中断", error, flush=True)
        return self.finish(error)


def main():
    parser = argparse.ArgumentParser(description="仅在 D 盘新建的独立副本执行破坏性故障复测")
    parser.add_argument("--run", help="使用已有开发记录目录名。省略时创建全新独立记录")
    parser.add_argument("--copy", help=argparse.SUPPRESS)
    args = parser.parse_args()
    require(sys.platform == "win32" and sys.flags.isolated and sys.flags.dont_write_bytecode
            and sys.flags.utf8_mode and Path(sys.executable) == plain(PY), "需要本版本私有 Python -I -B -X utf8")
    run = args.run or dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ-atelier-v2-fault-") + secrets.token_hex(4)
    require(re.fullmatch("[0-9]{8}T[0-9]{6}Z-atelier-v2-[a-z0-9-]{1,48}", run), "本轮目录名称无效")
    require(Path(__file__).absolute() == plain(PRODUCT / "tests" / "probe_faults.py"), "需要独立复测脚本")
    if args.copy:
        return Probe(run, child_guard(run, args.copy)).execute()
    return prepare(run, new=args.run is None)


if __name__ == "__main__":
    raise SystemExit(main())
