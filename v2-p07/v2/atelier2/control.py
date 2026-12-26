"""Local author client. Authenticate the listener before sending a bearer, on the same socket."""
from __future__ import annotations

import http.client
import os
import re
import secrets
from pathlib import Path

from .common import LEGACY_PORTS, Fault, check, encode, fail, home_path, parse, plain
from .identity import owner_token, proof


def descriptor(home: Path):
    try:
        path = plain(home / "instance.json")
        check(path.is_file(), "画室未启动，请双击 Start-Atelier.cmd。", "stopped", 503)
        info = parse(path.read_bytes())
    except (FileNotFoundError, PermissionError):
        # The owner can retire the descriptor between is_file and open.
        # This is discovery only. No HTTP command has been sent.
        fail("启动记录正被占用或已失效，请先诊断本机实例。", "stopped", 503)
    check(type(info) is dict and type(info.get("port")) is int and 1024 <= info["port"] <= 65535 and
          info["port"] not in LEGACY_PORTS and
          type(info.get("pid")) is int and type(info.get("instance")) is str and
          re.fullmatch("[a-f0-9]{32}", info["instance"]),
          "启动记录不完整，请再次双击启动。", "bad_instance", 503)
    return info


def _read(conn, *, limit=4_194_304, image=False):
    response = conn.getresponse()
    raw = response.read(limit + 1)
    check(len(raw) <= limit, "服务响应过长", "overflow", 502)
    if image and response.status == 200:
        mime = response.getheader("Content-Type", "").partition(";")[0].strip().lower()
        check(mime in ("image/png", "image/jpeg", "image/webp") and raw
              and response.getheader("Content-Length") == str(len(raw)),
              "图片响应类型或长度不符。", "bad_response", 502)
        return response.status, (raw, mime)
    result = parse(raw)
    check(type(result) is dict, "服务响应不正确", "bad_response", 502)
    return response.status, result


def visit(home, path=None, payload=None, *, timeout=100):
    info = descriptor(home)
    if path == "/api/stop":
        # The host's managed instance may have been replaced since it queued shutdown.
        managed = os.environ.get("ATELIER_V2_STOP_INSTANCE")
        check(managed is None or managed == info["instance"],
              "画室实例已变更，未停止当前实例。", "instance_changed", 409)
    token = owner_token(home)
    conn = http.client.HTTPConnection("127.0.0.1", info["port"], timeout=2)
    try:
        nonce = secrets.token_hex(24)
        conn.connect()
        conn.auto_open = False
        conn.request("GET", "/health?challenge=" + nonce)
        status, reply = _read(conn)
        expected = proof(token, nonce, owner=True)
        check(status == 200 and reply.get("service") == "atelier-v2" and
              reply.get("instance") == info["instance"] and reply.get("pid") == info["pid"] and
              conn.sock is not None and type(reply.get("owner_proof")) is str and
              reply["owner_proof"].isascii() and secrets.compare_digest(expected, reply["owner_proof"]),
              "该端口不是已验证的画室实例，未发送凭据。", "foreign", 503)
        if not path:
            return info
        check(path.startswith("/api/"), "只允许本机管理操作")
        conn.sock.settimeout(timeout)
        headers = {"Authorization": "Bearer " + token, "Connection": "close"}
        if payload is None:
            conn.request("GET", path, headers=headers)
        else:
            headers["Content-Type"] = "application/json"
            conn.request("POST", path, body=encode(payload).encode("utf-8"), headers=headers)
        image = payload is None and bool(re.fullmatch(
            r"/api/(?:originals/[a-f0-9]{32}|materials/[a-zA-Z][a-zA-Z0-9_-]{0,47}/[1-9][0-9]{0,8}|"
            r"runs/[a-f0-9]{32}/(?:image|artifacts/[a-f0-9]{64}))", path))
        large = path in ("/api/actions", "/api/providers", "/api/scene/montage", "/api/patch/image",
                         "/api/scene/compile") or path.startswith("/api/runs/")
        limit = (16 if image else 48 if large else 4) * 1024 * 1024
        status, result = _read(conn, limit=limit, image=image)
        if status >= 400:
            raise Fault(status, result.pop("code", "response"), result.pop("error", "画室未接受该操作"), **result)
        return result
    except (OSError, http.client.HTTPException):
        fail("服务没有回复。请先诊断或查询历史，操作可能已完成，请勿重复提交。", "unavailable", 503)
    finally:
        conn.close()


def call(path: str, payload=None):
    return visit(home_path(), path, payload)
