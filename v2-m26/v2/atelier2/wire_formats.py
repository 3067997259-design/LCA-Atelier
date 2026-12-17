"""OpenAI Images, Chat Completions and shared bounded inline image decoding.

No credentials in prepared requests. No paths, URLs, tools or peer-supplied
error messages are interpreted as instructions.
"""
from __future__ import annotations

import base64
from io import BytesIO
import re
import secrets
import struct
import zlib

from PIL import Image

from .capabilities import QUALITIES, SIZES
from .common import MAX_SIDE, Fault, digest, encode, parse, sha


MAX_TEXT = 32_000
MAX_IMAGE = 16 * 1024 * 1024
MAX_B64 = 4 * ((MAX_IMAGE + 2) // 3)
MAX_TEXT_BODY = 512 * 1024
MAX_IMAGE_BODY = MAX_B64 + 1024 * 1024
ROUTES = {"image": "images/generations", "text": "chat/completions", "edit": "images/edits"}
_UNSAFE_TEXT = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\ud800-\udfff\u202a-\u202e\u2066-\u2069]")
_SECRET = re.compile(
    r"lab-[0-9a-f]{32}|sk-[a-z0-9_-]{16,}|AIza[a-z0-9_-]{24,}|AQ\.[a-z0-9_.-]{24,}"
    r"|(?:bearer\s+|x-goog-api-key\s*:\s*)[a-z0-9._~+/=-]{8,}", re.I
)
_TOKEN_FIELDS = {
    "total_tokens", "input_tokens", "output_tokens", "prompt_tokens", "completion_tokens"
}
_DETAIL_FIELDS = {
    "text_tokens", "image_tokens", "cached_tokens", "reasoning_tokens", "audio_tokens",
    "accepted_prediction_tokens", "rejected_prediction_tokens"
}


class TransportError(Exception):
    """Safe data for the caller. Never include the URL, credentials or response body."""

    def __init__(self, code, message, state="unsent", http=None, request_id=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.state = state
        self.http = http
        self.requestId = request_id
        self.usage = {}
        self.images = None


def _unknown(code, message):
    raise TransportError(code, message, "unknown", 200)


def _text(value):
    return (type(value) is str and 0 < len(value) <= MAX_TEXT and value.strip()
            and not _UNSAFE_TEXT.search(value))


def _headers_ok(raw, png_only):
    """Reject truncation and cap canvas dimensions before decoding pixels."""
    if not 0 < len(raw) <= MAX_IMAGE:
        return False
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        if raw[8:16] != b"\x00\x00\x00\rIHDR" or not raw.endswith(bytes.fromhex("0000000049454e44ae426082")):
            return False
        w = int.from_bytes(raw[16:20], "big")
        h = int.from_bytes(raw[20:24], "big")
    elif png_only:
        return False
    elif raw.startswith(b"\xff\xd8"):
        # JPEG dimensions are available from Image.open before load.
        return raw.endswith(b"\xff\xd9")
    elif raw[:4] == b"RIFF" and raw[8:12] == b"WEBP" and len(raw) >= 30:
        if int.from_bytes(raw[4:8], "little") + 8 != len(raw):
            return False
        kind = raw[12:16]
        if kind == b"VP8X" and not raw[20] & 2:  # extended, not animated
            w = 1 + int.from_bytes(raw[24:27], "little")
            h = 1 + int.from_bytes(raw[27:30], "little")
        elif kind == b"VP8L" and raw[20] == 47:
            dims = int.from_bytes(raw[21:25], "little")
            w, h = 1 + (dims & 16383), 1 + ((dims >> 14) & 16383)
        elif kind == b"VP8 " and raw[23:26] == b"\x9d\x01\x2a":
            w = int.from_bytes(raw[26:28], "little") & 16383
            h = int.from_bytes(raw[28:30], "little") & 16383
        else:
            return False
    else:
        return False
    return 0 < w <= MAX_SIDE and 0 < h <= MAX_SIDE


def _decode(raw, *, png_only=False, key=None):
    if not _headers_ok(raw, png_only):
        return None
    formats = ("PNG",) if png_only else ("PNG", "JPEG", "WEBP")
    try:
        with Image.open(BytesIO(raw), formats=formats) as im:
            if (im.format not in formats or min(im.size) <= 0 or max(im.size) > MAX_SIDE
                    or getattr(im, "n_frames", 1) != 1):
                return None
            fmt = im.format
            im.verify()
        with Image.open(BytesIO(raw), formats=(fmt,)) as im:
            im.load()
            if png_only:
                return True
            # Pillow may expose compressed PNG text or profiles only after load.
            for field in (*im.info.keys(), *im.info.values()):
                if key and ((isinstance(field, str) and key in field)
                            or (isinstance(field, bytes) and key.encode("ascii") in field)):
                    _unknown("provider_echo", "已拦截图片中的疑似凭据回显，请在供应商处核对。")
            if im.has_transparency_data:
                rgba = im.convert("RGBA")
                rgb = Image.new("RGB", im.size, "white")
                rgb.paste(rgba, mask=rgba.getchannel("A"))
            else:
                rgb = im.convert("RGB")
            rgb.info.clear()  # metadata remains only in the original bytes
            return fmt, rgb
    except (OSError, ValueError, SyntaxError, RuntimeError, TypeError, EOFError, OverflowError,
            KeyError, IndexError, struct.error, zlib.error, Image.DecompressionBombError):
        return None


def looks_like_key(value):
    """Keep common accidental credential pastes out of visible configuration."""
    return isinstance(value, str) and _SECRET.search(value) is not None


def prepare_fields(base, kind, model, prompt, size, quality, system, refs):
    if type(kind) is not str or kind not in ROUTES:
        raise TransportError("provider_kind", "请选择图像生成、文字或参考图编辑协议。")
    if (type(model) is not str or not 0 < len(model) <= 256 or model != model.strip()
            or not model.isprintable() or looks_like_key(model)):
        raise TransportError("provider_model", "请填写有效的供应商模型 ID，最多 256 个可打印字符。")
    if not _text(prompt) or not (system == "" or _text(system)):
        raise TransportError("provider_prompt", "提示词不能为空，每段最多 32000 字，仅允许换行控制符。")
    if size not in SIZES or quality not in QUALITIES:
        raise TransportError("provider_parameters", "当前连接器不支持该尺寸或质量。")
    if (kind == "text" and (size or quality)) or (kind != "text" and system):
        raise TransportError("provider_parameters", "模型类型与系统提示、尺寸或质量参数不兼容。")
    if type(refs) not in (tuple, list) or (kind != "edit" and refs):
        raise TransportError("provider_refs", "只有参考图编辑协议可发送图片。")
    refs = tuple(refs)
    if kind == "edit":
        if (not 1 <= len(refs) <= 4 or not all(type(p) is bytes for p in refs)
                or sum(map(len, refs)) > 2 * MAX_IMAGE or not all(_decode(p, png_only=True) for p in refs)):
            raise TransportError("provider_refs", "需要 1 至 4 张有效 PNG，单张至多 16 MiB，合计至多 32 MiB。")
    obj = dict(base=base, url=base + "/" + ROUTES[kind], kind=kind, model=model,
               prompt=prompt, size=size, quality=quality, system=system, refs=refs)
    # Hash logical fields and ordered reference bytes, never the random MIME boundary.
    obj["digest"] = digest(dict(obj, protocol="openai.v1.single.1", refs=[sha(p) for p in refs]))
    return obj


def encode_body(obj):
    if "protocol" in obj:
        from . import gemini
        if obj["protocol"] != gemini.PROTOCOL:
            raise TransportError("provider_protocol", "请求缺少受支持的编码器。")
        return gemini.encode_body(obj)
    if obj["kind"] == "text":
        messages = []
        if obj["system"]:
            messages.append({"role": "system", "content": obj["system"]})
        messages.append({"role": "user", "content": obj["prompt"]})
        fields = dict(model=obj["model"], messages=messages)
    else:
        fields = dict(model=obj["model"], prompt=obj["prompt"], n=1)
        for name in ("size", "quality"):
            if obj[name]:
                fields[name] = obj[name]
    if obj["kind"] != "edit":
        return "application/json", encode(fields).encode("utf-8")

    boundary = "Atelier-" + secrets.token_hex(24)
    output = BytesIO()
    for name, value in fields.items():
        output.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
                     f'{value}\r\n'.encode("utf-8"))
    for i, data in enumerate(obj["refs"], 1):
        output.write(f'--{boundary}\r\nContent-Disposition: form-data; name="image[]"; '
                     f'filename="reference-{i}.png"\r\nContent-Type: image/png\r\n\r\n'.encode("ascii"))
        output.write(data)
        output.write(b"\r\n")
    output.write(f"--{boundary}--\r\n".encode("ascii"))
    return f"multipart/form-data; boundary={boundary}", output.getvalue()


def _echo(value, key):
    return key.lower() in value.lower() or _SECRET.search(value)


def safe_id(value, key):
    if type(value) is str and re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", value) and not _echo(value, key):
        return value
    return None


def _numbers(obj, names):
    if type(obj) is not dict:
        return {}
    return {k: n for k, n in obj.items() if k in names and type(n) is int and 0 <= n < 2**53}


def _usage(obj):
    clean = _numbers(obj, _TOKEN_FIELDS)
    if type(obj) is dict:
        for field in ("input_tokens_details", "output_tokens_details",
                      "prompt_tokens_details", "completion_tokens_details"):
            detail = _numbers(obj.get(field), _DETAIL_FIELDS)
            if detail:
                clean[field] = detail
    return clean


def _single(obj, name):
    items = obj.get(name)
    if type(items) is not list or len(items) != 1 or type(items[0]) is not dict:
        _unknown("provider_count", "供应商没有返回唯一的有效结果，请核对原单。")
    return items[0]


def decode_body(raw, kind, size, key):
    # A base64 image never needs a huge container of tiny fields. Bound JSON
    # fan-out before expanding a malformed body into millions of Python objects.
    if raw.count(b",") > 65536:
        _unknown("provider_json", "响应结构异常，请核对原单。")
    try:
        data = parse(raw)
    except Fault:
        data = None
    if type(data) is not dict or data.get("error") is not None:
        _unknown("provider_json", "供应商返回异常，无法确认结果，请核对原单。")
    result = {"usage": _usage(data.get("usage"))}
    if kind == "text":
        choice = _single(data, "choices")
        msg = choice.get("message")
        if (type(msg) is not dict or msg.get("role") != "assistant"
                or choice.get("finish_reason") != "stop" or msg.get("refusal")
                or msg.get("tool_calls") or msg.get("function_call") or not _text(msg.get("content"))):
            _unknown("provider_text", "需要完整、非空的助手文本，最多 32000 字。")
        if _echo(msg["content"], key):
            _unknown("provider_echo", "已拦截疑似凭据回显，请在供应商处核对。")
        result["text"] = msg["content"]
        return result

    entry = _single(data, "data")
    if entry.get("url") is not None:
        _unknown("provider_url", "仅接受内联图片，不会访问供应商返回的链接。")
    result.update(decode_image(entry.get("b64_json"), key, size=size))
    return result


def decode_image(b64, key, *, size="", mime=None):
    """Shared bounded inline image decoder. No data URLs or remote file references."""
    if type(b64) is not str or not 0 < len(b64) <= MAX_B64 or len(b64) % 4:
        _unknown("provider_base64", "缺少有效的内联 Base64 图片或图片过大。")
    try:
        blob = base64.b64decode(b64, validate=True)
    except ValueError:
        blob = b""
    if not blob or len(blob) > MAX_IMAGE:
        _unknown("provider_base64", "图片编码无效或超过 16 MiB。")
    if key.encode("ascii") in blob:
        _unknown("provider_echo", "已拦截疑似凭据回显，请在供应商处核对。")
    decoded = _decode(blob, key=key)
    if not decoded:
        _unknown("provider_image", "需要完整的单帧 PNG、JPEG 或 WebP，最长边 3200 像素。")
    fmt, image = decoded
    if mime is not None and mime != "image/" + fmt.lower():
        _unknown("provider_mime", "返回的图片类型与实际文件格式不符，请核对原单。")
    if size and size != "auto" and size != f"{image.width}x{image.height}":
        _unknown("provider_size", "供应商返回的尺寸与请求不符，请核对原单。")
    return dict(raw=blob, image=image, format=fmt)
