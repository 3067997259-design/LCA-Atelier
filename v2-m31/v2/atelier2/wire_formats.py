"""OpenAI Images, Chat Completions, Models List and shared inline image decoding."""
from __future__ import annotations

import base64
from io import BytesIO
import re
import secrets
import struct
import zlib

from PIL import Image

from .common import MAX_SIDE, Fault, digest, encode, parse, sha


MAX_TEXT = 32_000
MAX_IMAGE = 24 * 1024 * 1024
MAX_B64 = 4 * ((MAX_IMAGE + 2) // 3)
MAX_TEXT_BODY = 512 * 1024
MAX_IMAGE_BODY = MAX_B64 + 1024 * 1024
MAX_DIRECTORY_BYTES = 4 * 1024 * 1024
ROUTES = {
    "image": "images/generations",
    "text": "chat/completions",
    "vision_text": "chat/completions",
    "judge": "chat/completions",
    "edit": "images/edits",
    "catalog": "models",
}
_UNSAFE_TEXT = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\ud800-\udfff\u202a-\u202e\u2066-\u2069]")
_PARAM = re.compile(r"^[A-Za-z0-9x:._-]{1,32}$")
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
    """Structured error carrying concise user message and expandable diagnostics."""

    def __init__(self, code, message, state="unsent", http=None, request_id=None, detail=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.state = state
        self.http = http
        self.requestId = request_id
        self.detail = detail or {}
        self.usage = {}
        self.images = None


def _unknown(code, message, detail=None):
    raise TransportError(code, message, "unknown", 200, detail=detail)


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
        return raw.endswith(b"\xff\xd9")
    elif raw[:4] == b"RIFF" and raw[8:12] == b"WEBP" and len(raw) >= 30:
        if int.from_bytes(raw[4:8], "little") + 8 != len(raw):
            return False
        kind = raw[12:16]
        if kind == b"VP8X" and not raw[20] & 2:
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
            for field in (*im.info.keys(), *im.info.values()):
                if key and ((isinstance(field, str) and key in field)
                            or (isinstance(field, bytes) and key.encode("ascii") in field)):
                    _unknown("provider_echo", "响应图片包含异常凭据信息，已拦截。")
            if im.has_transparency_data:
                rgba = im.convert("RGBA")
                rgb = Image.new("RGB", im.size, "white")
                rgb.paste(rgba, mask=rgba.getchannel("A"))
            else:
                rgb = im.convert("RGB")
            rgb.info.clear()
            return fmt, rgb
    except (OSError, ValueError, SyntaxError, RuntimeError, TypeError, EOFError, OverflowError,
            KeyError, IndexError, struct.error, zlib.error, Image.DecompressionBombError):
        return None


def looks_like_key(value):
    """Keep common accidental credential pastes out of visible configuration."""
    return isinstance(value, str) and _SECRET.search(value) is not None


def prepare_fields(base, kind, model, prompt, size, quality, system, refs, *,
                   max_refs=8, mask=None, seed=None, temperature=None,
                   send_b64_format=False, local_endpoint=False):
    if type(kind) is not str or kind not in ("image", "text", "vision_text", "edit", "judge"):
        raise TransportError("provider_kind", "不支持的调用类型。")
    if (type(model) is not str or not 0 < len(model) <= 256 or model != model.strip()
            or not model.isprintable() or looks_like_key(model)):
        raise TransportError("provider_model", "模型 ID 格式无效。")
    if not _text(prompt) or not (system == "" or _text(system)):
        raise TransportError("provider_prompt", "提示词不能为空，且最多 32000 字。")
    if (size and (type(size) is not str or not _PARAM.fullmatch(size))) or (
            quality and (type(quality) is not str or not _PARAM.fullmatch(quality))):
        raise TransportError("provider_parameters", "尺寸或质量参数格式无效。")
    is_chat = kind in ("text", "vision_text", "judge")
    if (is_chat and (size or quality)) or (not is_chat and system):
        raise TransportError("provider_parameters", "参数与当前操作类型不匹配。")
    if seed is not None and (type(seed) is not int or not 0 <= seed <= 2_147_483_647):
        raise TransportError("provider_parameters", "随机种子须为 0–2147483647 整数。")
    if temperature is not None and (type(temperature) not in (int, float) or not 0.0 <= float(temperature) <= 2.0):
        raise TransportError("provider_parameters", "温度参数须在 0.0–2.0 之间。")
    needs_refs = kind in ("edit", "judge", "vision_text")
    if type(refs) not in (tuple, list) or (not needs_refs and refs):
        raise TransportError("provider_refs", "只有参考图编辑、多模态改写或视觉评审支持附带图片。")
    refs = tuple(refs)
    cap = min(max(int(max_refs or 8), 1), 14)
    if needs_refs:
        if (not 1 <= len(refs) <= cap or not all(type(p) is bytes for p in refs)
                or sum(map(len, refs)) > 2 * MAX_IMAGE or not all(_decode(p, png_only=True) for p in refs)):
            raise TransportError("provider_refs", f"附带图片需为 1–{cap} 张有效 PNG。")
    if mask is not None:
        if kind != "edit" or type(mask) is not bytes or not _decode(mask, png_only=True):
            raise TransportError("provider_refs", "局部重绘蒙版须为有效的 PNG 图像，且仅限编辑模式使用。")
    obj = dict(base=base, url=base + "/" + ROUTES[kind], kind=kind, model=model,
               prompt=prompt, size=size, quality=quality, system=system, refs=refs)
    if cap != 8:
        obj["max_refs"] = cap
    if mask is not None:
        obj["mask"] = mask
    if seed is not None:
        obj["seed"] = int(seed)
    if temperature is not None:
        obj["temperature"] = float(temperature)
    if send_b64_format:
        obj["send_b64_format"] = True
    if local_endpoint:
        obj["local_endpoint"] = True
    digest_payload = dict(
        {k: v for k, v in obj.items() if k != "mask"},
        protocol="openai.v1.single.1",
        refs=[sha(p) for p in refs],
        **({"mask": sha(mask)} if mask is not None else {}),
    )
    obj["digest"] = digest(digest_payload)
    return obj


def encode_body(obj):
    if "protocol" in obj:
        from . import gemini
        if obj["protocol"] != gemini.PROTOCOL:
            raise TransportError("provider_protocol", "缺少对应的协议编码器。")
        return gemini.encode_body(obj)
    if obj["kind"] == "text":
        messages = []
        if obj["system"]:
            messages.append({"role": "system", "content": obj["system"]})
        messages.append({"role": "user", "content": obj["prompt"]})
        fields = dict(model=obj["model"], messages=messages)
        if obj.get("temperature") is not None:
            fields["temperature"] = obj["temperature"]
        if obj.get("seed") is not None:
            fields["seed"] = obj["seed"]
    elif obj["kind"] in ("judge", "vision_text"):
        messages = []
        if obj["system"]:
            messages.append({"role": "system", "content": obj["system"]})
        content = [{"type": "text", "text": obj["prompt"]}]
        for raw_png in obj["refs"]:
            b64 = base64.b64encode(raw_png).decode("ascii")
            content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
        messages.append({"role": "user", "content": content})
        fields = dict(model=obj["model"], messages=messages)
        if obj.get("temperature") is not None:
            fields["temperature"] = obj["temperature"]
        if obj.get("seed") is not None:
            fields["seed"] = obj["seed"]
    else:
        fields = dict(model=obj["model"], prompt=obj["prompt"], n=1)
        for name in ("size", "quality"):
            if obj[name]:
                fields[name] = obj[name]
        if obj.get("seed") is not None:
            fields["seed"] = obj["seed"]
        if obj.get("send_b64_format"):
            fields["response_format"] = "b64_json"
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
    if obj.get("mask") is not None:
        output.write(f'--{boundary}\r\nContent-Disposition: form-data; name="mask"; '
                     f'filename="mask.png"\r\nContent-Type: image/png\r\n\r\n'.encode("ascii"))
        output.write(obj["mask"])
        output.write(b"\r\n")
    output.write(f"--{boundary}--\r\n".encode("ascii"))
    return f"multipart/form-data; boundary={boundary}", output.getvalue()


def _echo(value, key):
    return bool(key and value and key.lower() in value.lower()) or bool(value and _SECRET.search(value))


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
    if type(items) is not list or len(items) < 1 or type(items[0]) is not dict:
        _unknown("provider_count", "模型未返回有效结果。")
    return items[0]


def decode_openai_models(raw, key):
    """Parse OpenAI /v1/models (and optional OpenRouter/gateway metadata)."""
    if not 0 < len(raw) <= MAX_DIRECTORY_BYTES:
        _unknown("provider_catalog", "模型列表响应体积异常。")
    try:
        data = parse(raw)
    except Fault:
        _unknown("provider_catalog", "模型列表不是有效的 JSON。")
    items = data.get("data") if isinstance(data, dict) else None
    if not isinstance(items, list):
        _unknown("provider_catalog", "服务返回的模型列表缺少 data 字段。")
    clean, seen = [], set()
    for entry in items[:1000]:
        if not isinstance(entry, dict):
            continue
        mid = entry.get("id")
        if (type(mid) is not str or not 0 < len(mid) <= 256 or mid != mid.strip()
                or not mid.isprintable() or _echo(mid, key) or mid in seen):
            continue
        seen.add(mid)
        row = {"modelId": mid, "name": mid}
        display = entry.get("name")
        if type(display) is str and 0 < len(display) <= 256 and display.isprintable() and not _echo(display, key):
            row["displayName"] = display
        owner = entry.get("owned_by")
        if type(owner) is str and 0 < len(owner) <= 128 and owner.isprintable() and not _echo(owner, key):
            row["ownedBy"] = owner
        ctx = entry.get("context_length") or entry.get("context_window")
        if type(ctx) is int and 0 < ctx < 2**53:
            row["inputTokenLimit"] = ctx
        arch = entry.get("architecture")
        if isinstance(arch, dict):
            for field, target in (("input_modalities", "inputModalities"), ("output_modalities", "outputModalities")):
                vals = arch.get(field)
                if isinstance(vals, list) and all(type(v) is str and len(v) <= 32 for v in vals):
                    row[target] = vals[:12]
        sup = entry.get("supported_parameters")
        if isinstance(sup, list) and all(type(v) is str and len(v) <= 48 for v in sup):
            row["supportedParameters"] = sup[:64]
        clean.append(row)
    return clean


def decode_body(raw, kind, size, key):
    if raw.count(b",") > 65536:
        _unknown("provider_json", "响应结构异常。")
    try:
        data = parse(raw)
    except Fault:
        data = None
    if type(data) is not dict or data.get("error") is not None:
        err = data.get("error") if isinstance(data, dict) else None
        msg = err.get("message") if isinstance(err, dict) else None
        safe_msg = msg[:160] if isinstance(msg, str) and not _echo(msg, key) else ""
        _unknown("provider_json", f"服务返回错误：{safe_msg}" if safe_msg else "服务返回了错误响应。")
    result = {"usage": _usage(data.get("usage"))}
    if kind in ("text", "vision_text", "judge"):
        choice = _single(data, "choices")
        msg = choice.get("message")
        if (type(msg) is not dict or msg.get("role") != "assistant"
                or msg.get("refusal") or msg.get("tool_calls") or msg.get("function_call")
                or not _text(msg.get("content"))):
            _unknown("provider_text", "模型未返回有效文字内容。")
        if _echo(msg["content"], key):
            _unknown("provider_echo", "响应内容包含异常凭据信息，已拦截。")
        result["text"] = msg["content"]
        return result

    entry = _single(data, "data")
    if entry.get("url") is not None and not entry.get("b64_json"):
        _unknown("provider_url", "接口返回了外链而非内联图片，暂不支持直接抓取外链。")
    result.update(decode_image(entry.get("b64_json"), key, size=size))
    return result


def decode_image(b64, key, *, size="", mime=None):
    """Shared bounded inline image decoder."""
    if type(b64) is not str or not 0 < len(b64) <= MAX_B64 or len(b64) % 4:
        _unknown("provider_base64", "响应缺少有效的图片数据或体积超限。")
    try:
        blob = base64.b64decode(b64, validate=True)
    except ValueError:
        blob = b""
    if not blob or len(blob) > MAX_IMAGE:
        _unknown("provider_base64", "图片解码失败或超过 24 MiB 上限。")
    if key and key.encode("ascii") in blob:
        _unknown("provider_echo", "响应图片包含异常凭据信息，已拦截。")
    decoded = _decode(blob, key=key)
    if not decoded:
        _unknown("provider_image", f"图片无法解码或超过最长边 {MAX_SIDE}px 上限。")
    fmt, image = decoded
    if mime is not None and mime != "image/" + fmt.lower():
        _unknown("provider_mime", "返回的图片格式与声明类型不符。")
    out = dict(raw=blob, image=image, format=fmt)
    if size and size != "auto" and size != f"{image.width}x{image.height}":
        out["sizeNote"] = f"实际返回 {image.width}×{image.height}"
    return out
