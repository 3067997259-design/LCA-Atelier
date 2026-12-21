"""Windows acceptance for M0-04/05. Run with the packaged python.exe -I -B -X utf8.

No workspace or credentials are accepted as arguments. The default run creates
its own group under .local and runs. --group names an existing evidence group.
Each invocation copies the product to a fresh folder and starts an empty seat.
--verify runs/<group>/races/<trial> rechecks saved observations without a server
and tries eight in-memory counterexamples. Source evidence is never rewritten.
"""


# P07 keeps this historical source for comparison only.
if __name__ == "__main__":
    raise SystemExit("此历史注入器依赖自复制程序、运行库或旧端口。P07 已停用此入口，请按 TESTING.md 在新测试目录复核。")

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import ctypes
from datetime import datetime, timezone
from hashlib import file_digest, sha256
import importlib.util
from itertools import count
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import threading
import time


PRODUCT = Path(__file__).resolve().parents[1]
ROOT = PRODUCT.parent
RUNTIME = Path(".local/atelier-v2/runtime")
PYTHON = RUNTIME / "python/python.exe"
GROUP = r"\d{8}T\d{6}Z-atelier-v2-[A-Za-z0-9-]{3,40}"
TAG = r"\d{8}T\d{6}Z-[0-9a-f]{6}"
PORTS = (18753, 18754)
PUBLIC = "/v1/renders"
N = 20
clock = time.perf_counter_ns  # same clock across Python 3.13 processes on Windows


def require(value, reason):
    if not value:
        raise AssertionError(reason)


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def stamp():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def local(path):
    require(path.is_absolute() and re.fullmatch("[A-Za-z]:", path.drive) and ".." not in path.parts,
            "仅允许本地磁盘的绝对路径")
    for parent in (*reversed(path.parents), path):
        if os.path.lexists(parent):
            require(not parent.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                    "拒绝重解析点")
    return path


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True,
                      allow_nan=False).encode("utf-8")


def digest(data):
    return sha256(data).hexdigest()


def clean(raw):
    # Fail closed before persisting receipts. No auth headers, health proofs,
    # launch pages, local session grants, plan approvals or secrets are needed.
    require(not re.search(rb'(?i)bearer |"(?:token|owner_proof|proof|ticket|authorization|approval)"\s*:'
                          rb'|"[A-Za-z0-9_-]{43}"', raw), "回执出现不应留存的数据")
    return raw


def save(path, obj):
    with path.open("xb") as handle:
        handle.write(clean(json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")) + b"\n")


def tree(path):
    local(path)
    result = {}
    todo = [path]
    while todo:
        for entry in todo.pop().iterdir():
            require(not entry.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                    "副本源不允许链接或联接")
            if entry.is_dir():
                todo.append(entry)
            else:
                with entry.open("rb") as handle:
                    result[entry.relative_to(path).as_posix()] = file_digest(handle, "sha256").hexdigest()
    return result


def process_info(proc, expected):
    """Read back this child's actual path and start time from its Windows handle."""
    kernel = ctypes.WinDLL("kernel32")
    handle = ctypes.c_void_p(int(proc._handle))
    buf = ctypes.create_unicode_buffer(32768)
    n = ctypes.c_ulong(len(buf))
    times = [ctypes.c_ulonglong() for _ in range(4)]
    require(kernel.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(n)) and
            Path(buf.value).resolve() == expected.resolve() and kernel.GetProcessId(handle) == proc.pid
            and kernel.GetProcessTimes(handle, *(ctypes.byref(v) for v in times)), "子进程来源不符")
    return dict(pid=proc.pid, image=expected.name, created_filetime=times[0].value)


def watch(port):
    """Instrument only the copied service process. No server or runner source edits."""
    tag = PRODUCT.name.removeprefix("v2-")
    require(re.fullmatch(TAG, tag) and ROOT.name == "races" and ROOT.parent.parent.name == ".local"
            and re.fullmatch(GROUP, ROOT.parent.name) and Path(sys.executable).resolve() == ROOT / PYTHON,
            "观察入口只在独立产品副本中运行")
    work = local(ROOT / ("work-" + tag))
    home = local(work / "seat")
    require(work.is_dir() and not home.exists() and str(home) == os.environ.get("ATELIER_V2_HOME")
            and str(port) == os.environ.get("ATELIER_V2_PORT"), "拒绝已有工作区或错误端口")
    node = ROOT / RUNTIME / "nodetool/node.exe"
    ids = count(1)
    thread = threading.local()
    lock = threading.Lock()
    log = (work / "wire.jsonl").open("xb")

    def note(event, **values):
        with lock:
            row = dict(event=event, at=clock(), utc=utc(), tid=threading.get_native_id(), **values)
            log.write(clean(encoded(row)) + b"\n")
            log.flush()

    def audit(event, args):
        if event == "socket.bind":
            require(args[1] == ("127.0.0.1", port), "禁止备用监听地址")
            note("bind", address=args[1])
        elif event == "atelier.dispatch":
            thread.binding = dict(run=args[0], job=args[1])
            note("dispatch", **thread.binding)
        elif event == "subprocess.Popen":
            require(str(node) in args[1] and Path(args[2]) == node.parent, "未预期的子进程")
            thread.index = next(ids)
            note("Popen", index=thread.index, **getattr(thread, "binding", {}))
            thread.binding = {}

    class Pipe:
        """Observe successful writes and actual reads. Forward each byte unchanged."""

        def __init__(self, pipe, index):
            self.pipe = pipe
            self.index = index

        def __getattr__(self, name):
            return getattr(self.pipe, name)

        def write(self, data):
            size = self.pipe.write(data)
            require(size == len(data), "向执行器写入不完整")
            note("stdin", index=self.index, message=json.loads(data))
            return size

        def readline(self, *args):
            data = self.pipe.readline(*args)
            message = json.loads(data)
            note("stdout", index=self.index, message=message)
            # Only the first armed paint call waits. Request has already run.
            if (message.get("event") == "call" and message["id"] == "paint"
                    and (work / "arm").exists() and not (work / "held").exists()):
                note("hold", index=self.index)
                (work / "held").touch(exist_ok=False)
                end = time.monotonic() + 70
                while not (work / "resume").exists():
                    require(time.monotonic() < end, "慢单控制超时")
                    time.sleep(.02)
                note("resume", index=self.index)
            return data

    class Observed(subprocess.Popen):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.index = thread.index
            self.recorded = False
            note("spawn", index=self.index, **process_info(self, node))
            self.stdin = Pipe(self.stdin, self.index)
            self.stdout = Pipe(self.stdout, self.index)

        def wait(self, *args, **kwargs):
            result = super().wait(*args, **kwargs)
            if not self.recorded:
                self.recorded = True
                note("exit", index=self.index, code=result)
            return result

    sys.addaudithook(audit)
    subprocess.Popen = Observed
    sys.path.insert(0, str(PRODUCT))
    import atelier
    require(atelier.ROOT == ROOT and atelier._prepare_home() == home, "未使用独立产品副本")
    try:
        return atelier.main(["_serve", secrets.token_hex(16)])
    finally:
        log.close()


def setup(group, tag):
    require(PRODUCT.name == "v2" and Path(sys.executable).resolve() == ROOT / PYTHON,
            "请在产品根目录使用随附解释器运行")
    require(re.fullmatch(GROUP, group) and re.fullmatch(TAG, tag), "验收组名无效")
    temp = local(ROOT / ".local" / group / "races")
    out = local(ROOT / "runs" / group / "races" / tag)
    require(shutil.disk_usage(ROOT).free > 4500 * 1024 ** 2, "请先确认工作盘剩余空间")
    product = temp / ("v2-" + tag)
    work = temp / ("work-" + tag)
    require(not any(p.exists() for p in (product, work, out)), "拒绝覆盖已有试验")
    runtime = tree(ROOT / RUNTIME)
    if not local(temp / RUNTIME).exists():
        shutil.copytree(ROOT / RUNTIME, temp / RUNTIME)
    require(tree(temp / RUNTIME) == runtime, "独立运行环境副本不一致")
    source = tree(PRODUCT)
    shutil.copytree(PRODUCT, product)
    require(tree(product) == source, "复制期间产品发生变化，请使用稳定的候选版")
    work.mkdir()
    out.mkdir(parents=True)
    save(out / "source.json", dict(files=source, runtime_files=len(runtime),
                                   runtime_inventory_sha256=digest(encoded(runtime))))
    return product, work, out


class Trial:
    def __init__(self, product, work, out, port):
        self.product, self.work, self.out, self.port = product, work, out, port
        self.home = work / "seat"
        self.exe = product.parent / PYTHON
        self.env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "COMSPEC", "PATHEXT",
                                               "SystemDrive", "PROCESSOR_ARCHITECTURE") if k in os.environ}
        self.env.update(ATELIER_V2_HOME=str(self.home), ATELIER_V2_PORT=str(port),
                        **{k: str(work) for k in ("TMP", "TEMP", "USERPROFILE", "HOME", "LOCALAPPDATA", "APPDATA")})
        spec = importlib.util.spec_from_file_location("caller", product / "render.py")
        self.caller = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.caller)
        self.commands, self.requests = {}, {}
        self.report = dict(started=utc(), port=port, commands=self.commands, http=self.requests)
        self.barrier = threading.Barrier(N, timeout=4)
        self.body = {"request": "山巅天文台，月光落在折起的星图上 " + secrets.token_hex(4),
                     "context": {"place": "sky", "encounter": 7}}
        self.other = {"request": "海边灯塔旁，一封装着潮声的信 " + secrets.token_hex(4),
                      "context": {"place": "coast", "encounter": 3}}
        self.keys = {k: "test-" + secrets.token_hex(12) for k in ("A", "slow", "B", "B2", "A2", "race")}
        self.report.update(body=self.body, parallel_body=self.other, keys=self.keys)

    def command(self, label, *args, body=None, render=False, rejected=False):
        cmd = ["Render.cmd" if render else "atelier.cmd", *args, "--json"]
        sent = clock()
        proc = subprocess.run([str(self.product / cmd[0]), *cmd[1:]], env=self.env, cwd=self.work,
                              input=None if body is None else encoded(body), capture_output=True,
                              timeout=165, creationflags=subprocess.CREATE_NO_WINDOW)
        done = clock()
        require(not proc.stderr and len(proc.stdout.splitlines()) == 1, label + " 未返回一行 JSON")
        reply = json.loads(clean(proc.stdout))
        if "path" in reply:
            png = local(self.work / (label + ".png"))
            require(Path(reply["path"]) == png and digest(png.read_bytes()) == reply["sha256"], "原件回读失败")
            shutil.copyfile(png, self.out / png.name)
            reply["path"] = png.name
        entry = dict(sent=sent, done=done, cmd=cmd, exit=proc.returncode, reply=reply)
        if body is not None:
            entry["input"] = body
        self.commands[label] = entry
        require(reply["ok"] is not rejected and bool(proc.returncode) == rejected, label + " 命令结果不符")
        return reply

    def render(self, label, source=None, *, by_id=None):
        require(self.caller.render_identity(self.home) == (self.port, self.token), "调用身份或端口已变化")
        source = source or label
        if by_id:
            return self.command(label, "--id", by_id, "--out", label + ".png", render=True)
        body = self.other if source == "race" else self.body
        return self.command(label, "--body-stdin", "--key", self.keys[source], "--out", label + ".png",
                            render=True, body=body)

    def http(self, label, path=PUBLIC, *, key=None, body=None, race=False):
        """Public caller only. On race requests send all prefixes before any final byte."""
        deadline = time.monotonic() + 25
        conn = self.caller.authenticated_connection(self.port, self.token, deadline)
        record = dict(path=path, local_port=conn.sock.getsockname()[1], sent=clock())
        try:
            headers = {"Authorization": b"Bearer " + self.token, "Connection": "close"}
            if body is None:
                conn.request("GET", path, headers=headers)
            else:
                data = encoded(body)
                headers.update({"Content-Type": "application/json", "Idempotency-Key": key})
                record.update(input=body, key=key, input_sha256=digest(data))
                if race:
                    conn.putrequest("POST", path)
                    for k, v in headers.items():
                        conn.putheader(k, v)
                    conn.putheader("Content-Length", str(len(data)))
                    conn.endheaders(data[:-1])
                    record["prefix_sent"] = clock()
                    self.barrier.wait()
                    record["last_byte"] = clock()
                    conn.send(data[-1:])
                else:
                    conn.request("POST", path, data, headers)
            status, mime, raw = self.caller.read_response(conn, deadline, image=path.endswith("/image"))
            record.update(done=clock(), http=status, mime=mime, bytes=len(raw), sha256=digest(raw))
        finally:
            conn.close()
        if mime == "image/png":
            with (self.out / (label + ".png")).open("xb") as handle:
                handle.write(raw)
            record["file"] = label + ".png"
        else:
            require(mime == "application/json", "响应类型异常")
            record["reply"] = self.caller.json_object(clean(raw))
        self.requests[label] = record
        return record

    def transition(self):
        self.command("initial", "release", "list")
        a = self.render("A")
        (self.work / "arm").touch(exist_ok=False)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self.render, "slow")
            try:
                end = time.monotonic() + 25
                while not (self.work / "held").exists():
                    require(not future.done() and time.monotonic() < end, "未能暂停在绘制请求")
                    time.sleep(.02)
                pending = self.http("pending", key=self.keys["slow"], body=self.body)
                require(pending["http"] == 200 and pending["reply"]["state"] == "running", "慢单未保持在途")
                path = pending["reply"]["status_url"]
                self.command("inflight", "run", "show", pending["reply"]["id"])
                self.http("unready", path + "/image")
                self.command("edit", "node", "set", "sample", "frame", "color=ink", "--expect", "1")
                self.command("publish", "release", "publish", "sample", "--expect", "2", "--epoch", "1")
                self.render("B")
                self.render("A-on-B", "A")
                self.http("changed", key=self.keys["A"], body={**self.body, "request": "换了正文"})
                self.http("pending-again", path)
                self.http("pending-key", key=self.keys["slow"], body=self.body)
            finally:
                (self.work / "resume").touch()
            future.result()
        self.http("A-original", PUBLIC + "/" + a["id"] + "/image")
        # This candidate passes graph validation but its trial can never deliver.
        self.command("raise-threshold", "node", "set", "jury", "select", "threshold=100", "--expect", "1")
        err = self.command("bad-publish", "release", "publish", "jury", "--expect", "2", "--epoch", "2",
                           rejected=True)
        require(err.get("code") == "probe" and err.get("status") == 409, "应在真实发布校验中拒绝")
        self.command("after-error", "release", "list")
        self.render("B2")

    def parallel(self):
        def submit(i):
            return self.http(f"race-{i:02d}", key=self.keys["race"], body=self.other, race=True)

        with ThreadPoolExecutor(max_workers=N) as pool:
            replies = list(pool.map(submit, range(N)))
        accepted = [r["reply"] for r in replies if r["http"] == 202]
        require(len(accepted) == 1, "并发受理次数异常")
        job = accepted[0]
        end = time.monotonic() + 75
        for i in count():
            require(time.monotonic() < end, "并发单未及时完成")
            job = self.http(f"poll-{i:03d}", job["status_url"])["reply"]
            if job["state"] not in ("queued", "running"):
                break
            time.sleep(.15)
        require(job["state"] == "delivered", "并发单没有交付原件")
        image = self.http("race", job["image_url"])
        self.caller.verify_png(job, (self.out / image["file"]).read_bytes())
        self.command("rollback", "release", "rollback", "V1", "--epoch", "2")
        self.render("A2")
        self.render("race-after", "race")
        self.render("race-by-id", by_id=job["id"])
        self.http("race-context", key=self.keys["race"], body={**self.other, "context": {}})
        self.render("B-on-A", "B")
        self.command("final", "release", "list")
        rows = self.command("history", "run", "list")
        require(rows["total"] == len(rows["runs"]) <= 40, "历史单数异常")
        for row in rows["runs"]:
            self.command("job-" + row["id"], "run", "show", row["id"])

    def run(self):
        descriptor = self.home / "instance.json"
        proc = subprocess.Popen([str(self.exe), "-I", "-B", "-X", "utf8",
                                 str(self.product / "tests/probe_races.py"), "--watch", "--port", str(self.port)],
                                cwd=self.product, env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            self.report["service"] = process_info(proc, self.exe)
            end = time.monotonic() + 80
            while not descriptor.is_file():
                require(proc.poll() is None and time.monotonic() < end, "服务未能启动，请核对端口和副本")
                time.sleep(.05)
            info = json.loads(descriptor.read_bytes())
            require(info["pid"] == proc.pid and info["port"] == self.port, "进程与端口不匹配")
            self.report["service"]["started"] = info["started"]
            self.token = self.caller.render_identity(self.home)[1]
            self.transition()
            self.parallel()
            self.report["same_identity"] = self.caller.render_identity(self.home) == (self.port, self.token)
        finally:
            (self.work / "resume").touch()
            try:
                if proc.poll() is None and descriptor.is_file():
                    require(json.loads(descriptor.read_bytes())["pid"] == proc.pid, "拒绝停止非本次实例")
                    self.command("stop", "stop")
                proc.wait(timeout=30)
            finally:
                if proc.poll() is None:
                    proc.terminate()  # Only through our private process handle.
                    proc.wait(timeout=10)
                self.report.update(ended=utc(), service_exit=proc.returncode, descriptor_gone=not descriptor.exists())
                save(self.out / "receipts.json", self.report)
                if (self.work / "wire.jsonl").is_file():
                    shutil.copyfile(self.work / "wire.jsonl", self.out / "wire.jsonl")


def review_wire(rows, jobs):
    """Count Windows child processes, then join each wire job to its API history."""
    require(all(a["at"] <= b["at"] for a, b in zip(rows, rows[1:])), "观察时钟顺序异常")
    require(all(("index" in r) == (r["event"] not in ("bind", "dispatch")) for r in rows),
            "存在未归属的子进程事件")
    dispatches = [r for r in rows if r["event"] == "dispatch"]
    require(Counter(r["run"] for r in dispatches) == Counter(jobs.keys()), "派发与运行记录不一致")
    events = {}
    for row in rows:
        if "index" in row:
            events.setdefault(row["index"], []).append(row)
    seen = set()
    children = []
    for index, events_for_process in events.items():
        proc, started, submitted, loaded = events_for_process[:4]
        done, exited = events_for_process[-2:]
        require([e["event"] for e in (proc, started, submitted, loaded, done, exited)]
                == ["Popen", "spawn", "stdin", "stdout", "stdout", "exit"] and not exited["code"]
                and started["image"] == "node.exe" and len({e["tid"] for e in events_for_process}) == 1,
                "Node 进程、协议或退出状态不完整")
        require(sum(e["event"] == "Popen" for e in events_for_process) == 1 and
                sum(e["event"] == "spawn" for e in events_for_process) == 1, "子进程计数重复")
        first, end = submitted["message"], done["message"]
        graph = first["graph"]
        graph_hash = digest(encoded(graph))
        require(loaded["message"] == {"event": "loaded", "graph": graph} and end["event"] == "done",
                "运行端读回与提交图不一致")
        summary = dict(index=index, pid=started["pid"], created_filetime=started["created_filetime"],
                       mode=first["mode"], graph=graph_hash, start=started["at"], end=exited["at"])
        children.append(summary)
        if first["mode"] == "verify":
            require(len(events_for_process) == 6 and "run" not in proc and end["status"] == "verified",
                    "验图进程错误地执行了节点")
            continue
        rid = proc["run"]
        job = jobs[rid]
        dispatch = next(e for e in dispatches if e["run"] == rid)
        require(first["mode"] == "run" and rid not in seen and
                rid == job["id"] and dispatch["tid"] == proc["tid"] and dispatch["at"] < proc["at"] and
                dispatch["job"] == proc["job"] == first["job_id"] == job["job"] == job["receipt"]["job"]
                and first["workflow_id"] == job["flow"] and graph == job["graph"] and
                graph_hash == job["hash"] == job["receipt"]["graph"], "真实作业、图与历史记录未一一对应")
        seen.add(rid)
        outputs = [n["id"] for n in graph["nodes"] if n["type"] == "atelier.local.Output"]
        require(outputs == [job["exit"]] == [job["receipt"]["exit"]] and len(end["result"]) == 1,
                "无法确认唯一指定出口")
        steps = [r for r in events_for_process[4:-2] if r["event"] not in ("hold", "resume")]
        require(len(steps) == 2 * len(job["trace"]) == 2 * len(graph["nodes"]), "真实节点数量不符")
        handles = {}
        for left, right, step in zip(steps[::2], steps[1::2], job["trace"]):
            call, reply = left["message"], right["message"]
            require(left["event"] == "stdout" and right["event"] == "stdin"
                    and call["event"] == "call" and call["type"] == step["type"]
                    and step["id"] == call["id"] == reply["id"] and call["id"] not in handles,
                    "节点回执身份或次序不符")
            expected = {edge["targetHandle"]: handles[edge["source"]][edge["sourceHandle"]]
                        for edge in graph["edges"] if edge["target"] == step["id"]}
            require(call["inputs"] == expected and set(reply["outputs"]) == set(step["outputs"]),
                    "端口与实际句柄流不一致")
            handles[step["id"]] = reply["outputs"]
        exit_id = outputs[0]
        require(end["status"] == "completed" and end["events"] == job["receipt"]["events"] and
                end["result"] == {exit_id: [handles[exit_id]["png"]]}
                and digest(encoded(job["trace"])) == job["receipt"]["traceHash"], "交付或轨迹摘要不符")
        if job["state"] == "delivered":
            image = next(s for s in job["trace"] if s["id"] == exit_id)["outputs"]["png"]
            require(image["sha256"] == job["sha256"] and image["run"] == rid and image["job"] == job["job"],
                    "实际出口的原件或身份不符")
        summary.update(run=rid, job=job["job"], flow=job["flow"], purpose=job["mode"], release=job["release"],
                       state=job["state"], exit=exit_id, calls=list(handles))
    require(seen == set(jobs) and len({(p["pid"], p["created_filetime"]) for p in children}) == len(children),
            "存在遗漏或重复的原生进程")
    return children


def pixels(out, replies, images):
    from PIL import Image, ImageChops

    facts = {}
    for name, receipt in {**replies, **images}.items():
        path = local(out / (name + ".png"))
        require(receipt["sha256"] == digest(path.read_bytes()), name + " 文件摘要不符")
        with Image.open(path) as image:
            require(image.format == "PNG" and image.mode == "RGB" and image.size == (1248, 816), "原图规格不符")
            w, h = image.size
            inner = image.crop((24, 24, w - 24, h - 24))
            color = "#%02X%02X%02X" % image.getpixel((0, 0))
            edge = Image.new("RGB", image.size, color)
            edge.paste(inner, (24, 24))
            require(edge.tobytes() == image.tobytes(), "边缘不符合 24 像素纯色装裱")
            facts[name] = dict(sha256=receipt["sha256"], width=w, height=h, frame=color,
                               rgb=digest(image.tobytes()), interior_rgb=digest(inner.tobytes()))
    for names, color in [(("A", "slow", "A-on-B", "A-original", "A2"), "#F6EBD6"),
                         (("B", "B2", "B-on-A"), "#192337"),
                         (("race", "race-after", "race-by-id"), "#192337")]:
        require(len({facts[k]["sha256"] for k in names}) == 1 and facts[names[0]]["frame"] == color,
                "同组原件、复领或外框颜色不一致")
    require(facts["A"]["interior_rgb"] == facts["B"]["interior_rgb"] != facts["race"]["interior_rgb"],
            "装裱改动应保留全部内部像素，不同题面应改变内图")
    with Image.open(out / "A.png") as a, Image.open(out / "B.png") as b:
        red, green, blue = ImageChops.difference(a, b).split()
        different = sum(ImageChops.lighter(red, ImageChops.lighter(green, blue)).histogram()[1:])
    require(different == 1248 * 816 - 1200 * 768, "变化范围与外框面积不符")
    return dict(changed_pixels=different, unchanged_interior_pixels=1200 * 768, files=facts)


def observations(out):
    local(out)
    require(re.fullmatch(TAG, out.name) and out.parent.name == "races" and re.fullmatch(GROUP, out.parents[1].name)
            and out.parents[2] == ROOT / "runs", "只复核独立验收目录")
    data = json.loads(clean(local(out / "receipts.json").read_bytes()))
    rows = [json.loads(clean(line)) for line in local(out / "wire.jsonl").read_bytes().splitlines()]
    return data, rows


def review(out, data, rows):
    commands, http = data["commands"], data["http"]
    replies = {key: cmd["reply"] for key, cmd in commands.items()}
    for response in http.values():
        if "reply" in response:
            raw = encoded(response["reply"])
            require(response["mime"] == "application/json" and len(raw) == response["bytes"]
                    and digest(raw) == response["sha256"], "HTTP 回执与实际响应摘要不符")
    require(len(set(data["keys"].values())) == 6 and
            all(bool(cmd["exit"]) == (name == "bad-publish") for name, cmd in commands.items()),
            "新键未分离或命令退出码异常")
    require(data["same_identity"] and data["port"] in PORTS and
            [r["address"] for r in rows if r["event"] == "bind"] == [["127.0.0.1", data["port"]]]
            and not data["service_exit"] and data["descriptor_gone"] and
            replies["stop"]["pid"] == data["service"]["pid"], "调用身份、监听或清退不符")
    for label, version, epoch in (("initial", "V1", 1), ("publish", "V2", 2), ("after-error", "V2", 2),
                                  ("rollback", "V1", 3), ("final", "V1", 3)):
        require((replies[label]["active"], replies[label]["epoch"]) == (version, epoch), "发布指向异常")
    releases = {r["id"]: r for r in replies["final"]["releases"]}
    require(set(releases) == {"V1", "V2"} and replies["after-error"]["releases"] == replies["final"]["releases"],
            "错误发布产生多余版本或改写已有版本")
    jobs = {r["id"]: replies["job-" + r["id"]] for r in replies["history"]["runs"]}
    require(len(jobs) == replies["history"]["total"] == 9 and len({r["job"] for r in jobs.values()}) == len(jobs),
            "历史记录不完整或有未预期的新单")
    children = review_wire(rows, jobs)
    executions = [p for p in children if p["mode"] == "run"]
    require(Counter(p["purpose"] for p in executions) == {"check": 3, "api": 6}, "发布与调用工作流数量不符")
    bad = replies["bad-publish"]
    require((bad["status"], bad["code"]) == (409, "probe") and jobs[bad["run"]]["state"] == "rejected"
            and not jobs[bad["run"]]["ready"] and jobs[bad["run"]]["mode"] == "check", "未真实拒绝错误发布")
    require({r["probe"] for r in releases.values()} | {bad["run"]} ==
            {rid for rid, job in jobs.items() if job["mode"] == "check"}, "发布校验作业数不符")
    require(all(jobs[r["probe"]]["hash"] == r["hash"] and jobs[r["probe"]]["state"] == "delivered"
                for r in releases.values()), "发布记录未绑定成功校验作业")
    trial_graph = deepcopy(jobs[releases["V1"]["probe"]]["graph"])
    next(n for n in trial_graph["nodes"] if n["id"] == "frame")["data"]["color"] = "ink"
    require(trial_graph == jobs[releases["V2"]["probe"]]["graph"], "两版之间存在装裱颜色以外的改动")
    decision = next(s for s in jobs[bad["run"]]["trace"] if s["id"] == "select")["detail"]["decision"]
    require(decision["threshold"] == 100 and decision["winner"] is None, "错误发布缺少全拒证据")
    ports = []
    cohort = [http[f"race-{i:02d}"] for i in range(N)]
    for row in cohort:
        ports.append(row["local_port"])
        require(row["path"] == PUBLIC and row["key"] == data["keys"]["race"] and row["input"] == data["parallel_body"]
                and row["input_sha256"] == digest(encoded(row["input"])) and row["reply"]["release"] == "V2"
                and row["sent"] < row["prefix_sent"] <= row["last_byte"] < row["done"], "并发请求不一致")
    overlap = min(r["last_byte"] for r in cohort) - max(r["prefix_sent"] for r in cohort)
    statuses = Counter(r["http"] for r in cohort)
    require(len(set(ports)) == N and overlap >= 0 and statuses == {202: 1, 200: N-1}
            and len({r["reply"]["id"] for r in cohort}) == 1,
            "20 路没有真实重叠，或同键没有唯一受理")
    race_id = cohort[0]["reply"]["id"]
    ids = {name: replies[name]["id"] for name in ("A", "slow", "B", "B2", "A2")}
    ids["race"] = race_id
    require(len(set(ids.values())) == 6 and set(ids.values()) == {i for i in jobs if jobs[i]["mode"] == "api"},
            "外部运行数量不符")
    for name, rid in ids.items():
        job = jobs[rid]
        version = "V1" if name in ("A", "slow", "A2") else "V2"
        body = data["parallel_body"] if name == "race" else data["body"]
        if name != "race":
            require(commands[name]["cmd"] == ["Render.cmd", "--body-stdin", "--key", data["keys"][name],
                                               "--out", name + ".png", "--json"]
                    and commands[name]["input"] == body and replies[name]["http"] == 202
                    and replies[name]["release"] == version and replies[name]["sha256"] == job["sha256"],
                    "版本切换改变了客户、输入、版本或原图")
        trace = job["trace"]
        require(job["state"] == "delivered" and job["release"] == version and job["hash"] == releases[version]["hash"]
                and job["counts"]["draws"] == 1 and job["request"] == body["request"] and job["context"] == body["context"]
                and [s["id"] for s in trace] == ["start", "paint", "frame", "out"]
                and trace[0]["outputs"]["text"]["text"] == trace[1]["inputs"]["text"]["text"] == body["request"]
                and trace[2]["data"] == {"width": 24, "color": "paper" if version == "V1" else "ink"},
                "实际运行图、绘制步骤、输入或输出与预期不符")
    require(http["race"]["path"] == PUBLIC + "/" + race_id + "/image"
            and http["race"]["sha256"] == jobs[race_id]["sha256"] and http["race"]["http"] == 200,
            "并发单交付不一致")
    for name, original in [("A-on-B", "A"), ("B-on-A", "B"), ("race-after", "race"), ("race-by-id", "race")]:
        require(replies[name]["http"] == 200 and replies[name]["id"] == ids[original]
                and replies[name]["release"] == jobs[ids[original]]["release"]
                and replies[name]["sha256"] == jobs[ids[original]]["sha256"], "跨版复领指向错误原件")
        if name != "race-by-id":
            require(commands[name]["cmd"][3] == data["keys"][original] and
                    commands[name]["input"] == (data["parallel_body"] if original == "race" else data["body"]),
                    "复领没有使用旧键原文")
        else:
            require(commands[name]["cmd"][1:3] == ["--id", race_id], "未按旧单 ID 领取")
    for name, key, original in (("changed", "A", data["body"]), ("race-context", "race", data["parallel_body"])):
        require(http[name]["http"] == 409 and http[name]["reply"]["code"] == "key_conflict"
                and http[name]["key"] == data["keys"][key] and http[name]["input"] != original, "旧键异体未拒绝")
    require(http["unready"]["http"] == 409 and http["unready"]["reply"]["code"] == "not_ready", "提前返回图片")
    for name in ("pending", "pending-again", "pending-key"):
        r = http[name]
        require(r["http"] == 200 and r["reply"]["state"] == "running" and r["reply"]["id"] == ids["slow"]
                and r["reply"]["release"] == "V1", "旧慢单未保持运行状态")
    held = replies["inflight"]
    require(held["id"] == ids["slow"] and held["job"] == jobs[ids["slow"]]["job"] and
            [s["id"] for s in held["trace"]] == ["start"], "暂停点前必须完成真实入口节点")
    slow = next(p for p in executions if p["run"] == ids["slow"])
    pauses = [r for r in rows if r["event"] in ("hold", "resume")]
    require([(r["event"], r["index"]) for r in pauses] == [("hold", slow["index"]), ("resume", slow["index"])],
            "慢单控制误伤其他作业")
    stream = [r for r in rows if r.get("index") == slow["index"]]
    gate = stream.index(pauses[0])
    require(stream[gate-1]["message"]["id"] == stream[gate+2]["message"]["id"] == "paint"
            and stream[gate+1] == pauses[1], "慢单没有在真实绘制请求与回执之间暂停")
    start, finish = (p["at"] for p in pauses)
    require(commands["slow"]["sent"] < slow["start"] < start < commands["edit"]["sent"]
            < commands["publish"]["done"] < commands["B"]["sent"] < commands["B"]["done"]
            < commands["A-on-B"]["sent"] < commands["A-on-B"]["done"] < http["changed"]["done"]
            < http["pending-again"]["done"] < http["pending-key"]["done"] < finish < slow["end"] < commands["slow"]["done"]
            < commands["bad-publish"]["done"] < commands["B2"]["sent"] < min(r["sent"] for r in cohort)
            < http["race"]["done"] < commands["rollback"]["sent"] < commands["rollback"]["done"]
            < commands["A2"]["sent"] < commands["A2"]["done"] < commands["race-after"]["sent"]
            < commands["race-by-id"]["sent"] < http["race-context"]["sent"] < commands["B-on-A"]["sent"],
            "慢单先后顺序或跨版时间不符")
    receipt_jobs = [p for p in children if min(r["sent"] for r in cohort) <= p["start"] <= http["race"]["done"]]
    require(len(receipt_jobs) == 1 and receipt_jobs[0]["run"] == race_id, "并发窗口出现多余进程")
    reclaims = [commands[k] for k in ("A-on-B", "race-after", "race-by-id", "B-on-A")]
    reclaims += [http[k] for k in ("changed", "A-original", "pending-key", "race-context")]
    extra = [p for p in children if p["start"] >= commands["A2"]["done"] or
             any(e["sent"] <= p["start"] <= e["done"] for e in reclaims)]
    require(not extra, "旧单复领期间运行了新进程")
    image_rows = {k: r for k, r in replies.items() if "path" in r}
    require(set(image_rows) == {"A", "A-on-B", "A2", "B", "B2", "B-on-A", "slow", "race-after", "race-by-id"},
            "原图清单不完整")
    return dict(ok=True, url=f"http://127.0.0.1:{data['port']}{PUBLIC}", ids=ids, children=children,
                workflow_starts=len(executions), verification_processes=len(children) - len(executions),
                slow_hold_ms=(finish - start) / 1e6, parallel=dict(connections=len(set(ports)),
                    all_partial_requests_in_flight_ms=overlap / 1e6,
                    accepted=statuses[202], repeated=statuses[200], actual_starts=len(receipt_jobs),
                    job=jobs[race_id]["job"], pid=receipt_jobs[0]["pid"], fresh_starts_after_reclaim=len(extra)),
                pixels=pixels(out, image_rows, {k: http[k] for k in ("A-original", "race")}))


def counterexamples(out, result):
    """Exercise semantic checks even when individual transport digests still match."""
    rejected = {}
    index = next(p["index"] for p in result["children"] if p.get("run") == result["ids"]["race"])
    for name in ("double-start", "other-job", "wrong-graph", "other-exit", "two-accepted",
                 "no-concurrency", "early-delivery", "other-original"):
        data, rows = observations(out)
        seq = [r for r in rows if r.get("index") == index]
        cohort = [data["http"][f"race-{i:02d}"] for i in range(N)]
        if name == "double-start":
            for r in deepcopy(seq):
                r.update(index=999, at=rows[-1]["at"] + 1)
                rows.append(r)
        elif name == "other-job":
            seq[2]["message"]["job_id"] = result["ids"]["slow"]
        elif name == "wrong-graph":
            seq[3]["message"]["graph"]["nodes"].pop()
        elif name == "other-exit":
            seq[-2]["message"]["result"] = {"other": ["wrong"]}
        elif name == "two-accepted":
            next(r for r in cohort if r["http"] == 200)["http"] = 202
        elif name == "no-concurrency":
            last = max(cohort, key=lambda r: r["last_byte"])
            last["prefix_sent"] = last["last_byte"]
        elif name == "early-delivery":
            old = data["http"]["pending-again"]
            old["reply"]["state"] = "delivered"
            raw = encoded(old["reply"])
            old.update(bytes=len(raw), sha256=digest(raw))
        else:
            data["commands"]["A-on-B"]["reply"]["sha256"] = result["pixels"]["files"]["B"]["sha256"]
        try:
            review(out, data, rows)
        except AssertionError as exc:
            rejected[name] = str(exc)
        else:
            raise AssertionError(name + " 反例未检出")
    return rejected


def main():
    parser = argparse.ArgumentParser(description="在新副本中验收慢单换版与 20 路同键并发")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--watch", action="store_true", help=argparse.SUPPRESS)
    modes.add_argument("--verify", type=Path, help="只复核指定的验收记录")
    modes.add_argument("--group", help="已有验收组。默认以当前 UTC 创建独立组")
    parser.add_argument("--port", choices=PORTS, type=int, default=PORTS[0])
    args = parser.parse_args()
    if args.watch:
        return watch(args.port)
    if args.verify:
        out = args.verify.absolute()
        result = review(out, *observations(out))
        require(json.loads(local(out / "summary.json").read_bytes()) == result, "离线复核与交付记录不一致")
        print(json.dumps({"counterexamples": counterexamples(out, result)}, ensure_ascii=False))
    else:
        group = args.group or stamp() + "-atelier-v2-races-" + secrets.token_hex(2)
        product, work, out = setup(group, stamp() + "-" + secrets.token_hex(3))
        print("独立验收目录", out, flush=True)
        Trial(product, work, out, args.port).run()
        result = review(out, *observations(out))
        save(out / "summary.json", result)
    print(json.dumps({"ok": True, "out": str(out), "slow_hold_ms": result["slow_hold_ms"], **result["parallel"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
