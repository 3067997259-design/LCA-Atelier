"""M2.6 Composable Semantic Asset Library & Versioned Pure Deterministic Resolver.

- Entities: character / place / object / style with stable local ID, world scope,
  editable display name, aliases, tags, explicit outbound-vs-private descriptions,
  optimistic locking revisions, and world+branch-isolated external ID mappings.
- Asset Bindings: pin entity revision + exact material ID & version + purpose +
  outfit/variant + priority + status (candidate/adopted/default/disabled) + conditions.
- Pure Deterministic Resolver (m26.resolve/1): shared across preview, static checks,
  publish planning, atomic order intake, and NodeTool execution.
"""
from __future__ import annotations

import re
from typing import Any

from .common import (
    MAX_PROMPT,
    RESERVED,
    Fault,
    check,
    digest,
    encode,
    fail,
    fields,
    identifier,
    parse,
    text_value,
    uid,
    utc,
)
from .provider_data import (
    PURPOSES,
    PURPOSE_LABELS,
    bounded,
    material,
    purpose_label,
    setting,
    store,
    valid_purpose,
    verified,
)
from . import acg_layout
from .scene_contract import EXT_ID, SCENE_SCHEMA

RULE_VERSION = "m26.resolve/1"
ENTITY_KINDS = ("character", "place", "object", "style")
KIND_PURPOSES = {
    "character": ("actor", "body", "face", "expression", "detail"),
    "place": ("wide", "close", "medium", "lighting"),
    "object": ("object", "detail"),
    "style": ("style",),
}
BINDING_STATUSES = ("candidate", "adopted", "default", "disabled")
STATUS_RANK = {"default": 3, "adopted": 2, "candidate": 1, "disabled": 0}
MISSING_POLICIES = ("stop", "omit", "describe")
CLOSE_POLICIES = ("fallback_wide", "stop", "omit", "describe")
ORDER_POLICIES = ("actor-first", "place-first", "input-order", "priority", "face-first")
CHARACTER_SLOT_MODES = ("single", "adaptive")
SCOPE_MODES = ("frozen_bindings", "world_adopted")

_CLOSEUP_HINTS = (
    "书架", "架间", "近景", "特写", "细部", "书桌", "桌面", "窗台", "吧台", "柜台", "手部", "指尖",
    "aisle", "shelf", "shelves", "close-up", "closeup", "tabletop", "desk", "counter",
)
_INDOOR_HOME_PLACES = {"room", "bedroom", "dorm", "desk", "房间", "书桌", "卧室", "宿舍"}
_WINTER_CUES = ("冬", "雪", "十二月", "寒", "冷风", "围巾", "大衣", "winter", "december", "snow")
_UP_CUES = ("踮脚", "够书", "高处", "顶层", "仰", "抬头", "望向天空", "上层", "up", "tiptoe", "high")
_DOWN_CUES = ("低头", "俯", "翻书", "看书", "写字", "桌面", "书签", "垂眸", "down", "reading")
_SIDE_CUES = ("递", "接", "侧", "转身", "倚", "靠", "栏杆", "并肩", "走过", "profile", "side", "hand")
_RIGHT_FACING_CUES = ("站在左", "在左侧", "左边接", "朝右", "面向右", "向右")
_EXPR_CUE_MAP = (
    (("笑", "开心", "温柔", "smile", "happy"), ("smile", "浅笑", "开心", "温柔笑")),
    (("讶", "愣", "发现", "notice", "surprise"), ("notice", "微讶")),
    (("羞", "移开", "避开", "shy", "avert"), ("shy", "avert", "害羞")),
    (("担", "忧", "不安", "concern", "worry", "worried"), ("concern", "worried", "担心")),
    (("安心", "松气", "闭眼", "relief"), ("relief", "安心")),
    (("为难", "迟疑", "uneasy"), ("uneasy", "为难")),
    (("思", "想", "专注", "think", "focus"), ("think", "focus", "思考", "专注")),
)
_OBSERVER_PATTERNS = (
    re.compile(r"从\s*([^\s，。、；：]{1,16})\s*的视角"),
    re.compile(r"以\s*([^\s，。、；：]{1,16})\s*的视角"),
    re.compile(r"([^\s，。、；：]{1,16})\s*视角"),
)


def _ext_id_check(value: Any, label: str, *, allow_empty: bool = False) -> str:
    if allow_empty and value == "":
        return ""
    check(
        type(value) is str and bool(EXT_ID.fullmatch(value)) and value not in RESERVED,
        f"{label}须为 1–96 位 ASCII 标识（可含 . _ : -）",
        "bad_scene",
    )
    return value


def _clean_list(items: Any, label: str, *, limit: int = 24, item_len: int = 48) -> list[str]:
    check(type(items) is list and len(items) <= limit, f"{label}最多 {limit} 项")
    out, seen = [], set()
    for raw in items:
        s = text_value(raw, item_len, label).strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def _clean_mappings(items: Any) -> list[dict]:
    check(type(items) is list and len(items) <= 32, "外部 ID 映射最多 32 条")
    out, seen = [], set()
    for entry in items:
        check(type(entry) is dict, "映射项须为对象")
        fields(entry, ["externalId", "branchId"], ["externalId"], label="外部映射")
        ext_id = _ext_id_check(entry["externalId"], "外部 ID")
        branch = _ext_id_check(entry.get("branchId", ""), "分支 ID", allow_empty=True)
        key = (ext_id, branch)
        check(key not in seen, f"重复的外部映射 {ext_id} ({branch or '默认'})", "duplicate")
        seen.add(key)
        out.append({"externalId": ext_id, "branchId": branch})
    return out


def _allowed_purpose_for_kind(entity_kind: str, purpose: str) -> bool:
    if not valid_purpose(purpose):
        return False
    if purpose in KIND_PURPOSES.get(entity_kind, ()):
        return True
    prefixes = {
        "character": ("char_", "actor_", "face_", "body_", "expr_"),
        "place": ("place_", "bg_", "env_"),
        "object": ("obj_", "prop_"),
        "style": ("style_",),
    }.get(entity_kind, ())
    return purpose.startswith(prefixes)


def _clean_conditions(obj: Any) -> dict:
    if obj is None:
        return {}
    check(type(obj) is dict, "适用条件须为对象")
    fields(obj, ["shot", "perspective", "branchId", "time", "tags"], label="适用条件")
    out: dict[str, Any] = {}
    if "shot" in obj and obj["shot"]:
        check(obj["shot"] in ("wide", "close", "medium", "any"), "镜头条件无效")
        out["shot"] = obj["shot"]
    if "perspective" in obj and obj["perspective"]:
        check(obj["perspective"] in ("first_person", "third_person", "any"), "视角条件无效")
        out["perspective"] = obj["perspective"]
    if "branchId" in obj and obj["branchId"]:
        out["branchId"] = _ext_id_check(obj["branchId"], "分支条件")
    if "time" in obj and obj["time"]:
        t_raw = [obj["time"]] if isinstance(obj["time"], str) else obj["time"]
        out["time"] = _clean_list(t_raw, "时段条件", limit=8, item_len=32)
    if "tags" in obj and obj["tags"]:
        out["tags"] = _clean_list(obj["tags"], "条件标签", limit=16, item_len=32)
    return out


def _clean_crop_box(crop_raw: Any, img_w: int, img_h: int) -> list[int] | None:
    if crop_raw is None or crop_raw == []:
        return None
    check(
        type(crop_raw) is list and len(crop_raw) == 4 and all(type(v) is int for v in crop_raw),
        "裁切框 cropBox 须为 [x, y, width, height] 四个整数",
        "bad_crop",
    )
    x, y, w, h = crop_raw
    check(
        0 <= x < img_w and 0 <= y < img_h and 16 <= w <= img_w - x and 16 <= h <= img_h - y,
        f"裁切框 [{x}, {y}, {w}, {h}] 超出原图尺寸 ({img_w}×{img_h}) 或小于 16px",
        "bad_crop",
    )
    return [x, y, w, h]


# ---------------------------------------------------------------------------
# Signed SQLite Read/Write Helpers
# ---------------------------------------------------------------------------

def _entity_row(db, raw) -> dict:
    row = verified(db, "semantic_entities", raw)
    payload = parse(row.pop("payload"))
    row["enabled"] = bool(row["enabled"])
    return {**payload, **row}


def _binding_row(db, raw) -> dict:
    row = verified(db, "asset_bindings", raw)
    payload = parse(row.pop("payload"))
    return {**payload, **row}


def get_entity(db, tx, entity_id: str, rev: int | None = None, *, optional: bool = False) -> dict | None:
    identifier(entity_id, "实体 ID")
    if rev is None:
        raw = tx.execute(
            "SELECT * FROM semantic_entities WHERE id=? ORDER BY rev DESC LIMIT 1", (entity_id,)
        ).fetchone()
    else:
        bounded(rev, 1, 2_147_483_647, "实体修订号")
        raw = tx.execute(
            "SELECT * FROM semantic_entities WHERE id=? AND rev=?", (entity_id, rev)
        ).fetchone()
    if raw is None and optional:
        return None
    check(raw is not None, f"未找到语义实体 {entity_id}", "entity_missing", 404)
    return _entity_row(db, raw)


def list_entities(db, tx, *, world_id: str | None = None, kind: str | None = None) -> list[dict]:
    ids = [r[0] for r in tx.execute("SELECT DISTINCT id FROM semantic_entities ORDER BY id")]
    out = []
    for eid in ids:
        ent = get_entity(db, tx, eid)
        if world_id and ent["world_id"] != world_id:
            continue
        if kind and ent["kind"] != kind:
            continue
        out.append(ent)
    return out


def entity_history(db, tx, entity_id: str) -> list[dict]:
    identifier(entity_id, "实体 ID")
    rows = tx.execute(
        "SELECT * FROM semantic_entities WHERE id=? ORDER BY rev DESC LIMIT 50", (entity_id,)
    ).fetchall()
    check(rows, f"未找到语义实体 {entity_id}", "entity_missing", 404)
    return [_entity_row(db, r) for r in rows]


def get_binding(db, tx, binding_id: str, rev: int | None = None, *, optional: bool = False) -> dict | None:
    identifier(binding_id, "绑定 ID")
    if rev is None:
        raw = tx.execute(
            "SELECT * FROM asset_bindings WHERE id=? ORDER BY rev DESC LIMIT 1", (binding_id,)
        ).fetchone()
    else:
        bounded(rev, 1, 2_147_483_647, "绑定修订号")
        raw = tx.execute(
            "SELECT * FROM asset_bindings WHERE id=? AND rev=?", (binding_id, rev)
        ).fetchone()
    if raw is None and optional:
        return None
    check(raw is not None, f"未找到资产绑定 {binding_id}", "binding_missing", 404)
    return _binding_row(db, raw)


def list_bindings(db, tx, *, entity_id: str | None = None) -> list[dict]:
    if entity_id:
        identifier(entity_id, "实体 ID")
        ids = [
            r[0]
            for r in tx.execute(
                "SELECT DISTINCT id FROM asset_bindings WHERE entity_id=? ORDER BY id", (entity_id,)
            )
        ]
    else:
        ids = [r[0] for r in tx.execute("SELECT DISTINCT id FROM asset_bindings ORDER BY id")]
    return [get_binding(db, tx, bid) for bid in ids]


def binding_history(db, tx, binding_id: str) -> list[dict]:
    identifier(binding_id, "绑定 ID")
    rows = tx.execute(
        "SELECT * FROM asset_bindings WHERE id=? ORDER BY rev DESC LIMIT 50", (binding_id,)
    ).fetchall()
    check(rows, f"未找到资产绑定 {binding_id}", "binding_missing", 404)
    return [_binding_row(db, r) for r in rows]


class SemanticLibrary:
    """Author-side management of semantic entities, asset bindings, and scope compilation."""

    def __init__(self, db, archive, providers):
        self.db = db
        self.archive = archive
        self.providers = providers

    def overview(self, *, world_id: str | None = None, kind: str | None = None) -> dict:
        with self.db.tx(False) as tx:
            entities = list_entities(self.db, tx, world_id=world_id, kind=kind)
            bindings = list_bindings(self.db, tx)
            mats = {
                f"{r[0]}@{r[1]}": material(self.db, tx, r[0], r[1])
                for r in tx.execute("SELECT id, version FROM materials ORDER BY rowid DESC")
            }
            perms = {}
            for p in tx.execute("SELECT DISTINCT id FROM provider_settings WHERE kind='permission'"):
                rec = setting(self.db, tx, "permission", p[0])
                perms.setdefault(f"{rec['material']}@{rec['version']}", []).append(
                    {"connection": rec["connection"], "enabled": rec["enabled"], "rev": rec["rev"]}
                )
            world_perms = []
            for wp in tx.execute("SELECT DISTINCT id FROM provider_settings WHERE kind='world_permission'"):
                rec = setting(self.db, tx, "world_permission", wp[0])
                world_perms.append({
                    "id": rec["id"],
                    "connection": rec["connection"],
                    "scopeType": rec["scopeType"],
                    "scopeTarget": rec["scopeTarget"],
                    "enabled": rec["enabled"],
                    "allowJudge": rec.get("allowJudge", True),
                    "rev": rec["rev"],
                })
            # Detect alias conflicts per (world_id, kind)
            alias_index: dict[tuple[str, str, str], list[str]] = {}
            for ent in entities:
                if not ent["enabled"]:
                    continue
                for term in [ent["name"], *ent.get("aliases", [])]:
                    k = (ent["world_id"], ent["kind"], term.casefold())
                    alias_index.setdefault(k, []).append(ent["id"])
            conflicts = [
                {"world_id": w, "kind": knd, "alias": term, "entities": sorted(set(eids))}
                for (w, knd, term), eids in sorted(alias_index.items())
                if len(set(eids)) > 1
            ]
            by_ent: dict[str, list[dict]] = {}
            for b in bindings:
                mkey = f"{b['material_id']}@{b['material_version']}"
                mat = mats.get(mkey)
                enriched = {
                    **b,
                    "material": mat,
                    "permissions": perms.get(mkey, []),
                }
                by_ent.setdefault(b["entity_id"], []).append(enriched)
            worlds = sorted({e["world_id"] for e in entities})
            return {
                "ruleVersion": RULE_VERSION,
                "worlds": worlds,
                "entities": [{**e, "bindings": by_ent.get(e["id"], [])} for e in entities],
                "bindings": bindings,
                "materials": list(mats.values()),
                "worldPermissions": world_perms,
                "aliasConflicts": conflicts,
            }

    def save_entity(self, params: dict) -> dict:
        allowed = [
            "id", "rev", "kind", "world_id", "name", "aliases", "tags",
            "publicDesc", "allowPublicDesc", "privateNotes", "enabled",
            "source", "externalMappings", "strictBranch",
            "defaultVariant", "defaultOutingVariant", "closeupHints", "visualSpec",
        ]
        fields(params, allowed, label="语义实体")
        check("enabled" not in params or type(params["enabled"]) is bool, "启用状态须为布尔值")
        with self.providers.send_lock, self.db.tx() as tx:
            eid = params.get("id")
            old = get_entity(self.db, tx, identifier(eid, "实体 ID"), optional=True) if eid else None
            if old is None:
                eid = identifier(eid or f"ent_{uid()[:8]}", "实体 ID")
                check("rev" not in params or params["rev"] in (None, 0), "新建实体无需旧修订号", "conflict", 409)
                kind = params.get("kind")
                check(kind in ENTITY_KINDS, "实体类型须为 character/place/object/style")
                world_id = _ext_id_check(params.get("world_id", ""), "世界 ID")
                name = text_value(params.get("name", ""), 64, "实体名称").strip()
                rev = 0
                base_payload = {
                    "aliases": [], "tags": [], "publicDesc": "", "allowPublicDesc": False,
                    "privateNotes": "", "source": "author", "externalMappings": [], "strictBranch": False,
                    "defaultVariant": "", "defaultOutingVariant": "", "closeupHints": [], "visualSpec": {},
                }
                enabled = bool(params.get("enabled", True))
            else:
                rev = old["rev"]
                check("rev" in params and params["rev"] is not None, "修改实体须提供当前修订号 rev", "revision_required")
                expected = bounded(params["rev"], 1, 2_147_483_646, "实体修订号")
                check(expected == rev, f"实体 {eid} 已更新至 r{rev}，请刷新后重试。", "conflict", 409, current=rev)
                kind = params.get("kind", old["kind"])
                check(kind == old["kind"], "实体类型创建后不可更改", "immutable_kind")
                world_id = _ext_id_check(params.get("world_id", old["world_id"]), "世界 ID")
                check(world_id == old["world_id"], "实体所属世界创建后不可更改", "immutable_world")
                name = text_value(params.get("name", old["name"]), 64, "实体名称").strip()
                base_payload = {
                    "aliases": old.get("aliases", []),
                    "tags": old.get("tags", []),
                    "publicDesc": old.get("publicDesc", ""),
                    "allowPublicDesc": bool(old.get("allowPublicDesc", False)),
                    "privateNotes": old.get("privateNotes", ""),
                    "source": old.get("source", "author"),
                    "externalMappings": old.get("externalMappings", []),
                    "strictBranch": bool(old.get("strictBranch", False)),
                    "defaultVariant": old.get("defaultVariant", ""),
                    "defaultOutingVariant": old.get("defaultOutingVariant", ""),
                    "closeupHints": old.get("closeupHints", []),
                    "visualSpec": old.get("visualSpec", {}),
                }
                enabled = bool(params["enabled"]) if "enabled" in params else old["enabled"]

            if "aliases" in params:
                base_payload["aliases"] = _clean_list(params["aliases"], "别名", limit=24, item_len=48)
            if "tags" in params:
                base_payload["tags"] = _clean_list(params["tags"], "标签", limit=24, item_len=32)
            if "publicDesc" in params:
                base_payload["publicDesc"] = text_value(params["publicDesc"], 512, "外发描述", empty=True, lines=True).strip()
            if "allowPublicDesc" in params:
                check(type(params["allowPublicDesc"]) is bool, "外发描述开关须为布尔值")
                base_payload["allowPublicDesc"] = params["allowPublicDesc"]
            if "privateNotes" in params:
                base_payload["privateNotes"] = text_value(params["privateNotes"], 1024, "私有备注", empty=True, lines=True).strip()
            if "source" in params:
                base_payload["source"] = text_value(params["source"], 64, "来源", empty=True).strip() or "author"
            if "externalMappings" in params:
                base_payload["externalMappings"] = _clean_mappings(params["externalMappings"])
            if "strictBranch" in params:
                check(type(params["strictBranch"]) is bool, "严格分支开关须为布尔值")
                base_payload["strictBranch"] = params["strictBranch"]
            if "defaultVariant" in params:
                base_payload["defaultVariant"] = _ext_id_check(params["defaultVariant"], "默认服装/变体", allow_empty=True)
            if "defaultOutingVariant" in params:
                base_payload["defaultOutingVariant"] = _ext_id_check(
                    params["defaultOutingVariant"], "默认外出服装/变体", allow_empty=True
                )
            if "closeupHints" in params:
                base_payload["closeupHints"] = _clean_list(params["closeupHints"], "近景触发词", limit=24, item_len=24)
            if "visualSpec" in params:
                base_payload["visualSpec"] = acg_layout.clean_visual_spec(params["visualSpec"], kind)

            # Enforce unique (world_id, kind, externalId, branchId) across active entities
            existing_all = list_entities(self.db, tx, world_id=world_id, kind=kind)
            for m in base_payload["externalMappings"]:
                for other in existing_all:
                    if other["id"] == eid or not other["enabled"]:
                        continue
                    for om in other.get("externalMappings", []):
                        check(
                            not (om["externalId"] == m["externalId"] and om["branchId"] == m["branchId"]),
                            f"外部 ID {m['externalId']} ({m['branchId'] or '默认分支'}) 已被实体 {other['name']} ({other['id']}) 占用",
                            "mapping_conflict",
                            409,
                        )

            row = dict(
                id=eid, rev=rev + 1, kind=kind, world_id=world_id, name=name,
                enabled=1 if enabled else 0, created=utc(), payload=encode(base_payload),
            )
            store(self.db, tx, "semantic_entities", row)
            return get_entity(self.db, tx, eid)

    def save_binding(self, params: dict) -> dict:
        allowed = [
            "id", "rev", "entity_id", "entity_rev", "material_id", "material_version",
            "purpose", "variant", "status", "priority", "conditions", "source", "sourceRun", "notes",
            "cropBox", "roleLabel", "assetPrompt", "judgeNote",
        ]
        fields(params, allowed, label="资产绑定")
        with self.providers.send_lock, self.db.tx() as tx:
            bid = params.get("id")
            old = get_binding(self.db, tx, identifier(bid, "绑定 ID"), optional=True) if bid else None
            if old is None:
                bid = identifier(bid or f"bind_{uid()[:8]}", "绑定 ID")
                check("rev" not in params or params["rev"] in (None, 0), "新建绑定无需旧修订号", "conflict", 409)
                entity_id = identifier(params.get("entity_id"), "实体 ID")
                ent = get_entity(self.db, tx, entity_id, params.get("entity_rev"))
                entity_rev = ent["rev"]
                mat_id = identifier(params.get("material_id"), "素材 ID")
                mat_ver = bounded(params.get("material_version"), 1, 2_147_483_647, "素材版本")
                mat = material(self.db, tx, mat_id, mat_ver)
                self.providers.check_material(mat)
                purpose = params.get("purpose", mat["purpose"])
                check(valid_purpose(purpose), "参考用途无效")
                variant = _ext_id_check(params.get("variant", ""), "服装/变体", allow_empty=True)
                status = params.get("status", "candidate")
                check(status in BINDING_STATUSES, "绑定状态无效")
                priority = bounded(params.get("priority", 50), 0, 1000, "优先级")
                crop_box = _clean_crop_box(params.get("cropBox"), mat["image"]["width"], mat["image"]["height"])
                role_label = text_value(params.get("roleLabel", ""), 80, "参考图角色说明", empty=True).strip()
                asset_prompt = acg_layout.clean_asset_prompt(params.get("assetPrompt", ""))
                judge_note = acg_layout.clean_judge_note(params.get("judgeNote", ""))
                rev = 0
                payload = {
                    "conditions": _clean_conditions(params.get("conditions")),
                    "source": text_value(params.get("source", "author"), 64, "来源", empty=True).strip() or "author",
                    "sourceRun": text_value(params.get("sourceRun", ""), 64, "来源运行", empty=True).strip(),
                    "materialSha256": mat["image"]["sha256"],
                    "notes": text_value(params.get("notes", ""), 512, "私有备注", empty=True, lines=True).strip(),
                    "roleLabel": role_label,
                    "assetPrompt": asset_prompt,
                    "judgeNote": judge_note,
                }
            else:
                rev = old["rev"]
                check("rev" in params and params["rev"] is not None, "修改绑定须提供当前修订号 rev", "revision_required")
                expected = bounded(params["rev"], 1, 2_147_483_646, "绑定修订号")
                check(expected == rev, f"绑定 {bid} 已更新至 r{rev}，请刷新后重试。", "conflict", 409, current=rev)
                entity_id = old["entity_id"]
                ent = get_entity(self.db, tx, entity_id, params.get("entity_rev", old["entity_rev"]))
                entity_rev = ent["rev"]
                mat_id = params.get("material_id", old["material_id"])
                mat_ver = params.get("material_version", old["material_version"])
                mat = material(self.db, tx, mat_id, mat_ver)
                self.providers.check_material(mat)
                purpose = params.get("purpose", old["purpose"])
                check(valid_purpose(purpose), "参考用途无效")
                variant = _ext_id_check(params.get("variant", old["variant"]), "服装/变体", allow_empty=True)
                status = params.get("status", old["status"])
                check(status in BINDING_STATUSES, "绑定状态无效")
                priority = bounded(params.get("priority", old["priority"]), 0, 1000, "优先级")
                raw_cb = params["cropBox"] if "cropBox" in params else old.get("cropBox")
                crop_box = _clean_crop_box(raw_cb, mat["image"]["width"], mat["image"]["height"])
                role_label = text_value(
                    params.get("roleLabel", old.get("roleLabel", "")), 80, "参考图角色说明", empty=True
                ).strip()
                asset_prompt = acg_layout.clean_asset_prompt(
                    params["assetPrompt"] if "assetPrompt" in params else old.get("assetPrompt", "")
                )
                judge_note = acg_layout.clean_judge_note(
                    params["judgeNote"] if "judgeNote" in params else old.get("judgeNote", "")
                )
                payload = {
                    "conditions": _clean_conditions(params["conditions"]) if "conditions" in params else old.get("conditions", {}),
                    "source": text_value(params.get("source", old.get("source", "author")), 64, "来源", empty=True).strip() or "author",
                    "sourceRun": old.get("sourceRun", ""),
                    "materialSha256": mat["image"]["sha256"],
                    "notes": text_value(params.get("notes", old.get("notes", "")), 512, "私有备注", empty=True, lines=True).strip(),
                    "roleLabel": role_label,
                    "assetPrompt": asset_prompt,
                    "judgeNote": judge_note,
                }

            check(_allowed_purpose_for_kind(ent["kind"], purpose),
                  "素材用途与实体类型不匹配。", "material_mismatch", 409)
            if crop_box is None:
                check(
                    purpose == mat["purpose"] or _allowed_purpose_for_kind(ent["kind"], mat["purpose"]),
                    "素材用途与绑定或实体类型不匹配。",
                    "material_mismatch",
                    409,
                )
            else:
                src_im = self.archive.get(mat["image"])
                cx, cy, cw, ch = crop_box
                cropped = src_im.crop((cx, cy, cx + cw, cy + ch))
                crop_rec = self.archive.put(cropped)
                payload["cropBox"] = crop_box
                payload["croppedImage"] = crop_rec

            if status == "default":
                for other in list_bindings(self.db, tx, entity_id=entity_id):
                    if (
                        other["id"] != bid
                        and other["purpose"] == purpose
                        and other["variant"] == variant
                        and other["status"] == "default"
                    ):
                        other_payload = {
                            k: other.get(k)
                            for k in ("conditions", "source", "sourceRun", "materialSha256",
                                      "notes", "cropBox", "croppedImage", "roleLabel",
                                      "assetPrompt", "judgeNote")
                            if other.get(k) is not None
                        }
                        store(
                            self.db,
                            tx,
                            "asset_bindings",
                            dict(
                                id=other["id"], rev=other["rev"] + 1, entity_id=other["entity_id"],
                                entity_rev=other["entity_rev"], material_id=other["material_id"],
                                material_version=other["material_version"], purpose=other["purpose"],
                                variant=other["variant"], status="adopted", priority=other["priority"],
                                created=utc(), payload=encode(other_payload),
                            ),
                        )

            row = dict(
                id=bid, rev=rev + 1, entity_id=entity_id, entity_rev=entity_rev,
                material_id=mat_id, material_version=mat_ver, purpose=purpose,
                variant=variant, status=status, priority=priority,
                created=utc(), payload=encode(payload),
            )
            store(self.db, tx, "asset_bindings", row)
            return get_binding(self.db, tx, bid)

    def import_pack(self, params: dict) -> dict:
        """Atomically import or incrementally update a multi-entity / multi-outfit / multi-angle asset pack."""
        fields(params, ["world_id", "materials", "entities", "bindings", "grantConnections"], ["world_id"])
        world_id = _ext_id_check(params["world_id"], "世界 ID")
        imported_mats = []
        saved_entities = []
        saved_bindings = []
        granted_worlds = []

        for m_item in params.get("materials", []) or []:
            mat = self.providers.import_material(m_item)
            imported_mats.append({"id": mat["id"], "version": mat["version"], "sha256": mat["image"]["sha256"]})

        pending_bindings = list(params.get("bindings", []) or [])
        for e_item in params.get("entities", []) or []:
            e_copy = dict(e_item, world_id=e_item.get("world_id", world_id))
            inline_binds = e_copy.pop("bindings", None) or []
            with self.db.tx(False) as tx:
                cur = get_entity(self.db, tx, e_copy["id"], optional=True) if e_copy.get("id") else None
            if cur is not None and "rev" not in e_copy:
                e_copy["rev"] = cur["rev"]
            ent = self.save_entity(e_copy)
            saved_entities.append({"id": ent["id"], "rev": ent["rev"], "name": ent["name"]})
            for nb in inline_binds:
                pending_bindings.append({**nb, "entity_id": ent["id"]})

        with self.db.tx(False) as tx:
            latest_ver = {
                r[0]: r[1]
                for r in tx.execute("SELECT id, max(version) FROM materials GROUP BY id")
            }

        for b_item in pending_bindings:
            b_copy = dict(b_item)
            if "material_version" not in b_copy and b_copy.get("material_id") in latest_ver:
                b_copy["material_version"] = latest_ver[b_copy["material_id"]]
            with self.db.tx(False) as tx:
                cur_b = get_binding(self.db, tx, b_copy["id"], optional=True) if b_copy.get("id") else None
            if cur_b is not None and "rev" not in b_copy:
                b_copy["rev"] = cur_b["rev"]
            b_saved = self.save_binding(b_copy)
            saved_bindings.append({"id": b_saved["id"], "rev": b_saved["rev"], "purpose": b_saved["purpose"],
                                   "variant": b_saved["variant"]})

        for conn_spec in params.get("grantConnections", []) or []:
            cid = conn_spec if isinstance(conn_spec, str) else conn_spec["connection"]
            allow_j = True if isinstance(conn_spec, str) else bool(conn_spec.get("allowJudge", True))
            wp = self.providers.change({
                "kind": "world_permission",
                "connection": cid,
                "scopeType": "world",
                "scopeTarget": world_id,
                "enabled": True,
                "allowJudge": allow_j,
            })
            granted_worlds.append({"connection": cid, "id": wp["id"], "rev": wp["rev"]})

        return {
            "world_id": world_id,
            "importedMaterials": len(imported_mats),
            "savedEntities": len(saved_entities),
            "savedBindings": len(saved_bindings),
            "materials": imported_mats,
            "entities": saved_entities,
            "bindings": saved_bindings,
            "worldPermissions": granted_worlds,
        }

    def register_run_candidate(self, params: dict) -> dict:
        """Explicitly register a delivered run image as a material + candidate binding (never auto-default)."""
        fields(params, ["run", "entity_id", "purpose", "variant", "label", "material_id"], ["run", "entity_id", "purpose"])
        purpose = params["purpose"]
        check(valid_purpose(purpose), "参考用途无效")
        variant = _ext_id_check(params.get("variant", ""), "服装/变体", allow_empty=True)
        run = self.db.item(params["run"])
        check(run["state"] == "delivered" and run["result"] and run["result"].get("image"),
              "只能将已交付的运行结果登记为候选图", "not_ready", 409)
        # Check scope before importing any material. A bad target must not
        # manufacture a new revision for an existing, unrelated material ID.
        snapshot = run["bundle"]["lock"].get("scene", {}).get("snapshot", {})
        public_scene = run["body"].get("scene", {})
        scope = snapshot.get("world") or public_scene.get("world_id")
        branch = snapshot.get("branch") or public_scene.get("branch_id")
        with self.db.tx(False) as tx:
            target = get_entity(self.db, tx, params["entity_id"])
            check(target["enabled"], "目标实体已停用，请重新选择。", "asset_unavailable", 409)
            if scope:
                check(scope == target["world_id"], "候选图只可登记到原镜头所在世界。", "scene_scope", 409)
                if target.get("strictBranch"):
                    check(any(m["branchId"] == branch for m in target.get("externalMappings", [])),
                          "目标实体未明确对应原镜头的分支。", "scene_scope", 409)
        img_rec = run["result"]["image"]
        raw = self.archive.data(img_rec)
        import base64
        mat = self.providers.import_material({
            "id": params.get("material_id") or f"cand_{run['id'][:8]}",
            "label": params.get("label") or f"候选 · {run['id'][:8]}",
            "purpose": purpose,
            "data": base64.b64encode(raw).decode("ascii"),
        })
        binding = self.save_binding({
            "entity_id": params["entity_id"],
            "entity_rev": target["rev"],
            "conditions": {"branchId": branch} if branch else {},
            "material_id": mat["id"],
            "material_version": mat["version"],
            "purpose": purpose,
            "variant": variant,
            "status": "candidate",
            "source": "generated_candidate",
            "sourceRun": run["id"],
        })
        return {"material": mat, "binding": binding}

    def solidify_character_debut(
        self, params: dict, *, candidate_id: str | None = None, candidate_sha256: str | None = None,
    ) -> dict:
        """Solidify an author-adopted debut portrait as a world-scoped `world_adopted` character reference card.

        Locks the newly emerged resident's unique face, build, posture, and attire into `SemanticLibrary`
        under `status="adopted"` (or `"default"`) so subsequent scenes in the same world preserve identity.
        """
        fields(
            params,
            [
                "world_id", "external_id", "branch_id", "name", "entity_id",
                "visualIdentityAnchor", "publicDesc", "aliases", "tags",
                "run", "image_data", "material_id", "material_version",
                "purpose", "variant", "status", "label", "notes",
            ],
            ["world_id", "external_id", "name"],
            label="首图定妆固化",
        )
        world_id = _ext_id_check(params["world_id"], "世界 ID")
        external_id = _ext_id_check(params["external_id"], "外部角色 ID")
        branch_id = _ext_id_check(params.get("branch_id", ""), "分支 ID", allow_empty=True)
        name = text_value(params["name"], 64, "角色名称").strip()
        purpose = params.get("purpose", "actor")
        check(_allowed_purpose_for_kind("character", purpose), "角色定妆参考用途无效")
        variant = _ext_id_check(params.get("variant", ""), "服装/变体", allow_empty=True)
        status = params.get("status", "adopted")
        check(status in ("adopted", "default"), "首图定妆固化状态须为 adopted 或 default")

        # Build concise geometric public description from visualIdentityAnchor if provided
        anchor = params.get("visualIdentityAnchor")
        anchor_desc = ""
        if anchor is not None:
            check(type(anchor) is dict, "visualIdentityAnchor 须为对象")
            f = anchor.get("facialBoneAndFeatures") or {}
            s = anchor.get("somaticAndPose") or {}
            a = anchor.get("layeredAttireAndValueBlock") or {}
            parts = [
                f"骨相:{f.get('jawDescription', '')}/{f.get('browEyeDescription', '')}/{f.get('skinAndLocalMark', '')}",
                f"发型:{f.get('hairFunctionalReason', '')}",
                f"体态:{s.get('standingHeightCm', '')}cm {s.get('buildDescription', '')} {s.get('staticWeightBias', '')}",
                f"衣着:{a.get('outerLayer', '')}/{a.get('midOrBaseLayer', '')}/{a.get('footwearAndLower', '')} 明度:{a.get('luminanceDescription', '')}",
            ]
            if a.get("groundedCostumeNote"):
                parts.append(f"日常语境:{a['groundedCostumeNote']}")
            anchor_desc = "；".join(p for p in parts if p.split(":", 1)[-1].strip())[:512]

        public_desc = (params.get("publicDesc") or anchor_desc).strip()[:512]

        # Public Studio calls supply an adopted run. Including the full intent
        # distinguishes an exact replay from a different decision about the same run.
        binding_id = None
        if candidate_id is not None:
            check(params.get("run") and candidate_sha256, "首图定妆缺少原运行。", "candidate_mismatch", 409)
            binding_id = "debut_" + digest([candidate_id, candidate_sha256, params])[:40]

        # Resolve or create the world-scoped semantic character entity
        with self.db.tx(False) as tx:
            existing = None
            if params.get("entity_id"):
                existing = get_entity(self.db, tx, identifier(params["entity_id"], "实体 ID"), optional=True)
            if existing is None:
                for ent in list_entities(self.db, tx, world_id=world_id, kind="character"):
                    if any(
                        m["externalId"] == external_id and m["branchId"] == branch_id
                        for m in ent.get("externalMappings", [])
                    ):
                        existing = ent
                        break
            if binding_id:
                previous = get_binding(self.db, tx, binding_id, optional=True)
                related = [
                    b for b in list_bindings(self.db, tx, entity_id=existing["id"])
                    if b.get("sourceRun") == params["run"] and b.get("conditions", {}).get("branchId", "") == branch_id
                ] if existing else []
                if previous or related:
                    check(
                        previous and existing and existing["enabled"] and len(related) == 1
                        and related[0]["id"] == binding_id and previous["rev"] == 1
                        and previous["entity_rev"] == existing["rev"]
                        and previous.get("source") == "debut_solidified" and previous["status"] == status
                        and previous["purpose"] == purpose and previous["variant"] == variant,
                        "该运行已有不同、已编辑或已停用的定妆记录，请在画室核对。",
                        "candidate_mismatch", 409,
                    )
                    mat = material(self.db, tx, previous["material_id"], previous["material_version"])
                    check(mat["image"]["sha256"] == previous["materialSha256"]
                          and mat["image"].get("original") == candidate_sha256,
                          "定妆参考与原绑定不符。", "candidate_mismatch", 409)
                    self.providers.check_material(mat)
                    return {"entity": existing, "material": mat, "binding": previous, "scopeMode": "world_adopted"}

        merged_mappings = list(existing.get("externalMappings", [])) if existing else []
        if not any(m["externalId"] == external_id and m["branchId"] == branch_id for m in merged_mappings):
            merged_mappings.append({"externalId": external_id, "branchId": branch_id})

        merged_tags = list(existing.get("tags", [])) if existing else []
        for tag in ["world_adopted_debut", "modern_slice_of_life", *(params.get("tags") or [])]:
            if tag and tag not in merged_tags:
                merged_tags.append(tag)

        entity_payload: dict[str, Any] = {
            "kind": "character",
            "world_id": world_id,
            "name": name,
            "aliases": list(params.get("aliases") or (existing.get("aliases", []) if existing else [])),
            "tags": merged_tags[:24],
            "publicDesc": public_desc or (existing.get("publicDesc", "") if existing else ""),
            "allowPublicDesc": bool(public_desc or (existing and existing.get("allowPublicDesc"))),
            "externalMappings": merged_mappings,
            "source": "debut_solidified",
            "enabled": True,
        }
        scope_hash = digest([world_id, branch_id, external_id])[:12]
        if existing is not None:
            entity_payload["id"] = existing["id"]
            entity_payload["rev"] = existing["rev"]
        elif params.get("entity_id"):
            entity_payload["id"] = params["entity_id"]
        else:
            safe_ext = re.sub(r"[^A-Za-z0-9_-]+", "_", external_id).strip("_-")[:18] or "actor"
            entity_payload["id"] = f"char_{safe_ext}_{scope_hash}"

        entity = self.save_entity(entity_payload)

        # Resolve material from delivered run, inline base64 image_data, or existing material_id
        source_run_id = ""
        if params.get("run"):
            run = self.db.item(params["run"])
            check(
                run["state"] == "delivered" and run["result"] and run["result"].get("image"),
                "只能固化已交付运行结果的图像为定妆参考卡",
                "not_ready",
                409,
            )
            snapshot = run["bundle"]["lock"].get("scene", {}).get("snapshot", {})
            public_scene = run["body"].get("scene", {})
            snap_v2 = run["body"].get("snapshot", {}) if isinstance(run["body"].get("snapshot"), dict) else {}
            run_scope = (
                snapshot.get("world")
                or public_scene.get("world_id")
                or (snap_v2.get("scope") or {}).get("world")
            )
            if run_scope:
                check(run_scope == world_id, "定妆图只可固化到原镜头所在世界。", "scene_scope", 409)
            raw = self.archive.data(run["result"]["image"])
            import base64
            mat = self.providers.import_material({
                "id": params.get("material_id") or f"debut_{scope_hash}_{run['id'][:8]}"[:48],
                "label": params.get("label") or f"{name} · 首图定妆参考卡",
                "purpose": purpose,
                "data": base64.b64encode(raw).decode("ascii"),
            })
            source_run_id = run["id"]
        elif params.get("image_data"):
            mat = self.providers.import_material({
                "id": params.get("material_id") or f"debut_{scope_hash}_{uid()[:6]}"[:48],
                "label": params.get("label") or f"{name} · 首图定妆参考卡",
                "purpose": purpose,
                "data": params["image_data"],
            })
        else:
            mat_id = identifier(params.get("material_id"), "素材 ID")
            with self.db.tx(False) as tx:
                mat_ver = params.get("material_version")
                if mat_ver is None:
                    row = tx.execute("SELECT max(version) FROM materials WHERE id=?", (mat_id,)).fetchone()
                    check(row and row[0] is not None, f"未找到素材 {mat_id}", "material_missing", 404)
                    mat_ver = row[0]
                mat = material(self.db, tx, mat_id, mat_ver)

        binding = self.save_binding({
            **({"id": binding_id} if binding_id else {}),
            "entity_id": entity["id"],
            "entity_rev": entity["rev"],
            "material_id": mat["id"],
            "material_version": mat["version"],
            "purpose": purpose,
            "variant": variant,
            "status": status,
            "priority": 90,
            "conditions": {"branchId": branch_id} if branch_id else {},
            "source": "debut_solidified",
            "sourceRun": source_run_id,
            "roleLabel": "首次登场定妆参考卡（同册 world_adopted 锁定）",
            "notes": params.get("notes", ""),
        })
        return {
            "entity": entity,
            "material": mat,
            "binding": binding,
            "scopeMode": "world_adopted",
        }

    def entity_history(self, entity_id: str) -> dict:
        with self.db.tx(False) as tx:
            return {"id": entity_id, "versions": entity_history(self.db, tx, entity_id)}

    def binding_history(self, binding_id: str) -> dict:
        with self.db.tx(False) as tx:
            return {"id": binding_id, "versions": binding_history(self.db, tx, binding_id)}


# ---------------------------------------------------------------------------
# Scope Snapshot Builders (Live Author Library vs Immutable Release Scope)
# ---------------------------------------------------------------------------

def build_live_scope(db, tx, *, connections: list[dict] | None = None) -> dict:
    """Snapshot the live author semantic library inside a short read transaction."""
    entities = {e["id"]: e for e in list_entities(db, tx)}
    bindings = {b["id"]: b for b in list_bindings(db, tx)}
    materials: dict[str, dict] = {}
    for b in bindings.values():
        key = f"{b['material_id']}@{b['material_version']}"
        if key not in materials:
            try:
                materials[key] = material(db, tx, b["material_id"], b["material_version"])
            except Fault:
                pass
    consents: dict[str, dict] = {}
    denied_consents: set[str] = set()
    for (pid,) in tx.execute("SELECT DISTINCT id FROM provider_settings WHERE kind='permission'"):
        rec = setting(db, tx, "permission", pid)
        ckey = f"{rec['connection']}:{rec['material']}@{rec['version']}"
        if rec["enabled"]:
            consents[ckey] = {
                "rev": rec["rev"],
                "sha256": rec["sha256"],
                "purpose": rec["purpose"],
                "connectionRev": rec["connectionRev"],
            }
        else:
            denied_consents.add(ckey)
    world_consents: dict[str, dict] = {}
    for (wpid,) in tx.execute("SELECT DISTINCT id FROM provider_settings WHERE kind='world_permission'"):
        rec = setting(db, tx, "world_permission", wpid)
        if rec["enabled"]:
            wkey = f"{rec['connection']}:{rec['scopeType']}:{rec['scopeTarget']}"
            world_consents[wkey] = {
                "rev": rec["rev"],
                "connectionRev": rec["connectionRev"],
                "scopeType": rec["scopeType"],
                "scopeTarget": rec["scopeTarget"],
                "allowJudge": bool(rec.get("allowJudge", True)),
            }
    worlds = sorted({e["world_id"] for e in entities.values()})
    return {
        "ruleVersion": RULE_VERSION,
        "kind": "live",
        "allowedWorlds": worlds,
        "allowedBranches": ["*"],
        "entities": entities,
        "bindings": bindings,
        "materials": materials,
        "consents": consents,
        "deniedConsents": sorted(denied_consents),
        "worldConsents": world_consents,
    }


def resolve_consent_in_scope(
    scope: dict,
    conn_id: str,
    entity: dict | None,
    binding: dict | None,
    mat: dict,
    *,
    conn_rev: int | None = None,
    for_judge: bool = False,
) -> dict | None:
    """Evaluate outbound consent: explicit material revocation ALWAYS wins; then per-material grant;
    then entity/world standing grant for adopted/default bindings (NEVER candidate)."""
    mkey = f"{mat['id']}@{mat['version']}"
    ckey = f"{conn_id}:{mkey}"
    if ckey in set(scope.get("deniedConsents", ())):
        return None
    perm = scope.get("consents", {}).get(ckey)
    if perm is not None:
        if perm["sha256"] == mat["image"]["sha256"] and (conn_rev is None or perm["connectionRev"] == conn_rev):
            b_purp = binding["purpose"] if binding else mat["purpose"]
            if perm["purpose"] in (b_purp, mat["purpose"]):
                return {"rev": perm["rev"], "via": "material", "connectionRev": perm["connectionRev"],
                        "sha256": perm["sha256"], "purpose": perm["purpose"]}
    if binding is not None and entity is not None and binding.get("status") in ("default", "adopted"):
        wc = scope.get("worldConsents", {})
        for stype, starget in (("entity", entity["id"]), ("world", entity["world_id"]), ("world", "*")):
            wp = wc.get(f"{conn_id}:{stype}:{starget}")
            if wp is not None and (conn_rev is None or wp["connectionRev"] == conn_rev):
                if not for_judge or wp.get("allowJudge", True):
                    return {"rev": wp["rev"], "via": f"standing:{stype}:{starget}",
                            "connectionRev": wp["connectionRev"], "sha256": mat["image"]["sha256"],
                            "purpose": binding["purpose"]}
    return None


def build_release_scope(
    db,
    tx,
    *,
    scope_approval: dict | None,
    trial_resolution: dict | None,
    external_connections: list[dict],
    default_world: str = "",
) -> dict:
    """Build a bounded release allowlist (`frozen_bindings` static or `world_adopted` dynamic wardrobe growth)."""
    live = build_live_scope(db, tx)
    approval = {} if scope_approval is None else scope_approval
    fields(approval, ["entityIds", "bindingIds", "worlds", "branches", "scopeMode", "mode"], [])
    scope_mode = approval.get("scopeMode") or approval.get("mode") or "frozen_bindings"
    check(scope_mode in SCOPE_MODES, "发布范围模式须为 frozen_bindings 或 world_adopted")
    check(all(type(v) is list for k, v in approval.items() if k not in ("scopeMode", "mode")), "允许范围必须使用显式列表。")
    explicit_entities = approval.get("entityIds")
    explicit_bindings = approval.get("bindingIds")
    explicit_worlds = approval.get("worlds")
    explicit_branches = approval.get("branches")

    if scope_mode == "world_adopted":
        if explicit_worlds is not None:
            check(1 <= len(explicit_worlds) <= 32, "世界范围不能为空且最多 32 个。")
            worlds = sorted({_ext_id_check(w, "世界 ID") for w in explicit_worlds})
        else:
            worlds = sorted({default_world} if default_world else set(live["allowedWorlds"]))
            check(bool(worlds), "动态采用范围至少需要指定 1 个世界 ID。")
        if explicit_branches is not None:
            check(1 <= len(explicit_branches) <= 32, "分支范围不能为空且最多 32 个。")
            branches = ["*"] if explicit_branches == ["*"] else sorted({_ext_id_check(br, "分支 ID") for br in explicit_branches})
        else:
            branches = ["*"]

        # Verify standing world permission (or full current material consent) exists for approved worlds
        entities = {
            eid: ent for eid, ent in live["entities"].items()
            if ent["world_id"] in worlds and ent["enabled"]
        }
        bindings = {}
        materials = {}
        consents = dict(live["consents"])
        for bid, b in live["bindings"].items():
            if b["entity_id"] not in entities or b["status"] not in ("default", "adopted"):
                continue
            mkey = f"{b['material_id']}@{b['material_version']}"
            mat = live["materials"].get(mkey)
            if mat is None or mat["image"]["sha256"] != b["materialSha256"]:
                continue
            ok_all = True
            for conn in external_connections:
                c_res = resolve_consent_in_scope(
                    live, conn["id"], entities[b["entity_id"]], b, mat, conn_rev=conn["rev"]
                )
                if c_res is None:
                    ok_all = False
                    break
            if ok_all:
                bindings[bid] = b
                materials[mkey] = mat

        scope = {
            "ruleVersion": RULE_VERSION,
            "kind": "release",
            "scopeMode": "world_adopted",
            "allowedWorlds": worlds,
            "allowedBranches": branches,
            "approvedConnections": [{"id": c["id"], "rev": c["rev"], "name": c["name"]} for c in external_connections],
            "entities": entities,
            "bindings": bindings,
            "materials": materials,
            "consents": consents,
            "deniedConsents": live["deniedConsents"],
            "worldConsents": live["worldConsents"],
        }
        scope["manifestHash"] = digest({
            "ruleVersion": RULE_VERSION,
            "scopeMode": "world_adopted",
            "allowedWorlds": worlds,
            "allowedBranches": branches,
            "approvedConnections": scope["approvedConnections"],
        })
        return scope

    if explicit_entities is not None:
        check(type(explicit_entities) is list and len(explicit_entities) <= 128, "允许实体列表无效")
        chosen_ent_ids = sorted({identifier(x, "实体 ID") for x in explicit_entities})
    elif trial_resolution:
        chosen_ent_ids = sorted({
            e["entity_id"]
            for e in trial_resolution.get("resolvedEntities", [])
            if e.get("entity_id")
        })
        if not chosen_ent_ids and default_world:
            if not external_connections:
                chosen_ent_ids = sorted(
                    eid for eid, ent in live["entities"].items()
                    if ent["world_id"] == default_world and ent["enabled"]
                )
    else:
        chosen_ent_ids = []

    entities = {}
    for eid in chosen_ent_ids:
        ent = live["entities"].get(eid)
        check(ent is not None and ent["enabled"], f"实体 {eid} 不存在或已停用，无法纳入发布清单。", "asset_unavailable", 409)
        entities[eid] = ent

    if explicit_bindings is not None:
        check(type(explicit_bindings) is list and len(explicit_bindings) <= 256, "允许绑定列表无效")
        chosen_bind_ids = sorted({identifier(x, "绑定 ID") for x in explicit_bindings})
    else:
        if trial_resolution and external_connections:
            chosen_bind_ids = sorted({
                item["binding_id"]
                for item in trial_resolution.get("selectedRefs", [])
                if item.get("binding_id")
            })
        else:
            chosen_bind_ids = sorted(
                bid for bid, b in live["bindings"].items()
                if b["entity_id"] in entities and b["status"] in ("default", "adopted")
            )

    bindings = {}
    materials = {}
    consents = {}
    for bid in chosen_bind_ids:
        b = live["bindings"].get(bid)
        check(b is not None and b["status"] != "disabled", f"绑定 {bid} 不存在或已停用。", "asset_unavailable", 409)
        check(b["entity_id"] in entities, f"绑定 {bid} 所属实体未在发布清单中。", "asset_unavailable", 409)
        mkey = f"{b['material_id']}@{b['material_version']}"
        mat = live["materials"].get(mkey)
        check(mat is not None, f"绑定 {bid} 引用的素材 {mkey} 不存在。", "material_missing", 409)
        check(mat["image"]["sha256"] == b["materialSha256"], f"绑定 {bid} 素材摘要已变化。", "file_mismatch", 409)
        for conn in external_connections:
            ckey = f"{conn['id']}:{mkey}"
            c_res = resolve_consent_in_scope(
                live, conn["id"], entities[b["entity_id"]], b, mat, conn_rev=conn["rev"]
            )
            check(
                c_res is not None,
                f"参考图「{mat['label']} v{mat['version']}」未获得发往「{conn['name']}」的显式或常驻外发许可。",
                "material_denied",
                409,
            )
            consents[ckey] = c_res
        bindings[bid] = b
        materials[mkey] = mat

    if explicit_worlds is not None:
        check(1 <= len(explicit_worlds) <= 32, "世界范围不能为空且最多 32 个。")
        worlds = sorted({_ext_id_check(w, "世界 ID") for w in explicit_worlds})
    else:
        worlds = sorted({e["world_id"] for e in entities.values()} | ({default_world} if default_world else set()))

    if explicit_branches is not None:
        check(1 <= len(explicit_branches) <= 32, "分支范围不能为空且最多 32 个。")
        branches = ["*"] if explicit_branches == ["*"] else sorted({_ext_id_check(br, "分支 ID") for br in explicit_branches})
    else:
        branches = ["main"]

    scope = {
        "ruleVersion": RULE_VERSION,
        "kind": "release",
        "scopeMode": "frozen_bindings",
        "allowedWorlds": worlds,
        "allowedBranches": branches,
        "entities": entities,
        "bindings": bindings,
        "materials": materials,
        "consents": consents,
        "deniedConsents": live["deniedConsents"],
        "worldConsents": live["worldConsents"],
    }
    scope["manifestHash"] = digest(scope)
    return scope


def effective_release_scope(db, tx, release_scope: dict, external_connections: list[dict]) -> dict:
    """Resolve effective scope at atomic order intake.

    - `frozen_bindings`: returns the immutable publish-time scope untouched.
    - `world_adopted`: snapshots current live enabled entities & adopted/default bindings in `allowedWorlds`
      that satisfy standing or per-material consent for `external_connections`, allowing new outfits/angles
      to be used without re-publishing or per-image checkbox toil while NEVER admitting `candidate` items.
    """
    if not release_scope or release_scope.get("scopeMode") != "world_adopted":
        return release_scope
    live = build_live_scope(db, tx)
    worlds = set(release_scope.get("allowedWorlds", []))
    entities = {
        eid: ent for eid, ent in live["entities"].items()
        if ent["world_id"] in worlds and ent["enabled"]
    }
    bindings = {}
    materials = {}
    for bid, b in live["bindings"].items():
        if b["entity_id"] not in entities or b["status"] not in ("default", "adopted"):
            continue
        mkey = f"{b['material_id']}@{b['material_version']}"
        mat = live["materials"].get(mkey)
        if mat is None or mat["image"]["sha256"] != b["materialSha256"]:
            continue
        ok = True
        for conn in external_connections:
            if resolve_consent_in_scope(live, conn["id"], entities[b["entity_id"]], b, mat, conn_rev=conn["rev"]) is None:
                ok = False
                break
        if ok:
            bindings[bid] = b
            materials[mkey] = mat
    return {
        **release_scope,
        "entities": entities,
        "bindings": bindings,
        "materials": materials,
        "consents": live["consents"],
        "deniedConsents": live["deniedConsents"],
        "worldConsents": live["worldConsents"],
    }


def check_live_revocations(db, tx, resolved: dict, external_connections: list[dict], *, archive=None) -> None:
    """Verify no resolved entity, binding, material file, or connection consent was revoked/disabled."""
    def history(key, rev, *, binding=False):
        if binding:
            rows = tx.execute("SELECT * FROM asset_bindings WHERE id=? AND rev>=? ORDER BY rev", (key, rev))
            decode = _binding_row
        else:
            rows = tx.execute("SELECT * FROM semantic_entities WHERE id=? AND rev>=? ORDER BY rev", (key, rev))
            decode = _entity_row
        expected = rev
        for raw in rows:
            item = decode(db, raw)
            check(item["rev"] == expected, "资产修订历史不连续，请重新核对。", "asset_unavailable", 409)
            expected += 1
            yield item
        check(expected > rev, "缺少已批准的资产修订。", "asset_unavailable", 409)

    live = build_live_scope(db, tx)
    described = {field.get("entity_id") for field in resolved.get("projectedFields", [])
                 if field["source"].endswith((".publicDesc", ".visualSpec", ".assetPrompt", ".judgeNote"))}
    for ent_ref in resolved.get("resolvedEntities", []):
        eid = ent_ref.get("entity_id")
        if not eid:
            continue
        for cur in history(eid, ent_ref["entity_rev"]):
            check(cur["enabled"], f"实体「{ent_ref.get('name', eid)}」曾停用，请重新核对。", "asset_unavailable", 409)
            if eid in described:
                check(cur.get("allowPublicDesc"), "实体描述的外发许可已撤销，请重新核对。", "material_denied", 409)
    for ref in resolved.get("selectedRefs", []):
        bid = ref.get("binding_id")
        cur_binding = None
        if bid:
            for cur_b in history(bid, ref["binding_rev"], binding=True):
                check(cur_b["status"] != "disabled",
                      f"绑定「{bid}」曾停用，请重新核对。", "asset_unavailable", 409)
                cur_binding = cur_b
        mat = material(db, tx, ref["material_id"], ref["material_version"])
        expected_src_sha = ref.get("sourceMaterialSha256") or ref["sha256"]
        check(mat["image"]["sha256"] == expected_src_sha, "素材摘要与批准清单不符。", "file_mismatch", 409)
        if archive is not None:
            archive.original(mat["image"]["original"], mat["image"]["raw_size"])
            archive.data(mat["image"])
            if ref["image"]["sha256"] != mat["image"]["sha256"]:
                archive.data(ref["image"])
        ent_obj = live["entities"].get(ref.get("entity_id", ""))
        for conn in external_connections:
            c_res = resolve_consent_in_scope(
                live, conn["id"], ent_obj, cur_binding, mat, conn_rev=conn["rev"]
            )
            check(
                c_res is not None
                and (conn["id"] != resolved["outboundManifest"]["connection"]
                     or c_res["via"].startswith("standing:")
                     or c_res["rev"] == ref["permissionRev"]),
                f"参考图「{ref.get('label', ref['material_id'])} v{ref['material_version']}」外发许可已撤销或失效。",
                "material_denied",
                409,
            )


# ---------------------------------------------------------------------------
# Pure Deterministic Scene Resolver (m26.resolve/1)
# ---------------------------------------------------------------------------

def _is_closeup_request(text: str, extra_hints: list[str] | tuple[str, ...] = ()) -> bool:
    low = text.lower()
    return any(h.lower() in low for h in (*_CLOSEUP_HINTS, *extra_hints))


def _infer_scene_cues(action_text: str, request_text: str, scene_time: str = "") -> set[str]:
    """Infer deterministic visual angle/expression/season cue tokens from action & request text."""
    combined = f"{action_text} {request_text} {scene_time}".lower()
    act_low = (action_text or request_text).lower()
    cues: set[str] = set()
    if any(w in combined for w in _WINTER_CUES):
        cues.add("winter")
    if any(w in act_low for w in _UP_CUES):
        cues.update(("up", "仰视"))
    if any(w in act_low for w in _DOWN_CUES):
        cues.update(("down", "低头"))
    if any(w in act_low for w in _SIDE_CUES):
        cues.update(("three_quarter", "profile", "侧脸"))
    if any(w in act_low for w in _RIGHT_FACING_CUES):
        cues.add("facing_right")
    for triggers, tags in _EXPR_CUE_MAP:
        if any(t in act_low for t in triggers):
            cues.update(tags)
    if scene_time:
        cues.add(scene_time.lower())
    return cues


def format_ref_order_line(refs_items: list[dict]) -> str:
    if not refs_items:
        return ""
    parts = []
    for idx, r in enumerate(refs_items, 1):
        p_lbl = purpose_label(r["purpose"])
        ename = r.get("entity_name") or r.get("label", "")
        r_lbl = r.get("roleLabel") or r.get("role_label") or ""
        detail = f"{ename}（{r_lbl}）" if (ename and r_lbl) else (r_lbl or ename)
        parts.append(f"参考图 {idx}（{p_lbl}）= {detail}")
    return "参考图顺序：" + "；".join(parts)


def shot_for_attachment(resolution: dict) -> tuple[str, bool]:
    """Keep the local manifest intact. Number only the images a particular recipient will receive."""
    fields = resolution.get("projectedFields")
    if fields is not None:
        return ("\n".join(f["text"] for f in fields if f["source"] != "refs.order"),
                any(f["source"] == "refs.order" for f in fields))
    # Older compact projections have no source fields. Remove only their exact appended legend.
    text = resolution["shotText"]
    line = format_ref_order_line(resolution.get("selectedRefs", []))
    if line and text.endswith("\n" + line):
        return text.removesuffix("\n" + line), True
    return text, False


def filter_refs_subset(
    refs_items: list[dict],
    shot_text: str = "",
    *,
    include_purposes: str = "",
    exclude_purposes: str = "",
    max_refs: int = 14,
    order: str = "keep",
    rewrite_ref_order: bool = True,
) -> tuple[list[dict], str]:
    """Pure deterministic stage-specific reference subset filter & `参考图顺序：` re-indexer."""
    inc = {p.strip() for p in include_purposes.split(",") if p.strip()}
    exc = {p.strip() for p in exclude_purposes.split(",") if p.strip()}
    filtered = [
        dict(r) for r in refs_items
        if (not inc or r["purpose"] in inc) and (r["purpose"] not in exc)
    ]
    if order == "actor-first":
        rank = {"actor": 0, "body": 0, "face": 1, "expression": 1, "detail": 2,
                "wide": 3, "close": 3, "medium": 3, "lighting": 3, "object": 4, "style": 5}
        filtered.sort(key=lambda r: (rank.get(r["purpose"], 8), r.get("orderIndex", 99), r.get("binding_id", "")))
    elif order == "face-first":
        rank = {"face": 0, "expression": 0, "detail": 1, "actor": 2, "body": 2,
                "wide": 3, "close": 3, "medium": 3, "lighting": 3, "object": 4, "style": 5}
        filtered.sort(key=lambda r: (rank.get(r["purpose"], 8), r.get("orderIndex", 99), r.get("binding_id", "")))
    elif order == "place-first":
        rank = {"wide": 0, "close": 0, "medium": 0, "lighting": 0,
                "actor": 1, "body": 1, "face": 2, "expression": 2, "detail": 2, "object": 3, "style": 4}
        filtered.sort(key=lambda r: (rank.get(r["purpose"], 8), r.get("orderIndex", 99), r.get("binding_id", "")))

    if max_refs and len(filtered) > int(max_refs):
        filtered = filtered[:int(max_refs)]

    if not shot_text or not rewrite_ref_order:
        return filtered, shot_text

    new_line = format_ref_order_line(filtered)
    # A free-text author line may start with the same Chinese heading as a generated legend.
    old_line = format_ref_order_line(refs_items)
    before, found, after = ("\n" + shot_text + "\n").rpartition("\n" + old_line + "\n") if old_line else ("", "", "")
    if found:
        return filtered, (before + ("\n" + new_line if new_line else "") + "\n" + after).strip("\n")
    return filtered, shot_text + ("\n" + new_line if new_line else "")


def _match_entity_by_external(
    entities: dict[str, dict], world_id: str, branch_id: str, kind: str, ext_id: str, *, strict=False
) -> tuple[dict | None, str]:
    """Match an explicit external ID strictly within (world_id, kind).

    Priority: exact branch override > world default (branchId == '').
    Never falls back to display names across worlds or guesses wrong IDs.
    """
    branch_hits = []
    default_hits = []
    for ent in entities.values():
        if ent["world_id"] != world_id or ent["kind"] != kind or not ent["enabled"]:
            continue
        for m in ent.get("externalMappings", []):
            if m["externalId"] != ext_id:
                continue
            if m["branchId"] == branch_id and branch_id:
                branch_hits.append(ent)
            elif m["branchId"] == "":
                default_hits.append(ent)
    if branch_hits:
        ent = sorted(branch_hits, key=lambda e: e["id"])[0]
        return ent, "branch_mapping"
    if default_hits:
        ent = sorted(default_hits, key=lambda e: e["id"])[0]
        if (strict or ent.get("strictBranch")) and branch_id:
            return None, "unregistered_branch"
        return ent, "world_mapping"
    return None, "unregistered_external_id"


def _match_text_aliases(
    entities: dict[str, dict], world_id: str, kind: str, text: str, pin_map: dict[str, str]
) -> tuple[list[dict], list[dict]]:
    """Deterministic alias matcher for plain-text/legacy scenes within one world."""
    low = text.casefold()
    # Map matched term -> list of matching enabled entities
    hits_by_term: dict[str, list[dict]] = {}
    for ent in sorted(entities.values(), key=lambda e: e["id"]):
        if ent["world_id"] != world_id or ent["kind"] != kind or not ent["enabled"]:
            continue
        for term in [ent["name"], *ent.get("aliases", [])]:
            t = term.strip()
            if not t:
                continue
            if t.casefold() in low:
                hits_by_term.setdefault(t, []).append(ent)

    matched: list[dict] = []
    seen_ids: set[str] = set()
    ambiguities: list[dict] = []
    for term, cands in sorted(hits_by_term.items(), key=lambda kv: (-len(kv[0]), kv[0])):
        unique_cands = list({e["id"]: e for e in cands}.values())
        if len(unique_cands) == 1:
            e = unique_cands[0]
            if e["id"] not in seen_ids:
                seen_ids.add(e["id"])
                matched.append({"entity": e, "via": f"alias:{term}"})
        else:
            pinned_id = pin_map.get(term)
            pinned_ent = next((e for e in unique_cands if e["id"] == pinned_id), None)
            if pinned_ent:
                if pinned_ent["id"] not in seen_ids:
                    seen_ids.add(pinned_ent["id"])
                    matched.append({"entity": pinned_ent, "via": f"pinned_alias:{term}"})
            else:
                ambiguities.append({
                    "term": term,
                    "kind": kind,
                    "candidates": [{"id": e["id"], "name": e["name"]} for e in unique_cands],
                })
    return matched, ambiguities


def _detect_text_observer(text: str, entities: dict[str, dict], world_id: str) -> str | None:
    """Detect first-person observer phrasing in plain Chinese text so observer isn't drawn."""
    for pat in _OBSERVER_PATTERNS:
        m = pat.search(text)
        if m:
            who = m.group(1).strip()
            for ent in entities.values():
                if ent["world_id"] == world_id and ent["kind"] == "character" and ent["enabled"]:
                    terms = {ent["name"].casefold(), *(a.casefold() for a in ent.get("aliases", []))}
                    if who.casefold() in terms:
                        return ent["id"]
    return None


def resolve_scene(
    body: dict,
    scope: dict,
    *,
    identity_cfg: dict | None = None,
    retrieve_cfg: dict | None = None,
    compose_cfg: dict | None = None,
    draft_mode: bool = False,
    max_model_refs: int | None = None,
    recipient_name: str = "本机合成预览",
    recipient_connection: str = "",
) -> dict:
    """Pure deterministic resolution function (RULE_VERSION = m26.resolve/1).

    Returns a complete auditable resolution structure with:
    - sceneMeta (world_id, branch_id, perspective, observer)
    - resolvedEntities (matched entities + roles)
    - selectedRefs (ordered final refs with material_id, version, purpose, sha256, bytes, swatch, reason)
    - excluded (explicit reasons for every skipped/excluded entity or binding)
    - missing (required/optional gaps + honest policy explanations)
    - ambiguities (unresolved alias conflicts if any)
    - localOnly (items strictly kept local, NEVER sent to providers)
    - shotText (minimal projected text safe for outbound)
    - outboundManifest (exact recipient, text, ordered refs, total bytes)
    - blockingFault (None if ok, else {code, error})
    - resolutionHash
    """
    id_cfg = identity_cfg or {}
    ret_cfg = retrieve_cfg or {}
    cmp_cfg = compose_cfg or {}

    entities: dict[str, dict] = scope.get("entities", {})
    bindings: dict[str, dict] = scope.get("bindings", {})
    materials: dict[str, dict] = scope.get("materials", {})
    consents: dict[str, dict] = scope.get("consents", {})

    request_text: str = body.get("request", "")
    is_snapshot_v2 = body.get("schema") == "visual-snapshot/2"
    is_structured = body.get("schema") == SCENE_SCHEMA or is_snapshot_v2
    compiled_v2: dict | None = None
    v2_doc: dict | None = None

    if is_snapshot_v2:
        from .scene_contract import project_snapshot_v2_order
        projected_v2 = project_snapshot_v2_order(body)
        compiled_v2 = projected_v2["compiled"]
        v2_doc = projected_v2["doc"]
        request_text = compiled_v2["draw"]
        world_id = projected_v2["world_id"]
        branch_id = projected_v2["branch_id"]
        cam = projected_v2["camera"]
        perspective = cam["perspective"]
        observer_ext = cam.get("observer")
        place_ext = projected_v2["place"]
        scene_time = projected_v2["time"]
        chars = projected_v2["characters"]
    elif body.get("schema") == SCENE_SCHEMA:
        sc = body["scene"]
        cam = body["camera"]
        chars = body["characters"]
        world_id = sc["world_id"]
        branch_id = sc["branch_id"]
        perspective = cam["perspective"]
        observer_ext = cam.get("observer")
        place_ext = sc.get("place")
        scene_time = sc.get("time", "")
    else:
        ctx = body.get("context") or {}
        world_id = id_cfg.get("worldId") or ctx.get("world_id") or id_cfg.get("defaultWorld") or "demo"
        branch_id = ctx.get("branch_id") or "main"
        observer_ext = str(ctx["observer"]) if ctx.get("observer") else None
        perspective = "first_person" if observer_ext else "third_person"
        place_ext = str(ctx["place"]) if ctx.get("place") else None
        scene_time = str(ctx.get("time", "")) if ctx.get("time") else ""
        chars = []
        if ctx.get("subject"):
            chars.append({"id": str(ctx["subject"]), "visible": True,
                          **({"outfit": str(ctx["outfit"])} if ctx.get("outfit") else {})})
        if observer_ext and all(c["id"] != str(observer_ext) for c in chars):
            chars.insert(0, {"id": str(observer_ext), "visible": False})

    # Scope world/branch guard (for immutable release manifests)
    allowed_worlds = scope.get("allowedWorlds", [])
    allowed_branches = scope.get("allowedBranches", ["*"])
    blocking: dict | None = None
    excluded: list[dict] = []
    missing: list[dict] = []
    ambiguities: list[dict] = []
    local_only: list[dict] = []
    resolved_entities: list[dict] = []
    notes: list[str] = []

    if scope.get("kind") == "release":
        if world_id not in allowed_worlds:
            blocking = {"code": "asset_unavailable", "error": f"世界 {world_id} 不在当前发布允许范围内。"}
        elif allowed_branches != ["*"] and branch_id not in allowed_branches:
            blocking = {"code": "asset_unavailable", "error": f"分支 {branch_id} 不在当前发布允许范围内。"}

    strict = id_cfg.get("strictBranch", False)
    aliases_enabled = not is_structured and id_cfg.get("allowAliases", True) and not strict
    alias_entities = {key: entity for key, entity in entities.items() if not entity.get("strictBranch")}
    pin_map: dict[str, str] = {}
    if draft_mode and id_cfg.get("pinMap"):
        raw_pm = parse(id_cfg["pinMap"]) if isinstance(id_cfg["pinMap"], str) else id_cfg["pinMap"]
        check(type(raw_pm) is dict and all(type(v) is str and v for v in raw_pm.values()),
              "别名消歧须为别名到实体 ID 的 JSON 对象。", "pin_invalid")
        pin_map = raw_pm

    manual_pins: dict[str, str] = {}
    if draft_mode and ret_cfg.get("manualPins"):
        raw_mp = parse(ret_cfg["manualPins"]) if isinstance(ret_cfg["manualPins"], str) else ret_cfg["manualPins"]
        check(type(raw_mp) is dict and all(type(v) is str and v for v in raw_mp.values()),
              "手动固定须为槽位到绑定 ID 或 ID@修订号的 JSON 对象。", "pin_invalid")
        manual_pins = raw_mp

    observer_entity_id: str | None = None
    observer_name: str = ""
    visible_char_slots: list[dict] = []
    unregistered_char_slots: list[dict] = []
    place_slot: dict | None = None

    # --- Step 1: Identity Resolution ---
    if is_structured or chars or place_ext or observer_ext:
        if perspective == "first_person" and observer_ext:
            obs_ent, via = _match_entity_by_external(entities, world_id, branch_id, "character", observer_ext, strict=strict)
            if obs_ent is None and aliases_enabled and via != "unregistered_branch":
                # Plain context may use display name or alias within the same world
                m_obs, amb = _match_text_aliases(alias_entities, world_id, "character", observer_ext, pin_map)
                ambiguities.extend(amb)
                if m_obs:
                    obs_ent, via = m_obs[0]["entity"], m_obs[0]["via"]
            if obs_ent is not None:
                observer_entity_id = obs_ent["id"]
                observer_name = obs_ent["name"]
                resolved_entities.append({
                    "slot": "observer", "role": "observer", "visible": False,
                    "externalId": observer_ext, "entity_id": obs_ent["id"],
                    "entity_rev": obs_ent["rev"], "name": obs_ent["name"], "via": via,
                })
                local_only.append({
                    "kind": "observer", "entity_id": obs_ent["id"], "name": obs_ent["name"],
                    "reason": "第一人称观察者仅提供视角，不作为画面人物参考发送。",
                })
                notes.append(f"{obs_ent['name']}为第一人称观察者（不入镜，不发人物参考）")
            else:
                observer_name = "观察者"
                notes.append(f"观察者 {observer_ext} 仅作视角参考")

        for idx, ch in enumerate(chars):
            cid = ch["id"]
            vis = bool(ch.get("visible", False))
            if not vis:
                excluded.append({
                    "slot": f"character:{cid}", "externalId": cid, "kind": "character",
                    "reason": "observer_not_visible" if cid == observer_ext else "character_not_visible",
                    "detail": "第一人称观察者不入镜" if cid == observer_ext else "角色标记为不可见 (visible=false)",
                })
                continue
            ent, via = _match_entity_by_external(entities, world_id, branch_id, "character", cid, strict=strict)
            if ent is None and aliases_enabled and via != "unregistered_branch":
                m_c, amb = _match_text_aliases(alias_entities, world_id, "character", cid, pin_map)
                ambiguities.extend(amb)
                if m_c:
                    ent, via = m_c[0]["entity"], m_c[0]["via"]
            if ent is None:
                reason = "unregistered_branch" if via == "unregistered_branch" else "unregistered_character"
                msg = (f"角色 {cid} 未在分支 {branch_id} 登记" if reason == "unregistered_branch"
                       else f"角色 {cid} 未在世界 {world_id} 登记或不在发布允许范围内")
                pol_actor = ret_cfg.get("missingActor", "stop")
                missing.append({"slot": f"character:{cid}", "kind": "character", "externalId": cid,
                                "reason": reason, "detail": msg, "policy": pol_actor})
                if pol_actor == "describe":
                    unregistered_char_slots.append({
                        "slot": f"character:{cid}", "externalId": cid,
                        "action": ch.get("action", ""), "entity": None,
                    })
                elif pol_actor == "stop" and blocking is None:
                    blocking = {"code": "asset_unavailable", "error": msg}
                continue
            if ent["id"] == observer_entity_id or any(slot["entity_id"] == ent["id"] for slot in visible_char_slots):
                blocking = blocking or {"code": "ambiguous_identity", "error": "不同人物槽位指向了同一实体，请核对身份映射。"}
                continue
            if not ent["enabled"]:
                msg = f"角色「{ent['name']}」已停用"
                excluded.append({"slot": f"character:{cid}", "entity_id": ent["id"], "name": ent["name"],
                                 "reason": "entity_disabled", "detail": msg})
                missing.append({"slot": f"character:{cid}", "kind": "character", "entity_id": ent["id"],
                                "reason": "entity_disabled", "detail": msg, "policy": ret_cfg.get("missingActor", "stop")})
                if ret_cfg.get("missingActor", "stop") == "stop" and blocking is None:
                    blocking = {"code": "asset_unavailable", "error": msg}
                continue
            slot_info = {
                "slot": f"character:{cid}", "role": "subject", "visible": True, "orderIndex": idx,
                "externalId": cid, "entity_id": ent["id"], "entity_rev": ent["rev"],
                "name": ent["name"], "via": via,
                "outfit": ch.get("outfit", ""), "action": ch.get("action", ""),
                "entity": ent,
            }
            visible_char_slots.append(slot_info)
            resolved_entities.append({k: v for k, v in slot_info.items() if k != "entity"})
            if ent.get("privateNotes"):
                local_only.append({"kind": "privateNotes", "entity_id": ent["id"], "name": ent["name"],
                                   "reason": "私有备注永不外发"})

        if place_ext:
            p_ent, p_via = _match_entity_by_external(entities, world_id, branch_id, "place", place_ext, strict=strict)
            if p_ent is None and aliases_enabled and p_via != "unregistered_branch":
                m_p, amb = _match_text_aliases(alias_entities, world_id, "place", place_ext, pin_map)
                ambiguities.extend(amb)
                if m_p:
                    p_ent, p_via = m_p[0]["entity"], m_p[0]["via"]
            if p_ent is None:
                msg = f"场所 {place_ext} 未在世界 {world_id} 登记（不以其他地点替代）"
                missing.append({"slot": f"place:{place_ext}", "kind": "place", "externalId": place_ext,
                                "reason": "unregistered_place", "detail": msg,
                                "policy": ret_cfg.get("missingPlace", "omit")})
                if ret_cfg.get("missingPlace", "omit") == "stop" and blocking is None:
                    blocking = {"code": "asset_unavailable", "error": msg}
            elif not p_ent["enabled"]:
                msg = f"场所「{p_ent['name']}」已停用"
                excluded.append({"slot": f"place:{place_ext}", "entity_id": p_ent["id"],
                                 "reason": "entity_disabled", "detail": msg})
                if ret_cfg.get("missingPlace", "omit") == "stop" and blocking is None:
                    blocking = {"code": "asset_unavailable", "error": msg}
            else:
                place_slot = {
                    "slot": f"place:{place_ext}", "role": "place", "visible": True,
                    "externalId": place_ext, "entity_id": p_ent["id"], "entity_rev": p_ent["rev"],
                    "name": p_ent["name"], "via": p_via, "entity": p_ent,
                }
                resolved_entities.append({k: v for k, v in place_slot.items() if k != "entity"})
                if p_ent.get("privateNotes"):
                    local_only.append({"kind": "privateNotes", "entity_id": p_ent["id"], "name": p_ent["name"],
                                       "reason": "私有备注永不外发"})
    elif aliases_enabled:
        # Plain text mode: deterministic alias matching within world_id
        obs_id = _detect_text_observer(request_text, alias_entities, world_id)
        if obs_id and obs_id in entities:
            perspective = "first_person"
            observer_entity_id = obs_id
            observer_name = entities[obs_id]["name"]
            resolved_entities.append({
                "slot": "observer", "role": "observer", "visible": False,
                "entity_id": obs_id, "entity_rev": entities[obs_id]["rev"],
                "name": observer_name, "via": "text_observer_phrase",
            })
            local_only.append({"kind": "observer", "entity_id": obs_id, "name": observer_name,
                               "reason": "第一人称观察者不入镜"})
            notes.append(f"{observer_name}为第一人称观察者（不入镜）")

        char_hits, char_amb = _match_text_aliases(alias_entities, world_id, "character", request_text, pin_map)
        ambiguities.extend(char_amb)
        for idx, hit in enumerate(char_hits):
            e = hit["entity"]
            if e["id"] == observer_entity_id:
                excluded.append({"slot": f"character:{e['id']}", "entity_id": e["id"], "name": e["name"],
                                 "reason": "observer_not_visible", "detail": "文本中识别为观察者，排除出可见人物"})
                continue
            slot_info = {
                "slot": f"character:{e['id']}", "role": "subject", "visible": True, "orderIndex": idx,
                "entity_id": e["id"], "entity_rev": e["rev"], "name": e["name"], "via": hit["via"],
                "outfit": "", "action": "", "entity": e,
            }
            visible_char_slots.append(slot_info)
            resolved_entities.append({k: v for k, v in slot_info.items() if k != "entity"})

        place_hits, place_amb = _match_text_aliases(alias_entities, world_id, "place", request_text, pin_map)
        ambiguities.extend(place_amb)
        if place_hits:
            p = place_hits[0]["entity"]
            place_slot = {
                "slot": f"place:{p['id']}", "role": "place", "visible": True,
                "entity_id": p["id"], "entity_rev": p["rev"], "name": p["name"],
                "via": place_hits[0]["via"], "entity": p,
            }
            resolved_entities.append({k: v for k, v in place_slot.items() if k != "entity"})

    # Dynamic text matching for objects when matchObjectsInText is enabled (even on structured lca.scene/1!)
    fixed_slots: list[dict] = []
    seen_obj_ids: set[str] = set()
    obj_ids = [x.strip() for x in str(id_cfg.get("objectSlots", "")).split(",") if x.strip()]
    for oid in obj_ids:
        ent = entities.get(oid)
        if ent and ent["kind"] == "object" and ent["enabled"] and ent["world_id"] == world_id:
            seen_obj_ids.add(ent["id"])
            slot = {"slot": f"object:{oid}", "role": "object", "visible": True,
                    "entity_id": ent["id"], "entity_rev": ent["rev"], "name": ent["name"],
                    "via": "author_fixed_slot", "entity": ent}
            fixed_slots.append(slot)
            resolved_entities.append({k: v for k, v in slot.items() if k != "entity"})
        else:
            missing.append({"slot": f"object:{oid}", "kind": "object", "entity_id": oid,
                            "reason": "fixed_object_missing", "detail": f"固定物件 {oid} 不可用或不在范围", "policy": "omit"})
    if id_cfg.get("matchObjectsInText", False):
        obj_hits, obj_amb = _match_text_aliases(alias_entities, world_id, "object", request_text, pin_map)
        ambiguities.extend(obj_amb)
        for hit in obj_hits:
            ent = hit["entity"]
            if ent["id"] not in seen_obj_ids:
                seen_obj_ids.add(ent["id"])
                slot = {"slot": f"object:{ent['id']}", "role": "object", "visible": True,
                        "entity_id": ent["id"], "entity_rev": ent["rev"], "name": ent["name"],
                        "via": hit["via"], "entity": ent}
                fixed_slots.append(slot)
                resolved_entities.append({k: v for k, v in slot.items() if k != "entity"})
    style_id = str(id_cfg.get("styleSlot", "")).strip()
    if style_id:
        ent = entities.get(style_id)
        if ent and ent["kind"] == "style" and ent["enabled"] and ent["world_id"] == world_id:
            slot = {"slot": f"style:{style_id}", "role": "style", "visible": True,
                    "entity_id": ent["id"], "entity_rev": ent["rev"], "name": ent["name"],
                    "via": "author_fixed_slot", "entity": ent}
            fixed_slots.append(slot)
            resolved_entities.append({k: v for k, v in slot.items() if k != "entity"})
        else:
            missing.append({"slot": f"style:{style_id}", "kind": "style", "entity_id": style_id,
                            "reason": "fixed_style_missing", "detail": f"固定画风 {style_id} 不可用或不在范围", "policy": "omit"})

    if ambiguities and blocking is None:
        terms = "、".join(a["term"] for a in ambiguities)
        blocking = {"code": "ambiguous_identity", "error": f"存在同名/重复别名冲突（{terms}），请明确指定或消歧。"}

    place_hints = place_slot["entity"].get("closeupHints", []) if place_slot else []
    extra_hints_cfg = [x.strip() for x in str(ret_cfg.get("closeupHints", "")).split(",") if x.strip()]
    wants_close = _is_closeup_request(request_text, (*place_hints, *extra_hints_cfg))
    shot_kind = "close" if wants_close else "wide"
    place_key_low = (
        (place_slot["externalId"] if place_slot and place_slot.get("externalId") else "")
        or (place_slot["name"] if place_slot else "")
        or (place_ext or "")
    ).lower()
    is_home_indoor = place_key_low in _INDOOR_HOME_PLACES

    # --- Step 2: Asset Retrieval & Binding Selection ---
    def _resolve_default_outfit(entity: dict, action_text: str) -> str:
        """Choose sensible default outfit when request omits `outfit` so outfits never mix randomly."""
        cues = _infer_scene_cues(action_text, request_text, scene_time)
        ent_variants = {
            b["variant"] for b in bindings.values()
            if b["entity_id"] == entity["id"] and b["status"] in ("default", "adopted")
            and b["purpose"] in ("actor", "body") and b["variant"]
        }
        if "winter" in cues and "winter" in ent_variants:
            return "winter"
        if not is_home_indoor and (place_slot is not None or bool(place_ext)):
            out_v = entity.get("defaultOutingVariant", "")
            if out_v and out_v in ent_variants:
                return out_v
            if "outing" in ent_variants:
                return "outing"
        def_v = entity.get("defaultVariant", "")
        if def_v and def_v in ent_variants:
            return def_v
        return ""

    def _pick_binding(
        slot_key: str,
        entity: dict,
        wanted_purpose: str | tuple[str, ...],
        wanted_variant: str = "",
        *,
        explicit_variant: bool = True,
        cues: set[str] | None = None,
        allow_candidate_pin: bool = False,
    ) -> tuple[dict | None, list[dict], str]:
        """Select the best binding for (entity, purpose(s), variant). Returns (chosen, rejected_list, reason)."""
        wanted_purposes = (wanted_purpose,) if isinstance(wanted_purpose, str) else tuple(wanted_purpose)
        rejected_local: list[dict] = []
        pin_spec = manual_pins.get(slot_key) if draft_mode else None
        pin_id, _, pin_rev = (pin_spec or "").partition("@")
        cue_set = cues or set()

        cands = []
        for b in sorted(bindings.values(), key=lambda x: x["id"]):
            if b["entity_id"] != entity["id"]:
                continue
            if b["status"] == "disabled":
                rejected_local.append({"binding_id": b["id"], "material": f"{b['material_id']}@{b['material_version']}",
                                       "reason": "binding_disabled", "detail": "绑定已停用"})
                continue
            if b["purpose"] not in wanted_purposes:
                continue
            if wanted_variant:
                if explicit_variant:
                    if b["variant"] != wanted_variant:
                        rejected_local.append({"binding_id": b["id"], "variant": b["variant"],
                                               "reason": "variant_mismatch",
                                               "detail": f"服装/变体不匹配（需要 {wanted_variant}，该项为 {b['variant'] or '未标注'}）"})
                        continue
            if b["status"] == "candidate" and not (allow_candidate_pin or b["id"] == pin_id):
                rejected_local.append({"binding_id": b["id"], "material": f"{b['material_id']}@{b['material_version']}",
                                       "reason": "unadopted_candidate", "detail": "仅为候选图，尚未由作者采用或设为默认"})
                continue
            cond = b.get("conditions") or {}
            if cond.get("branchId") and cond["branchId"] != branch_id:
                rejected_local.append({"binding_id": b["id"], "reason": "branch_condition_mismatch",
                                       "detail": f"仅限分支 {cond['branchId']}"})
                continue
            if cond.get("perspective") and cond["perspective"] not in ("any", perspective):
                rejected_local.append({"binding_id": b["id"], "reason": "perspective_condition_mismatch",
                                       "detail": f"仅限视角 {cond['perspective']}"})
                continue
            if cond.get("shot") and cond["shot"] not in ("any", shot_kind):
                rejected_local.append({"binding_id": b["id"], "reason": "shot_condition_mismatch",
                                       "detail": f"仅限景别 {cond['shot']}"})
                continue
            if cond.get("time") and scene_time:
                t_list = [t.lower() for t in cond["time"]]
                if scene_time.lower() not in t_list:
                    rejected_local.append({"binding_id": b["id"], "reason": "time_condition_mismatch",
                                           "detail": f"仅限时段 {','.join(cond['time'])}"})
                    continue
            cands.append(b)

        if pin_spec:
            chosen = next((b for b in cands if b["id"] == pin_id
                           and ("@" not in pin_spec or str(b["rev"]) == pin_rev)), None)
            if chosen:
                return chosen, rejected_local, f"author_pin:{pin_spec}"
            if "close" in wanted_purposes and bindings.get(pin_id, {}).get("purpose") == "wide":
                return None, rejected_local, "no_matching_binding"
            fail("固定的参考图版本、用途、服装或适用条件不匹配，请重新选择。", "pin_invalid", 409)
        if not cands:
            return None, rejected_local, "no_matching_binding"

        def _rank_key(b: dict):
            # Prefer inferred default variant when request omitted outfit; prefer time/tag matches when present
            var_match = 1 if (wanted_variant and b["variant"] == wanted_variant) else (
                0 if not wanted_variant and b["variant"] == "" else -1
            )
            b_tags = {t.lower() for t in (b.get("conditions") or {}).get("tags", [])}
            tag_hits = len(b_tags & {c.lower() for c in cue_set})
            time_cond = (b.get("conditions") or {}).get("time") or []
            time_hit = 1 if (scene_time and any(t.lower() == scene_time.lower() for t in time_cond)) else 0
            return (
                -var_match,
                -time_hit,
                -STATUS_RANK.get(b["status"], 0),
                -tag_hits,
                -b["priority"],
                -b["material_version"],
                b["id"],
            )

        cands.sort(key=_rank_key)
        winner = cands[0]
        tie_note = ""
        if len(cands) > 1:
            second = cands[1]
            same_rank = (
                STATUS_RANK.get(winner["status"], 0) == STATUS_RANK.get(second["status"], 0)
                and winner["priority"] == second["priority"]
                and winner["variant"] == second["variant"]
            )
            tie_note = "（同级并列，按版本/ID 确定性优先）" if same_rank else ""
            for loser in cands[1:]:
                rejected_local.append({
                    "binding_id": loser["id"],
                    "material": f"{loser['material_id']}@{loser['material_version']}",
                    "status": loser["status"],
                    "priority": loser["priority"],
                    "reason": "lower_priority_or_tiebreak",
                    "detail": f"次于选中项 {winner['id']}" + tie_note,
                })
        return winner, rejected_local, f"matched:{winner['status']}:p{winner['priority']}{tie_note}"

    def _pick_supplementary_bindings(
        slot: dict,
        active_outfit: str,
        cues: set[str],
        budget: int,
    ) -> list[tuple[dict, str]]:
        """Adaptive multi-slot picker: selects up to `budget` best angle/expression/detail refs for a character."""
        if budget <= 0:
            return []
        ent = slot["entity"]
        supp_purposes = ("face", "expression", "detail")
        cue_low = {c.lower() for c in cues}
        scored: list[tuple[int, dict, str]] = []
        for b in sorted(bindings.values(), key=lambda x: x["id"]):
            if b["entity_id"] != ent["id"] or b["status"] not in ("default", "adopted"):
                continue
            if b["purpose"] not in supp_purposes:
                continue
            # Never mix another outfit's clothing into supplementary face/detail refs!
            if b["variant"] and active_outfit and b["variant"] != active_outfit:
                excluded.append({
                    "binding_id": b["id"], "variant": b["variant"], "reason": "supplementary_outfit_guard",
                    "detail": f"防止串装排除：当前服装为 {active_outfit}，该补充参考带 {b['variant']} 服装",
                })
                continue
            cond = b.get("conditions") or {}
            if cond.get("branchId") and cond["branchId"] != branch_id:
                continue
            if cond.get("perspective") and cond["perspective"] not in ("any", perspective):
                continue
            if cond.get("shot") and cond["shot"] not in ("any", shot_kind):
                continue
            b_tags = {t.lower() for t in cond.get("tags", [])}
            hits = sorted(b_tags & cue_low)
            score = STATUS_RANK.get(b["status"], 0) * 50 + b["priority"]
            if hits:
                score += 500 * len(hits)
                why = f"adaptive_cue:{'+'.join(hits)}:p{b['priority']}"
            elif b["purpose"] == "face" and (not b_tags or b_tags & {"front", "正面", "calm", "平静", "anchor"}):
                score += 180
                why = f"adaptive_face_anchor:p{b['priority']}"
            elif b["purpose"] == "face":
                score += 80
                why = f"adaptive_face_angle:p{b['priority']}"
            else:
                # Don't randomly inject unmatched specialized expressions (like crying/worried) when there's no cue!
                continue
            scored.append((score, b, why))

        scored.sort(key=lambda row: (-row[0], -row[1]["material_version"], row[1]["id"]))
        chosen_list: list[tuple[dict, str]] = []
        used_angle_buckets: set[str] = set()
        for _, b, why in scored:
            if len(chosen_list) >= budget:
                break
            b_tags = {t.lower() for t in (b.get("conditions") or {}).get("tags", [])}
            bucket = next((g for g in ("up", "down", "profile", "three_quarter", "front") if g in b_tags), b["id"])
            if bucket in used_angle_buckets and len(scored) > budget:
                continue
            used_angle_buckets.add(bucket)
            chosen_list.append((b, why))
        return chosen_list

    raw_selected: list[dict] = []
    seen_material_sha: dict[str, str] = {}

    def _attach_binding(slot: dict, b: dict, reason: str, role_group: str, note_extra: str = "") -> None:
        nonlocal blocking
        mkey = f"{b['material_id']}@{b['material_version']}"
        mat = materials.get(mkey)
        if mat is None:
            msg = f"绑定 {b['id']} 缺少素材 {mkey}"
            missing.append({"slot": slot["slot"], "binding_id": b["id"], "reason": "material_missing", "detail": msg})
            if blocking is None:
                blocking = {"code": "asset_unavailable", "error": msg}
            return
        src_sha = mat["image"]["sha256"]
        if src_sha != b["materialSha256"]:
            msg = f"素材 {mkey} 内容指纹损坏或已篡改"
            missing.append({"slot": slot["slot"], "binding_id": b["id"], "reason": "file_mismatch", "detail": msg})
            if blocking is None:
                blocking = {"code": "asset_unavailable", "error": msg}
            return
        check(
            _allowed_purpose_for_kind(slot["entity"]["kind"], b["purpose"]),
            "绑定用途与实体类型不一致。",
            "asset_unavailable",
            409,
        )
        eff_image = b.get("croppedImage") or mat["image"]
        eff_sha = eff_image["sha256"]
        if eff_sha in seen_material_sha:
            excluded.append({
                "slot": slot["slot"], "binding_id": b["id"], "material": mkey,
                "reason": "duplicate_image_hash",
                "detail": f"与 {seen_material_sha[eff_sha]} 共用同一张图/裁片，去重排除避免多人争同一图",
            })
            return
        perm_rev = 0
        if recipient_connection:
            c_res = resolve_consent_in_scope(scope, recipient_connection, slot["entity"], b, mat)
            if c_res is None:
                msg = f"素材「{mat['label']} v{mat['version']}」未授权发往 {recipient_name}"
                excluded.append({"slot": slot["slot"], "binding_id": b["id"], "material": mkey,
                                 "reason": "material_denied", "detail": msg})
                if blocking is None:
                    blocking = {"code": "material_denied", "error": msg}
                return
            perm_rev = c_res["rev"]

        seen_material_sha[eff_sha] = slot["slot"]
        raw_selected.append({
            "slot": slot["slot"],
            "roleGroup": role_group,
            "orderIndex": slot.get("orderIndex", 99),
            "entity_id": slot["entity_id"],
            "entity_rev": slot["entity_rev"],
            "entity_name": slot["name"],
            "binding_id": b["id"],
            "binding_rev": b["rev"],
            "material_id": mat["id"],
            "material_version": mat["version"],
            "label": b.get("roleLabel") or mat["label"],
            "roleLabel": b.get("roleLabel", ""),
            "assetPrompt": b.get("assetPrompt", ""),
            "judgeNote": b.get("judgeNote", ""),
            "purpose": b["purpose"],
            "variant": b["variant"],
            "status": b["status"],
            "priority": b["priority"],
            "sha256": eff_sha,
            "sourceMaterialSha256": src_sha,
            "cropBox": b.get("cropBox"),
            "bytes": eff_image["bytes"],
            "width": eff_image["width"],
            "height": eff_image["height"],
            "image": eff_image,
            "permissionRev": perm_rev,
            "reason": reason + (f"；{note_extra}" if note_extra else ""),
        })

    max_refs = int(cmp_cfg.get("maxRefs", 4))
    effective_cap = min(max_refs, max_model_refs) if max_model_refs is not None else max_refs
    char_slot_mode = ret_cfg.get("characterSlots", "single")
    max_extra_per_actor = int(ret_cfg.get("maxExtraPerActor", 2))

    # Reserve base slots (1 per visible character + 1 place + fixed slots) so adaptive extras never overflow cap!
    reserved_base_count = (
        (len(visible_char_slots) if ret_cfg.get("includeCharacters", True) else 0)
        + (1 if (ret_cfg.get("includePlace", True) and place_slot is not None) else 0)
        + sum(
            1 for s in fixed_slots
            if (s["role"] == "object" and ret_cfg.get("includeObjects", True))
            or (s["role"] == "style" and ret_cfg.get("includeStyle", True))
        )
    )
    remaining_extra_pool = max(0, effective_cap - reserved_base_count) if char_slot_mode == "adaptive" else 0

    # Characters
    if ret_cfg.get("includeCharacters", True):
        n_chars = max(1, len(visible_char_slots))
        for idx_c, slot in enumerate(visible_char_slots):
            req_outfit = slot.get("outfit", "")
            cues = _infer_scene_cues(slot.get("action", ""), request_text, scene_time)
            explicit_var = bool(req_outfit)
            wanted_var = req_outfit if explicit_var else _resolve_default_outfit(slot["entity"], slot.get("action", ""))
            primary_purposes = ("actor", "body") if char_slot_mode == "adaptive" else "actor"
            chosen, rej, why = _pick_binding(
                slot["slot"], slot["entity"], primary_purposes, wanted_var,
                explicit_variant=explicit_var, cues=cues,
            )
            excluded.extend(rej)
            if chosen is None:
                msg = (f"角色「{slot['name']}」缺少服装「{req_outfit}」的已采用参考图（不穿错服装）"
                       if req_outfit else f"角色「{slot['name']}」缺少已采用的人物参考图")
                pol = ret_cfg.get("missingActor", "stop")
                missing.append({"slot": slot["slot"], "kind": "character", "entity_id": slot["entity_id"],
                                "outfit": req_outfit, "reason": "actor_binding_missing", "detail": msg, "policy": pol})
                if pol == "stop" and blocking is None:
                    blocking = {"code": "asset_unavailable", "error": msg}
                elif pol == "describe":
                    notes.append(f"{msg}，按策略改用已批准文字描述")
            else:
                _attach_binding(slot, chosen, why, "actor")
                if char_slot_mode == "adaptive" and remaining_extra_pool > 0:
                    chars_left = n_chars - idx_c
                    share = min(max_extra_per_actor, (remaining_extra_pool + chars_left - 1) // chars_left)
                    extras = _pick_supplementary_bindings(slot, chosen["variant"], cues, share)
                    for ext_b, ext_why in extras:
                        before_len = len(raw_selected)
                        _attach_binding(slot, ext_b, ext_why, "actor")
                        if len(raw_selected) > before_len:
                            remaining_extra_pool = max(0, remaining_extra_pool - 1)

    # Place (wide vs close honesty + time-of-day matching!)
    if ret_cfg.get("includePlace", True) and place_slot is not None:
        p_cues = _infer_scene_cues("", request_text, scene_time)
        if wants_close:
            close_b, rej_c, why_c = _pick_binding(
                place_slot["slot"], place_slot["entity"], "close", "", explicit_variant=False, cues=p_cues
            )
            excluded.extend(rej_c)
            if close_b is not None:
                _attach_binding(place_slot, close_b, why_c, "place")
            else:
                pol = ret_cfg.get("missingClose", "fallback_wide")
                gap_msg = f"场所「{place_slot['name']}」缺少近景参考"
                if pol == "stop":
                    missing.append({"slot": place_slot["slot"], "kind": "place", "entity_id": place_slot["entity_id"],
                                    "reason": "close_missing", "detail": gap_msg + "，已按策略停止", "policy": pol})
                    if blocking is None:
                        blocking = {"code": "asset_unavailable", "error": gap_msg + "，已按策略停止。"}
                elif pol == "fallback_wide":
                    wide_b, rej_w, why_w = _pick_binding(
                        place_slot["slot"], place_slot["entity"], "wide", "", explicit_variant=False, cues=p_cues
                    )
                    excluded.extend(rej_w)
                    honest = "缺少近景，仅作全景环境参考（绝不伪称近景或以其他地点替代）"
                    missing.append({"slot": place_slot["slot"], "kind": "place", "entity_id": place_slot["entity_id"],
                                    "reason": "close_missing_fallback_wide", "detail": gap_msg + "；" + honest,
                                    "policy": pol})
                    notes.append(honest)
                    if wide_b is not None:
                        _attach_binding(place_slot, wide_b, why_w, "place", note_extra=honest)
                    else:
                        if ret_cfg.get("missingPlace", "omit") == "stop" and blocking is None:
                            blocking = {"code": "asset_unavailable", "error": f"场所「{place_slot['name']}」既缺近景也缺全景参考。"}
                elif pol == "describe":
                    missing.append({"slot": place_slot["slot"], "kind": "place", "entity_id": place_slot["entity_id"],
                                    "reason": "close_missing", "detail": gap_msg + "，改用已批准文字描述", "policy": pol})
                    notes.append(gap_msg + "，按策略仅用文字说明")
                else:
                    missing.append({"slot": place_slot["slot"], "kind": "place", "entity_id": place_slot["entity_id"],
                                    "reason": "close_missing", "detail": gap_msg + "，已省略场所参考", "policy": pol})
        else:
            wide_b, rej_w, why_w = _pick_binding(
                place_slot["slot"], place_slot["entity"], ("wide", "medium"), "", explicit_variant=False, cues=p_cues
            )
            excluded.extend(rej_w)
            if wide_b is not None:
                _attach_binding(place_slot, wide_b, why_w, "place")
            else:
                pol = ret_cfg.get("missingPlace", "omit")
                msg = f"场所「{place_slot['name']}」缺少全景参考图"
                missing.append({"slot": place_slot["slot"], "kind": "place", "entity_id": place_slot["entity_id"],
                                "reason": "place_binding_missing", "detail": msg, "policy": pol})
                if pol == "stop" and blocking is None:
                    blocking = {"code": "asset_unavailable", "error": msg}

    # Fixed & dynamically matched objects & styles
    for slot in fixed_slots:
        if slot["role"] == "object" and not ret_cfg.get("includeObjects", True):
            continue
        if slot["role"] == "style" and not ret_cfg.get("includeStyle", True):
            continue
        chosen, rej, why = _pick_binding(slot["slot"], slot["entity"], slot["role"], "", explicit_variant=False)
        excluded.extend(rej)
        if chosen is not None:
            _attach_binding(slot, chosen, why, slot["role"])
        else:
            missing.append({"slot": slot["slot"], "kind": slot["role"], "entity_id": slot["entity_id"],
                            "reason": "binding_missing", "detail": f"「{slot['name']}」暂无已采用参考图", "policy": "omit"})

    # --- Step 3: Ordering, Cap Enforcement & Minimal Text Projection ---
    order_mode = cmp_cfg.get("order", "actor-first")
    purpose_subrank = {"actor": 0, "body": 0, "face": 1, "expression": 2, "detail": 3}
    if order_mode == "actor-first":
        group_rank = {"actor": 0, "place": 1, "object": 2, "style": 3}
        raw_selected.sort(key=lambda r: (
            group_rank.get(r["roleGroup"], 9), r["orderIndex"], purpose_subrank.get(r["purpose"], 5), r["binding_id"]
        ))
    elif order_mode == "face-first":
        face_rank = {"face": 0, "expression": 0, "detail": 1, "actor": 2, "body": 2}
        group_rank = {"actor": 0, "place": 1, "object": 2, "style": 3}
        raw_selected.sort(key=lambda r: (
            group_rank.get(r["roleGroup"], 9), r["orderIndex"], face_rank.get(r["purpose"], 5), r["binding_id"]
        ))
    elif order_mode == "place-first":
        group_rank = {"place": 0, "actor": 1, "object": 2, "style": 3}
        raw_selected.sort(key=lambda r: (
            group_rank.get(r["roleGroup"], 9), r["orderIndex"], purpose_subrank.get(r["purpose"], 5), r["binding_id"]
        ))
    elif order_mode == "priority":
        raw_selected.sort(key=lambda r: (-r["priority"], r["orderIndex"], r["binding_id"]))
    else:  # input-order
        raw_selected.sort(key=lambda r: (r["orderIndex"], purpose_subrank.get(r["purpose"], 5), r["binding_id"]))

    max_refs = int(cmp_cfg.get("maxRefs", 4))
    effective_cap = min(max_refs, max_model_refs) if max_model_refs is not None else max_refs
    if len(raw_selected) > effective_cap and blocking is None:
        blocking = {
            "code": "provider_refs",
            "error": f"本场命中 {len(raw_selected)} 张参考图，超过允许上限 {effective_cap} 张（拒绝静默截断）。",
        }

    if cmp_cfg.get("requireImageForEdit", False) and not raw_selected and blocking is None:
        blocking = {
            "code": "asset_unavailable",
            "error": "参考图编辑至少需要 1 张有效参考图，已停止（不会静默降级为文生图）。",
        }

    # Minimal outbound text projection — NEVER includes raw JSON, internal IDs, or privateNotes!
    proj_lines: list[str] = [request_text.strip()]
    projected_fields: list[dict] = [{"source": "request", "text": request_text.strip()}]

    if cmp_cfg.get("projectObserverNote", True) and perspective == "first_person":
        # The local identity resolves the camera. Project only its pose, leaving the author's request intact.
        line = "视角：第一人称（观察者本人不入镜）"
        proj_lines.append(line)
        projected_fields.append({"source": "camera.perspective", "text": line})
    elif cmp_cfg.get("projectObserverNote", True) and perspective == "third_person":
        line = "视角：第三人称"
        proj_lines.append(line)
        projected_fields.append({"source": "camera.perspective", "text": line})

    if cmp_cfg.get("projectTime", True) and scene_time:
        line = f"时段：{scene_time}"
        proj_lines.append(line)
        projected_fields.append({"source": "scene.time", "text": line})

    if cmp_cfg.get("projectAction", True):
        for slot in visible_char_slots:
            if slot.get("action"):
                line = f"{slot['name']}动作：{slot['action']}"
                proj_lines.append(line)
                projected_fields.append({"source": f"{slot['slot']}.action", "text": line})

    if cmp_cfg.get("projectPublicDesc", True):
        for slot in [*visible_char_slots, *([place_slot] if place_slot else []), *fixed_slots]:
            ent = slot["entity"]
            if ent.get("allowPublicDesc") and ent.get("publicDesc"):
                line = f"{ent['name']}：{ent['publicDesc']}"
                proj_lines.append(line)
                projected_fields.append({"source": f"{slot['slot']}.publicDesc", "entity_id": ent["id"], "text": line})
            elif ent.get("publicDesc") and not ent.get("allowPublicDesc"):
                local_only.append({"kind": "publicDesc_blocked", "entity_id": ent["id"], "name": ent["name"],
                                   "reason": "未开启描述外发开关，描述文字仅留在本机"})

    entities_by_id = {
        s["entity_id"]: s["entity"]
        for s in [*visible_char_slots, *([place_slot] if place_slot else []), *fixed_slots]
        if s and s.get("entity") is not None
    }
    acg_info = acg_layout.compile_acg_layout(
        request_text=request_text,
        camera_mode=cmp_cfg.get("cameraPreset", "off"),
        project_visual_spec=bool(cmp_cfg.get("projectVisualSpec", False)),
        project_asset_prompt=bool(cmp_cfg.get("projectAssetPrompt", False)),
        topology_guard=cmp_cfg.get("topologyGuard", "auto"),
        camera_override=cmp_cfg.get("cameraOverride", ""),
        visible_char_slots=[*visible_char_slots, *unregistered_char_slots],
        place_slot=place_slot,
        place_hint=place_slot["name"] if place_slot else (place_ext or ""),
        fixed_slots=fixed_slots,
        selected_refs=raw_selected,
        entities_by_id=entities_by_id,
        snapshot_v2_doc=v2_doc,
    )
    if acg_info is not None:
        proj_lines.extend(acg_info["drawLines"])
        projected_fields.extend(acg_info["projectedFields"])
        local_only.extend(acg_info["localOnly"])

    if cmp_cfg.get("projectRefOrder", True) and raw_selected:
        line = format_ref_order_line(raw_selected)
        proj_lines.append(line)
        projected_fields.append({"source": "refs.order", "text": line})

    if any(m.get("reason") == "close_missing_fallback_wide" for m in missing):
        p_label = f"「{place_slot['name']}」" if place_slot else ""
        line = f"参考说明：场所{p_label}仅提供全景环境参考，局部细节请按镜头描述自然推演。"
        proj_lines.append(line)
        projected_fields.append({"source": "missing_policy.fallback_wide", "text": line})

    shot_text = "\n".join(proj_lines)
    if len(shot_text) > MAX_PROMPT and blocking is None:
        blocking = {"code": "text_capacity", "error": f"组合后的镜头说明超过 {MAX_PROMPT} 字上限。"}

    total_bytes = sum(r["bytes"] for r in raw_selected)
    out = {
        "ruleVersion": RULE_VERSION,
        "scopeKind": scope.get("kind", "live"),
        "scopeHash": scope.get("manifestHash", ""),
        "sceneMeta": {
            "world_id": world_id,
            "branch_id": branch_id,
            "perspective": perspective,
            "observer": observer_name,
            "observerEntityId": observer_entity_id,
            "place": place_slot["name"] if place_slot else (place_ext or ""),
            "time": scene_time,
            "structured": is_structured,
        },
        "resolvedEntities": resolved_entities,
        "selectedRefs": raw_selected,
        "excluded": excluded,
        "missing": missing,
        "ambiguities": ambiguities,
        "notes": notes,
        "localOnly": local_only,
        "projectedFields": projected_fields,
        "shotText": shot_text,
        "outboundManifest": {
            "recipient": recipient_name,
            "connection": recipient_connection,
            "text": shot_text,
            "refs": [
                {
                    "order": idx,
                    "material_id": r["material_id"],
                    "material_version": r["material_version"],
                    "label": r["label"],
                    "purpose": r["purpose"],
                    "variant": r["variant"],
                    "entity_name": r["entity_name"],
                    "sha256": r["sha256"],
                    "bytes": r["bytes"],
                    "width": r["width"],
                    "height": r["height"],
                    "normalization": "RGB PNG",
                }
                for idx, r in enumerate(raw_selected, 1)
            ],
            "totalRefBytes": total_bytes,
            "refCount": len(raw_selected),
        },
        "blockingFault": blocking,
    }
    hash_payload = {
        "ruleVersion": RULE_VERSION,
        "sceneMeta": out["sceneMeta"],
        "selectedRefs": [(r["material_id"], r["material_version"], r["purpose"], r["sha256"]) for r in raw_selected],
        "shotText": shot_text,
        "blocking": blocking,
    }
    if acg_info is not None:
        out["acgLayout"] = acg_info
        hash_payload["acgLayout"] = {
            "preset": acg_info["preset"],
            "topologyGuard": acg_info["topologyGuard"],
            "bypassFaceRefine": acg_info["bypassFaceRefine"],
            "seatRubricPatches": acg_info["seatRubricPatches"],
        }
    out["resolutionHash"] = digest(hash_payload)
    if compiled_v2 is not None:
        out["compiledSnapshotV2"] = {
            "director": compiled_v2["director"],
            "draw": compiled_v2["draw"],
            "judge": compiled_v2["judge"],
            "checks": compiled_v2["checks"],
            "digest": compiled_v2["digest"],
        }
    return out


def extract_semantic_config(graph: dict) -> dict:
    """Extract SceneInput / IdentityResolve / AssetRetrieve / AssetCompose config from a graph."""
    from .catalog import PREFIX
    cfg: dict[str, dict] = {"hasScene": False, "scene": {}, "identity": {}, "retrieve": {}, "compose": {}}
    for n in graph.get("nodes", []):
        t = n["type"]
        if t == PREFIX + "SceneInput":
            cfg["hasScene"] = True
            cfg["scene"] = dict(n["data"], _node=n["id"])
        elif t == PREFIX + "IdentityResolve":
            cfg["identity"] = dict(n["data"], _node=n["id"])
        elif t == PREFIX + "AssetRetrieve":
            cfg["retrieve"] = dict(n["data"], _node=n["id"])
        elif t == PREFIX + "AssetCompose":
            cfg["compose"] = dict(n["data"], _node=n["id"])
    cfg["identity"]["defaultWorld"] = cfg["scene"].get("defaultWorld") or "demo"
    return cfg


def diff_trial_vs_scope(trial_resolution: dict | None, release_scope: dict, live_scope: dict) -> dict:
    """Build clean author-facing diff comparing 'this trial run' vs 'release allowed scope'."""
    trial_ent_ids = sorted({e["entity_id"] for e in (trial_resolution or {}).get("resolvedEntities", []) if e.get("entity_id")})
    trial_bind_ids = sorted({r["binding_id"] for r in (trial_resolution or {}).get("selectedRefs", []) if r.get("binding_id")})
    rel_ent_ids = sorted(release_scope.get("entities", {}).keys())
    rel_bind_ids = sorted(release_scope.get("bindings", {}).keys())
    unapproved_ent_ids = sorted(set(live_scope.get("entities", {}).keys()) - set(rel_ent_ids))
    unapproved_bind_ids = sorted(set(live_scope.get("bindings", {}).keys()) - set(rel_bind_ids))
    return {
        "trial": {
            "entityIds": trial_ent_ids,
            "bindingIds": trial_bind_ids,
            "refs": (trial_resolution or {}).get("selectedRefs", []),
            "sceneMeta": (trial_resolution or {}).get("sceneMeta", {}),
        },
        "releaseScope": {
            "ruleVersion": release_scope.get("ruleVersion", RULE_VERSION),
            "manifestHash": release_scope.get("manifestHash", ""),
            "allowedWorlds": release_scope.get("allowedWorlds", []),
            "allowedBranches": release_scope.get("allowedBranches", []),
            "entityIds": rel_ent_ids,
            "entities": [
                {"id": e["id"], "rev": e["rev"], "kind": e["kind"], "world_id": e["world_id"], "name": e["name"]}
                for e in release_scope.get("entities", {}).values()
            ],
            "bindingIds": rel_bind_ids,
            "bindings": [
                {
                    "id": b["id"], "rev": b["rev"], "entity_id": b["entity_id"],
                    "material": f"{b['material_id']}@{b['material_version']}",
                    "purpose": b["purpose"], "variant": b["variant"], "status": b["status"],
                    "sha256": b["materialSha256"][:12],
                }
                for b in release_scope.get("bindings", {}).values()
            ],
            "extraBeyondTrialEntities": sorted(set(rel_ent_ids) - set(trial_ent_ids)),
            "extraBeyondTrialBindings": sorted(set(rel_bind_ids) - set(trial_bind_ids)),
        },
        "excludedFromRelease": {
            "entityIds": unapproved_ent_ids,
            "bindingIds": unapproved_bind_ids,
        },
    }
