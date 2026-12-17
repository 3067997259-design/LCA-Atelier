"""Independent Windows client for Atelier's public loopback API. Standard library only."""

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
JOB = re.compile(r"[0-9a-f]{32}")
KEY = re.compile(r"[a-zA-Z0-9._:-]{1,96}")
STATES = {"queued", "running", "delivered", "failed", "unknown", "rejected"}
REASONS = {
    "file_missing": "旧单原件缺失。请从备份恢复，客户端未重画。",
    "file_mismatch": "旧单原件与登记不符。请从备份恢复。",
    "bad_image": "图片无法解码。请核对画室中的原件。",
    "no_release": "本机入口尚未发布。请先在画室确认发布状态。",
    "dependency": "发布依赖已变化。请在画室运行诊断。",
    "material_missing": "缺少精确参考，已停止。请在画室查看运行记录。",
    "asset_version": "指定参考版本不可用，请核对上下文。",
    "asset_role": "场景或人物与允许的参考不符，请核对上下文。",
}


class Problem(Exception):
    def __init__(self, status, code, message, http=None):
        super().__init__(message)
        self.status, self.code, self.http = status, code, http


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate field")
    return result


def _invalid(_):
    raise ValueError("invalid number")


def json_object(raw):
    obj = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique, parse_constant=_invalid)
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
            if entry.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise Problem(2, "path", "请使用真实的本机目录，避免链接或重解析点。")
        except FileNotFoundError:
            break
    return path


def home_dir():
    home = local_path(os.getenv("ATELIER_V2_HOME", ROOT / "data" / "atelier-v2"))
    if len(home.parts) < 3:
        raise Problem(2, "path", "无效的本机画室工作区。")
    return home


def render_identity(home):
    """Read only the public rendezvous record and the current user's sealed caller key."""
    class Blob(ct.Structure):
        _fields_ = [("size", ct.c_uint32), ("data", ct.c_void_p)]

    try:
        with local_path(home / "instance.json").open("rb") as fp:
            port = json_object(fp.read(16384))["port"]
        if type(port) is not int or not 1 <= port <= 65535:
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
            return port, token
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
    limit = 32 * 1024 * 1024 if image else 256 * 1024
    if (not re.fullmatch(r"[0-9]{1,9}", length) or int(length) > limit
            or response.getheader("Transfer-Encoding") or response.getheader("Content-Encoding")):
        raise Problem(7, "length", "响应长度或编码不符合约定，已停止。")
    data = response.read()
    remaining(deadline)
    return response.status, response.headers.get_content_type(), data


def authenticated_connection(port, token, deadline):
    """Prove ownership on this TCP connection. Never reconnect with credentials."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=remaining(deadline))
    try:
        conn.connect()
        conn.auto_open = False
        challenge = secrets.token_hex(24)
        expected = hmac.digest(token, b"atelier-v2:" + challenge.encode("ascii"), "sha256").hex()
        conn.request("GET", "/health?challenge=" + challenge)
        status, mime, data = read_response(conn, deadline)
        if (status == 200 and mime == "application/json" and conn.sock is not None
                and hmac.compare_digest(json_object(data).get("proof", ""), expected)):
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
        self.port, self._token = render_identity(home)
        self.deadline = deadline

    def get_or_submit(self, path, *, body=None, key=None, image=False):
        conn = authenticated_connection(self.port, self._token, self.deadline)
        try:
            headers = {"Authorization": b"Bearer " + self._token, "Connection": "close"}
            if body is not None:
                headers.update({"Content-Type": "application/json", "Idempotency-Key": key})
            conn.sock.settimeout(remaining(self.deadline))
            conn.request("POST" if body is not None else "GET", path, body, headers)
            status, mime, data = read_response(conn, self.deadline, image=image)
        finally:
            conn.close()
        if status not in ((200, 202) if body is not None else (200,)):
            # Error payloads are not safe to echo. Match only known public error codes.
            try:
                code = json_object(data).get("code") if mime == "application/json" else None
            except (ValueError, RecursionError):
                code = None
            msg = {
                401: "本机调用身份无效。请用同一 Windows 用户运行诊断。",
                403: "没有权利访问这个入口。",
                404: "找不到对应的运行或图片。",
                409: ("请求冲突。请核对原键、原文和上下文。" if body is not None
                      else "当前没有可交付的原图。请在画室运行记录中核对。"),
                410: "旧单原图已不可用，请在画室检查文件。",
                422: "请求格式不符，请检查文字、上下文和请求键。",
            }.get(status, "访问失败，请在画室中查看运行记录。")
            if isinstance(code, str):
                msg = REASONS.get(code, msg)
            raise Problem(4, f"http_{status}", f"HTTP {status}　{msg}", status)
        if image and mime == "image/png":
            return status, data
        if not image and mime == "application/json":
            try:
                return status, json_object(data)
            except (ValueError, RecursionError):
                pass
        raise Problem(7, "format", "收到非预期格式。未保存图片。")


def check_job(job, receipt):
    job_id = job.get("id")
    release = job.get("release")
    state = job.get("state")
    if not (isinstance(job_id, str) and JOB.fullmatch(job_id)
            and isinstance(release, str) and re.fullmatch(r"V[1-9][0-9]*", release)
            and isinstance(state, str) and state in STATES
            and job_id == receipt.get("id", job_id) and release == receipt.get("release", release)
            and job.get("status_url") == f"{RENDER}/{job_id}"
            and job.get("image_url") == f"{RENDER}/{job_id}/image"):
        raise Problem(7, "job", "返回的运行号、版本、状态或地址不一致。已停止领取。")
    receipt.update(id=job_id, release=release, state=state)


def verify_png(job, raw):
    """Verify receipt, PNG container, dimensions, and the bounded RGB(A) pixel stream."""
    width, height = job.get("width"), job.get("height")
    digest = hashlib.sha256(raw).hexdigest()
    bad = Problem(7, "integrity", "原图格式、尺寸或 SHA-256 不符，未保存。")
    if (type(width) is not int or type(height) is not int or not 0 < width <= 4096
            or not 0 < height <= 4096 or digest != job.get("sha256")
            or raw[:8] != b"\x89PNG\r\n\x1a\n" or raw[8:16] != b"\x00\x00\x00\rIHDR"
            or raw[16:24] != struct.pack(">II", width, height)
            or raw[24:29] not in (b"\x08\x02\0\0\0", b"\x08\x06\0\0\0")):
        raise bad
    pos, packed = 8, bytearray()
    while pos + 12 <= len(raw):
        size = int.from_bytes(raw[pos:pos+4])
        kind = raw[pos+4:pos+8]
        end = pos + 8 + size
        if (end + 4 > len(raw) or zlib.crc32(raw[pos+4:end]) != int.from_bytes(raw[end:end+4])
                or (kind == b"IHDR" and pos != 8)):
            raise bad
        if kind == b"IDAT":
            packed.extend(raw[pos+8:end])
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
    return {"width": width, "height": height, "sha256": digest}


def save_png(destination, data, digest):
    # In Windows, rename into an existing target fails. Never replace an old export.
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


def run(args, receipt):
    home = home_dir()
    body = None
    if args.id is not None:
        if args.key is not None or not JOB.fullmatch(args.id):
            raise Problem(2, "id", "复领只填 --id 和 32 位运行号，无须 --key。")
        receipt["id"] = args.id
    else:
        try:
            if args.body_stdin:
                raw = sys.stdin.buffer.read(65537)
                if len(raw) > 65536:
                    raise ValueError
                payload = json_object(raw)
            else:
                payload = {"request": args.request}
            text = payload["request"]
            if (not isinstance(text, str) or not text.strip() or len(text) > 96 or text.count("\n") > 2
                    or re.search(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", text)
                    or set(payload) - {"request", "workflow", "context"}
                    or payload.get("workflow", "lca-scene") != "lca-scene"
                    or not isinstance(payload.get("context", {}), dict)):
                raise ValueError
            body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
            if len(body) > 65536:
                raise ValueError
        except (KeyError, ValueError, RecursionError):
            raise Problem(2, "body", "请输入 1 至 96 个字符，最多三行。JSON 支持 request、context 和 workflow。") from None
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
    if not math.isfinite(args.timeout) or not 0 < args.timeout <= 3600:
        raise Problem(2, "timeout_range", "--timeout 应大于 0 秒且不超过 3600 秒。")
    client = Client(home, time.monotonic() + args.timeout)
    if dest is None:
        local_path(home / "exports").mkdir(exist_ok=True)
    if not args.json and "key" in receipt:
        print("请求键　" + receipt["key"], flush=True)
    try:
        status, job = client.get_or_submit(
            f"{RENDER}/{args.id}" if body is None else RENDER, body=body, key=receipt.get("key"))
        receipt["http"] = status
        check_job(job, receipt)
        if not args.json:
            print(f"运行号　{receipt['id']}　发布版 {receipt['release']}", flush=True)
        while receipt["state"] in ("queued", "running"):
            time.sleep(min(0.2, remaining(client.deadline)))
            _, job = client.get_or_submit(f"{RENDER}/{receipt['id']}")
            check_job(job, receipt)
        if receipt["state"] != "delivered":
            reason = {"failed": "运行失败。请查看画室中的运行记录。",
                      "unknown": "运行中断，结果待核对。请勿重新提交。",
                      "rejected": "本次没有候选通过评审，未交付图片。"}[receipt["state"]]
            if receipt["state"] == "failed" and isinstance(job.get("code"), str) and job["code"] in REASONS:
                receipt["cause"] = job["code"]
                reason = REASONS[job["code"]]
            raise Problem(5, receipt["state"], reason)
        _, raw = client.get_or_submit(f"{RENDER}/{receipt['id']}/image", image=True)
    except TimeoutError:
        raise Problem(6, "timeout", "等待超时。停止轮询，服务端的任务可能仍在继续。") from None
    except (OSError, http.client.HTTPException):
        raise Problem(3, "transport", "无法与画室通信。请确认 Start-Atelier.cmd 已成功启动。") from None
    details = verify_png(job, raw)
    if dest is None:
        dest = home / "exports" / f"{receipt['release']}-{receipt['id']}-{secrets.token_hex(3)}.png"
    save_png(dest, raw, details["sha256"])
    receipt.update(ok=True, path=str(dest), **details)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Problem(2, "args", "参数不正确，请运行 Render.cmd --help。")


def main(argv):
    parser = Parser(prog="Render.cmd", allow_abbrev=False, description="从本机画室领取已发布画法的 PNG。")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("request", nargs="?", help="输入一句话，例如「今天的图书馆，蓝色书签 0731」")
    source.add_argument("--id", help="只领取已有运行，不再提交")
    source.add_argument("--body-stdin", action="store_true", help="从标准输入读取 UTF-8 JSON")
    parser.add_argument("--key", help="同一请求用同一键，默认每次新建")
    parser.add_argument("--out", help="新建 .png 文件，默认保存在画室数据目录的 exports 中")
    parser.add_argument("--timeout", type=float, default=60, help="网络等待秒数，默认 60")
    parser.add_argument("--json", action="store_true", help="只输出一行 UTF-8 JSON 回执")
    receipt, result = {"ok": False}, 0
    interactive = not argv and sys.stdin.isatty()
    try:
        args = parser.parse_args(argv)
        if not argv:
            args.request = input("画室 · 本机已发布入口\n请输入一句话，然后按回车\n> " if interactive else "")
        run(args, receipt)
    except Problem as exc:
        result = exc.status
        receipt.update(error=str(exc), code=exc.code)
        if exc.http is not None:
            receipt.update(http=exc.http)
    except (KeyboardInterrupt, EOFError):
        result = 6
        receipt.update(error="已停止客户端，未取消可能已受理的任务。", code="interrupted")
    except (OSError, ValueError):
        result = 7
        receipt.update(error="无法保存文件。请检查路径、权限和剩余空间。", code="output")
    if "--json" in argv:
        print(json.dumps(receipt, ensure_ascii=False, separators=(",", ":")))
    elif result == 0:
        print(f"{receipt['width']} × {receipt['height']} px\nSHA-256　{receipt['sha256']}\n已保存　{receipt['path']}")
    else:
        print(receipt["error"], file=sys.stderr)
        if "id" in receipt:
            print(f"仅查原单　Render.cmd --id {receipt['id']}", file=sys.stderr)
        elif "key" in receipt and receipt["code"] in ("transport", "timeout", "interrupted", "format", "job"):
            print(f"请先核对是否受理。需要恢复时沿用原正文及 --key {receipt['key']}。", file=sys.stderr)
    if interactive:
        try:
            input("\n按回车关闭窗口。")
        except (EOFError, KeyboardInterrupt):
            pass
    return result


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
