"""Gemini Developer API. Single-turn generateContent and read-only Models.List.

The payload builder never sees credentials. Directory data is evidence only:
it cannot change a destination, a model binding or an authorization.
"""
from __future__ import annotations

import base64
import math
import re

from .common import MAX_SIDE, Fault, digest, encode, parse, sha
from .wire_formats import (
    MAX_IMAGE, MAX_IMAGE_BODY, MAX_TEXT_BODY, TransportError, _decode, _echo, _numbers,
    _text, _unknown, decode_image, looks_like_key, safe_id,
)

from .capabilities import GOOGLE as PROTOCOL, RATIOS, RESOLUTIONS, supported_frame

ASPECT_RATIOS = RATIOS[1:]
IMAGE_SIZES = RESOLUTIONS[1:]
MAX_REQUEST_BYTES = 20_000_000  # conservative product limit for the complete UTF-8 request
MAX_DIRECTORY_BYTES = 2 * 1024 * 1024
PAGE_SIZE = 100
MAX_PAGES = 3
_PURPOSES = dict(actor="人物", wide="场景全景", close="局部", object="道具", style="画风")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,255}")
_USAGE = {
    "totalTokenCount", "promptTokenCount", "candidatesTokenCount", "thoughtsTokenCount",
    "cachedContentTokenCount", "toolUsePromptTokenCount",
}


def normalize_model(model):
    """Only one validated path segment; optionally accept the directory prefix."""
    if type(model) is str:
        name = model.removeprefix("models/")
        if (_NAME.fullmatch(name) and ".." not in name and not name.endswith(".")
                and not looks_like_key(name)):
            return name
    raise TransportError("provider_model", "请填写单个 Gemini 模型 ID，可带一层 models/ 前缀。")


def target(base, kind, model):
    if kind == "catalog":
        return base + "/models"
    if kind not in ("text", "image", "edit"):
        raise TransportError("provider_kind", "Google 原生连接不支持该操作。")
    return base + "/models/" + normalize_model(model) + ":generateContent"


def reference_labels(purposes):
    if (type(purposes) not in (list, tuple) or len(purposes) > 4
            or any(type(v) is not str or v not in _PURPOSES for v in purposes)):
        raise TransportError("provider_refs", "请检查每张参考图的用途。")
    return [f"参考图 {i}（{_PURPOSES[p]}）" for i, p in enumerate(purposes, 1)]


def _fields(kind, prompt, system, aspect_ratio, image_size, purposes, images):
    parts = [{"text": prompt}]
    for label, data in zip(reference_labels(purposes), images, strict=True):
        parts.extend(({"text": label}, {"inlineData": {"mimeType": "image/png", "data": data}}))
    body = {"contents": [{"role": "user", "parts": parts}]}
    if kind == "text":
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
    else:
        config = {}
        if aspect_ratio:
            config["aspectRatio"] = aspect_ratio
        if image_size:
            config["imageSize"] = image_size
        body["generationConfig"] = {"responseModalities": ["IMAGE"]}
        if config:
            body["generationConfig"]["imageConfig"] = config
    return body


def request_bytes(prompt, *, kind="image", system="", aspect_ratio="", image_size="", lengths=(), purposes=()):
    """Compute exact size before allocating base64 or accepting a reference set."""
    if kind not in ("text", "image", "edit"):
        raise TransportError("provider_kind", "Google 原生连接不支持该操作。")
    if not _text(prompt) or not (system == "" or _text(system)):
        raise TransportError("provider_prompt", "提示词不能为空，每段最多 32000 字，仅允许换行控制符。")
    if (aspect_ratio not in ("", *ASPECT_RATIOS) or image_size not in ("", *IMAGE_SIZES)
            or not supported_frame(aspect_ratio, image_size, kind)
            or (kind == "text" and (aspect_ratio or image_size)) or (kind != "text" and system)):
        raise TransportError("provider_parameters", "当前 Gemini 操作不支持这组画幅、分辨率或系统指令。")
    if (type(lengths) not in (list, tuple) or type(purposes) not in (list, tuple)
            or len(lengths) != len(purposes) or len(lengths) > 4 or bool(lengths) != (kind == "edit")
            or any(type(n) is not int or not 0 < n <= MAX_IMAGE for n in lengths)):
        raise TransportError("provider_refs", "参考编辑需 1 至 4 张有明确用途的 PNG，每张至多 16 MiB。")
    body = _fields(kind, prompt, system, aspect_ratio, image_size, purposes, [""] * len(lengths))
    total = len(encode(body).encode("utf-8")) + sum(4 * ((n + 2) // 3) for n in lengths)
    if total > MAX_REQUEST_BYTES:
        raise TransportError("provider_refs", "参考图编码后整份请求超过 20 MB，请减少图片或缩小文件。")
    return total


def prepare(base, kind, model, prompt, system, refs, aspect_ratio, image_size, purposes):
    model = normalize_model(model)
    if type(refs) not in (list, tuple) or len(refs) > 4 or not all(type(p) is bytes for p in refs):
        raise TransportError("provider_refs", "请使用已获准的 PNG 参考图。")
    total = request_bytes(prompt, kind=kind, system=system, aspect_ratio=aspect_ratio, image_size=image_size,
                          lengths=[len(p) for p in refs], purposes=purposes)
    if not all(_decode(p, png_only=True) for p in refs):
        raise TransportError("provider_refs", "参考图片损坏或不符合 PNG 要求。")
    obj = dict(base=base, protocol=PROTOCOL, url=target(base, kind, model), kind=kind, model=model,
               prompt=prompt, system=system, size="", quality="", aspect_ratio=aspect_ratio,
               image_size=image_size, refs=tuple(refs), purposes=tuple(purposes), bodyBytes=total)
    obj["digest"] = digest(dict(obj, refs=[sha(p) for p in refs]))
    return obj


def encode_body(obj):
    data = (base64.b64encode(p).decode("ascii") for p in obj["refs"])
    body = _fields(obj["kind"], obj["prompt"], obj["system"], obj["aspect_ratio"], obj["image_size"],
                   obj["purposes"], data)
    raw = encode(body).encode("utf-8")
    if not 0 < len(raw) == obj["bodyBytes"] <= MAX_REQUEST_BYTES:
        raise TransportError("provider_changed", "请求大小已变化，请重新预演。")
    return "application/json", raw


def _json(raw, limit):
    if 0 < len(raw) <= limit and raw.count(b",") <= 65536:
        try:
            obj = parse(raw)
        except Fault:
            obj = None
        if type(obj) is dict and obj.get("error") is None:
            return obj
    _unknown("provider_json", "Gemini 返回的 JSON 异常，请核对原单。")


def _final_parts(data):
    feedback = data.get("promptFeedback", {})
    if type(feedback) is not dict:
        _unknown("provider_json", "Gemini 提示反馈无效，请核对原单。")
    if feedback.get("blockReason"):
        _unknown("provider_blocked", "Gemini 拦截了请求内容，请核对原单与用量。")
    candidates = data.get("candidates")
    if type(candidates) is not list or len(candidates) != 1 or type(candidates[0]) is not dict:
        _unknown("provider_count", "Gemini 未返回唯一候选，请核对原单。")
    item = candidates[0]
    if item.get("finishReason") != "STOP":
        if item.get("finishReason") in ("SAFETY", "IMAGE_SAFETY", "PROHIBITED_CONTENT",
                                         "IMAGE_PROHIBITED_CONTENT", "BLOCKLIST", "RECITATION"):
            _unknown("provider_blocked", "Gemini 拦截了输出内容，请核对原单与用量。")
        _unknown("provider_finish", "Gemini 未正常结束生成，请核对原单。")
    content = item.get("content")
    if type(content) is not dict or content.get("role", "model") != "model":
        _unknown("provider_content", "缺少 Gemini 模型的最终内容。")
    parts = content.get("parts")
    if type(parts) is not list or not 0 < len(parts) <= 512:
        _unknown("provider_content", "Gemini 的返回片段为空或过多。")
    text, images = [], []
    for part in parts:
        if type(part) is not dict or type(part.get("thought", False)) is not bool:
            _unknown("provider_content", "Gemini 的返回片段无效。")
        if part.get("thought"):
            continue  # no reasoning or intermediate image goes into the archive
        if set(part) - {"text", "inlineData", "thought", "thoughtSignature", "partMetadata"}:
            _unknown("provider_content", "只接受 Gemini 最终文字和内联图片。")
        if "text" in part and "inlineData" not in part and type(part["text"]) is str:
            text.append(part["text"])
        elif "inlineData" in part and "text" not in part and type(part["inlineData"]) is dict:
            images.append(part["inlineData"])
        elif "thoughtSignature" not in part or "text" in part or "inlineData" in part:
            _unknown("provider_content", "无法识别 Gemini 最终片段。")
    return "".join(text), images


def _image_count(data):
    """Count reported final inline images, even for failures. Invalid structure is unknown."""
    items = data.get("candidates", [])
    if type(items) is not list:
        return None
    count = 0
    for item in items:
        if type(item) is not dict or type(item.get("content", {})) is not dict:
            return None
        parts = item.get("content", {}).get("parts", [])
        if type(parts) is not list:
            return None
        for p in parts:
            if type(p) is not dict or type(p.get("thought", False)) is not bool:
                return None
            if not p.get("thought") and type(p.get("inlineData")) is dict:
                mime = p["inlineData"].get("mimeType")
                if type(mime) is str and mime.startswith("image/"):
                    count += 1
    return count


MAX_AREA_PERCENT = 120
RATIO_PERCENT = 4


def output_level(spec):
    # A local acceptance bound, never used to add an unsupported imageSize field.
    return spec["image_size"] or ("1K" if spec["model"] == "gemini-2.5-flash-image" else "")


def bounds(spec):
    """Proof from the very same area and ratio bounds enforced on received pixels."""
    if spec.get("ratioBinding") and spec["ratioBinding"]["pending"]:
        cases = [bounds(dict(spec, ratioBinding=None, aspect_ratio=r)) for r in spec["ratioBinding"]["allowed"]]
        return tuple(map(max, zip(*cases)))
    level, ratio = output_level(spec), spec["aspect_ratio"]
    if not level or not ratio:
        return MAX_SIDE, MAX_SIDE
    x, y = map(int, ratio.split(":"))
    area = (1024 if level == "1K" else 2048)**2 * MAX_AREA_PERCENT
    # w² = wh * w/h. Use integer arithmetic to round the exact upper bound down.
    return (min(MAX_SIDE, math.isqrt(area * x * (100 + RATIO_PERCENT) // (10000 * y))),
            min(MAX_SIDE, math.isqrt(area * y // ((100 - RATIO_PERCENT) * x))))


def _check_dimensions(image, aspect_ratio, image_size):
    w, h = image.size
    if aspect_ratio:
        x, y = map(int, aspect_ratio.split(":"))
        # Google rounds target proportions to model-specific pixel grids.
        if abs(w * y - h * x) * 100 > RATIO_PERCENT * h * x:
            _unknown("provider_ratio", "返回图片比例与请求的画幅偏差超过 4%，请核对原单。")
    if image_size:
        area = (1024 if image_size == "1K" else 2048) ** 2
        if not 70 * area <= w * h * 100 <= MAX_AREA_PERCENT * area:
            _unknown("provider_size", "返回图片的像素量与所选分辨率档位不符，请核对原单。")


def decode_body(raw, kind, key, *, aspect_ratio="", image_size=""):
    data = _json(raw, MAX_TEXT_BODY if kind == "text" else MAX_IMAGE_BODY)
    request_id = safe_id(data.get("responseId"), key)
    usage = _numbers(data.get("usageMetadata"), _USAGE)
    count = _image_count(data)
    result = dict(requestId=request_id, usage=usage, images=count)
    reported = safe_id(data.get("modelVersion"), key)
    if reported:
        result["modelVersion"] = reported
    try:
        text, images = _final_parts(data)
        if _echo(text, key):
            _unknown("provider_echo", "已拦截疑似凭据回显，请在供应商处核对。")
        if kind == "text":
            if images or not _text(text):
                _unknown("provider_text", "文字改写需要完整非空的纯文字。")
            result["text"] = text
        else:
            if len(images) != 1:
                _unknown("provider_count", "Gemini 没有返回唯一的最终内联图，请核对原单与用量。")
            blob = images[0]
            mime = blob.get("mimeType")
            if mime not in ("image/png", "image/jpeg", "image/webp") or set(blob) - {"mimeType", "data", "displayName"}:
                _unknown("provider_mime", "Gemini 没有返回可接受的内联图片格式。")
            result.update(decode_image(blob.get("data"), key, mime=mime))
            _check_dimensions(result["image"], aspect_ratio, image_size)
        return result
    except TransportError as issue:
        issue.requestId = request_id
        issue.usage = usage
        issue.images = count
        raise


def _bad_directory():
    _unknown("provider_catalog", "模型目录数据不完整、有重复或包含异常字段。请保留原设置或手填模型。")


def decode_page(raw, key):
    """Return only known fields and a bounded opaque value for the next query."""
    data = _json(raw, MAX_DIRECTORY_BYTES)
    # A proto with an empty repeated field may serialize as {}. Do not
    # mistake an unrelated (e.g. OpenAI-format) response for an empty list.
    if data and "models" not in data and "nextPageToken" not in data:
        _bad_directory()
    models = data.get("models", [])
    token = data.get("nextPageToken", "")
    if (type(models) is not list or len(models) > PAGE_SIZE or type(token) is not str
            or (token and (not re.fullmatch(r"[A-Za-z0-9_./+=~-]{1,2048}", token) or _echo(token, key)))):
        _bad_directory()
    clean = []
    for entry in models:
        if type(entry) is not dict or type(entry.get("name")) is not str or not entry["name"].startswith("models/"):
            _bad_directory()
        name = entry["name"]
        if _echo(name, key):
            _bad_directory()
        try:
            model_id = normalize_model(name)
        except TransportError:
            _bad_directory()
        row = {"modelId": model_id, "name": name}
        for field in ("displayName", "version"):
            if field in entry:
                value = entry[field]
                if type(value) is not str or not value.isprintable() or len(value) > 256 or _echo(value, key):
                    _bad_directory()
                row[field] = value
        for field in ("inputTokenLimit", "outputTokenLimit"):
            if field in entry:
                value = entry[field]
                if type(value) is not int or not 0 < value < 2**53:
                    _bad_directory()
                row[field] = value
        if "supportedGenerationMethods" in entry:
            methods = entry["supportedGenerationMethods"]
            if (type(methods) is not list or len(methods) > 64
                    or any(type(m) is not str or not re.fullmatch("[a-zA-Z][a-zA-Z0-9_]{0,95}", m)
                           or _echo(m, key) for m in methods)):
                _bad_directory()
            row["supportedGenerationMethods"] = methods
        clean.append(row)
    return clean, token
