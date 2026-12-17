"""Isolated NodeTool WorkflowRunner integration for typed, local, one-shot actors.

The JS runner alone chooses actor order. Python checks its graph and the actual
edge values, then executes an already authorized local callback on this thread.
Request bodies, pixels and credentials are not sent through this pipe.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import threading
import time
from typing import Callable

_V2 = Path(__file__).resolve().parents[1]
SOURCE = _V2 / "runtime" / "nt"
RUNTIME = _V2.parent / ".local" / "atelier-v2" / "runtime" / "nodetool"
LOCK_SHA256 = "33208fd65401feb26fa0dfc2b85b72e6cc0927d8d539f8eeaa6eb9b8f9d1a1be"
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}")
_TYPE = re.compile(r"atelier\.local\.[A-Za-z][A-Za-z0-9_]{0,63}")
_RESERVED = {"constructor", "prototype", "hasOwnProperty", "valueOf", "toString",
             "isPrototypeOf", "propertyIsEnumerable", "toLocaleString"}
_UNSAFE_FIELD = re.compile(r"^(?:endpoint|uri|url|path|script|command|secret|api_?key|password)$", re.I)
_LOCATION = re.compile(
    r"[a-z][a-z0-9+.-]*://|file:|data:|javascript:|[a-z]:[/\\]|\\\\|(?:^|[\s/\\])\.\.(?:[/\\]|$)"
    r"|^[/\\]|\s(?:\\|/(?!\s))", re.I)
_MAX_LINE = 2 ** 20
Callback = Callable[[str, dict[str, str]], dict[str, str]]


class BridgeError(RuntimeError):
    """The pinned runtime is unavailable or its wire contract was violated."""


def _require(ok, message: str) -> None:
    if not ok:
        raise BridgeError(message)


def read_lock() -> dict:
    """Shared with the explicit recovery tool. No network access at startup."""
    try:
        raw = (SOURCE / "lock.json").read_bytes()
        _require(hashlib.sha256(raw).hexdigest() == LOCK_SHA256, "NodeTool 依赖锁已变化，请恢复配套版本。")
        return json.loads(raw)
    except OSError as exc:
        raise BridgeError("找不到 NodeTool 依赖锁，请恢复 v2/runtime/nt。") from exc


def _tree(root: Path) -> tuple[int, int, str]:
    """Hash every regular file by exact relative path and SHA-256, reject links."""
    records = []
    total = 0
    pending = [root]
    while pending:
        parent = pending.pop()
        with os.scandir(parent) as entries:
            for item in entries:
                _require(not item.is_symlink() and not item.is_junction(), "执行环境不允许链接或目录联接。")
                if item.is_dir(follow_symlinks=False):
                    pending.append(item.path)
                    continue
                _require(item.is_file(follow_symlinks=False), "执行环境含有异常文件。")
                name = os.path.relpath(item.path, root).replace("\\", "/").encode()
                with open(item.path, "rb") as stream:
                    data = hashlib.file_digest(stream, "sha256").digest()
                total += item.stat(follow_symlinks=False).st_size
                records.append((name, data))
    digest = hashlib.sha256()
    for name, value in sorted(records):
        digest.update(name + b"\0" + value)
    return len(records), total, digest.hexdigest()


def verify_runtime() -> str:
    """Verify executable, selected npm contents and adapter. Return the release lock."""
    lock = read_lock()
    try:
        for folder in (RUNTIME, *RUNTIME.parents[:3], SOURCE, SOURCE.parent):
            _require(not folder.is_symlink() and not folder.is_junction(), "执行环境不允许链接或目录联接。")
        for name, expected in lock["adapter"].items():
            path = SOURCE / name
            _require(not path.is_symlink() and hashlib.sha256(path.read_bytes()).hexdigest() == expected,
                     f"NodeTool 适配文件 {name} 与锁定版本不符。")
        _require(_tree(RUNTIME) == (lock["files"], lock["size_bytes"], lock["tree_sha256"]),
                 "NodeTool 执行环境与锁定版本不符，请参阅 v2/NODETOOL.md 恢复。")
        return LOCK_SHA256
    except OSError as exc:
        raise BridgeError("NodeTool 文件缺失或不可读，请参阅 v2/NODETOOL.md 恢复。") from exc


def _wire(obj) -> bytes:
    try:
        raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                         allow_nan=False).encode("utf-8")
    except (ValueError, TypeError, RecursionError) as exc:
        raise BridgeError("图或句柄包含无效数据。") from exc
    _require(len(raw) <= _MAX_LINE, "工作流或句柄过大。")
    return raw


def _name(value) -> bool:
    return isinstance(value, str) and _NAME.fullmatch(value) is not None and value not in _RESERVED


def safe_parameter_text(value) -> bool:
    """Use one transport rule at authoring and execution. A spaced ' / ' is punctuation."""
    return isinstance(value, str) and '\0' not in value and not _LOCATION.search(value)


def _has_fields(value, *names) -> bool:
    return isinstance(value, dict) and value.keys() == set(names)


def node_ports(types, kind, node):
    declaration = types[kind]
    return declaration.get("instances", {}).get(node, declaration)


def _check_graph(graph: dict, types: dict):
    # Domain-level parameter and port-type checks belong to the authoring layer.
    # The transport has a narrower purpose: no extra execution flags, hidden
    # inputs, alternate handlers, external addresses, or ambiguous handle routes.
    _require(_has_fields(graph, "nodes", "edges") and isinstance(types, dict), "图结构不完整。")
    nodes, edges = graph["nodes"], graph["edges"]
    _require(isinstance(nodes, list) and 1 <= len(nodes) <= 128
             and isinstance(edges, list) and len(edges) <= 512, "图大小不在支持范围内。")
    instances = set()
    for kind, ports in types.items():
        _require(isinstance(kind, str) and _TYPE.fullmatch(kind)
                 and (_has_fields(ports, "inputs", "outputs") or _has_fields(ports, "inputs", "outputs", "instances")),
                 "仅可运行已注册的本机节点。")
        extra = ports.get("instances", {})
        _require(isinstance(extra, dict) and len(extra) <= len(nodes) and all(map(_name, extra)),
                 "节点实例端口无效。")
        for nid, local in extra.items():
            _require(_has_fields(local, "inputs", "outputs"), "节点实例端口无效。")
            instances.add((kind, nid))
        for item in (ports, *extra.values()):
            for group in (item["inputs"], item["outputs"]):
                _require(isinstance(group, list) and len(group) <= 64 and all(map(_name, group))
                         and len(group) == len(set(group)), "端口声明不正确。")
    kinds, incoming, edge_ids = {}, {}, set()
    for node in nodes:
        _require(_has_fields(node, "id", "type", "data", "ui_properties"), "节点存在未批准字段。")
        nid, kind, data, ui = node["id"], node["type"], node["data"], node["ui_properties"]
        _require(_name(nid) and nid not in kinds and isinstance(kind, str) and kind in types,
                 "节点标识无效或类型未批准。")
        _require(_has_fields(ui, "position") and _has_fields(ui["position"], "x", "y")
                 and all(type(v) is int and abs(v) <= 2 ** 31 for v in ui["position"].values()),
                 f"节点 {nid} 的布局无效，或包含未批准的运行开关。")
        _require(isinstance(data, dict), f"节点 {nid} 的参数无效。")
        for key, val in data.items():
            _require(_name(key) and key not in node_ports(types, kind, nid)["inputs"] and not _UNSAFE_FIELD.match(key)
                     and (type(val) is bool or (type(val) is int and abs(val) < 2 ** 53)
                          or safe_parameter_text(val)),
                     f"节点 {nid} 含有无法安全传递的参数。")
        kinds[nid] = kind
        incoming[nid] = {}
        instances.discard((kind, nid))
    _require(not instances, "不能为图外节点声明端口。")
    for edge in edges:
        _require(_has_fields(edge, "id", "source", "sourceHandle", "target", "targetHandle", "edge_type")
                 and all(map(_name, edge.values())) and edge["edge_type"] == "data", "仅允许普通数据连线。")
        eid, src, dest = edge["id"], edge["source"], edge["target"]
        out, inp = edge["sourceHandle"], edge["targetHandle"]
        _require(eid not in edge_ids and src in kinds and dest in kinds and src != dest
                 and out in node_ports(types, kinds[src], src)["outputs"]
                 and inp in node_ports(types, kinds[dest], dest)["inputs"]
                 and inp not in incoming[dest], f"连线 {eid} 指向未知节点、重复输入或无效端口。")
        edge_ids.add(eid)
        incoming[dest][inp] = (src, out)
    return kinds, incoming


def _spawn():
    system = os.environ.get("SystemRoot", r"C:\Windows")
    env = {
        "SystemRoot": system, "WINDIR": system, "PATH": str(RUNTIME),
        "NODE_ENV": "production", "NODETOOL_LOG_LEVEL": "error",
        "OTEL_SDK_DISABLED": "true", "NODETOOL_TELEMETRY_DISABLED": "1", "DO_NOT_TRACK": "1",
        **{key: str(RUNTIME / "empty") for key in
           ("TMP", "TEMP", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA")},
    }
    command = [
        str(RUNTIME / "node.exe"), "--permission", f"--allow-fs-read={RUNTIME}",
        f"--allow-fs-read={SOURCE}", "--no-addons", "--no-global-search-paths",
        "--max-old-space-size=144", "--require", str(SOURCE / "offline.cjs"),
        str(SOURCE / "dispatch.mjs"),
    ]
    try:
        return subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, env=env, cwd=RUNTIME,
                                creationflags=subprocess.CREATE_NO_WINDOW)
    except OSError as exc:
        raise BridgeError("无法启动私有 NodeTool 进程，请检查执行环境。") from exc


def _send(proc, raw: bytes):
    try:
        proc.stdin.write(raw + b"\n")
        proc.stdin.flush()
    except OSError as exc:
        raise BridgeError("执行进程已关闭，未继续派发节点。") from exc


def _receive(proc, deadline):
    try:
        line = proc.stdout.readline(_MAX_LINE + 1024)
        _require(time.monotonic() < deadline, "NodeTool 执行超时，已停止。")
        _require(line.endswith(b"\n"), "NodeTool 提前退出或回执过大。")
        msg = json.loads(line)
        _require(isinstance(msg, dict) and msg.get("event") != "error",
                 "NodeTool 拒绝了这份图，请检查环路、节点和连线。")
        return msg
    except (OSError, ValueError, RecursionError) as exc:
        raise BridgeError("无法读取 NodeTool 回执。") from exc


def _exchange(graph, types, callback, *, job_id, workflow_id, timeout):
    _require(isinstance(timeout, (int, float)) and math.isfinite(timeout) and 0 < timeout <= 3600,
             "执行超时设置无效。")
    _require(all(isinstance(k, str) and 0 < len(k) <= 160 for k in (job_id, workflow_id)),
             "执行标识不正确。")
    # Snapshot caller-owned containers once, then check the same bytes that go on the wire.
    raw = _wire({"mode": "verify" if callback is None else "run", "graph": graph, "types": types,
                 "job_id": job_id, "workflow_id": workflow_id})
    snapshot = json.loads(raw)
    graph, types = snapshot["graph"], snapshot["types"]
    kinds, incoming = _check_graph(graph, types)
    wire_graph = _wire(graph)
    result = {"digest": hashlib.sha256(wire_graph).hexdigest(), "runtime": verify_runtime()}
    proc = _spawn()
    deadline = time.monotonic() + timeout
    watchdog = threading.Timer(timeout, proc.kill)
    watchdog.daemon = True
    watchdog.start()
    try:
        _send(proc, raw)
        loaded = _receive(proc, deadline)
        _require(loaded.get("event") == "loaded" and _wire(loaded.get("graph")) == wire_graph,
                 "NodeTool 读回的图与提交的图不同，已阻止执行。")
        outputs = {}
        while True:
            message = _receive(proc, deadline)
            if message.get("event") == "done":
                break
            _require(message.get("event") == "call" and callback is not None, "出现未授权节点调用。")
            nid = message.get("id")
            _require(_name(nid) and nid in kinds and nid not in outputs
                     and kinds[nid] == message.get("type"), "节点被重复执行或未获批准。")
            expected = {port: outputs.get(src, {}).get(handle)
                        for port, (src, handle) in incoming[nid].items()}
            _require(message.get("inputs") == expected and all(expected.values()),
                     f"节点 {nid} 的实际输入与图中连线不符。")
            # Deliberately outside catch-all handlers. Preserve callback exceptions
            # and execute on the caller's thread (for example, its own SQLite session).
            values = callback(nid, expected)
            _require(time.monotonic() < deadline, "节点执行超时，已停止后续节点。")
            _require(isinstance(values, dict) and values.keys() == set(node_ports(types, kinds[nid], nid)["outputs"])
                     and all(isinstance(v, str) and 0 < len(v) <= 512 for v in values.values()),
                     f"节点 {nid} 没有返回约定的句柄。")
            outputs[nid] = dict(values)
            _send(proc, _wire({"id": nid, "outputs": outputs[nid]}))
        try:
            code = proc.wait(timeout=max(0.01, deadline - time.monotonic()))
        except subprocess.TimeoutExpired as exc:
            raise BridgeError("NodeTool 未能正常结束。") from exc
        _require(code == 0 and not proc.stdout.read(1), "执行进程退出异常。")
        if callback is None:
            _require(message.get("status") == "verified", "NodeTool 图检查失败。")
            return result | {"status": "verified", "graph": loaded["graph"]}
        receipt = message.get("result")
        _require(message.get("status") == "completed" and outputs.keys() == kinds.keys()
                 and isinstance(receipt, dict), "NodeTool 未完成整张图。")
        endpoints = [nid for nid, kind in kinds.items() if kind == "atelier.local.Output"]
        if endpoints:
            end = endpoints[0]
            _require(len(endpoints) == 1 and receipt == {end: [outputs[end].get("png")]},
                     "NodeTool 的交付回执与指定 PNG 出口不符。")
        return result | {"status": "completed", "result": receipt, "events": message["events"]}
    finally:
        watchdog.cancel()
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        for stream in (proc.stdin, proc.stdout):
            try:
                stream.close()
            except OSError:
                pass


def verify_graph(graph: dict, types: dict) -> dict:
    """Hydrate the exact graph using the same binary and adapter, without invoking actors."""
    return _exchange(graph, types, None, job_id="verify", workflow_id="preview", timeout=20)


def run_graph(graph: dict, types: dict, callback: Callback, *, job_id: str,
              workflow_id: str, timeout: float = 90) -> dict:
    """Run one isolated job. A slow local callback must enforce its own time limit."""
    _require(callable(callback), "缺少本机节点实现。")
    return _exchange(graph, types, callback, job_id=job_id, workflow_id=workflow_id, timeout=timeout)
