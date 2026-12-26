"""Strict M3.0 RC1 lca.scene/1 & legacy request contract validation.

Offline pure validator matching docs/atelier-v2-lca-interface.md and
docs/atelier-v2-lca-contract/scene-v1.schema.json exactly.
"""
from __future__ import annotations

import math
import re

from .common import (
    ALIAS,
    MAX_REQUEST,
    RESERVED,
    Fault,
    check,
    check_request,
    fail,
    identifier,
    parse,
)

SCENE_SCHEMA = "lca.scene/1"
SNAPSHOT_V2_SCHEMA = "visual-snapshot/2"
PROTOCOL_VERSION = "atelier.render/1"

EXT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,95}\Z")
WORKSPACE_ID = re.compile(r"[0-9a-f]{32}\Z")
RELEASE_ID = re.compile(r"V[1-9][0-9]{0,9}\Z")
UNSAFE_MULTILINE = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\ud800-\udfff\u202a-\u202e\u2066-\u2069]")
UNSAFE_SINGLELINE = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff\u202a-\u202e\u2066-\u2069]")

TOP_KEYS = {"schema", "workflow", "target", "request", "scene", "camera", "characters"}
SNAPSHOT_V2_TOP_KEYS = {"schema", "workflow", "target", "snapshot"}
TARGET_KEYS = {"workspace_id", "release", "epoch", "mode"}
SCENE_REQUIRED = {"world_id", "branch_id", "event_id", "id", "revision"}
SCENE_ALLOWED = SCENE_REQUIRED | {"place", "time", "encounter"}
CHAR_REQUIRED = {"id", "visible"}
CHAR_ALLOWED = CHAR_REQUIRED | {"action", "outfit"}


def _int_range(value, low: int, high: int, label: str, code: str = "bad_scene") -> int:
    # Reject booleans (isinstance(True, int) is True) and floats (1.0 / 1e2)
    check(type(value) is int and low <= value <= high, f"{label}须为 {low} 至 {high} 的整数", code)
    return value


def _ext_id(value, label: str, code: str = "bad_scene") -> str:
    check(
        type(value) is str and bool(EXT_ID.fullmatch(value)) and value not in RESERVED,
        f"{label}格式无效，限 1–96 位 ASCII 标识字符",
        code,
    )
    return value


def _singleline(value, limit: int, label: str, code: str = "bad_scene") -> str:
    check(
        type(value) is str and 0 < len(value) <= limit and bool(value.strip())
        and not UNSAFE_SINGLELINE.search(value),
        f"{label}须为 1–{limit} 字的单行有效文本",
        code,
    )
    return value


def _request_text(value) -> str:
    check(
        type(value) is str and 0 < len(value) <= MAX_REQUEST and bool(value.strip())
        and not UNSAFE_MULTILINE.search(value)
        and value.count("\n") < 128 and len(value.encode("utf-8")) <= 32768,
        "request 须为 1–8192 字、最多 128 行、UTF-8 不超 32 KiB 的有效文本",
        "bad_text",
    )
    return value


def parse_raw_json(raw: bytes) -> dict:
    """Parse strict UTF-8 without BOM, rejecting duplicate keys, NaN/Inf, and non-object roots."""
    check(isinstance(raw, (bytes, bytearray)) and 0 < len(raw) <= 524288,
          "请求正文长度无效或超过 512 KiB", "bad_length")
    check(not raw.startswith(b"\xef\xbb\xbf"), "不接受 UTF-8 BOM", "bad_json")
    obj = parse(raw)
    check(type(obj) is dict, "请求正文必须为 JSON 对象", "bad_json")
    return obj


def validate_scene_v1(body: dict, *, require_target: bool = True) -> dict:
    """Validate lca.scene/1 strictly per RC1 schema & semantic invariants.

    When require_target=False (author draft trial in Studio), target may be omitted.
    """
    check(type(body) is dict, "请求须为 JSON 对象", "bad_scene")
    schema = body.get("schema")
    check(schema == SCENE_SCHEMA, "不支持的场景契约版本", "unsupported_schema")

    allowed = TOP_KEYS if require_target else TOP_KEYS
    extra = set(body) - allowed
    check(not extra, f"请求含未开放顶层字段：{','.join(sorted(extra))}", "extra_field")

    required = TOP_KEYS if require_target else (TOP_KEYS - {"target", "workflow"})
    missing = required - set(body)
    check(not missing, f"场景请求缺少必填字段：{','.join(sorted(missing))}", "bad_scene")

    if "workflow" in body or require_target:
        wf = body.get("workflow")
        check(type(wf) is str and wf == ALIAS, "没有该入口的调用权限", "forbidden", 403)

    _request_text(body["request"])

    if "target" in body:
        t = body["target"]
        check(type(t) is dict and set(t) == TARGET_KEYS, "target 字段不完整或含多余键", "bad_scene")
        check(type(t["workspace_id"]) is str and bool(WORKSPACE_ID.fullmatch(t["workspace_id"])),
              "target.workspace_id 无效", "bad_scene")
        check(type(t["release"]) is str and bool(RELEASE_ID.fullmatch(t["release"])),
              "target.release 无效", "bad_scene")
        _int_range(t["epoch"], 1, 2_147_483_647, "target.epoch", "bad_scene")
        check(t["mode"] in ("local", "external"), "target.mode 须为 local 或 external", "bad_scene")

    sc = body["scene"]
    check(type(sc) is dict, "scene 须为对象", "bad_scene")
    check(not (set(sc) - SCENE_ALLOWED), "scene 含未定义字段", "bad_scene")
    check(SCENE_REQUIRED <= set(sc), "scene 缺少必填字段", "bad_scene")
    for k in ("world_id", "branch_id", "event_id", "id"):
        _ext_id(sc[k], f"scene.{k}", "bad_scene")
    _int_range(sc["revision"], 1, 2_147_483_647, "scene.revision", "bad_scene")
    if "place" in sc:
        _ext_id(sc["place"], "scene.place", "bad_scene")
    if "time" in sc:
        _singleline(sc["time"], 64, "scene.time", "bad_scene")
    if "encounter" in sc:
        _int_range(sc["encounter"], 1, 9999, "scene.encounter", "bad_scene")

    chars = body["characters"]
    check(type(chars) is list and len(chars) <= 8, "characters 须为 0–8 项数组", "bad_scene")
    char_map: dict[str, dict] = {}
    for idx, ch in enumerate(chars):
        check(type(ch) is dict, f"characters[{idx}] 须为对象", "bad_scene")
        check(not (set(ch) - CHAR_ALLOWED), f"characters[{idx}] 含未定义字段", "bad_scene")
        check(CHAR_REQUIRED <= set(ch), f"characters[{idx}] 缺少必填字段", "bad_scene")
        cid = _ext_id(ch["id"], f"characters[{idx}].id", "bad_scene")
        check(cid not in char_map, f"characters 中角色 ID 重复：{cid}", "bad_scene")
        check(type(ch["visible"]) is bool, f"characters[{idx}].visible 须为布尔值", "bad_scene")
        if "action" in ch:
            _singleline(ch["action"], 240, f"characters[{idx}].action", "bad_scene")
        if "outfit" in ch:
            _ext_id(ch["outfit"], f"characters[{idx}].outfit", "bad_scene")
        char_map[cid] = ch

    cam = body["camera"]
    check(type(cam) is dict, "camera 须为对象", "bad_scene")
    persp = cam.get("perspective")
    if persp == "first_person":
        check(set(cam) == {"perspective", "observer"}, "first_person 需要且仅需要 observer 字段", "bad_scene")
        obs = _ext_id(cam["observer"], "camera.observer", "bad_scene")
        check(obs in char_map and char_map[obs]["visible"] is False,
              "first_person 观察者必须在 characters 中且 visible=false", "bad_scene")
    elif persp == "third_person":
        check(set(cam) == {"perspective"}, "third_person 不允许包含 observer 字段", "bad_scene")
    else:
        fail("camera.perspective 须为 first_person 或 third_person", "bad_scene")

    return body


def validate_snapshot_v2_order(body: dict, *, require_target: bool = True) -> dict:
    """Validate a capability-negotiated `visual-snapshot/2` public order envelope."""
    check(type(body) is dict, "请求须为 JSON 对象", "bad_scene")
    check(body.get("schema") == SNAPSHOT_V2_SCHEMA, "不支持的场景契约版本", "unsupported_schema")

    extra = set(body) - SNAPSHOT_V2_TOP_KEYS
    check(not extra, f"请求含未开放顶层字段：{','.join(sorted(extra))}", "extra_field")

    required = SNAPSHOT_V2_TOP_KEYS if require_target else (SNAPSHOT_V2_TOP_KEYS - {"target", "workflow"})
    missing = required - set(body)
    check(not missing, f"场景请求缺少必填字段：{','.join(sorted(missing))}", "bad_scene")

    if "workflow" in body or require_target:
        wf = body.get("workflow")
        check(type(wf) is str and wf == ALIAS, "没有该入口的调用权限", "forbidden", 403)

    if "target" in body:
        t = body["target"]
        check(type(t) is dict and set(t) == TARGET_KEYS, "target 字段不完整或含多余键", "bad_scene")
        check(type(t["workspace_id"]) is str and bool(WORKSPACE_ID.fullmatch(t["workspace_id"])),
              "target.workspace_id 无效", "bad_scene")
        check(type(t["release"]) is str and bool(RELEASE_ID.fullmatch(t["release"])),
              "target.release 无效", "bad_scene")
        _int_range(t["epoch"], 1, 2_147_483_647, "target.epoch", "bad_scene")
        check(t["mode"] in ("local", "external"), "target.mode 须为 local 或 external", "bad_scene")

    snap = body.get("snapshot")
    check(type(snap) is dict and snap.get("format") == SNAPSHOT_V2_SCHEMA,
          "snapshot 须为有效的 visual-snapshot/2 对象", "bad_scene")
    from .scenelab_exchange import import_snapshot_v2, resolve_snapshot_v2_distribution
    from .scenelab_compile import compile_scene
    try:
        dist_policy, rc1_compat = resolve_snapshot_v2_distribution(snap)
        doc = import_snapshot_v2(snap)
        compiled = compile_scene(doc, distribution_policy=dist_policy, rc1_compat=rc1_compat)
    except Fault as err:
        fail(str(err), "bad_scene", 422)
    check(compiled.get("ready", False), "visual-snapshot/2 编译校验未通过", "bad_scene")
    if "target" in body and body["target"]["mode"] == "external":
        check(
            compiled.get("externalAllowed", False),
            "该 visual-snapshot/2 快照受 local_only 隐私策略限制，禁止提交到外发公开入口。",
            "scene_restricted",
            403,
        )
    return body


def project_snapshot_v2_order(body: dict) -> dict:
    """Compile and project a validated `visual-snapshot/2` envelope into SceneInput / resolve_scene metadata."""
    from .scenelab_exchange import import_snapshot_v2, resolve_snapshot_v2_distribution
    from .scenelab_compile import compile_scene
    snap = body["snapshot"]
    dist_policy, rc1_compat = resolve_snapshot_v2_distribution(snap)
    doc = import_snapshot_v2(snap)
    compiled = compile_scene(doc, distribution_policy=dist_policy, rc1_compat=rc1_compat)
    scope = snap["scope"]
    moment = snap["moment"]
    sc = snap["scene"]
    view = snap["view"]
    observer_ext = view.get("observer") if view["mode"] == "first_person" else None
    characters = []
    for ent in snap.get("entities", []):
        if ent.get("role") != "person":
            continue
        is_obs = observer_ext is not None and ent["id"] == observer_ext
        vis = False if is_obs else bool(ent.get("visible", True))
        rec = {"id": ent["id"], "visible": vis}
        if ent.get("name"):
            rec["name"] = ent["name"]
        characters.append(rec)
    if observer_ext and all(c["id"] != observer_ext for c in characters):
        characters.insert(0, {"id": observer_ext, "visible": False})
    camera = (
        {"perspective": "first_person", "observer": observer_ext}
        if view["mode"] == "first_person"
        else {"perspective": "third_person"}
    )
    return {
        "world_id": scope["world"],
        "branch_id": scope["branch"],
        "event_id": moment["event"],
        "scene_id": sc["id"],
        "revision": sc["revision"],
        "place": sc["place"],
        "time": sc.get("daypart") or moment.get("local_time", ""),
        "camera": camera,
        "characters": characters,
        "request": snap["request"],
        "distributionPolicy": compiled.get("distributionPolicy", dist_policy),
        "rc1Compat": compiled.get("rc1Compat", rc1_compat),
        "doc": doc,
        "compiled": compiled,
    }


def validate_public_body(body: dict, *, require_target: bool = True) -> tuple[str, dict]:
    """Validate legacy, lca.scene/1, or visual-snapshot/2 request body. Returns (schema_tag, body)."""
    check(type(body) is dict, "请求须为 JSON 对象", "bad_json")
    if "schema" in body:
        if body.get("schema") == SNAPSHOT_V2_SCHEMA:
            return SNAPSHOT_V2_SCHEMA, validate_snapshot_v2_order(body, require_target=require_target)
        return SCENE_SCHEMA, validate_scene_v1(body, require_target=require_target)
    return "legacy", check_request(body)


def is_scene_request(body: dict) -> bool:
    return isinstance(body, dict) and body.get("schema") == SCENE_SCHEMA


def is_snapshot_v2_request(body: dict) -> bool:
    return isinstance(body, dict) and body.get("schema") == SNAPSHOT_V2_SCHEMA


def is_structured_scene_request(body: dict) -> bool:
    return isinstance(body, dict) and body.get("schema") in (SCENE_SCHEMA, SNAPSHOT_V2_SCHEMA)
