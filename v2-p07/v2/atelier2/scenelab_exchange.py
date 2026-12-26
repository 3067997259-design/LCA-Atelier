"""One-way, offline W1 draft reader and shareable, revocable local project export."""
from __future__ import annotations

from copy import deepcopy
import re

from .common import check, fail, text_value
from .scene_contract import _ext_id
from .scenelab_model import (CLOCK, KNOWN, STATUS, bounded_doc, integer, keys,
                             select_shot, sequence, structure, validate, visible_ids)
from .scenelab_samples import FORMAT

DRAFT = "visual-snapshot-draft/0"
SNAPSHOT_V2 = "visual-snapshot/2"
_V2_ROLES = ("place", "person", "prop", "phenomenon")
_V2_REQUIRED = "format snapshot_id scope moment scene view request entities shot"
_REQUIRED = "format snapshot_id scope moment scene view request entities facts shot distribution"
_ANTI_CLICHE_BOILERPLATES = (
    "禁磨平为千篇一律的大众鹅蛋脸或通用白衬衫百褶裙模板",
    "禁磨平为大众鹅蛋脸或通用白衬衫百褶裙模板",
)
_GLOBAL_SOFT_PREFIXES = (
    "反套路禁画：",
    "全员反套路禁画：",
    "跨角色反套路禁画：",
    "角色反套路禁画：",
    "各角色禁套俗套或越界特征：",
    "同场角色禁套俗套或越界特征：",
)
_UNSAFE_FORBID_CTRL = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\ud800-\udfff\u202a-\u202e\u2066-\u2069]")
_KINDS = ("person", "place", "book_copy", "bookmark", "rail")
_ROLES = {"person": "人物", "place": "地点", "book_copy": "藏书", "bookmark": "书签", "rail": "护栏"}
_PROPERTIES = {
    "standing_height_cm": ("person",),
    "rail_top_cm": ("rail",),
    "held_by": ("book_copy", "bookmark"),
    "owner": ("book_copy", "bookmark"),
    "location": ("book_copy", "bookmark"),
    "cover_color": ("book_copy", "bookmark"),
}


def _unique(raw, allowed, required, path, count=64):
    seen = set()
    for i, obj in enumerate(sequence(raw, count, path)):
        p = f"{path}/{i}"
        keys(obj, allowed, required, p)
        key = _ext_id(obj["id"], p + "/id")
        check(key not in seen, f"{p}/id 与先前条目重复。", "scene_duplicate")
        seen.add(key)
        yield obj, p


def _read_entities(data):
    entities = {}
    for e, p in _unique(data, "id kind name state visible", "id kind state", "/entities"):
        kind = e["kind"]
        check(kind in _KINDS, f"{p}/kind 不受支持。", "snapshot_kind")
        integer(e["state"], p + "/state")
        if "name" in e:
            text_value(e["name"], 96, p + "/name")
        if kind == "person" or "visible" in e:
            check(type(e.get("visible")) is bool, f"{p}/visible 需要布尔值。", "snapshot_visible")
        entities[e["id"]] = e
    return entities


def _read_facts(data, entities):
    normalized = []
    confirmed = {}
    seen = set()
    for f, p in _unique(data, "id subject property value basis status use", "id subject property status", "/facts"):
        target = _ext_id(f["subject"], p + "/subject")
        check(target in entities, f"{p}/subject 缺少实体。", "snapshot_entity")
        key = f["property"]
        check(type(key) is str and entities[target]["kind"] in _PROPERTIES.get(key, ()),
              f"{p}/property 无法无损映射到当前场景。", "snapshot_property")
        check((target, key) not in seen, f"{p}/property 同一对象同一属性有多条断言。", "snapshot_conflict")
        seen.add((target, key))
        status = f["status"]
        use = f.get("use", "visible")
        check(status in STATUS and use in ("local_only", "visible"),
              f"{p} 的状态或使用范围不受支持。", "snapshot_scope")
        if "basis" in f:
            text_value(f["basis"], 256, p + "/basis")
        if status in KNOWN:
            check("value" in f and "basis" in f, f"{p} 缺少值或来源。", "snapshot_basis")
            v = f["value"]
            if key in ("standing_height_cm", "rail_top_cm"):
                check(type(v) in (int, float) and 0 < v <= 3000,
                      f"{p}/value 需要以厘米计的正数。", "snapshot_dimension")
            elif key in ("held_by", "owner", "location"):
                _ext_id(v, p + "/value")
                check(v in entities and (key != "held_by" or entities[v]["kind"] == "person"),
                      f"{p}/value 必须指向已声明的合适实体。", "snapshot_relation")
            else:
                text_value(v, 96, p + "/value")
        else:
            check("value" not in f, f"{p}/value 不能为此状态指定值。", "snapshot_value")
            if status == "absent":
                check("basis" in f, f"{p}/basis 明确不存在也需要来源。", "snapshot_basis")
        out = dict(id=f["id"], subject=target, property=key, status=status, use=use)
        if "basis" in f:
            out["source"] = f["basis"]
        if "value" in f:
            out["value"] = f["value"]
        normalized.append(out)
        # No derived public field, color, shape, or position may carry a private assertion.
        if use == "visible" and status in ("confirmed", "absent", "estimated"):
            confirmed[(target, key)] = out
    return normalized, confirmed


def _continuity(raw, entities):
    keys(raw, "previous same_instances different_instances unknown_instances", "", "/continuity")
    if "previous" in raw:
        _ext_id(raw["previous"], "/continuity/previous")
    relation = {}
    for key in ("same", "different", "unknown"):
        field = key + "_instances"
        for i, entity_id in enumerate(sequence(raw.get(field, []), 48, "/continuity/" + field)):
            path = f"/continuity/{field}/{i}"
            _ext_id(entity_id, path)
            check(entity_id in entities and entities[entity_id]["kind"] in ("book_copy", "bookmark"),
                  f"{path} 缺少实例。", "snapshot_entity")
            check(entity_id not in relation, f"{path} 声明了重复或相互矛盾的同册关系。", "snapshot_conflict")
            relation[entity_id] = key
    return relation


def import_snapshot(src):
    """Read one self-contained snapshot. References are inert, no previous picture is required."""
    bounded_doc(src)
    check(type(src) is dict and src.get("format") == DRAFT, "不支持该快照版本。", "scene_format")
    keys(src, _REQUIRED + " continuity", _REQUIRED, "W1")
    check(src["distribution"] == "local_only", "仅接受 local_only 的离线 W1 样例。", "scene_restricted", 403)
    sid = _ext_id(src["snapshot_id"], "/snapshot_id")
    scope, moment, scene, view = (src[k] for k in ("scope", "moment", "scene", "view"))
    keys(scope, "world branch", "world branch", "/scope")
    keys(moment, "event step day local_time history_revision", "event step day local_time history_revision", "/moment")
    keys(scene, "id revision place", "id revision place", "/scene")
    keys(view, "mode observer intent", "mode intent", "/view")
    check(view["intent"] == "event" and ("observer" in view) == (view["mode"] == "first_person"),
          "/view 仅接受事件重现，第一人称必须单独指定观察者。", "snapshot_view")
    _ext_id(scene["id"], "/scene/id")
    _ext_id(scene["place"], "/scene/place")
    integer(moment["day"], "/moment/day")
    check(type(moment["local_time"]) is str and CLOCK.fullmatch(moment["local_time"]),
          "/moment/local_time 需要 HH:mm 时间。", "scene_time")
    text_value(src["request"], 4096, "/request", lines=True)
    entities = _read_entities(src["entities"])
    selected = entities.get(scene["place"])
    check(selected and selected["kind"] == "place", "/scene/place 需要一个已声明的地点。", "snapshot_place")
    facts, index = _read_facts(src["facts"], entities)
    continuity = src.get("continuity", {})
    relation = _continuity(continuity, entities)
    shot = src["shot"]
    shot_keys = "must_show must_not_show performance artistic_freedom"
    keys(shot, shot_keys + " may_occlude", shot_keys, "/shot")
    check(continuity.get("previous") != sid, "/continuity/previous 不能指向本快照。", "snapshot_cycle")
    source = dict(snapshot=sid, scene=scene["id"], revision=scene["revision"],
                  historyRevision=moment["history_revision"])
    if "previous" in continuity:
        source["previous"] = continuity["previous"]
    place = dict(id=selected["id"], name=selected.get("name", "现场"), kind="generic",
                 source="W1", revision=selected["state"], status="confirmed")
    s = dict(id=scene["id"], title=f"第 {integer(moment['step'], '/moment/step')} 步",
             step=moment["step"], day=moment["day"], time=moment["local_time"], request=src["request"],
             view=view["mode"], observer=view.get("observer"), cast=[], props=[], facts=facts,
             mustShow=deepcopy(shot["must_show"]), must=[], forbid=deepcopy(shot["must_not_show"]),
             occlude=deepcopy(shot.get("may_occlude", [])), suggestions=deepcopy(shot["artistic_freedom"]),
             performance=deepcopy(shot["performance"]), camera={"mode": "ortho"}, overrides={}, locked=False)
    doc = dict(format=FORMAT, title=scene["id"], world=scope["world"], branch=scope["branch"],
               event=moment["event"], unit="cm", distribution="local_only", place=place, people=[],
               objects=[], shots=[s], art={}, w1=source)

    def confirmed(eid, prop):
        f = index.get((eid, prop))
        return f["value"] if f and f["status"] == "confirmed" else None

    people = [e for e in entities.values() if e["kind"] == "person" and e["visible"]]
    visible_rank = {p["id"]: i for i, p in enumerate(people)}
    for key, e in entities.items():
        if key == place["id"]:
            continue
        kind = e["kind"]
        visible = e.get("visible", kind != "place")
        seq = len(doc["people"] if kind == "person" else doc["objects"]) + 1
        base = dict(id=key, name=e.get("name", _ROLES[kind] + str(seq)), source="W1",
                    revision=e["state"], status="confirmed")
        if kind == "person":
            fact = index.get((key, "standing_height_cm"))
            if fact and fact["status"] in KNOWN:
                base.update(height=fact["value"], measurement="自然直立，不含鞋底",
                            source=fact["source"], status=fact["status"])
            doc["people"].append(base)
            actor = dict(id=key, visible=visible)
            if visible:
                # Local layout only. These guesses never become a person's measurements.
                actor["x"] = (2*visible_rank[key] - len(people) + 1) * 44
            s["cast"].append(actor)
            continue
        base.update(kind={"place": "anchor", "book_copy": "book"}.get(kind, kind), version=e["state"])
        prop = dict(id=key, visible=visible, version=e["state"])
        if key in relation:
            prop.update(identity=relation[key])
        if kind == "rail":
            rail = index.get((key, "rail_top_cm"))
            if visible and rail and rail["status"] in KNOWN:
                check("rail" not in place, "本地构图一次只能使用一处护栏。", "snapshot_rail")
                place.update(kind="roof", rail=rail["value"], railBase="floor",
                             status=rail["status"], source=rail["source"])
        if kind in ("book_copy", "bookmark"):
            holder = index.get((key, "held_by"))
            location = confirmed(key, "location")
            if holder and holder["status"] in ("confirmed", "absent"):
                prop["holder"] = holder.get("value")
                if prop["holder"]:
                    check(not location or location == prop["holder"],
                          "持有人与物件位置互相矛盾。", "snapshot_relation")
            if location is not None:
                prop["location"] = location
            owner = confirmed(key, "owner")
            if owner is not None:
                base["owner"] = owner
            color = confirmed(key, "cover_color")
            if color is not None:
                prop["cover"] = color
        doc["objects"].append(base)
        s["props"].append(prop)
    result = validate(doc)
    fatal = [i for i in result["issues"] if i["level"] == "error" and i["code"] != "fact_conflict"]
    if fatal:
        fail(fatal[0]["message"], fatal[0]["code"], path=fatal[0]["path"])
    return doc


def _identity_rule_coverage(name, explicit_must):
    """Recognize both Entelecheia and SceneLab headings for this actor only."""
    covered = set()
    for line in explicit_must:
        if not line.startswith(name):
            continue
        heading, _, body = line[len(name):].partition("：")
        # One exporter adds height and pose in parentheses, the other only pose.
        category = heading.partition("（")[0]
        if category in ("骨相五官", "骨相与五官"):
            covered.add("face")
            if "；发型：" in body:
                covered.add("hair")
        elif category == "功能发型":
            covered.add("hair")
        elif category in ("体格重心", "体格与体态"):
            covered.add("pose")
        elif category in ("衣着与明度", "衣着廓形与明度块"):
            covered.add("attire")
        elif category in ("现代日常番自洽语境", "现代沿海大学城日常番写实语境"):
            covered.add(category)
    return covered


def prompt_appearance(actor, must):
    """Keep the full V2 record for layout. Omit a generated summary from prose
    only when each literal value is in this actor's matching required clauses."""
    appearance = actor.get("appearance", "")
    if not str(actor.get("source", "")).startswith("V2:"):
        return appearance
    prefix, marker, summary = appearance.rpartition("骨相：")
    if not marker or (prefix and not prefix.endswith("；")):
        return appearance
    try:
        face, remainder = summary.split("；发型：")
        jaw, brow = face.split("、")
        hair, remainder = remainder.split("；体态：")
        build, remainder = remainder.split("；衣着：")
        attire, lum = remainder.split("；明度：")
        outer, mid, lower = attire.split("/")
    except ValueError:
        return appearance
    if not all((jaw, brow, hair, build, outer, mid, lower, lum)):
        return appearance

    # Match complete fields of the two known formats, never a substring of
    # another term or a negation. Unrecognized wording keeps the summary.
    name = actor["name"]
    face_ok = hair_ok = pose_ok = attire_ok = False
    layers = set()
    for line in must:
        covered = _identity_rule_coverage(name, (line,))
        _, _, body = line[len(name):].partition("：")
        if "face" in covered and body.startswith(f"{jaw}；{brow}；"):
            face_ok = True
        if "hair" in covered and (body.endswith(f"；发型：{hair}") or body == hair
                                  or (body.startswith(hair + "（") and body.endswith("）"))):
            hair_ok = True
        if "pose" in covered and body.startswith(build + "；"):
            pose_ok = True
        if "attire" in covered:
            layers.update(body.split("；"))
            if ((body.startswith(f"外层{outer}，内搭{mid}，下装{lower}；") and body.endswith(f"；明度：{lum}"))
                    or (body.startswith(f"外层{outer}，内层{mid}，下装鞋履{lower}；")
                        and body.endswith(f"；明度对比：{lum}"))):
                attire_ok = True
    if {f"外层：{outer}", f"内层：{mid}", f"下装鞋履：{lower}", f"明度对比：{lum}"} <= layers:
        attire_ok = True
    return prefix.removesuffix("；") if face_ok and hair_ok and pose_ok and attire_ok else appearance


def _format_visual_identity_anchor(name, anchor, path, explicit_must=(), explicit_forbid=()):
    """Validate and translate an Entelecheia `VisualIdentityAnchor` into geometric appearance + must/forbid rules."""
    check(type(anchor) is dict, f"{path} 须为对象。", "snapshot_anchor")
    keys(
        anchor,
        "facialBoneAndFeatures somaticAndPose layeredAttireAndValueBlock antiClicheForbid modernSliceOfLifeTag",
        "facialBoneAndFeatures somaticAndPose layeredAttireAndValueBlock",
        path,
    )
    facial = anchor["facialBoneAndFeatures"]
    somatic = anchor["somaticAndPose"]
    attire = anchor["layeredAttireAndValueBlock"]
    check(type(facial) is dict and type(somatic) is dict and type(attire) is dict,
          f"{path} 须包含骨相、体态与衣着三组对象。", "snapshot_anchor")

    keys(
        facial,
        "jawContour jawDescription browEyeSlope browEyeDescription skinAndLocalMark hairStyleCategory hairFunctionalReason",
        "jawDescription browEyeDescription skinAndLocalMark hairFunctionalReason",
        path + "/facialBoneAndFeatures",
    )
    keys(
        somatic,
        "standingHeightCm heightBucket buildArchetype buildDescription staticWeightBias handHabit recommendedPoseArchetype",
        "standingHeightCm buildDescription staticWeightBias handHabit",
        path + "/somaticAndPose",
    )
    keys(
        attire,
        "silhouetteGeometry outerLayer midOrBaseLayer footwearAndLower weatheredMarks luminancePattern luminanceDescription groundedCostumeNote",
        "outerLayer midOrBaseLayer footwearAndLower luminanceDescription",
        path + "/layeredAttireAndValueBlock",
    )

    jaw = text_value(facial["jawDescription"], 160, path + "/facialBoneAndFeatures/jawDescription")
    brow = text_value(facial["browEyeDescription"], 160, path + "/facialBoneAndFeatures/browEyeDescription")
    mark = text_value(facial["skinAndLocalMark"], 160, path + "/facialBoneAndFeatures/skinAndLocalMark")
    hair = text_value(facial["hairFunctionalReason"], 160, path + "/facialBoneAndFeatures/hairFunctionalReason")

    h_cm = somatic["standingHeightCm"]
    check(type(h_cm) in (int, float) and 10 <= h_cm <= 450,
          f"{path}/somaticAndPose/standingHeightCm 超出范围。", "snapshot_dimension")
    build = text_value(somatic["buildDescription"], 160, path + "/somaticAndPose/buildDescription")
    weight = text_value(somatic["staticWeightBias"], 200, path + "/somaticAndPose/staticWeightBias")
    hand = text_value(somatic["handHabit"], 160, path + "/somaticAndPose/handHabit")
    pose_code = somatic.get("recommendedPoseArchetype")
    if pose_code is not None:
        pose_code = text_value(pose_code, 16, path + "/somaticAndPose/recommendedPoseArchetype")

    outer = text_value(attire["outerLayer"], 160, path + "/layeredAttireAndValueBlock/outerLayer")
    mid = text_value(attire["midOrBaseLayer"], 160, path + "/layeredAttireAndValueBlock/midOrBaseLayer")
    lower = text_value(attire["footwearAndLower"], 160, path + "/layeredAttireAndValueBlock/footwearAndLower")
    lum = text_value(attire["luminanceDescription"], 180, path + "/layeredAttireAndValueBlock/luminanceDescription")
    marks = []
    if "weatheredMarks" in attire and attire["weatheredMarks"] is not None:
        for mi, m in enumerate(sequence(attire["weatheredMarks"], 12, path + "/layeredAttireAndValueBlock/weatheredMarks")):
            marks.append(text_value(m, 96, f"{path}/layeredAttireAndValueBlock/weatheredMarks/{mi}"))
    costume_note = attire.get("groundedCostumeNote")
    if costume_note is not None:
        costume_note = text_value(costume_note, 200, path + "/layeredAttireAndValueBlock/groundedCostumeNote", empty=True)

    raw_anti = []
    if "antiClicheForbid" in anchor and anchor["antiClicheForbid"] is not None:
        for fi, item in enumerate(sequence(anchor["antiClicheForbid"], 16, path + "/antiClicheForbid")):
            clean_item = text_value(item, 160, f"{path}/antiClicheForbid/{fi}").strip()
            if clean_item and clean_item not in raw_anti:
                raw_anti.append(clean_item)
    prefix = f"{name}禁套俗套或越界特征："
    explicit_anti = [line[len(prefix):] for line in explicit_forbid if line.startswith(prefix)]
    compact_anti = "、".join(raw_anti)
    all_supplied = compact_anti in explicit_anti or (
        compact_anti + "（禁磨平为大众鹅蛋脸或通用白衬衫百褶裙模板）" in explicit_anti
    )
    supplied_items = {part for line in explicit_anti for part in line.split("；")}
    anti_forbid = []
    for item in raw_anti:
        if all_supplied or item in supplied_items:
            continue
        if anti_forbid and len(anti_forbid[-1]) + len(item) + 1 <= 320:
            anti_forbid[-1] += "、" + item
        else:
            anti_forbid.append(prefix + item)

    pose_suffix = f"（姿态原语{pose_code}）" if pose_code else ""
    marks_text = f"；生活旧化：{'、'.join(marks)}" if marks else ""
    # Keep every explicit line, including split attire. Fill only uncovered
    # features. The old local face rule also contained hair, unlike the engine.
    covered = _identity_rule_coverage(name, explicit_must)
    must_rules = []
    if "face" not in covered:
        hair_part = f"；发型：{hair}" if "hair" not in covered else ""
        must_rules.append(f"{name}骨相五官：{jaw}；{brow}；细节：{mark}{hair_part}"[:320])
    elif "hair" not in covered:
        must_rules.append(f"{name}功能发型：{hair}"[:320])
    if "pose" not in covered:
        must_rules.append(f"{name}体格重心{pose_suffix}：{build}；{weight}；手部：{hand}"[:320])
    if "attire" not in covered:
        must_rules.append(f"{name}衣着与明度：外层{outer}，内搭{mid}，下装{lower}{marks_text}；明度：{lum}"[:320])
    if costume_note:
        if "现代日常番自洽语境" not in covered:
            must_rules.append(f"{name}现代日常番自洽语境：{costume_note}"[:320])
    elif "现代沿海大学城日常番写实语境" not in covered:
        must_rules.append(f"{name}现代沿海大学城日常番写实语境（无超自然光效与跨题材奇幻背景）"[:320])
    appearance = f"骨相：{jaw}、{brow}；发型：{hair}；体态：{build}；衣着：{outer}/{mid}/{lower}；明度：{lum}"[:512]
    return dict(
        height_cm=h_cm,
        appearance=appearance,
        must=must_rules,
        forbid=anti_forbid,
        raw_anti=raw_anti,
    )


def resolve_snapshot_v2_distribution(src):
    """Validate and decouple V2 `distributionPolicy` (outbound privacy) from `rc1Compat` (RC1 losslessness)."""
    check(type(src) is dict, "V2 须为对象。")
    has_legacy = "distribution" in src
    has_policy = "distributionPolicy" in src
    check(has_legacy or has_policy, "V2缺少 distribution", "missing_field")
    if has_legacy:
        check(
            src["distribution"] in ("local_only", "atelier_rc1_eligible", "external_allowed"),
            "快照分发标记不受支持。",
            "snapshot_scope",
        )
    if has_policy:
        check(
            src["distributionPolicy"] in ("external_allowed", "local_only"),
            "快照 distributionPolicy 不受支持。",
            "snapshot_scope",
        )
    if "rc1Compat" in src:
        check(
            src["rc1Compat"] in ("eligible", "lossy_v2_only"),
            "快照 rc1Compat 不受支持。",
            "snapshot_scope",
        )
    if has_policy:
        policy = src["distributionPolicy"]
    else:
        policy = (
            "external_allowed"
            if src["distribution"] in ("atelier_rc1_eligible", "external_allowed")
            else "local_only"
        )
    rc1_compat = src.get(
        "rc1Compat",
        "eligible" if src.get("distribution") == "atelier_rc1_eligible" else "lossy_v2_only",
    )
    raw_facts = src.get("facts")
    if isinstance(raw_facts, list):
        for f in raw_facts:
            if isinstance(f, dict) and f.get("use") == "local_only":
                policy = "local_only"
                break
    return policy, rc1_compat


def _split_anti_cliche_terms(body):
    text = body.strip()
    extra_tail = []
    for bp in _ANTI_CLICHE_BOILERPLATES:
        wrapped = f"（{bp}）"
        if text.endswith(wrapped):
            text = text[: -len(wrapped)].strip()
            extra_tail.append(bp)
            break
    out = []
    for chunk in text.split("；"):
        for part in chunk.split("、"):
            clean = part.strip()
            if clean and clean not in out:
                out.append(clean)
    for bp in extra_tail:
        if bp not in out:
            out.append(bp)
    return out


def _parse_single_soft_anti_segment(segment, person_names, *, allow_short_actor_prefix=False):
    seg = segment.strip()
    if not seg:
        return None
    for gp in _GLOBAL_SOFT_PREFIXES:
        if seg.startswith(gp):
            terms = _split_anti_cliche_terms(seg[len(gp):])
            return [(None, t) for t in terms] if terms else None
    for bp in _ANTI_CLICHE_BOILERPLATES:
        if seg.endswith(bp):
            head = seg[: -len(bp)].strip()
            if head in person_names:
                return [(head, bp)]
            parts = [p.strip() for p in re.split(r"[、/，,]", head) if p.strip()]
            if parts and all(p in person_names for p in parts):
                return [(p, bp) for p in parts]
    if "禁套俗套或越界特征：" in seg:
        head, _, body = seg.partition("禁套俗套或越界特征：")
        terms = _split_anti_cliche_terms(body)
        if not terms:
            return None
        if head in person_names:
            return [(head, t) for t in terms]
        parts = [p.strip() for p in re.split(r"[、/，,]", head) if p.strip()]
        if parts and all(p in person_names for p in parts):
            return [(p, t) for p in parts for t in terms]
    if allow_short_actor_prefix and "禁：" in seg:
        head, _, body = seg.partition("禁：")
        terms = _split_anti_cliche_terms(body)
        if terms:
            if head in person_names:
                return [(head, t) for t in terms]
            parts = [p.strip() for p in re.split(r"[、/，,]", head) if p.strip()]
            if parts and all(p in person_names for p in parts):
                return [(p, t) for p in parts for t in terms]
    return None


def _parse_soft_anti_cliche_line(line, person_names):
    """Return list of `(actor_or_None, term)` if `line` is a soft anti-cliche clause; else `None` (hard forbid)."""
    direct = _parse_single_soft_anti_segment(line, person_names, allow_short_actor_prefix=False)
    if direct is not None:
        return direct
    if "；" in line and any(
        marker in line for marker in ("禁套俗套或越界特征：", *_GLOBAL_SOFT_PREFIXES, *_ANTI_CLICHE_BOILERPLATES)
    ):
        segments = [s.strip() for s in line.split("；") if s.strip()]
        parsed_all = [
            _parse_single_soft_anti_segment(s, person_names, allow_short_actor_prefix=True)
            for s in segments
        ]
        if parsed_all and all(p is not None for p in parsed_all):
            return [pair for group in parsed_all for pair in group]
    return None


def _chunk_prefixed_terms(prefix, terms, limit=320):
    chunks = []
    for term in terms:
        clean = term.strip()
        if not clean:
            continue
        candidate = f"{prefix}{clean}"
        if len(candidate) > limit:
            candidate = candidate[:limit]
        if chunks and len(chunks[-1]) + 1 + len(clean) <= limit:
            chunks[-1] = f"{chunks[-1]}、{clean}"
        else:
            chunks.append(candidate)
    return chunks


def _fold_soft_anti_cliche_forbids(soft_pairs, max_slots, excluded_lines):
    """Fold character `antiClicheForbid` items across actors into `<= max_slots` lines (`<= 320` chars each)."""
    if max_slots <= 0 or not soft_pairs:
        return []
    actors_order = []
    global_terms = []
    actor_terms = {}
    for actor, raw_term in soft_pairs:
        for term in _split_anti_cliche_terms(raw_term):
            if actor is None:
                if term not in global_terms:
                    global_terms.append(term)
            else:
                if actor not in actor_terms:
                    actors_order.append(actor)
                    actor_terms[actor] = []
                if term not in actor_terms[actor]:
                    actor_terms[actor].append(term)

    term_to_actors = {}
    for actor in actors_order:
        for term in actor_terms[actor]:
            term_to_actors.setdefault(term, []).append(actor)

    shared_all = list(global_terms)
    shared_subset = {}
    unique_by_actor = {actor: [] for actor in actors_order}

    for actor in actors_order:
        for term in actor_terms[actor]:
            if term in shared_all:
                continue
            owners = term_to_actors.get(term, [actor])
            if len(actors_order) >= 2 and len(owners) == len(actors_order):
                shared_all.append(term)
            elif len(owners) >= 2:
                key = tuple(owners)
                shared_subset.setdefault(key, [])
                if term not in shared_subset[key]:
                    shared_subset[key].append(term)
            else:
                unique_by_actor[actor].append(term)

    clauses = []
    if shared_all:
        clauses.extend(_chunk_prefixed_terms("反套路禁画：", shared_all, 320))
    for owners, terms in shared_subset.items():
        clauses.extend(_chunk_prefixed_terms(f"{'/'.join(owners)}禁：", terms, 320))
    for actor in actors_order:
        if unique_by_actor[actor]:
            clauses.extend(_chunk_prefixed_terms(f"{actor}禁：", unique_by_actor[actor], 320))

    packed = []
    for clause in clauses:
        if packed and len(packed[-1]) + 1 + len(clause) <= 320:
            packed[-1] = f"{packed[-1]}；{clause}"
        else:
            packed.append(clause[:320])

    if len(packed) > max_slots:
        kept = packed[: max_slots - 1]
        tail = packed[max_slots - 1]
        for extra in packed[max_slots:]:
            if len(tail) + 1 + len(extra) <= 320:
                tail = f"{tail}；{extra}"
            else:
                room = 320 - len(tail) - 1
                if room >= 4:
                    cut = extra[:room].rsplit("、", 1)[0]
                    if len(cut) >= 4 and not cut.endswith("："):
                        tail = f"{tail}；{cut}"
                break
        packed = [*kept, tail[:320]]

    out = []
    seen = set(excluded_lines)
    for line in packed:
        clean = line.strip()
        if clean and clean not in seen:
            seen.add(clean)
            out.append(clean)
    return out


def import_snapshot_v2(src):
    """Read an open-world `visual-snapshot/2` payload (4 closed structural roles x open archetypes).

    Preserves explicit hard `must_not_show` rules at top priority while folding soft character
    anti-cliche forbids across actors when combined forbid lines exceed 32 slots.
    """
    bounded_doc(src)
    check(type(src) is dict and src.get("format") == SNAPSHOT_V2, "不支持该快照版本。", "scene_format")
    keys(src, _V2_REQUIRED + " distribution distributionPolicy rc1Compat facts continuity", _V2_REQUIRED, "V2")
    dist_policy, _ = resolve_snapshot_v2_distribution(src)
    sid = _ext_id(src["snapshot_id"], "/snapshot_id")
    scope, moment, scene, view = (src[k] for k in ("scope", "moment", "scene", "view"))
    keys(scope, "world branch epoch", "world branch", "/scope")
    keys(moment, "event step day local_time history_revision", "event step day local_time history_revision", "/moment")
    keys(scene, "id revision place weather daypart", "id revision place", "/scene")
    keys(view, "mode observer intent", "mode intent", "/view")
    check(view["intent"] in ("event", "memory", "preview"),
          "/view/intent 不受支持。", "snapshot_view")
    check(("observer" in view and view["observer"] is not None) == (view["mode"] == "first_person")
          or (view["mode"] == "third_person" and "observer" not in view),
          "/view 第一人称必须单独指定观察者。", "snapshot_view")
    if view["mode"] == "first_person":
        _ext_id(view["observer"], "/view/observer")
    _ext_id(scene["id"], "/scene/id")
    _ext_id(scene["place"], "/scene/place")
    integer(moment["day"], "/moment/day")
    integer(moment["step"], "/moment/step")
    integer(moment["history_revision"], "/moment/history_revision")
    integer(scene["revision"], "/scene/revision")
    check(type(moment["local_time"]) is str and CLOCK.fullmatch(moment["local_time"]),
          "/moment/local_time 需要 HH:mm 时间。", "scene_time")
    text_value(src["request"], 4096, "/request", lines=True)

    raw_entities = sequence(src["entities"], 64, "/entities")
    seen_ids = set()
    by_eid = {}
    for i, e in enumerate(raw_entities):
        p = f"/entities/{i}"
        keys(e,
             "id role archetype state name visible standingHeightCm reachCm surfaces "
             "holder location owner onSupport opacity continuity visualTraits visualIdentityAnchor",
             "id role archetype state",
             p)
        eid = _ext_id(e["id"], p + "/id")
        check(eid not in seen_ids, f"{p}/id 与先前条目重复。", "scene_duplicate")
        seen_ids.add(eid)
        check(e["role"] in _V2_ROLES, f"{p}/role 需为 place/person/prop/phenomenon。", "snapshot_role")
        text_value(e["archetype"], 64, p + "/archetype")
        integer(e["state"], p + "/state")
        if "name" in e:
            text_value(e["name"], 96, p + "/name")
        if "visible" in e:
            check(type(e["visible"]) is bool, f"{p}/visible 需要布尔值。", "snapshot_visible")
        if "standingHeightCm" in e:
            v = e["standingHeightCm"]
            check(type(v) in (int, float) and 10 <= v <= 450, f"{p}/standingHeightCm 数值超出范围。", "snapshot_dimension")
        if "reachCm" in e:
            v = e["reachCm"]
            check(type(v) in (int, float) and 0 <= v <= 700, f"{p}/reachCm 数值超出范围。", "snapshot_dimension")
        if "opacity" in e:
            check(e["opacity"] in ("opaque", "open"), f"{p}/opacity 需为 opaque 或 open。", "snapshot_scope")
        if "continuity" in e:
            check(e["continuity"] in ("same", "different", "unknown"),
                  f"{p}/continuity 需为 same/different/unknown。", "snapshot_continuity")
        if "holder" in e and e["holder"] is not None:
            _ext_id(e["holder"], p + "/holder")
        if "owner" in e and e["owner"] is not None:
            _ext_id(e["owner"], p + "/owner")
        if "location" in e and e["location"] is not None:
            text_value(e["location"], 96, p + "/location")
        if "onSupport" in e and e["onSupport"] is not None:
            text_value(e["onSupport"], 96, p + "/onSupport")
        if "visualTraits" in e:
            traits = sequence(e["visualTraits"], 16, p + "/visualTraits")
            for ti, trait in enumerate(traits):
                text_value(trait, 120, f"{p}/visualTraits/{ti}")
        if "visualIdentityAnchor" in e and e["visualIdentityAnchor"] is not None:
            check(e["role"] == "person", f"{p}/visualIdentityAnchor 仅允许绑定在 person 角色上。", "snapshot_anchor")
            _format_visual_identity_anchor(e.get("name", eid), e["visualIdentityAnchor"], p + "/visualIdentityAnchor")
        if "surfaces" in e:
            check(type(e["surfaces"]) is dict and len(e["surfaces"]) <= 12,
                  f"{p}/surfaces 应为最多 12 项的对象。", "snapshot_surface")
            for sk, sv in e["surfaces"].items():
                text_value(sk, 48, f"{p}/surfaces/{sk}")
                if type(sv) in (int, float):
                    check(0 <= sv <= 3000, f"{p}/surfaces/{sk} 超出范围。", "snapshot_dimension")
                else:
                    text_value(str(sv), 96, f"{p}/surfaces/{sk}")
        by_eid[eid] = e

    place_entry = by_eid.get(scene["place"])
    check(place_entry and place_entry["role"] == "place",
          "/scene/place 需要一个 role 为 place 的已声明实体。", "snapshot_place")

    shot = src["shot"]
    shot_keys = "must_show must_not_show performance artistic_freedom"
    keys(shot, shot_keys + " may_occlude must_constraints", shot_keys, "/shot")
    observer = view.get("observer") if view["mode"] == "first_person" else None

    place = dict(
        id=place_entry["id"],
        name=place_entry.get("name", place_entry["id"]),
        kind="generic",
        source=f"V2:{sid}",
        revision=place_entry["state"],
        status="confirmed",
    )
    surfaces = place_entry.get("surfaces") or {}
    rail_val = surfaces.get("railingHeightCm", surfaces.get("rail_top_cm"))
    if type(rail_val) in (int, float) and rail_val > 0:
        place.update(kind="roof", rail=rail_val, railBase="floor")

    required_ids = [
        _ext_id(item, f"/shot/must_show/{i}")
        for i, item in enumerate(sequence(shot["must_show"], 64, "/shot/must_show"))
    ]
    raw_must_not_show = shot["must_not_show"]
    check(type(raw_must_not_show) is list and len(raw_must_not_show) <= 256,
          "/shot/must_not_show 需要最多 256 项的数组。", "scene_items")
    forbidden = []
    for i, item in enumerate(raw_must_not_show):
        fp = f"/shot/must_not_show/{i}"
        check(type(item) is str and bool(item.strip()), f"{fp} 应为非空文字。", "bad_text")
        check(not _UNSAFE_FORBID_CTRL.search(item) and "\n" not in item,
              f"{fp} 中包含不支持的控制符。", "bad_text")
        clean_forbid = item.strip()
        check(len(clean_forbid) <= 320,
              "禁画约束超过 32 条或单条超过 320 字，不能截断。", "forbid_capacity", path=fp)
        forbidden.append(clean_forbid)
    must_show = []
    priority_phenomena_ids = set()
    for mi, eid in enumerate(required_ids):
        if eid == observer:
            continue
        ent = by_eid.get(eid)
        check(ent and ent.get("visible", True) and eid not in forbidden,
              "必画对象须已声明、可见且未被同时禁画。", "must_hidden", path=f"/shot/must_show/{mi}")
        if ent["role"] == "phenomenon":
            priority_phenomena_ids.add(eid)
            continue
        if eid not in must_show:
            check(len(must_show) < 32, "明确必画对象超过 32 个。", "must_capacity", path=f"/shot/must_show/{mi}")
            must_show.append(eid)

    must = []
    seen_must = set()

    def _add_must(line, *, path=None):
        clean = str(line).strip()
        if path is not None:
            check(len(clean) <= 320, "明确必画要求超过单条长度上限。", "must_capacity", path=path)
        else:
            clean = clean[:320]
        if not clean or clean in seen_must:
            return
        if len(must) >= 32:
            if path is not None:
                fail("明确必画要求与必画现象合计超过 32 条。", "must_capacity", path=path)
            return
        seen_must.add(clean)
        must.append(clean)

    # Explicit must_show phenomena take top priority so 32-item anchor rules never crowd them out.
    for mi, eid in enumerate(required_ids):
        if eid in priority_phenomena_ids:
            ent = by_eid[eid]
            label = ent.get("name", ent["archetype"])
            traits = ent.get("visualTraits") or []
            app = "；".join(traits)
            path = f"/shot/must_show/{mi}"
            line = f"{label}（{app}）" if app else label
            if len(line) <= 320:
                _add_must(line, path=path)
            else:
                for trait in traits:
                    _add_must(f"{label}（{trait}）", path=path)

    person_name_set = {
        e.get("name", eid)
        for eid, e in by_eid.items()
        if e["role"] == "person" and e.get("visible", True) and eid != observer
    }
    hard_forbids = []
    seen_hard = set()
    unfolded_soft_lines = []
    seen_unfolded_soft = set()
    soft_pairs = []

    for item in forbidden:
        parsed_soft = _parse_soft_anti_cliche_line(item, person_name_set)
        if parsed_soft is None:
            if item not in seen_hard:
                seen_hard.add(item)
                hard_forbids.append(item)
        else:
            if item not in seen_unfolded_soft and item not in seen_hard:
                seen_unfolded_soft.add(item)
                unfolded_soft_lines.append(item)
            soft_pairs.extend(parsed_soft)

    check(
        len(hard_forbids) <= 32,
        "禁画约束超过 32 条或单条超过 320 字，不能截断。",
        "forbid_capacity",
        path="/shot/must_not_show",
    )
    covered_soft_by_actor = {}
    covered_global_soft = set()
    for actor_key, term in soft_pairs:
        if actor_key is None:
            covered_global_soft.add(term)
        else:
            covered_soft_by_actor.setdefault(actor_key, set()).add(term)

    explicit_must = []
    for mi, item in enumerate(sequence(shot.get("must_constraints", []), 32, "/shot/must_constraints")):
        path = f"/shot/must_constraints/{mi}"
        line = text_value(item, 320, path)
        _add_must(line, path=path)
        explicit_must.append(line.strip())
    suggestions = deepcopy(shot["artistic_freedom"])
    if place_entry.get("visualTraits"):
        suggestions.append(f"地点外观：{'；'.join(place_entry['visualTraits'])}"[:320])
    if scene.get("weather"):
        suggestions.append(f"天气：{scene['weather']}")
    if scene.get("daypart"):
        suggestions.append(f"时段：{scene['daypart']}")

    people = []
    objects = []
    cast = []
    props = []
    visible_people = [
        e for e in by_eid.values()
        if e["role"] == "person" and e.get("visible", True) and e["id"] != observer
    ]
    visible_rank = {p["id"]: i for i, p in enumerate(visible_people)}

    for eid, e in by_eid.items():
        if eid == place["id"]:
            continue
        role = e["role"]
        traits = e.get("visualTraits") or []
        appearance = "；".join(traits)[:512] if traits else ""
        if role == "person":
            is_obs = observer is not None and eid == observer
            vis = False if is_obs else bool(e.get("visible", True))
            rec = dict(
                id=eid,
                name=e.get("name", eid),
                source=f"V2:{sid}",
                revision=e["state"],
                status="confirmed",
            )
            if "standingHeightCm" in e:
                rec.update(height=e["standingHeightCm"], measurement="自然直立，不含鞋底")
            if "reachCm" in e:
                rec["reach"] = e["reachCm"]
            if e.get("visualIdentityAnchor"):
                anchor_compiled = _format_visual_identity_anchor(
                    rec["name"], e["visualIdentityAnchor"], f"/entities/{eid}/visualIdentityAnchor", explicit_must, forbidden
                )
                if "height" not in rec:
                    rec.update(height=anchor_compiled["height_cm"], measurement="自然直立，不含鞋底")
                rec["appearance"] = "；".join(filter(None, [appearance, anchor_compiled["appearance"]]))[:512]
                if vis:
                    for rule in anchor_compiled["must"]:
                        _add_must(rule)
                    already_covered = covered_global_soft | covered_soft_by_actor.get(rec["name"], set())
                    missing_raw_anti = [t for t in anchor_compiled["raw_anti"] if t not in already_covered]
                    if missing_raw_anti:
                        for item in anchor_compiled["forbid"]:
                            clean = item.strip()
                            if clean and clean not in seen_hard and clean not in seen_unfolded_soft:
                                seen_unfolded_soft.add(clean)
                                unfolded_soft_lines.append(clean)
                    for term in anchor_compiled["raw_anti"]:
                        soft_pairs.append((rec["name"], term))
            elif appearance:
                rec["appearance"] = appearance
            people.append(rec)
            actor = dict(id=eid, visible=vis)
            if vis:
                actor["x"] = (2 * visible_rank[eid] - len(visible_people) + 1) * 44
            cast.append(actor)
            continue

        if role == "prop":
            vis = bool(e.get("visible", True))
            obj_kind = {"book_copy": "book", "bookmark": "bookmark", "rail": "rail"}.get(e["archetype"], "prop")
            rec = dict(
                id=eid,
                name=e.get("name", eid),
                kind=obj_kind,
                model=e["archetype"],
                source=f"V2:{sid}",
                revision=e["state"],
                version=e["state"],
                status="confirmed",
            )
            if e.get("owner"):
                rec["owner"] = e["owner"]
            if e.get("opacity") == "opaque":
                appearance = f"不透明容器；{appearance}".strip("；")[:512]
            if appearance:
                rec["appearance"] = appearance
            objects.append(rec)
            prop = dict(id=eid, visible=vis, version=e["state"])
            if e.get("holder") and e["holder"] in by_eid and by_eid[e["holder"]]["role"] == "person":
                prop["holder"] = e["holder"]
            elif e.get("location"):
                prop["location"] = e["location"]
            elif e.get("onSupport"):
                prop["location"] = e["onSupport"]
            if "continuity" in e:
                prop["identity"] = e["continuity"]
            props.append(prop)
            continue

        if role == "phenomenon":
            vis = bool(e.get("visible", True))
            if eid in priority_phenomena_ids:
                continue
            label = e.get("name", e["archetype"])
            desc = f"{label}（{appearance}）" if appearance else label
            if vis:
                _add_must(desc)
            continue

        # Secondary place marker kept as non-blocking anchor
        objects.append(dict(
            id=eid,
            name=e.get("name", eid),
            kind="anchor",
            model=e["archetype"],
            source=f"V2:{sid}",
            revision=e["state"],
            version=e["state"],
            status="confirmed",
            **(dict(appearance=appearance) if appearance else {}),
        ))
        props.append(dict(id=eid, visible=bool(e.get("visible", False)), version=e["state"]))

    if observer is not None and observer not in by_eid:
        people.append(dict(id=observer, name=observer, source=f"V2:{sid}", revision=1, status="confirmed"))
        cast.append(dict(id=observer, visible=False))

    facts = []
    if "facts" in src:
        for i, f in enumerate(sequence(src["facts"], 64, "/facts")):
            fp = f"/facts/{i}"
            keys(f, "id subject property value basis status use", "id subject property status", fp)
            _ext_id(f["id"], fp + "/id")
            _ext_id(f["subject"], fp + "/subject")
            status = f["status"]
            use = f.get("use", "visible")
            check(status in STATUS and use in ("local_only", "visible"),
                  f"{fp} 状态或范围不受支持。", "snapshot_scope")
            if use == "local_only":
                dist_policy = "local_only"
                continue
            if f["subject"] not in by_eid:
                continue
            out = dict(id=f["id"], subject=f["subject"], property=f["property"], status=status, use="visible")
            if "basis" in f:
                out["source"] = str(f["basis"])[:256]
            if "value" in f and status in KNOWN:
                out["value"] = f["value"]
            facts.append(out)

    if len(hard_forbids) + len(unfolded_soft_lines) <= 32:
        forbid = [*hard_forbids, *unfolded_soft_lines]
    else:
        folded_soft = _fold_soft_anti_cliche_forbids(soft_pairs, 32 - len(hard_forbids), seen_hard)
        forbid = [*hard_forbids, *folded_soft]

    s = dict(
        id=scene["id"],
        title=f"第 {moment['step']} 步",
        step=moment["step"],
        day=moment["day"],
        time=moment["local_time"],
        request=src["request"],
        view=view["mode"],
        observer=observer,
        cast=cast,
        props=props,
        facts=facts,
        mustShow=must_show,
        must=must,
        forbid=forbid,
        occlude=deepcopy(shot.get("may_occlude", []))[:32],
        suggestions=suggestions[:32],
        performance=deepcopy(shot["performance"])[:32],
        camera={"mode": "ortho"},
        overrides={},
        locked=False,
    )
    doc = dict(
        format=FORMAT,
        title=scene["id"],
        world=scope["world"],
        branch=scope["branch"],
        event=moment["event"],
        unit="cm",
        distribution="reviewed" if dist_policy == "external_allowed" else "local_only",
        place=place,
        people=people,
        objects=objects,
        shots=[s],
        art={},
    )
    structure(doc)
    result = validate(doc)
    fatal = [i for i in result["issues"] if i["level"] == "error" and i["code"] != "fact_conflict"]
    if fatal:
        fail(fatal[0]["message"], fatal[0]["code"], path=fatal[0]["path"])
    return doc


def import_project(src):
    """Never import local binding IDs, budgets or external capabilities."""
    if type(src) is dict and src.get("format") == DRAFT:
        return import_snapshot(src)
    if type(src) is dict and src.get("format") == SNAPSHOT_V2:
        result = import_snapshot_v2(src)
        result["distribution"] = "local_only"
        return result
    structure(src)
    result = deepcopy(src)
    result["distribution"] = "local_only"
    for row in [result["place"], *result["people"], *result["objects"]]:
        row.pop("slot", None)
    return result


def export_project(doc, shot=None):
    """Portable local copy. Use a signed full backup to preserve private notes and dormant profiles.

    Invisible participants retain opaque identity only. A profile visible in a
    different frame remains available in the multi-frame file, never in a solo
    export of the hidden frame. This exchange format is not a provider input.
    """
    structure(doc)
    result = deepcopy(doc)
    result["distribution"] = "local_only"
    if shot is not None:
        s = select_shot(result, shot)
        result["shots"] = [s]
        s.pop("previous", None)
    visible, referenced = set(), set()
    for s in result["shots"]:
        active = visible_ids(result, s)
        visible.update(active)
        for key in ("cast", "props"):
            referenced.update(item["id"] for item in s[key])
            s[key] = [item if item["id"] in active else dict(id=item["id"], visible=False)
                      for item in s[key]]
        if "facts" in s:
            s["facts"] = [f for f in s["facts"] if f.get("use", "visible") == "visible"
                          and f["subject"] in active]
            for fact in s["facts"]:
                if fact["property"] in ("held_by", "location", "owner") and type(fact.get("value")) is str:
                    referenced.add(fact["value"])
    result["place"].pop("slot", None)
    for key in ("people", "objects"):
        if shot is not None:
            result[key] = [row for row in result[key] if row["id"] in referenced]
        for row in result[key]:
            row.pop("slot", None)
            if row["id"] not in visible:
                opaque = {k: row[k] for k in ("id", "kind") if k in row}
                row.clear()
                row.update(opaque, name="")
    return structure(result)
