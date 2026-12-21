"""Gemini Developer API. Single-turn generateContent and Models.List."""
from __future__ import annotations

import base64
import math
import re

from .common import MAX_SIDE, Fault, digest, encode, parse, sha
from .wire_formats import (
    MAX_IMAGE, MAX_IMAGE_BODY, MAX_TEXT_BODY, TransportError, _decode, _echo, _numbers,
    _text, _unknown, decode_image, looks_like_key, safe_id,
)

from .capabilities import GOOGLE as PROTOCOL

MAX_REQUEST_BYTES = 32_000_000
MAX_DIRECTORY_BYTES = 4 * 1024 * 1024
PAGE_SIZE = 100
MAX_PAGES = 3
MAX_REFS = 8
HARD_MAX_REFS = 14
_PURPOSES = dict(
    actor="人物", body="全身服设", face="面部特写", expression="表情特写", detail="局部细节",
    wide="场景全景", close="局部", medium="中景", lighting="光影时段",
    object="道具", style="画风", draft="构图底稿", mask="重绘蒙版", candidate="匿名候选图",
)
_CUSTOM_PURPOSE = re.compile(r"^[a-z][a-z0-9_]{1,23}$")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,255}")
_RATIO = re.compile(r"^[1-9][0-9]?:[1-9][0-9]?$")
_LEVEL = re.compile(r"^[A-Za-z0-9._-]{1,16}$")
_USAGE = {
    "totalTokenCount", "promptTokenCount", "candidatesTokenCount", "thoughtsTokenCount",
    "cachedContentTokenCount", "toolUsePromptTokenCount",
}


def normalize_model(model):
    """Only one validated path segment; optionally accept the directory prefix."""
    if type(model) is str and model == model.strip():
        name = model.removeprefix("models/")
        if (_NAME.fullmatch(name) and ".." not in name and not name.endswith(".")
                and not looks_like_key(name)):
            return name
    raise TransportError("provider_model", "Gemini 模型 ID 格式无效。")


def target(base, kind, model):
    if kind == "catalog":
        return base + "/models"
    if kind not in ("text", "vision_text", "image", "edit", "judge"):
        raise TransportError("provider_kind", "不支持的 Gemini 操作类型。")
    return base + "/models/" + normalize_model(model) + ":generateContent"


def _valid_purpose_token(v) -> bool:
    return type(v) is str and (v in _PURPOSES or bool(_CUSTOM_PURPOSE.fullmatch(v)))


def reference_labels(purposes, *, max_refs=MAX_REFS, inline_labels=()):
    cap = min(max(int(max_refs or MAX_REFS), 1), HARD_MAX_REFS)
    if (type(purposes) not in (list, tuple) or len(purposes) > cap
            or any(not _valid_purpose_token(v) for v in purposes)):
        raise TransportError("provider_refs", "参考图用途参数无效。")
    if inline_labels:
        if (type(inline_labels) not in (list, tuple) or len(inline_labels) != len(purposes)
                or any(not _text(lbl) or len(lbl) > 200 or looks_like_key(lbl) for lbl in inline_labels)):
            raise TransportError("provider_refs", "参考图内联说明无效。")
        return list(inline_labels)
    return [f"参考图 {i}（{_PURPOSES.get(p, p)}）" for i, p in enumerate(purposes, 1)]


def _fields(kind, prompt, system, aspect_ratio, image_size, purposes, images, *,
            max_refs=MAX_REFS, inline_labels=(), seed=None, temperature=None):
    parts = [{"text": prompt}]
    for label, data in zip(reference_labels(purposes, max_refs=max_refs, inline_labels=inline_labels), images, strict=True):
        parts.extend(({"text": label}, {"inlineData": {"mimeType": "image/png", "data": data}}))
    body = {"contents": [{"role": "user", "parts": parts}]}
    gen_cfg = {}
    if seed is not None:
        gen_cfg["seed"] = int(seed)
    if temperature is not None:
        gen_cfg["temperature"] = float(temperature)
    if kind in ("text", "vision_text", "judge"):
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if gen_cfg:
            body["generationConfig"] = gen_cfg
    else:
        config = {}
        if aspect_ratio:
            config["aspectRatio"] = aspect_ratio
        if image_size:
            config["imageSize"] = image_size
        gen_cfg["responseModalities"] = ["IMAGE"]
        if config:
            gen_cfg["imageConfig"] = config
        body["generationConfig"] = gen_cfg
    return body


def request_bytes(prompt, *, kind="image", system="", aspect_ratio="", image_size="", lengths=(), purposes=(),
                  max_refs=MAX_REFS, inline_labels=(), seed=None, temperature=None):
    """Compute exact size before allocating base64 or accepting a reference set."""
    if kind not in ("text", "vision_text", "image", "edit", "judge"):
        raise TransportError("provider_kind", "不支持的 Gemini 操作类型。")
    if not _text(prompt) or not (system == "" or _text(system)):
        raise TransportError("provider_prompt", "提示词不能为空，且最多 32000 字。")
    if ((aspect_ratio and not _RATIO.fullmatch(aspect_ratio))
            or (image_size and not _LEVEL.fullmatch(image_size))
            or (kind in ("text", "vision_text", "judge") and (aspect_ratio or image_size))
            or (kind not in ("text", "vision_text", "judge") and system)):
        raise TransportError("provider_parameters", "画幅比例或分辨率格式无效。")
    if seed is not None and (type(seed) is not int or not 0 <= seed <= 2_147_483_647):
        raise TransportError("provider_parameters", "随机种子须为 0–2147483647 整数。")
    if temperature is not None and (type(temperature) not in (int, float) or not 0.0 <= float(temperature) <= 2.0):
        raise TransportError("provider_parameters", "温度参数须在 0.0–2.0 之间。")
    cap = min(max(int(max_refs or MAX_REFS), 1), HARD_MAX_REFS)
    needs_refs = kind in ("edit", "judge", "vision_text")
    if (type(lengths) not in (list, tuple) or type(purposes) not in (list, tuple)
            or len(lengths) != len(purposes) or len(lengths) > cap or bool(lengths) != needs_refs
            or any(type(n) is not int or not 0 < n <= MAX_IMAGE for n in lengths)):
        raise TransportError("provider_refs", f"参考图/评审图需 1–{cap} 张 PNG，每张不超过 24 MiB。")
    body = _fields(kind, prompt, system, aspect_ratio, image_size, purposes, [""] * len(lengths),
                   max_refs=cap, inline_labels=inline_labels, seed=seed, temperature=temperature)
    total = len(encode(body).encode("utf-8")) + sum(4 * ((n + 2) // 3) for n in lengths)
    if total > MAX_REQUEST_BYTES:
        raise TransportError("provider_refs", "参考图编码后请求超过 32 MB，请减少张数或压缩图片。")
    return total


def prepare(base, kind, model, prompt, system, refs, aspect_ratio, image_size, purposes, *,
            max_refs=MAX_REFS, inline_labels=(), seed=None, temperature=None, local_endpoint=False):
    model = normalize_model(model)
    cap = min(max(int(max_refs or MAX_REFS), 1), HARD_MAX_REFS)
    if type(refs) not in (list, tuple) or len(refs) > cap or not all(type(p) is bytes for p in refs):
        raise TransportError("provider_refs", "参考图数据无效。")
    total = request_bytes(prompt, kind=kind, system=system, aspect_ratio=aspect_ratio, image_size=image_size,
                          lengths=[len(p) for p in refs], purposes=purposes, max_refs=cap,
                          inline_labels=inline_labels, seed=seed, temperature=temperature)
    if not all(_decode(p, png_only=True) for p in refs):
        raise TransportError("provider_refs", "参考图片损坏或格式异常。")
    obj = dict(base=base, protocol=PROTOCOL, url=target(base, kind, model), kind=kind, model=model,
               prompt=prompt, system=system, size="", quality="", aspect_ratio=aspect_ratio,
               image_size=image_size, refs=tuple(refs), purposes=tuple(purposes), bodyBytes=total)
    if cap != MAX_REFS:
        obj["max_refs"] = cap
    if inline_labels:
        obj["inline_labels"] = tuple(inline_labels)
    if seed is not None:
        obj["seed"] = int(seed)
    if temperature is not None:
        obj["temperature"] = float(temperature)
    if local_endpoint:
        obj["local_endpoint"] = True
    obj["digest"] = digest(dict(obj, refs=[sha(p) for p in refs]))
    return obj


def encode_body(obj):
    data = (base64.b64encode(p).decode("ascii") for p in obj["refs"])
    body = _fields(
        obj["kind"], obj["prompt"], obj["system"], obj["aspect_ratio"], obj["image_size"],
        obj["purposes"], data,
        max_refs=obj.get("max_refs", MAX_REFS),
        inline_labels=obj.get("inline_labels", ()),
        seed=obj.get("seed"),
        temperature=obj.get("temperature"),
    )
    raw = encode(body).encode("utf-8")
    if not 0 < len(raw) == obj["bodyBytes"] <= MAX_REQUEST_BYTES:
        raise TransportError("provider_changed", "请求内容已变化，请重试。")
    return "application/json", raw


def _json(raw, limit):
    if 0 < len(raw) <= limit and raw.count(b",") <= 65536:
        try:
            obj = parse(raw)
        except Fault:
            obj = None
        if type(obj) is dict and obj.get("error") is None:
            return obj
    _unknown("provider_json", "Gemini 返回的 JSON 格式异常。")


def _final_parts(data):
    feedback = data.get("promptFeedback", {})
    if type(feedback) is not dict:
        _unknown("provider_json", "Gemini 提示反馈格式异常。")
    if feedback.get("blockReason"):
        _unknown("provider_blocked", "请求被内容策略拦截。")
    candidates = data.get("candidates")
    if type(candidates) is not list or len(candidates) != 1 or type(candidates[0]) is not dict:
        _unknown("provider_count", "Gemini 单次请求需恰好一份候选结果。")
    item = candidates[0]
    if item.get("finishReason") != "STOP":
        reason = item.get("finishReason")
        if reason in ("SAFETY", "IMAGE_SAFETY", "PROHIBITED_CONTENT",
                      "IMAGE_PROHIBITED_CONTENT", "BLOCKLIST", "RECITATION"):
            _unknown("provider_blocked", f"生成结果被安全策略拦截（{reason}）。")
        _unknown("provider_finish", "生成提前结束或未提供明确的完成标志。")
    content = item.get("content")
    if type(content) is not dict or content.get("role", "model") != "model":
        _unknown("provider_content", "响应缺少模型输出内容。")
    parts = content.get("parts")
    if type(parts) is not list or not 0 < len(parts) <= 512:
        _unknown("provider_content", "响应输出片段为空。")
    text, images = [], []
    for part in parts:
        if type(part) is not dict or type(part.get("thought", False)) is not bool:
            _unknown("provider_content", "响应片段格式异常。")
        if part.get("thought"):
            continue
        if "text" in part and "inlineData" not in part and type(part["text"]) is str:
            text.append(part["text"])
        elif "inlineData" in part and "text" not in part and type(part["inlineData"]) is dict:
            images.append(part["inlineData"])
    return "".join(text), images


def _image_count(data):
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
    return spec.get("image_size") or ("1K" if spec.get("model") == "gemini-2.5-flash-image" else "")


def bounds(spec):
    if spec.get("ratioBinding") and spec["ratioBinding"]["pending"]:
        cases = [bounds(dict(spec, ratioBinding=None, aspect_ratio=r)) for r in spec["ratioBinding"]["allowed"]]
        return tuple(map(max, zip(*cases))) if cases else (MAX_SIDE, MAX_SIDE)
    level, ratio = output_level(spec), spec.get("aspect_ratio", "")
    if not level or not ratio or not _RATIO.fullmatch(ratio):
        return MAX_SIDE, MAX_SIDE
    base = {"1K": 1024, "2K": 2048, "4K": 4096}.get(level.upper(), 2048)
    x, y = map(int, ratio.split(":"))
    area = base**2 * MAX_AREA_PERCENT
    return (min(MAX_SIDE, math.isqrt(area * x * (100 + RATIO_PERCENT) // (10000 * y))),
            min(MAX_SIDE, math.isqrt(area * y // ((100 - RATIO_PERCENT) * x))))


def _dimension_note(image, aspect_ratio, image_size):
    w, h = image.size
    notes = []
    if aspect_ratio and _RATIO.fullmatch(aspect_ratio):
        x, y = map(int, aspect_ratio.split(":"))
        if abs(w * y - h * x) * 100 > 6 * h * x:
            notes.append(f"实际比例 {w}×{h}（请求 {aspect_ratio}）")
    return " · ".join(notes)


def decode_body(raw, kind, key, *, aspect_ratio="", image_size=""):
    data = _json(raw, MAX_TEXT_BODY if kind in ("text", "vision_text", "judge") else MAX_IMAGE_BODY)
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
            _unknown("provider_echo", "响应包含异常凭据信息，已拦截。")
        if kind in ("text", "vision_text", "judge"):
            if images or not _text(text):
                _unknown("provider_text", "文字模型未返回有效文本。")
            result["text"] = text
        else:
            if len(images) != 1:
                _unknown("provider_count", "单图工作流需恰好一张最终图片。")
            blob = images[0]
            mime = blob.get("mimeType")
            if mime not in ("image/png", "image/jpeg", "image/webp"):
                _unknown("provider_mime", "不支持的图片格式。")
            result.update(decode_image(blob.get("data"), key, mime=mime))
            note = _dimension_note(result["image"], aspect_ratio, image_size)
            if note:
                result["dimensionNote"] = note
        return result
    except TransportError as issue:
        issue.requestId = request_id
        issue.usage = usage
        issue.images = count
        raise


def _bad_directory():
    _unknown("provider_catalog", "模型列表格式异常，无法解析。")


def decode_page(raw, key, *, received=False):
    """Parse Gemini /v1beta/models page."""
    data = _json(raw, MAX_DIRECTORY_BYTES)
    if received and key and key.encode("ascii") in raw:
        _bad_directory()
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
            continue
        name = entry["name"]
        if _echo(name, key):
            continue
        try:
            model_id = normalize_model(name)
        except TransportError:
            continue
        row = {"modelId": model_id, "name": name}
        for field in ("displayName", "version"):
            if field in entry:
                value = entry[field]
                if type(value) is str and value.isprintable() and len(value) <= 256 and not _echo(value, key):
                    row[field] = value
        for field in ("inputTokenLimit", "outputTokenLimit"):
            if field in entry:
                value = entry[field]
                if type(value) is int and 0 < value < 2**53:
                    row[field] = value
        if "supportedGenerationMethods" in entry and type(entry["supportedGenerationMethods"]) is list:
            methods = [m for m in entry["supportedGenerationMethods"][:64]
                       if type(m) is str and re.fullmatch("[a-zA-Z][a-zA-Z0-9_]{0,95}", m) and not _echo(m, key)]
            row["supportedGenerationMethods"] = methods
        clean.append(row)
    if received and models and not clean:
        _bad_directory()
    return clean, token
