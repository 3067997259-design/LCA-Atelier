"""Independent Windows client for Atelier's public loopback API (M3.0 RC1). Standard library only."""

import argparse
import ctypes as ct
import hashlib
import hmac
import http.client
import json
import math
import os
from pathlib import Path
import re
import secrets
import stat
import struct
import sys
import time
import zlib

ROOT = Path(__file__).resolve().parents[1]
RENDER = "/v1/renders"
CAPS = "/v1/capabilities"
LOOKUP = "/v1/renders/lookup"
SCENE_SCHEMA = "lca.scene/1"
SNAPSHOT_V2_SCHEMA = "visual-snapshot/2"
STRUCTURED_SCHEMAS = (SCENE_SCHEMA, SNAPSHOT_V2_SCHEMA)
JOB = re.compile(r"[0-9a-f]{32}")
KEY = re.compile(r"[a-zA-Z0-9._:-]{1,96}")
EXT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,95}")
WORKSPACE_ID = re.compile(r"[0-9a-f]{32}")
RELEASE_ID = re.compile(r"V[1-9][0-9]{0,9}")
STATES = {"queued", "running", "delivered", "failed", "unknown", "rejected"}
LEGACY_PORTS = (18740, 18840, 18940, 18950, 19040, 19140, 19149)
OTHER_SPACES = ("edition.m24", "edition.m25", "edition.m26", "edition.m31", "edition.mock07", "mock_lca.sqlite")
MAX_BODY = 512 * 1024
MAX_PNG = 16 * 1024 * 1024
MAX_SIDE = 3200
SHA256_HEX = re.compile(r"[0-9a-f]{64}")
UNSAFE_TEXT = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\ud800-\udfff\u202a-\u202e\u2066-\u2069]")
UNSAFE_LINE = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff\u202a-\u202e\u2066-\u2069]")
RESERVED = {"constructor", "prototype", "toString", "valueOf", "hasOwnProperty", "then",
            "isPrototypeOf", "propertyIsEnumerable", "toLocaleString"}
REASONS = {
    "legacy_release": "当前发布来自旧版。请在新版画室预演并重新发布。旧单仍可用原键或运行号复领。",
    "key_conflict": "这个幂等键已有不同正文。请核对原文，不要换键补投。",
    "order_not_found": "只读核对未找到原单。请勿自动补投。",
    "target_changed": "入口已改变（workspace_id/release/epoch/mode 不匹配）。已停在本地，未下单。",
    "schema_unavailable": "当前发布版本不支持 lca.scene/1 场景格式，不会静默降级。",
    "asset_unavailable": "本单必需的场景资产缺失、未授权或不在发布允许范围内。",
    "unsupported_schema": "不支持的场景请求版本。",
    "bad_scene": "场景结构、人物、观察者或目标字段格式无效。",
    "bad_text": "请求文字长度、行数或控制字符不符合约定。",
    "extra_field": "请求包含未开放的字段。",
    "not_authorized": "当前发布未获授权、授权过期或已撤销。请联系画室作者核对。",
    "disabled": "当前发布所需的连接或授权已变化。请联系画室作者重新核对。",
    "no_key": "画室尚未完成连接配置。请由画室作者在本机检查。",
    "material_denied": "本单使用的参考素材缺少有效许可，请由画室作者核对。",
    "fixed_input": "请求与已固定的历史结果不匹配，请核对原文和上下文。",
    "budget": "当前发布的可用次数不足。请联系画室作者核对额度。",
    "concurrency": "当前发布正在执行的任务已达上限。客户端没有重发。",
    "file_missing": "旧单原件缺失。请从备份恢复，客户端未重画。",
    "file_mismatch": "旧单原件与登记不符。请从备份恢复。",
    "bad_image": "图片无法解码。请核对画室中的原件。",
    "no_release": "本机入口尚未发布。请先在画室确认发布状态。",
    "dependency": "发布依赖已变化。请在画室运行诊断。",
    "material_missing": "缺少精确参考，已停止。请在画室查看运行记录。",
    "asset_version": "指定参考版本不可用，请核对上下文。",
    "asset_role": "场景或人物与允许的参考不符，请检查上下文。",
    "intake": "受理状态待确认，请保留原键与原正文，切勿换键补投。",
    "not_adopted": "候选图未由用户确认采纳，拒绝固化定妆参考卡。",
    "candidate_mismatch": "候选图摘要或运行号与已交付原图不一致。",
    "scene_scope": "世界、分支或出场角色与原交付运行不匹配。",
}


class Problem(Exception):
    def __init__(self, status, code, message, http=None, cause=None):
        super().__init__(message)
        self.status, self.code, self.http, self.cause = status, code, http, cause


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate field")
    return result


def _invalid(_):
    raise ValueError("invalid number")


def json_object(raw, *, allow_bom=False):
    if not allow_bom and raw.startswith(b"\xef\xbb\xbf"):
        raise ValueError("UTF-8 BOM rejected")
    obj = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_invalid)
    if not isinstance(obj, dict):
        raise ValueError("expected JSON object")
    return obj


def local_path(value):
    path = Path(value)
    if (not path.is_absolute() or not re.fullmatch("[A-Za-z]:", path.drive)
            or ".." in path.parts or os.path.isreserved(path)):
        raise Problem(2, "path", "需要本机磁盘上的绝对路径。")
    for entry in [*reversed(path.parents), path]:
        try:
            info = entry.lstat()
            if (info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT or
                    (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)):
                raise Problem(2, "path", "请使用真实的本机目录，避免链接或重解析点。")
        except FileNotFoundError:
            break
    return path


def legacy_home(path):
    return (path.is_relative_to(ROOT / ".local") or path.is_relative_to(Path(__file__).resolve().parent)
            or path.is_relative_to(ROOT.parent / "data") or any(path.is_relative_to(ROOT.parent / name)
                         for name in ("v2", "v2-m2", "v2-m24", "v2-m25", "v2-m26", "v2-m31")))


def home_dir():
    requested = Path(os.getenv("ATELIER_V2_HOME", ROOT / "data" / "atelier-v2"))
    if legacy_home(requested):
        raise Problem(2, "legacy_home", "客户端不能直接连接旧版工作区。")
    home = local_path(requested)
    if len(home.parts) < 3:
        raise Problem(2, "path", "无效的本机画室工作区。")
    if (legacy_home(home.resolve()) or home.name.casefold().startswith(".partial-") or
            any(any((p / k).exists() for k in (*OTHER_SPACES, "atelier.sqlite", "edition.p07"))
                or ((p / "manifest.json").is_file() and (p / "atelier-v2").is_dir())
                or p.name.casefold().startswith(".partial-") for p in home.parents)):
        raise Problem(2, "legacy_home", "客户端不能直接连接旧版工作区。")
    if any((home / name).exists() for name in OTHER_SPACES):
        raise Problem(2, "legacy_home", "该目录并非本版画室工作区。")
    if any((home / k).exists() for k in ("instance.json", "atelier.sqlite", "workspace.json", "credentials",
                                         "edition.m25", "edition.m26", "edition.m31", "edition.p07")):
        marker = local_path(home / "edition.p07")
        if not marker.is_file() or marker.stat().st_size != 15 or marker.read_bytes() != b"atelier-p07-v1\n":
            raise Problem(2, "legacy_home", "工作区版本标记不符。")
    return home


def render_identity(home, *, with_instance=False):
    """Read only the public rendezvous record and the current user's sealed caller key."""
    class Blob(ct.Structure):
        _fields_ = [("size", ct.c_uint32), ("data", ct.c_void_p)]

    try:
        with local_path(home / "instance.json").open("rb") as fp:
            instance = json_object(fp.read(16384))
            port = instance["port"]
        if (type(port) is not int or not 1024 <= port <= 65535 or port in LEGACY_PORTS
                or type(instance.get("pid")) is not int or not isinstance(instance.get("instance"),str)
                or not JOB.fullmatch(instance["instance"])):
            raise ValueError
    except (OSError, KeyError, ValueError, RecursionError):
        raise Problem(3, "offline", "找不到运行中的画室。请先双击 Start-Atelier.cmd。") from None
    try:
        with local_path(home / "credentials" / "render.dpapi").open("rb") as fp:
            data = fp.read(16384)
        buf = ct.create_string_buffer(data)
        source, target = Blob(len(data), ct.addressof(buf)), Blob()
        unseal = ct.WinDLL("crypt32").CryptUnprotectData
        unseal.argtypes = [ct.POINTER(Blob), ct.c_void_p, ct.c_void_p, ct.c_void_p,
                           ct.c_void_p, ct.c_uint32, ct.POINTER(Blob)]
        unseal.restype = ct.c_int
        free = ct.WinDLL("kernel32").LocalFree
        free.argtypes, free.restype = [ct.c_void_p], ct.c_void_p
        if not unseal(ct.byref(source), None, None, None, None, 1, ct.byref(target)):
            raise ValueError
        try:
            token = ct.string_at(target.data, target.size)
            if not re.fullmatch(rb"[A-Za-z0-9_-]{43}", token):
                raise ValueError
            return (port, token, instance) if with_instance else (port, token)
        finally:
            ct.memset(target.data, 0, target.size)
            free(target.data)
    except (OSError, ValueError, AttributeError):
        raise Problem(3, "identity", "无法读取本机调用身份。请用启动画室的 Windows 用户运行诊断。") from None


def remaining(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError
    return left


def read_response(conn, deadline, *, image=False):
    conn.sock.settimeout(remaining(deadline))
    response = conn.getresponse()
    length = response.headers.get("Content-Length", "")
    limit = MAX_PNG if image else 256 * 1024
    if (len(response.headers.get_all("Content-Length", [])) != 1
            or not re.fullmatch(r"[0-9]{1,9}", length) or int(length) > limit
            or response.getheader("Transfer-Encoding") or response.getheader("Content-Encoding")):
        raise Problem(7, "length", "响应长度或编码不符合约定，已停止。")
    data = response.read()
    remaining(deadline)
    return response.status, response.headers.get_content_type(), data


def authenticated_connection(port, token, deadline, *, instance=None):
    """Prove ownership on this TCP connection. Never reconnect with credentials."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=remaining(deadline))
    try:
        conn.connect()
        conn.auto_open = False
        challenge = secrets.token_hex(24)
        expected = hmac.digest(token, b"atelier-v2:" + challenge.encode("ascii"), "sha256").hex()
        conn.request("GET", "/health?challenge=" + challenge)
        status, mime, data = read_response(conn, deadline)
        info = json_object(data)
        if (status == 200 and mime == "application/json" and conn.sock is not None
                and (instance is None or (info.get("service")=="atelier-v2"
                    and all(info.get(k)==instance[k] for k in ("pid", "instance"))))
                and hmac.compare_digest(info.get("proof", ""), expected)):
            return conn
    except (ValueError, TypeError, RecursionError):
        pass
    except BaseException:
        conn.close()
        raise
    conn.close()
    raise Problem(3, "server", "端口身份未通过验证，未发送调用令牌。请重新启动画室。")


class Client:
    def __init__(self, home, deadline):
        self.port, self._token, self._instance = render_identity(home, with_instance=True)
        self.deadline = deadline

    def get_or_submit(self, path, *, body=None, key=None, image=False, expect_statuses=None):
        conn = authenticated_connection(self.port, self._token, self.deadline, instance=self._instance)
        try:
            headers = {"Authorization": b"Bearer " + self._token, "Connection": "close"}
            if body is not None:
                headers["Content-Type"] = "application/json"
                if key is not None:
                    headers["Idempotency-Key"] = key
            conn.sock.settimeout(remaining(self.deadline))
            conn.request("POST" if body is not None else "GET", path, body, headers)
            status, mime, data = read_response(conn, self.deadline, image=image)
        finally:
            conn.close()
        ok_codes = expect_statuses or ((200, 202) if body is not None else (200,))
        if status not in ok_codes:
            try:
                code = json_object(data).get("code") if mime == "application/json" else None
            except (ValueError, RecursionError):
                code = None
            msg = {
                401: "本机调用身份无效。请用同一 Windows 用户运行诊断。",
                403: "没有权利访问这个入口。",
                404: "找不到对应的运行、入口或原单。",
                409: ("请在画室核对原单和当前发布状态。" if body is not None
                      else "当前没有可交付的原图。请在画室运行记录中核对。"),
                410: "旧单原图已不可用，请在画室检查文件。",
                422: "请求格式不符，请检查场景结构、文字与请求键。",
                429: "当前额度或并发名额不足。请核对授权和原单，客户端不会补投。",
                503: "画室暂不可用。请核对是否已经受理，不要换键重投。",
            }.get(status, "访问失败，请在画室中查看运行记录。")
            cause = code if (isinstance(code, str) and code in REASONS) else None
            if cause:
                msg = REASONS[cause]
            raise Problem(4, f"http_{status}", f"HTTP {status}　{msg}", status, cause=cause)
        if image and mime == "image/png":
            return status, data
        if not image and mime == "application/json":
            try:
                return status, json_object(data)
            except (ValueError, RecursionError):
                pass
        raise Problem(7, "format", "收到非预期格式。未保存图片。")


def check_target_obj(t):
    if (type(t) is not dict or set(t) != {"workspace_id", "release", "epoch", "mode"}
            or type(t["workspace_id"]) is not str or not WORKSPACE_ID.fullmatch(t["workspace_id"])
            or type(t["release"]) is not str or not RELEASE_ID.fullmatch(t["release"])
            or type(t["epoch"]) is not int or not 1 <= t["epoch"] <= 2_147_483_647
            or t["mode"] not in ("local", "external")):
        raise ValueError("bad target")


def check_capabilities(caps):
    try:
        if (type(caps) is not dict or caps.get("protocol") != "atelier.render/1"
                or caps.get("workflow") != "lca-scene"
                or type(caps.get("schemas")) is not list
                or not all(isinstance(s, str) for s in caps["schemas"])):
            raise ValueError
        check_target_obj(caps.get("target"))
    except ValueError:
        raise Problem(7, "format", "能力响应格式不符合 RC1 约定。") from None


def check_job(job, receipt, *, expected_scene=False, expected_target=None):
    if type(job) is not dict:
        raise Problem(7, "job", "回执正文不是 JSON 对象。")
    job_id = job.get("id")
    release = job.get("release")
    state = job.get("state")
    pending = job.get("pending")
    ready = job.get("ready")
    created = job.get("created")
    updated = job.get("updated")
    if not (isinstance(job_id, str) and JOB.fullmatch(job_id)
            and isinstance(release, str) and RELEASE_ID.fullmatch(release)
            and isinstance(state, str) and state in STATES
            and job_id == receipt.get("id", job_id) and release == receipt.get("release", release)
            and job.get("status_url") == f"{RENDER}/{job_id}"
            and job.get("image_url") == f"{RENDER}/{job_id}/image"
            and type(pending) is bool and pending is (state in ("queued", "running"))
            and type(ready) is bool and ready is (state == "delivered")
            and job.get("can_retry") is False
            and isinstance(created, str) and len(created) >= 1
            and isinstance(updated, str) and len(updated) >= 1):
        raise Problem(7, "job", "返回的运行号、版本、状态标志或时间字段不符合 RC1 约定。已停止领取。")
    if "recordedState" in job:
        if job["recordedState"] != "delivered" or state != "failed":
            raise Problem(7, "job", "回执中的 recordedState 与状态不匹配。")
    if state == "delivered":
        w, h, nbytes, digest = job.get("width"), job.get("height"), job.get("bytes"), job.get("sha256")
        if not (type(w) is int and 1 <= w <= MAX_SIDE
                and type(h) is int and 1 <= h <= MAX_SIDE
                and type(nbytes) is int and 1 <= nbytes <= MAX_PNG
                and isinstance(digest, str) and SHA256_HEX.fullmatch(digest)):
            raise Problem(7, "job", "delivered 回执缺少有效的尺寸、字节数或 SHA-256。")
    if expected_scene or "schema" in job:
        try:
            if job.get("schema") not in STRUCTURED_SCHEMAS:
                raise ValueError
            check_target_obj(job.get("target"))
            if job["target"]["release"] != release:
                raise ValueError
            if expected_target is not None and job["target"] != expected_target:
                raise ValueError
            prev_job = receipt.get("job")
            if isinstance(prev_job, dict) and "target" in prev_job and job["target"] != prev_job["target"]:
                raise ValueError
        except ValueError:
            raise Problem(7, "job", "场景单回执中的 schema 或 target 与原单不一致。") from None
    receipt["job"] = job
    receipt.update(id=job_id, release=release, state=state)


def verify_png(job, raw):
    """Verify receipt, PNG container, dimensions (<=3200px, <=16 MiB), and bounded RGB(A) pixel stream."""
    width, height, expected_bytes = job.get("width"), job.get("height"), job.get("bytes")
    digest = hashlib.sha256(raw).hexdigest()
    bad = Problem(7, "integrity", "原图格式、尺寸、字节数或 SHA-256 不符，未保存。")
    if (type(width) is not int or type(height) is not int or not 0 < width <= MAX_SIDE
            or not 0 < height <= MAX_SIDE or digest != job.get("sha256")
            or type(expected_bytes) is not int or not 0 < expected_bytes <= MAX_PNG
            or len(raw) > MAX_PNG or len(raw) != expected_bytes
            or raw[:8] != b"\x89PNG\r\n\x1a\n" or raw[8:16] != b"\x00\x00\x00\rIHDR"
            or raw[16:24] != struct.pack(">II", width, height)
            or raw[24:29] not in (b"\x08\x02\0\0\0", b"\x08\x06\0\0\0")):
        raise bad
    pos, packed, ended = 8, bytearray(), False
    while pos + 12 <= len(raw):
        size = int.from_bytes(raw[pos:pos + 4])
        kind = raw[pos + 4:pos + 8]
        end = pos + 8 + size
        if (end + 4 > len(raw) or zlib.crc32(raw[pos + 4:end]) != int.from_bytes(raw[end:end + 4])
                or (kind == b"IHDR" and pos != 8) or kind in (b"acTL", b"fcTL", b"fdAT")
                or not re.fullmatch(rb"[A-Za-z]{4}", kind)
                or (kind[0] < 97 and kind not in (b"IHDR", b"IDAT", b"IEND"))):
            raise bad
        if kind == b"IDAT":
            if ended:
                raise bad
            packed.extend(raw[pos + 8:end])
        elif packed:
            ended = True
        if kind == b"IEND":
            if size or end + 4 != len(raw):
                raise bad
            break
        pos = end + 4
    else:
        raise bad
    stride = 1 + width * (3 if raw[25] == 2 else 4)
    expected = height * stride
    decoder = zlib.decompressobj()
    try:
        pixels = decoder.decompress(packed, expected + 1)
    except zlib.error:
        raise bad from None
    if (len(pixels) != expected or not decoder.eof or decoder.unused_data
            or max(pixels[::stride]) > 4):
        raise bad
    return {"width": width, "height": height, "bytes": len(raw), "sha256": digest}


def save_new(destination, data, digest):
    tmp = destination.parent / ("." + secrets.token_hex(16) + ".part")
    file = tmp.open("xb")
    try:
        with file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        if hashlib.sha256(tmp.read_bytes()).hexdigest() != digest:
            raise Problem(7, "disk", "磁盘回读校验不符，请检查磁盘。")
        tmp.rename(destination)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _check_ext_id(val):
    if type(val) is not str or not EXT_ID.fullmatch(val) or val in RESERVED:
        raise ValueError


def _validate_scene_payload(payload):
    if payload.get("schema") != SCENE_SCHEMA:
        raise ValueError("unsupported_schema")
    if set(payload) != {"schema", "workflow", "target", "request", "scene", "camera", "characters"}:
        raise ValueError("bad_fields")
    if payload.get("workflow") != "lca-scene":
        raise ValueError("workflow")
    check_target_obj(payload["target"])
    text = payload["request"]
    if (not isinstance(text, str) or not text.strip() or len(text) > 8192
            or text.count("\n") >= 128 or UNSAFE_TEXT.search(text) or len(text.encode("utf-8")) > 32768):
        raise ValueError("request")
    sc = payload["scene"]
    if (type(sc) is not dict or not {"world_id", "branch_id", "event_id", "id", "revision"} <= set(sc)
            or set(sc) - {"world_id", "branch_id", "event_id", "id", "revision", "place", "time", "encounter"}):
        raise ValueError("scene")
    for k in ("world_id", "branch_id", "event_id", "id"):
        _check_ext_id(sc[k])
    if type(sc["revision"]) is not int or not 1 <= sc["revision"] <= 2_147_483_647:
        raise ValueError("revision")
    if "place" in sc:
        _check_ext_id(sc["place"])
    if "time" in sc:
        t = sc["time"]
        if type(t) is not str or not t.strip() or len(t) > 64 or UNSAFE_LINE.search(t):
            raise ValueError("time")
    if "encounter" in sc:
        if type(sc["encounter"]) is not int or not 1 <= sc["encounter"] <= 9999:
            raise ValueError("encounter")
    chars = payload["characters"]
    if type(chars) is not list or len(chars) > 8:
        raise ValueError("characters")
    seen = {}
    for ch in chars:
        if (type(ch) is not dict or not {"id", "visible"} <= set(ch)
                or set(ch) - {"id", "visible", "action", "outfit"}
                or type(ch["visible"]) is not bool):
            raise ValueError("char")
        _check_ext_id(ch["id"])
        if ch["id"] in seen:
            raise ValueError("dup_char")
        if "action" in ch:
            a = ch["action"]
            if type(a) is not str or not a.strip() or len(a) > 240 or UNSAFE_LINE.search(a):
                raise ValueError("action")
        if "outfit" in ch:
            _check_ext_id(ch["outfit"])
        seen[ch["id"]] = ch
    cam = payload["camera"]
    if type(cam) is not dict:
        raise ValueError("camera")
    if cam.get("perspective") == "first_person":
        if set(cam) != {"perspective", "observer"}:
            raise ValueError("camera_fp")
        _check_ext_id(cam["observer"])
        if cam["observer"] not in seen or seen[cam["observer"]]["visible"] is not False:
            raise ValueError("observer_visible")
    elif cam.get("perspective") == "third_person":
        if set(cam) != {"perspective"}:
            raise ValueError("camera_tp")
    else:
        raise ValueError("perspective")


def _validate_snapshot_v2_envelope(payload):
    if payload.get("schema") != SNAPSHOT_V2_SCHEMA:
        raise ValueError("unsupported_schema")
    if set(payload) != {"schema", "workflow", "target", "snapshot"}:
        raise ValueError("bad_fields")
    if payload.get("workflow") != "lca-scene":
        raise ValueError("workflow")
    check_target_obj(payload["target"])
    snap = payload.get("snapshot")
    if type(snap) is not dict or snap.get("format") != SNAPSHOT_V2_SCHEMA:
        raise ValueError("snapshot")


def read_body(args, *, raw_passthrough=False):
    try:
        if args.body_stdin:
            raw = sys.stdin.buffer.read(MAX_BODY + 1)
            if len(raw) > MAX_BODY:
                raise ValueError
            payload = json_object(raw, allow_bom=False)
        else:
            payload = {"request": args.request}
        if isinstance(payload.get("request"), str):
            payload["request"] = payload["request"].replace("\r\n", "\n")
        if "schema" in payload:
            if not raw_passthrough:
                if payload.get("schema") == SNAPSHOT_V2_SCHEMA:
                    _validate_snapshot_v2_envelope(payload)
                else:
                    _validate_scene_payload(payload)
            is_scene = payload.get("schema") in STRUCTURED_SCHEMAS
            target = payload.get("target") if is_scene else None
        else:
            is_scene, target = False, None
            text = payload["request"]
            if (not isinstance(text, str) or not text.strip() or len(text) > 8192 or text.count("\n") >= 128
                    or UNSAFE_TEXT.search(text) or len(text.encode("utf-8")) > 32768
                    or set(payload) - {"request", "workflow", "context"}
                    or payload.get("workflow", "lca-scene") != "lca-scene"):
                raise ValueError
            context = payload.get("context", {})
            if not isinstance(context, dict) or len(context) > 16:
                raise ValueError
            for name, value in context.items():
                if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,47}", name) or name in RESERVED:
                    raise ValueError
                if type(value) is str:
                    if len(value) > 160 or "\n" in value or UNSAFE_TEXT.search(value):
                        raise ValueError
                elif value is not None and type(value) is not bool:
                    if type(value) not in (int, float) or not math.isfinite(value) or not abs(value) <= 1_000_000_000_000:
                        raise ValueError
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
        if len(body) > MAX_BODY:
            raise ValueError
        return body, is_scene, target
    except (KeyError, ValueError, RecursionError):
        raise Problem(2, "body", "检查请求 JSON。支持 legacy 与 lca.scene/1，UTF-8 无 BOM 且限 512 KiB。") from None


def save_record(folder, name, value):
    data = (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    save_new(local_path(folder / name), data, hashlib.sha256(data).hexdigest())


def check_result(job, receipt):
    state = receipt["state"]
    if state in ("failed", "unknown", "rejected"):
        reason = {"failed": "运行失败。请查看画室中的运行记录。",
                  "unknown": "运行中断，结果待核对。请勿重新提交。",
                  "rejected": "本次没有候选通过评审，未交付图片。"}[state]
        if job.get("recordedState") == "delivered":
            receipt["recordedState"] = "delivered"
        code = job.get("code")
        if state == "failed" and isinstance(code, str) and code in REASONS:
            receipt["cause"] = code
            reason = REASONS[code]
        raise Problem(5, state, reason)


def run(args, receipt):
    if not math.isfinite(args.timeout) or not 0 < args.timeout <= 3600:
        raise Problem(2, "timeout_range", "--timeout 应大于 0 秒且不超过 3600 秒。")
    home = home_dir()

    if args.adopt_debut is not None:
        if (not args.body_stdin or not JOB.fullmatch(args.adopt_debut) or args.lookup
                or args.submit_only or args.save is not None or args.out is not None
                or args.key is not None or args.id is not None or args.status is not None
                or args.request is not None or args.capabilities):
            raise Problem(2, "args", "--adopt-debut 需配合 32 位运行号与 --body-stdin 使用。")
        try:
            raw = sys.stdin.buffer.read(MAX_BODY + 1)
            if len(raw) > MAX_BODY:
                raise ValueError
            payload = json_object(raw, allow_bom=False)
            body = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
        except (KeyError, ValueError, RecursionError):
            raise Problem(2, "body", "定妆固化请求须为合法无 BOM 的 UTF-8 JSON 对象。") from None
        client = Client(home, time.monotonic() + args.timeout)
        try:
            status, adoption = client.get_or_submit(
                f"{RENDER}/{args.adopt_debut}/adopt-debut", body=body, expect_statuses=(200,)
            )
        except TimeoutError:
            raise Problem(6, "timeout", "提交首图定妆固化超时。") from None
        except (OSError, http.client.HTTPException):
            raise Problem(3, "transport", "无法与画室通信。请确认 Start-Atelier.cmd 已启动。") from None
        receipt.update(ok=True, http=status, id=args.adopt_debut, adoption=adoption)
        return

    if args.capabilities:
        if any(x is not None and x is not False for x in (
                args.request, args.id, args.status, args.body_stdin, args.lookup,
                args.submit_only, args.save, args.key, args.out, args.adopt_debut)):
            raise Problem(2, "args", "--capabilities 为独立只读查询，不能与其他操作选项混用。")
        client = Client(home, time.monotonic() + args.timeout)
        try:
            status, caps = client.get_or_submit(CAPS)
        except TimeoutError:
            raise Problem(6, "timeout", "查询能力超时。") from None
        except (OSError, http.client.HTTPException):
            raise Problem(3, "transport", "无法与画室通信。请确认 Start-Atelier.cmd 已成功启动。") from None
        check_capabilities(caps)
        receipt.update(ok=True, http=status, capabilities=caps)
        return

    if args.lookup:
        if (not args.body_stdin or not args.key or args.submit_only or args.save is not None
                or args.out is not None or args.id is not None or args.status is not None):
            raise Problem(2, "args", "--lookup 必须配合 --body-stdin 与 --key 使用，且不可与提交、下载或保存选项混用。")
        if not KEY.fullmatch(args.key):
            raise Problem(2, "key", "请求键限 1 至 96 个英文字母、数字、点、下划线、连字符或冒号。")
        body, is_scene, target = read_body(args)
        receipt["key"] = args.key
        client = Client(home, time.monotonic() + args.timeout)
        try:
            status, job = client.get_or_submit(LOOKUP, body=body, key=args.key, expect_statuses=(200,))
        except TimeoutError:
            raise Problem(6, "timeout", "只读核对超时。") from None
        except (OSError, http.client.HTTPException):
            raise Problem(3, "transport", "无法与画室通信。请确认 Start-Atelier.cmd 已成功启动。") from None
        receipt["http"] = status
        check_job(job, receipt, expected_scene=is_scene, expected_target=target)
        check_result(job, receipt)
        receipt.update(ok=True, ready=receipt["state"] == "delivered")
        return

    once = args.submit_only or args.status is not None
    job_id = args.status if args.status is not None else args.id
    if (once and args.out is not None) or (job_id is not None and (args.submit_only or args.save is not None)):
        raise Problem(2, "args", "仅提交或查状态时不能指定图片路径。已有运行号时不可再次提交或保存请求。")
    body, is_scene, target = None, False, None
    if job_id is not None:
        if args.key is not None or not JOB.fullmatch(job_id):
            raise Problem(2, "id", "查旧单只填 --id 或 --status 与 32 位运行号，无须 --key。")
        receipt["id"] = job_id
    else:
        body, is_scene, target = read_body(args)
        if args.key is not None and not KEY.fullmatch(args.key):
            raise Problem(2, "key", "请求键限 1 至 96 个英文字母、数字、点、下划线、连字符或冒号。")
        receipt["key"] = args.key or secrets.token_hex(16)
    if args.out is not None:
        dest = local_path(Path(os.path.abspath(args.out)))
        if dest.suffix.lower() != ".png" or not dest.parent.is_dir():
            raise Problem(2, "path", "--out 需要现有目录下的新 .png 文件名。")
        if os.path.lexists(dest):
            raise Problem(2, "exists", "文件已存在，未覆盖。请换一个新文件名。")
    else:
        dest = None
    if args.save is not None:
        folder = local_path(Path(os.path.abspath(args.save)))
        if not folder.parent.is_dir() or os.path.lexists(folder):
            raise Problem(2, "save", "--save 需要现有本机目录下的新子目录名。不会覆盖或重发旧单。")
        folder.mkdir()
        save_record(folder, "order.json", dict(key=receipt["key"], body=json_object(body)))
        receipt["saved"] = str(folder)
        if not args.json:
            print(f"已在本机保存请求和幂等键　{folder}", flush=True)
    client = Client(home, time.monotonic() + args.timeout)
    if not once and dest is None:
        local_path(home / "exports").mkdir(exist_ok=True)
    if not args.json and "key" in receipt:
        print("请求键　" + receipt["key"], flush=True)
    try:
        status, job = client.get_or_submit(
            f"{RENDER}/{job_id}" if body is None else RENDER, body=body, key=receipt.get("key"))
        receipt["http"] = status
        check_job(job, receipt, expected_scene=is_scene, expected_target=target)
        if not args.json:
            print(f"运行号　{receipt['id']}　发布版 {receipt['release']}", flush=True)
        if args.save is not None:
            try:
                saved_acc = {k: receipt[k] for k in ("key", "id", "release", "http", "state")}
                # check_job validates target on scene receipts. Legacy receipts
                # also have a job, but their public contract omits the target.
                if is_scene:
                    saved_acc["target"] = job["target"]
                save_record(folder, "accepted.json", saved_acc)
            except (OSError, Problem):
                raise Problem(7, "ticket", "已取得运行号，但保存回执失败。请记录运行号，用原单查状态。") from None
        if once:
            check_result(job, receipt)
            receipt.update(ok=True, ready=receipt["state"] == "delivered")
            return
        while receipt["state"] in ("queued", "running"):
            time.sleep(min(0.2, remaining(client.deadline)))
            _, job = client.get_or_submit(f"{RENDER}/{receipt['id']}")
            check_job(job, receipt, expected_scene=is_scene, expected_target=target)
        check_result(job, receipt)
        _, raw = client.get_or_submit(f"{RENDER}/{receipt['id']}/image", image=True)
    except TimeoutError:
        raise Problem(6, "timeout", "等待超时。停止轮询，服务端的任务可能仍在继续。") from None
    except (OSError, http.client.HTTPException):
        raise Problem(3, "transport", "无法与画室通信。请确认 Start-Atelier.cmd 已成功启动。") from None
    details = verify_png(job, raw)
    if dest is None:
        dest = home / "exports" / f"{receipt['release']}-{receipt['id']}-{secrets.token_hex(3)}.png"
    save_new(dest, raw, details["sha256"])
    receipt.update(ok=True, path=str(dest), **details)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Problem(2, "args", "参数不正确，请运行 Render.cmd --help。")


def main(argv):
    parser = Parser(prog="Render.cmd", allow_abbrev=False, description="从本机画室查询能力或领取已发布画法的 PNG (RC1)。")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("request", nargs="?", help="输入一句话，例如「今天的图书馆，蓝色书签 0731」")
    source.add_argument("--id", help="只领取已有运行，不再提交")
    source.add_argument("--status", metavar="ID", help="按运行号查一次状态，不等图、不下载")
    source.add_argument("--body-stdin", action="store_true", help="从标准输入读取 UTF-8 JSON（legacy、lca.scene/1 或 visual-snapshot/2）")
    source.add_argument("--capabilities", action="store_true", help="只读查询公开入口能力与 target 条件")
    parser.add_argument("--adopt-debut", metavar="ID", help="按已采纳的 32 位运行号提交首图定妆固化（需配合 --body-stdin）")
    parser.add_argument("--lookup", action="store_true", help="按原键与原正文只读核对已有订单（绝不新建）")
    parser.add_argument("--submit-only", action="store_true", help="拿到运行号即返回，不等待或下载")
    parser.add_argument("--save", metavar="DIR", help="发送前在新目录中明文保存正文和幂等键，受理后另存回执")
    parser.add_argument("--key", help="幂等键，同一请求用同一键，默认每次新建。切勿填写供应商密钥")
    parser.add_argument("--out", help="新建 .png 文件，默认保存在画室数据目录的 exports 中")
    parser.add_argument("--timeout", type=float, default=60, help="网络等待秒数，默认 60")
    parser.add_argument("--json", action="store_true", help="只输出一行 UTF-8 JSON 回执")
    receipt, result = {"ok": False}, 0
    interactive = not argv and sys.stdin.isatty()
    try:
        args = parser.parse_args(argv)
        if not argv:
            args.request = input("画室 · 本机已发布入口\n新订单可能使用已授权的计费模型。"
                                 "输入一句话后按回车提交，留空退出。\n> " if interactive else "")
            if interactive and not args.request.strip():
                return 0
        run(args, receipt)
    except Problem as exc:
        result = exc.status
        receipt.update(error=str(exc), code=exc.code)
        if exc.http is not None:
            receipt.update(http=exc.http)
        if exc.cause is not None:
            receipt.update(cause=exc.cause)
    except (KeyboardInterrupt, EOFError):
        result = 6
        receipt.update(error="已停止客户端，未取消可能已受理的任务。", code="interrupted")
    except (OSError, ValueError):
        result = 7
        receipt.update(error="无法保存文件。请检查路径、权限和剩余空间。", code="output")
    if "--json" in argv:
        print(json.dumps(receipt, ensure_ascii=True, separators=(",", ":")))
    elif result == 0 and "capabilities" in receipt:
        caps = receipt["capabilities"]
        t = caps["target"]
        print(f"协议 {caps['protocol']}　格式 {','.join(caps['schemas'])}　目标 {t['release']}#e{t['epoch']} ({t['mode']})")
    elif result == 0 and "adoption" in receipt:
        a = receipt["adoption"]
        print(f"已固化首图定妆　{a.get('entityId', '')} / {a.get('materialId', '')}")
    elif result == 0 and "path" not in receipt:
        print(f"状态　{receipt['state']}　未下载图片")
        print(f"查一次状态　Render.cmd --status {receipt['id']}\n领取原单　Render.cmd --id {receipt['id']}")
    elif result == 0:
        print(f"{receipt['width']} × {receipt['height']} px\nSHA-256　{receipt['sha256']}\n已保存　{receipt['path']}")
    else:
        print(receipt["error"], file=sys.stderr)
        if "id" in receipt:
            print(f"仅查原单　Render.cmd --id {receipt['id']}", file=sys.stderr)
        elif "key" in receipt and receipt["code"] in ("transport", "timeout", "interrupted", "format", "job"):
            print(f"请先核对是否受理。可用 --lookup 沿用原正文及 --key {receipt['key']} 只读查证。", file=sys.stderr)
    if interactive:
        try:
            input("\n按回车关闭窗口。")
        except (EOFError, KeyboardInterrupt):
            pass
    return result


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
