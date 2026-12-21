"""Hot-updatable external model capability registry with family matching & auto-learning."""
from __future__ import annotations

from fnmatch import fnmatchcase
import json
from pathlib import Path
import re

from .common import MAX_SIDE, PRODUCT, atomic, check, digest, encode, parse, plain

OPENAI = "openai-v1-inline/1"
GOOGLE = "gemini-v1beta/1"
DATE = "2026-12-17"
EDITION = "2026.12.17.2"
RATIOS = ("", "1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9", "4:1", "1:4")
RESOLUTIONS = ("", "1K", "2K", "4K")
SIZES = ("", "auto", "1024x1024", "1536x1024", "1024x1536")
QUALITIES = ("", "auto", "low", "medium", "high")
EXCLUDED_FRAMES = []
_RATIO_RE = re.compile(r"^[1-9][0-9]?:[1-9][0-9]?$")
_TOKEN_RE = re.compile(r"^[A-Za-z0-9x:._-]{1,32}$")
OPTIONS = {
    "size": ("sizes", "尺寸", SIZES),
    "quality": ("qualities", "质量", QUALITIES),
    "aspect_ratio": ("aspect_ratios", "画幅", RATIOS),
    "image_size": ("image_sizes", "分辨率", RESOLUTIONS),
}
LIMITS = {
    GOOGLE: dict(name="Google Gemini 原生", base="https://generativelanguage.googleapis.com/v1beta",
                 sizes=[""], qualities=[""], aspect_ratios=list(RATIOS), image_sizes=list(RESOLUTIONS),
                 max_refs=8, notes="支持文生图、多图参考编辑与文字改写。"),
    OPENAI: dict(name="OpenAI 兼容", base="https://api.openai.com/v1",
                 sizes=list(SIZES), qualities=list(QUALITIES), aspect_ratios=[""], image_sizes=[""],
                 max_refs=8, notes="支持官方 OpenAI 及兼容中转服务。"),
}
FIELD_INFO = {
    "aspect_ratio": dict(field="imageConfig.aspectRatio", unit="宽:高", summary="目标画幅比例"),
    "image_size": dict(field="imageConfig.imageSize", unit="分辨率档位", summary="输出像素档位（1K / 2K / 4K）"),
    "size": dict(field="size", unit="像素", summary="输出宽×高像素"),
    "quality": dict(field="quality", unit="质量档位", summary="生成质量档位"),
}
for _protocol, _limits in LIMITS.items():
    _limits.update(
        auth="x-goog-api-key" if _protocol == GOOGLE else "Authorization Bearer",
        version=_protocol, maxSide=MAX_SIDE, maxBytes=24 * 1024 * 1024,
        excludedFrames=[],
        conditions=[],
        fields={key: dict(FIELD_INFO[key], type="string", default="", omit="", values=_limits[k])
                for key, (k, _, _) in OPTIONS.items() if len(_limits[k]) > 1},
    )


def _catalog_file() -> Path:
    return PRODUCT / "capabilities.json"


def _override_file(home: Path | None) -> Path | None:
    return (home / "capabilities.override.json") if home else None


def load_catalog(home: Path | None = None) -> dict:
    """Load built-in capabilities.json merged with optional workspace overrides."""
    base_data = {"version": EDITION, "families": [], "defaults": {}}
    path = _catalog_file()
    if path.is_file():
        try:
            loaded = parse(path.read_bytes())
            if isinstance(loaded, dict):
                base_data = loaded
        except Exception:
            pass
    overrides = {"models": {}, "verified": {}}
    ov_path = _override_file(home)
    if ov_path and ov_path.is_file():
        try:
            loaded = parse(ov_path.read_bytes())
            if isinstance(loaded, dict):
                overrides["models"] = loaded.get("models") or {}
                overrides["verified"] = loaded.get("verified") or {}
        except Exception:
            pass
    return {"catalog": base_data, "overrides": overrides}


def save_override(home: Path, protocol: str, model_id: str, patch: dict, *, verified: bool = False):
    """Persist user custom options or runtime-verified options in workspace override file."""
    ov_path = _override_file(home)
    if not ov_path:
        return
    data = load_catalog(home)["overrides"]
    bucket = "verified" if verified else "models"
    key = f"{protocol}::{model_id}"
    entry = dict(data[bucket].get(key) or {})
    for k, v in patch.items():
        if isinstance(v, list):
            merged = list(entry.get(k) or [])
            for item in v:
                if item not in merged:
                    merged.append(item)
            entry[k] = merged
        elif v is not None:
            entry[k] = v
    data[bucket][key] = entry
    atomic(ov_path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"), replace=True)


def match_family(protocol: str, model_id: str, home: Path | None = None) -> dict | None:
    """Find best matching family rule from capabilities.json."""
    low = (model_id or "").lower().removeprefix("models/")
    families = load_catalog(home)["catalog"].get("families", [])
    for rule in families:
        if rule.get("protocol") != protocol:
            continue
        for pat in rule.get("match", []):
            if fnmatchcase(low, pat.lower()):
                return rule
    return None


def infer_model(protocol: str, model_id: str, discovered: dict | None = None, home: Path | None = None) -> dict:
    """Infer full model capability profile from /models metadata + capabilities.json + overrides."""
    discovered = discovered or {}
    clean_id = (model_id or "").strip().removeprefix("models/")
    bundle = load_catalog(home)
    rule = match_family(protocol, clean_id, home)
    key = f"{protocol}::{clean_id}"
    custom = bundle["overrides"]["models"].get(key) or {}
    verified = bundle["overrides"]["verified"].get(key) or {}

    # Modality inference: discovered outputModalities > family rule > model name heuristic
    out_mods = [m.lower() for m in discovered.get("outputModalities", []) if isinstance(m, str)]
    if "image" in out_mods:
        cap = "image"
    elif out_mods and "text" in out_mods and "image" not in out_mods:
        cap = "text"
    elif rule:
        cap = rule.get("capability", "text")
    else:
        low = clean_id.lower()
        cap = "image" if any(k in low for k in ("image", "banana", "imagen", "dall-e", "flux", "seedream", "kolors")) else "text"
    if custom.get("capability") in ("image", "text", "edit"):
        cap = custom["capability"]
    elif any(k in custom or k in verified for k in ("aspect_ratios", "image_sizes", "sizes", "qualities")):
        cap = "image"

    is_image = cap in ("image", "edit")
    base_limit = LIMITS[protocol]
    out = {
        "protocol": protocol,
        "modelId": clean_id,
        "name": discovered.get("displayName") or (rule["label"] if rule and rule.get("match") != ["*"] else clean_id),
        "capability": "image" if is_image else "text",
        "context": discovered.get("inputTokenLimit") or (rule.get("context") if rule else None),
        "max_refs": (custom.get("max_refs") if "max_refs" in custom else
                     verified.get("max_refs") if "max_refs" in verified else
                     rule.get("max_refs", 4) if (rule and is_image) else (4 if is_image else 0)),
        "notes": custom.get("notes") or (rule.get("notes", "") if rule else ""),
        "source": "override" if custom else ("catalog" if rule else "discovered"),
        "verified": verified,
    }
    for opt_key, (list_name, _, default_vals) in OPTIONS.items():
        if not is_image or opt_key not in base_limit["fields"]:
            out[list_name] = [""]
            continue
        vals = list(custom.get(list_name) or (rule.get(list_name) if rule and list_name in rule else base_limit[list_name]))
        if "" not in vals:
            vals.insert(0, "")
        for v in verified.get(list_name, []):
            if v not in vals:
                vals.append(v)
        out[list_name] = vals
    return out


def supported_frame(ratio, level, operation="*"):
    return True


def receiver(conn):
    return digest([conn["id"], conn["protocol"], conn["base"]])


def _valid_option(key: str, value: str) -> bool:
    if value == "":
        return True
    if type(value) is not str:
        return False
    if key == "aspect_ratio":
        return bool(_RATIO_RE.fullmatch(value))
    return bool(_TOKEN_RE.fullmatch(value))


def metadata(model, conn):
    is_image = model["capability"] in ("image", "edit")
    allowed = {n: dict(defn, values=model.get(OPTIONS[n][0], [""]), canOmit="" in model.get(OPTIONS[n][0], [""]))
               for n, defn in LIMITS[conn["protocol"]]["fields"].items()} if is_image else {}
    model.update(fields=allowed,
                 referenceTypes=["image/png"] if (is_image and model.get("max_refs", 0) > 0) else [],
                 endpointHash=receiver(conn))


_DATA = (
    (GOOGLE, "gemini-3.1-flash-image", "Nano Banana 2 · Gemini 3.1 Flash Image", 131072, 6,
     "支持文生图与参考图编辑，可选比例与 1K/2K/4K。"),
    (GOOGLE, "gemini-3-pro-image", "Nano Banana 3 Pro · Gemini 3 Pro Image", 131072, 8,
     "支持文生图与多图参考编辑，支持 4K 与扩展画幅。"),
    (GOOGLE, "gemini-2.5-flash-image", "Nano Banana · Gemini 2.5 Flash Image", 65536, 3,
     "支持文生图与参考图编辑，可指定画幅比例。"),
    (GOOGLE, "gemini-3.6-flash", "Gemini 3.6 Flash · 文字", 1048576, 0,
     "提示词改写与结构化构图输出。"),
    (OPENAI, "gpt-image-1.5", "GPT Image 1.5", 32768, 6,
     "OpenAI 图像生成与多图参考编辑。"),
    (OPENAI, "gpt-5-mini", "GPT-5 Mini · 文字", 128000, 0,
     "提示词改写与结构化构图输出。"),
)


def _profile(proto, model_id, label, context, refs, info):
    inferred = infer_model(proto, model_id)
    cap = "image" if refs > 0 else "text"
    values = dict(LIMITS[proto])
    values.update(
        protocol=proto, modelId=model_id, name=label, capability=cap,
        context=context, price=None, asOf=DATE, edition=EDITION,
        inputs=["text", "image"] if refs > 0 else ["text"],
        output="text" if cap == "text" else "image",
        source="", max_refs=refs, skills=[], notes=info,
        sizes=inferred["sizes"], qualities=inferred["qualities"],
        aspect_ratios=inferred["aspect_ratios"], image_sizes=inferred["image_sizes"],
    )
    values["fields"] = {n: dict(defn, values=values[OPTIONS[n][0]], canOmit=True)
                        for n, defn in values["fields"].items() if len(values[OPTIONS[n][0]]) > 1}
    values["referenceTypes"] = ["image/png"] if refs > 0 else []
    values.pop("base", None)
    return values


PROFILES = [_profile(*row) for row in _DATA]


def define(model, conn, home: Path | None = None, *, manual=False):
    """Validate & enrich a model profile without hard-blocking newly released ratios/resolutions."""
    proto, name, op = conn["protocol"], model["modelId"], model["capability"]
    check(op in ("text", "image", "edit"), "不支持的模型类型。", "capability")
    is_image = op in ("image", "edit")
    inferred = infer_model(proto, name, home=home)
    builtin = bool(model.get("builtin", False))
    profile = next((p for p in PROFILES if (p["protocol"], p["modelId"]) == (proto, name)), None)
    if not is_image and proto == OPENAI:
        model.update(sizes=[""], qualities=[""])
    for opt_key, (list_name, label, _) in OPTIONS.items():
        if not is_image or opt_key not in LIMITS[proto]["fields"]:
            model[list_name] = [""]
            continue
        default_list = inferred[list_name]
        values = default_list if list_name not in model else model[list_name]
        check(type(values) is list and 1 <= len(values) <= 32
              and all(_valid_option(opt_key, v) for v in values),
              f"{label}选项格式无效。", "capability")
        dedup = []
        for v in values:
            if v not in dedup:
                dedup.append(v)
        model[list_name] = dedup
    default_refs = inferred["max_refs"] if is_image else 0
    maximum = model.get("max_refs", default_refs)
    check(type(maximum) is int and 0 <= maximum <= 14, "参考图上限需在 0–14 之间。", "capability")
    model.update(
        max_refs=maximum if is_image else 0,
        builtin=builtin,
        protocol=proto,
        price=None,
        declared="builtin" if builtin else "manual" if manual else inferred["source"],
        profile=profile,
        edition=EDITION,
        declaredAtRev=conn["rev"],
        inputs=["text", "image"] if (is_image and maximum > 0) else ["text"],
        output="text" if not is_image else "image",
        context=model.get("context") or inferred.get("context"),
        notes=model.get("notes") or inferred.get("notes", ""),
    )
    metadata(model, conn)


def resolve(model, preset, overrides):
    """Resolve effective parameters: node override > preset default > provider default."""
    values, sources = {}, {}
    preset = preset or {}
    overrides = overrides or {}
    for key, (choices, label, _) in OPTIONS.items():
        node = overrides.get(key, "")
        default = preset.get(key, "")
        allowed = model.get(choices, [""])
        check(type(default) is str and (not default or default in allowed),
              f"预设中的{label}「{default}」与当前模型不兼容，请先调整预设。", "capability")
        val = "" if node == "omit" else node or default
        # New options can be declared on the model, never implicitly by a preset
        # or a node override. An empty value omits the parameter on the wire.
        check(type(val) is str and (not val or val in allowed),
              f"{label}「{val}」不在当前模型的可用范围内。请调整参数或核对模型能力。", "capability")
        values[key] = val
        sources[key] = "omit" if node == "omit" else "node" if node else "preset" if default else "default"
    return values, sources


def describe(model):
    protocol = model.get("protocol", OPENAI)
    names = ("declared", "profile", "context", "price", "inputs", "output", "edition", "declaredAtRev",
             "endpointHash", "fields", "referenceTypes", "skills", "notes")
    info = {k: model.get(k) for k in names}
    is_image = model["capability"] in ("image", "edit")
    info.update(modelId=model["modelId"], protocol=protocol, capability=model["capability"],
                excludedFrames=[], conditions=[],
                maxSide=LIMITS[protocol]["maxSide"], maxBytes=LIMITS[protocol]["maxBytes"],
                max_refs=model.get("max_refs", 4 if is_image else 0),
                **{k: model.get(k, [""]) for k, _, _ in OPTIONS.values()})
    return info
