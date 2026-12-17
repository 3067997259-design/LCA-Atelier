"""Versioned, offline model contracts shared by author clients and runtime.

Catalogue entries are suggestions. A saved model copies a restricted subset.
Discovery responses never widen the subset or confer permission to execute.
"""
from __future__ import annotations

from .common import check, digest

OPENAI = "openai-v1-inline/1"
GOOGLE = "gemini-v1beta/1"
DATE = "2026-12-17"
EDITION = "2026.12.17.1"
RATIOS = ("", "1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9")
RESOLUTIONS = ("", "1K", "2K")
SIZES = ("", "auto", "1024x1024", "1536x1024", "1024x1536")
QUALITIES = ("", "auto", "low", "medium", "high")
EXCLUDED_FRAMES = [
    dict(aspect_ratio="21:9", image_size="2K", operation="*"),
    dict(aspect_ratio="", image_size="2K", operation="edit"),
]
OPTIONS = {
    "size": ("sizes", "尺寸", SIZES),
    "quality": ("qualities", "质量", QUALITIES),
    "aspect_ratio": ("aspect_ratios", "画幅", RATIOS),
    "image_size": ("image_sizes", "分辨率", RESOLUTIONS),
}
LIMITS = {
    GOOGLE: dict(name="Google Gemini 原生", base="https://generativelanguage.googleapis.com/v1beta",
                 sizes=[""], qualities=[""], aspect_ratios=list(RATIOS), image_sizes=list(RESOLUTIONS),
                 max_refs=4, notes="单次请求，实际输出张数与金额未知。画室保守禁用 2K 超宽画幅及 4K 以上。"),
    OPENAI: dict(name="OpenAI 兼容", base="https://api.openai.com/v1",
                 sizes=list(SIZES), qualities=list(QUALITIES), aspect_ratios=[""], image_sizes=[""],
                 max_refs=4, notes="单张内联图，尺寸和质量按服务实际支持选用。"),
}
FIELD_INFO = {
    "aspect_ratio": dict(field="imageConfig.aspectRatio", unit="宽:高", summary="目标宽高比，接收容差 4%"),
    "image_size": dict(field="imageConfig.imageSize", unit="分辨率档位", summary="整图像素量档位，与质量无关"),
    "size": dict(field="size", unit="像素", summary="宽 x 高，auto 为请求供应商决定"),
    "quality": dict(field="quality", unit="质量档位", summary="auto 为请求供应商决定"),
}
for _protocol, _limits in LIMITS.items():
    _limits.update(
        auth="x-goog-api-key" if _protocol == GOOGLE else "Authorization Bearer",
        version=_protocol, maxSide=3200, maxBytes=16*1024*1024,
        excludedFrames=EXCLUDED_FRAMES if _protocol == GOOGLE else [],
        conditions=(["2K 不可与 21:9 同用", "2K 参考图编辑需指定画幅，或连接上游画幅",
                     "整份请求不能超过 20,000,000 字节"]
                    if _protocol == GOOGLE else ["一份响应只能有一张最终内联图片"]),
        fields={key: dict(FIELD_INFO[key], type="string", default="", omit="", values=_limits[k])
                for key, (k, _, _) in OPTIONS.items() if len(_limits[k]) > 1},
    )


def supported_frame(ratio, level, operation="*"):
    return not any(rule["operation"] in ("*", operation) and rule["aspect_ratio"] == ratio
                   and rule["image_size"] == level for rule in EXCLUDED_FRAMES)


def receiver(conn):
    return digest([conn["id"], conn["protocol"], conn["base"]])


def metadata(model, conn):
    allowed = {n: dict(defn, values=model[OPTIONS[n][0]], canOmit="" in model[OPTIONS[n][0]])
               for n, defn in LIMITS[conn["protocol"]]["fields"].items()} if model["capability"] != "text" else {}
    model.update(fields=allowed, referenceTypes=["image/png"] if model["capability"] == "edit" else [],
                 endpointHash=receiver(conn))


_IMAGE_DOC = "https://aistudio.google.com/docs/image-generation?generate-content=true"
_OPENAI_DOC = "https://developers.openai.com/api/reference/resources/images/methods/"
_DATA = (
    (GOOGLE, "gemini-3.1-flash-image", "Nano Banana 2 · Gemini 3.1 Flash Image",
     131072, 4, _IMAGE_DOC, "画幅可选，支持 1K 和 2K。"),
    (GOOGLE, "gemini-2.5-flash-image", "Nano Banana · Gemini 2.5 Flash Image",
     65536, 3, _IMAGE_DOC, "可指定比例，不发送分辨率。计划 2027-03-15 停用，使用前核对。"),
    (GOOGLE, "gemini-3-pro-image", "Nano Banana Pro · Gemini 3 Pro Image",
     65536, 4, _IMAGE_DOC, "可指定比例与分辨率，注意账户费用。"),
    (GOOGLE, "gemini-3.6-flash", "Gemini 3.6 Flash · 文字",
     1048576, 0, "https://aistudio.google.com/docs/models/gemini-3.6-flash", "单轮改写，只取最终文字。"),
    (GOOGLE, "gemini-3.5-flash", "Gemini 3.5 Flash · 旧别名，服务转往 3.6",
     1048576, 0, "https://aistudio.google.com/docs/models/gemini-3.5-flash",
     "Google 已弃用此别名并自动转至 gemini-3.6-flash。新预设请选择 3.6。"),
    (OPENAI, "gpt-image-1.5", "GPT Image 1.5", None, 4, _OPENAI_DOC + "generate/",
     "本机仅支持单张内联图，参数按模型及实际服务核实。"),
)


def _profile(proto, model, label, context, refs, url, info, kind):
    values = dict(LIMITS[proto])
    if proto == OPENAI and kind == "edit":
        url = _OPENAI_DOC + "edit/"
    if model == "gemini-2.5-flash-image":
        values["image_sizes"] = [""]
    if kind == "text":
        values.update({key: [""] for key, _, _ in OPTIONS.values()})
    values.update(protocol=proto, modelId=model, name=label, capability=kind,
                  context=context, price=None, asOf=DATE, edition=EDITION,
                  inputs=["text", "image"] if kind == "edit" else ["text"],
                  output="text" if kind == "text" else "image", source=url,
                  max_refs=refs if kind == "edit" else 0, skills=[], notes=info)
    values["fields"] = {n: dict(defn, values=values[OPTIONS[n][0]], canOmit=True)
                        for n, defn in values["fields"].items() if len(values[OPTIONS[n][0]]) > 1}
    values["referenceTypes"] = ["image/png"] if kind == "edit" else []
    values.pop("base")
    return values


PROFILES = [_profile(*row, kind) for row in _DATA
            for kind in (("image", "edit") if row[4] else ("text",))]


def define(model, conn):
    """Validate declared controls against a conservative local and known-model cap."""
    proto, name, op = conn["protocol"], model["modelId"], model["capability"]
    known = [p for p in PROFILES if (p["protocol"], p["modelId"]) == (proto, name)]
    profile = next((p for p in known if p["capability"] == op), None)
    check(not known or profile, "内置型号不支持此操作，请核对模型 ID 和用途。", "capability")
    builtin = model.get("builtin", False)
    check(type(builtin) is bool and (not builtin or profile), "所选内置档案不适用，请重新选择。", "capability")
    limits = profile or LIMITS[proto]
    # M2 submitted its OpenAI image choices with text model forms. Keep its
    # normalization on that single legacy input; never forward them to text.
    if op == "text" and proto == OPENAI:
        model.update(sizes=[""], qualities=[""])
    for key, label, _ in OPTIONS.values():
        allowed = [""] if op == "text" else limits[key]
        values = (allowed if builtin else [""]) if key not in model else model[key]
        check(type(values) is list and 1 <= len(values) <= len(allowed)
              and all(type(v) is str and v in allowed for v in values) and len(set(values)) == len(values),
              f"{label}超出所选模型或适配器的范围，请重新声明。", "capability")
        model[key] = [v for v in allowed if v in values]
    if proto == GOOGLE:
        check(any(supported_frame(r, level, op) for r in model["aspect_ratios"] for level in model["image_sizes"]),
              "画幅与分辨率没有可用组合。请选择支持的比例或更低分辨率。", "capability")
    metadata(model, conn)
    upper = limits["max_refs"] if op == "edit" else 0
    maximum = model.get("max_refs", upper)
    check(type(maximum) is int and int(op == "edit") <= maximum <= upper,
          f"当前操作最多支持 {upper} 张参考图，请核对声明。", "capability")
    model.update(max_refs=maximum, builtin=builtin, protocol=proto, price=None,
                 declared="builtin" if builtin else "manual", profile=profile if builtin else None,
                 edition=EDITION, declaredAtRev=conn["rev"],
                 inputs=["text", "image"] if op == "edit" else ["text"],
                 output="text" if op == "text" else "image",
                 context=profile["context"] if builtin else None)


def resolve(model, preset, overrides):
    """An empty node setting inherits. 'omit' explicitly removes a preset field."""
    values, sources = {}, {}
    for key, (choices, label, _) in OPTIONS.items():
        node = overrides.get(key, "")
        default = preset.get(key, "")
        allowed = model.get(choices, [""])
        check(default in allowed, f"预设的{label}不在本模型声明范围内。", "capability")
        values[key] = "" if node == "omit" else node or default
        check(values[key] in allowed, f"{label}不在模型声明范围内，请重新选择。", "capability")
        sources[key] = "omit" if node == "omit" else "node" if node else "preset" if default else "default"
    check(supported_frame(values["aspect_ratio"], values["image_size"]),
          "画室暂不开放 2K 超宽画幅。请选择 1K 或其他比例。", "capability")
    return values, sources


def describe(model):
    protocol = model.get("protocol", OPENAI)
    names = ("declared", "profile", "context", "price", "inputs", "output", "edition", "declaredAtRev",
             "endpointHash", "fields", "referenceTypes", "skills")
    info = {k: model.get(k) for k in names}
    info.update(modelId=model["modelId"], protocol=protocol, capability=model["capability"],
                excludedFrames=LIMITS[protocol]["excludedFrames"], conditions=LIMITS[protocol]["conditions"],
                maxSide=LIMITS[protocol]["maxSide"], maxBytes=LIMITS[protocol]["maxBytes"],
                max_refs=model.get("max_refs", 4 if model["capability"] == "edit" else 0),
                **{k: model.get(k, [""]) for k, _, _ in OPTIONS.values()})
    return info
