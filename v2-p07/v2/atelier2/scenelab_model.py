"""Closed, data-only scene vocabulary shared by the CLI, GUI and workflow compiler."""
from __future__ import annotations

from copy import deepcopy
from math import isfinite
import re

from .common import check, encode, fail, fields, identifier, text_value
from .scene_contract import _ext_id
from .scenelab_samples import FORMAT

UNITS = {"cm": 1, "m": 100, "mm": .1}
STATUS = ("confirmed", "absent", "unknown", "estimated", "conflict", "unavailable")
KNOWN = ("confirmed", "estimated")
NODES = ("director", "draw", "judge")
POSES = ("stand", "lean", "reach", "offer", "receive", "hold")
MAX_BYTES = 512 * 1024
REQUIRED = "format title world branch event unit place people objects shots"
PROFILE = "id name source status revision slot"
PLACE = PROFILE + " kind floor curb rail railBase railDepth shelf windowWall"
PERSON = PROFILE + " height measurement appearance reach"
OBJECT = PROFILE + " kind model appearance version owner"
ACTOR = "id visible x depth support shoe pose lean action outfit outfitId emotion heightOverride toeLift unassisted"
PROP = "id visible holder location version cover identity crease hole"
SHOT = ("id title day asOfDay time step request view observer cast props must forbid occlude suggestions "
        "facts camera previous locked overrides mustShow performance")
OVERRIDES = "curb rail railBase railDepth shelf"
FACT = "id subject property value source status use nodes"
W1 = "snapshot scene revision historyRevision previous"
CLOCK = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]\Z")


def bounded_doc(doc):
    try:
        size = len(encode(doc).encode("utf-8"))
    except (UnicodeError, TypeError, ValueError, RecursionError, OverflowError):
        fail("场景需要有限数值和有效的 UTF-8 JSON。", "scene_json")
    check(0 < size <= MAX_BYTES, "场景项目超过 512 KiB。可将独立事件拆分保存。", "scene_length")


def scene_numbers(value):
    """Use the same JSON number for 155.0 and 155 after validating the original input.

    Browser edits drop the decimal suffix on whole numbers, including -0.0.
    Scene measurements are bounded below JS' integer precision limit. Never round
    fractional measurements, coerce booleans, or rewrite stored signed records.
    """
    if type(value) is dict:
        return {k: scene_numbers(v) for k, v in value.items()}
    if type(value) is list:
        return [scene_numbers(v) for v in value]
    if type(value) is float and value.is_integer():
        return int(value)
    return value


def same_scene_value(a, b):
    # Native equality alone would also consider False and 0 interchangeable.
    return encode(scene_numbers(a)) == encode(scene_numbers(b))


def keys(obj, allowed, required, path):
    fields(obj, allowed.split(), required.split(), label=path)


def _text(obj, path, names, limit=256, *, lines=False):
    for name in names.split():
        if obj.get(name) is not None:
            text_value(obj[name], limit, f"{path}/{name}", empty=True, lines=lines)


def _num(obj, path, name, low, high, scale=1):
    value = obj.get(name)
    if value is not None:
        check(type(value) in (int, float) and -10**10 <= value <= 10**10 and isfinite(value)
              and low <= value * scale <= high,
              f"{path}/{name} 需为 {low/scale:g} 至 {high/scale:g} 的数值。", "scene_number")


def _bool(obj, path, names):
    for name in names.split():
        if name in obj:
            check(type(obj[name]) is bool, f"{path}/{name} 需要 true 或 false。", "scene_bool")


def _enum(obj, path, name, choices, *, nullable=False):
    if name in obj and not (nullable and obj[name] is None):
        check(type(obj[name]) is str and obj[name] in choices,
              f"{path}/{name} 需要使用 {' / '.join(choices)}。", "scene_choice")


def integer(value, label):
    check(type(value) is int and 1 <= value <= 2147483647, f"{label} 需要正整数。", "scene_integer")
    return value


def sequence(items, limit, path):
    check(type(items) is list and len(items) <= limit, f"{path} 需要最多 {limit} 项的数组。", "scene_items")
    return items


def _ids(items, limit, path):
    result = set()
    for i, item in enumerate(sequence(items, limit, path)):
        check(type(item) is dict, f"{path}/{i} 应为对象。", "scene_items")
        key = _ext_id(item.get("id"), f"{path}/{i}/id")
        check(key not in result, f"{path}/{i}/id 重复。请为不同实例分配不同 ID。", "scene_duplicate")
        result.add(key)
    return result


def _slot(obj, path):
    if obj.get("slot") is None:
        return
    slot = obj["slot"]
    keys(slot, "entity rev", "entity rev", path + "/slot")
    identifier(slot["entity"], path + "/slot/entity")
    integer(slot["rev"], path + "/slot/rev")


def _profile(obj, path, allowed):
    keys(obj, allowed, "id name", path)
    _ext_id(obj["id"], path + "/id")
    text_value(obj["name"], 96, path + "/name", empty=True)
    _enum(obj, path, "status", STATUS)
    _text(obj, path, "source appearance", 512)
    if "revision" in obj:
        integer(obj["revision"], path + "/revision")
    _slot(obj, path)


def _dimensions(obj, path, scale):
    _enum(obj, path, "railBase", ("floor", "curb"), nullable=True)
    for name in ("curb", "rail", "shelf"):
        _num(obj, path, name, 0, 3000, scale)
    _num(obj, path, "railDepth", -3000, 3000, scale)


def _fact(f, path):
    keys(f, FACT, "id subject property status", path)
    _ext_id(f["subject"], path + "/subject")
    text_value(f["property"], 80, path + "/property")
    _enum(f, path, "status", STATUS)
    _enum(f, path, "use", ("local_only", "visible", "nodes"))
    _text(f, path, "source")
    if "nodes" in f:
        nodes = sequence(f["nodes"], len(NODES), path + "/nodes")
        check(all(type(n) is str and n in NODES for n in nodes) and len(set(nodes)) == len(nodes),
              f"{path}/nodes 需要不重复的 director、draw 或 judge。", "scene_receivers")
        check(f.get("use") == "nodes" or not nodes,
              f"{path}/use 设为 nodes 后才能指定接收节点。", "scene_receivers")
    if f.get("use") == "nodes":
        check(f.get("nodes"), f"{path}/nodes 未选择节点。", "scene_receivers")
    if "value" in f:
        v = f["value"]
        if type(v) is str:
            text_value(v, 512, path + "/value", empty=True)
        else:
            check(v is None or type(v) is bool or (type(v) in (float, int) and abs(v) <= 10**10),
                  f"{path}/value 仅接受文字、有限数值、布尔值或空值。", "scene_value")


def _shot_shape(s, path, scale):
    keys(s, SHOT, "id title step request view cast props", path)
    text_value(s["title"], 96, path + "/title", empty=True)
    text_value(s["request"], 4096, path + "/request", empty=True, lines=True)
    integer(s["step"], path + "/step")
    for name in ("day", "asOfDay"):
        if s.get(name) is not None:
            integer(s[name], path + "/" + name)
    if s.get("time") is not None:
        check(type(s["time"]) is str and (not s["time"] or CLOCK.fullmatch(s["time"])),
              f"{path}/time 使用 24 小时制 HH:mm。", "scene_time")
    for name in ("previous", "observer"):
        if s.get(name) is not None:
            _ext_id(s[name], path + "/" + name)
    _enum(s, path, "view", ("first_person", "third_person"))
    _bool(s, path, "locked")
    for name in ("must", "forbid", "occlude", "suggestions", "mustShow", "performance"):
        for i, part in enumerate(sequence(s.get(name, []), 32, path + "/" + name)):
            if name == "mustShow":
                _ext_id(part, f"{path}/{name}/{i}")
            else:
                text_value(part, 320, f"{path}/{name}/{i}")
    overrides = s.get("overrides", {})
    keys(overrides, OVERRIDES, "", path + "/overrides")
    _dimensions(overrides, path + "/overrides", scale)
    camera = s.get("camera", {})
    cp = path + "/camera"
    keys(camera, "mode reverse distance height fov pitch", "", cp)
    _enum(camera, cp, "mode", ("ortho", "perspective"))
    _bool(camera, cp, "reverse")
    _num(camera, cp, "distance", 20, 10000, scale)
    _num(camera, cp, "height", -2000, 2000, scale)
    _num(camera, cp, "fov", 5, 140)
    _num(camera, cp, "pitch", -60, 60)
    _ids(s["cast"], 16, path + "/cast")
    for i, a in enumerate(s["cast"]):
        ap = f"{path}/cast/{i}"
        keys(a, ACTOR, "id visible", ap)
        _bool(a, ap, "visible unassisted")
        _text(a, ap, "action outfit emotion", 320)
        if a.get("outfitId") not in (None, ""):
            _ext_id(a["outfitId"], ap + "/outfitId")
        _enum(a, ap, "pose", POSES, nullable=True)
        for name in ("x", "support", "depth"):
            _num(a, ap, name, -3000, 3000, scale)
        _num(a, ap, "heightOverride", 10, 450, scale)
        _num(a, ap, "lean", -80, 80)
        _num(a, ap, "shoe", 0, 100, scale)
        _num(a, ap, "toeLift", 0, 25, scale)
    _ids(s["props"], 48, path + "/props")
    for i, prop in enumerate(s["props"]):
        pp = f"{path}/props/{i}"
        keys(prop, PROP, "id visible", pp)
        _bool(prop, pp, "visible")
        for b in ("hole", "crease"):
            if prop.get(b) is not None:
                _bool(prop, pp, b)
        if prop.get("holder") is not None:
            _ext_id(prop["holder"], pp + "/holder")
        if "version" in prop:
            integer(prop["version"], pp + "/version")
        _text(prop, pp, "location cover", 96)
        _enum(prop, pp, "identity", ("same", "different", "unknown"), nullable=True)
    _ids(s.get("facts", []), 64, path + "/facts")
    for i, fact in enumerate(s.get("facts", [])):
        _fact(fact, f"{path}/facts/{i}")


def structure(doc):
    """Reject unknown shape and incompatible versions before using any caller-controlled reference."""
    bounded_doc(doc)
    check(type(doc) is dict and doc.get("format") == FORMAT, "不支持的场景格式或版本。", "scene_format")
    keys(doc, REQUIRED + " distribution art w1", REQUIRED, "场景")
    text_value(doc["title"], 96, "/title")
    for key in ("world", "branch", "event"):
        _ext_id(doc[key], "/" + key)
    _enum(doc, "", "unit", UNITS)
    _enum(doc, "", "distribution", ("local_only", "reviewed"))
    scale = UNITS[doc["unit"]]
    place = doc["place"]
    _profile(place, "/place", PLACE)
    _enum(place, "/place", "kind", ("roof", "library", "generic"))
    _enum(place, "/place", "windowWall", ("west", "east", "north", "south"), nullable=True)
    _num(place, "/place", "floor", -3000, 3000, scale)
    _dimensions(place, "/place", scale)
    people = _ids(doc["people"], 16, "/people")
    objects = _ids(doc["objects"], 48, "/objects")
    check(not people.intersection(objects) and place["id"] not in people | objects,
          "人物、地点与物件的 ID 不能共用。", "scene_duplicate")
    for i, person in enumerate(doc["people"]):
        p = f"/people/{i}"
        _profile(person, p, PERSON)
        _text(person, p, "measurement")
        _num(person, p, "height", 10, 450, scale)
        _num(person, p, "reach", 0, 700, scale)
    for i, obj in enumerate(doc["objects"]):
        p = f"/objects/{i}"
        _profile(obj, p, OBJECT)
        _enum(obj, p, "kind", ("book", "bookmark", "prop", "rail", "anchor"))
        _text(obj, p, "model owner", 96)
        if "version" in obj:
            integer(obj["version"], p + "/version")
    art = doc.get("art", {})
    keys(art, "style palette heads", "", "/art")
    _text(art, "/art", "style palette", 256)
    _num(art, "/art", "heads", 2, 14)
    if "w1" in doc:
        w = doc["w1"]
        keys(w, W1, "snapshot scene revision historyRevision", "/w1")
        for k in ("snapshot", "scene", "previous"):
            if k in w:
                _ext_id(w[k], "/w1/" + k)
        for k in ("revision", "historyRevision"):
            integer(w[k], "/w1/" + k)
        check(doc.get("distribution") == "local_only",
              "W1 原快照只允许本机预览，不可改变分发范围。", "scene_restricted", 403)
    _ids(doc["shots"], 48, "/shots")
    check(doc["shots"], "请至少保留一幕。", "scene_empty")
    for i, shot in enumerate(doc["shots"]):
        _shot_shape(shot, f"/shots/{i}", scale)
    return doc


def by_id(items):
    return {item["id"]: item for item in items}


def select_shot(doc, shot):
    if shot is None:
        return doc["shots"][0]
    _ext_id(shot, "镜头 ID")
    found = by_id(doc["shots"]).get(shot)
    check(found, "指定的镜头不在这份修订里，请重新选择。", "scene_shot", 404)
    return found


def effective_place(doc, shot):
    """A shot may override individual physical settings without modifying the profile."""
    place = deepcopy(doc["place"])
    if place.get("status", "confirmed") not in KNOWN:
        for k in ("floor", "curb", "rail", "shelf", "railDepth", "windowWall"):
            place.pop(k, None)
    if place.get("status") in ("absent", "conflict"):
        # An invalid location can still have a neutral draft preview, but a
        # temporary measurement cannot resurrect its name or its scenery.
        place.update(kind="generic", name="")
        return place
    place.update(shot.get("overrides", {}))
    return place


def effective_height(person, actor):
    return actor.get("heightOverride", person.get("height") if
                     person.get("status", "confirmed") in KNOWN else None)


def rail_top(rail, base, curb):
    """Height above the standing surface, in the caller's unit."""
    if rail is None:
        return None
    if base == "floor":
        return rail
    if base == "curb" and curb is not None:
        return rail + curb
    return None


def has_previous(doc, shot):
    # A stand-alone W1 import may name a predecessor outside this project.
    return bool(shot.get("previous") or doc.get("w1", {}).get("previous"))


def visible_ids(doc, shot):
    shot = preview_shot(shot)
    ids = {doc["place"]["id"]} | {a["id"] for a in shot["cast"] + shot["props"] if a["visible"]}
    if shot["view"] == "first_person":
        ids.discard(shot.get("observer"))
    return ids


def preview_shot(shot):
    """Even a draft with a broken observer toggle must not preview private observer materials."""
    if shot["view"] != "first_person":
        return shot
    observer = shot.get("observer")
    hide_all = observer not in by_id(shot["cast"])
    return dict(shot, cast=[dict(a, visible=False) if hide_all or a["id"] == observer else a
                            for a in shot["cast"]])


def is_later(source, destination):
    """Use the observation date for a lookback, without inventing a missing wall-clock time."""
    if source["step"] > destination["step"]:
        return True
    before, after = source.get("day"), destination.get("day")
    observed_before, observed_after = source.get("asOfDay") or before, destination.get("asOfDay") or after
    if before and after and before > after:
        return True
    if observed_before and observed_after and observed_before > observed_after:
        return True
    return bool((before == after or observed_before == observed_after) and
                source.get("time") and destination.get("time") and source["time"] > destination["time"])


def _fact_issues(doc, shot, report, ids):
    seen = {}
    linked = {**by_id(doc["people"]), **by_id(doc["objects"])}
    actors = by_id(shot["cast"])
    props = by_id(shot["props"])
    # Check the two assertions together, even when their order is reversed or
    # the author has not copied them into a per-shot object state.
    held = {f["subject"]: f.get("value") for f in shot.get("facts", [])
            if f["property"] == "held_by" and f["status"] == "confirmed" and f.get("use") != "local_only"}
    for i, f in enumerate(shot.get("facts", [])):
        path = f"/facts/{i}"
        target, prop, status = f["subject"], f["property"], f["status"]
        value = f.get("value")
        if target not in ids:
            report(path + "/subject", "missing_subject", "依据指向的实体不存在。")
            continue
        if status in KNOWN and value is None:
            report(path + "/value", "missing_value", "确认或估计需要数值或文字。")
        if status in ("absent", "unknown", "unavailable") and value is not None:
            report(path + "/value", "unexpected_value", "不存在、未知、暂时无法查询的依据不能断言一个值。")
        if status == "conflict":
            report(path + "/status", "fact_conflict", "依据有冲突。请先核对来源，不能自行选边。")
        if f.get("use") == "local_only":
            continue
        key = (target, prop)
        if status in ("confirmed", "absent"):
            actual = (status, encode(scene_numbers(value)))
            if key in seen and seen[key] != actual:
                report(path + "/value", "fact_conflict", "同一时点的两份依据互相矛盾。")
            seen[key] = actual
        if status not in ("confirmed", "absent"):
            continue
        if prop in ("held_by", "owner", "location") and status == "confirmed":
            if type(value) is not str or value not in ids:
                report(path + "/value", "missing_relation", "关系必须指向已登记的对象。")
                continue
        if prop == "held_by":
            position = props.get(target, {}).get("location")
            if target not in props or (value is not None and value not in actors):
                report(path, "missing_holder", "持有人或物件不在当前镜头。")
            elif "holder" in props[target] and props[target]["holder"] != value:
                report(path, "holder_conflict", "持有人与本幕物件状态不一致。")
            elif value and (position in ("shelf", "page", "ground") or (position in ids and position != value)):
                report(path + "/value", "location_conflict", "持有人与本幕物件位置不一致。请核对交接时点。")
        if prop == "location" and target in props:
            position = props[target].get("location")
            holder = props[target].get("holder") or held.get(target)
            # Location can also be descriptive text. Compare entity references
            # as IDs, without treating a note such as “left hand” as a new ID.
            if (holder and holder != value) or (position in ids and position != value) or (
                    status == "absent" and position):
                report(path + "/value", "location_conflict", "物件位置与当前持有人或本幕位置不一致。请核对交接时点。")
        if prop == "owner" and target in linked and "owner" in linked[target] and linked[target]["owner"] != value:
            report(path, "owner_conflict", "所有者与物件档案不一致。")
        if prop == "standing_height_cm" and target in actors and target in linked:
            height = linked[target].get("height")
            if height is not None and (type(value) not in (int, float) or
                    abs(height * UNITS[doc["unit"]] - value) > 1e-7):
                report(path, "height_conflict", "标称身高与本幕确认依据不一致。请核对来源和单位。")
        if prop == "rail_top_cm" and (target == doc["place"]["id"] or
                                      linked.get(target, {}).get("kind") == "rail"):
            # The source assertion describes the place, not an author's temporary
            # shot override. As with nominal height, check the original profile.
            place = doc["place"]
            top = rail_top(place.get("rail"), place.get("railBase"), place.get("curb"))
            if top is not None and (type(value) not in (int, float) or
                                    abs(top * UNITS[doc["unit"]] - value) > 1e-7):
                report(path + "/value", "rail_conflict", "确认的护栏顶距与地点档案不一致。请核对单位、挡台和参照面。")


def validate(doc):
    """Keep incomplete drafts editable. Only structurally valid projects reach this stage."""
    structure(doc)
    issues = []
    people = by_id(doc["people"])
    objects = by_id(doc["objects"])
    place_id = doc["place"]["id"]
    ids = set(people) | set(objects) | {place_id}
    earlier = {}
    for i, shot in enumerate(doc["shots"]):
        def report(path, code, message, level="error", stage="run"):
            issues.append(dict(path=f"/shots/{i}" + path, code=code, message=message,
                               shot=shot["id"], level=level, stage=stage))
        if not shot["request"].strip():
            report("/request", "request_empty", "试跑前先填写这一幕已经发生的动作。")
        if shot.get("asOfDay") is not None and (not shot.get("day") or shot["asOfDay"] > shot["day"]):
            report("/asOfDay", "future_history", "回看依据不能晚于当前日期。")
        if shot.get("previous"):
            prev = earlier.get(shot["previous"])
            if prev is None:
                report("/previous", "future_reference", "只能引用本项目中排在前面的镜头。")
            elif is_later(prev, shot):
                report("/previous", "future_reference", "不能将以后时点的状态或图片送入过往镜头。")
        earlier[shot["id"]] = shot
        cast = by_id(shot["cast"])
        visible = visible_ids(doc, shot)
        observer = shot.get("observer")
        if shot["view"] == "first_person":
            if observer not in cast or cast[observer]["visible"]:
                report("/observer", "observer", "第一人称需要一位在场且不入镜的观察者。")
        elif observer is not None:
            report("/observer", "observer", "第三人称镜头请清空观察者。")
        for j, actor in enumerate(shot["cast"]):
            p = people.get(actor["id"])
            if not p:
                report(f"/cast/{j}/id", "missing_person", "找不到人物档案。请检查稳定 ID。")
                continue
            if actor["visible"]:
                if p.get("status") in ("absent", "conflict"):
                    report(f"/cast/{j}", "identity_conflict", "此人明确不存在或身份有冲突，不能直接入镜。")
                if effective_height(p, actor) is None:
                    report(f"/cast/{j}", "height_unknown", "没有有效身高。仅作文字预览，此人不参与标尺。",
                           "warning", "geometry")
                if not p["name"].strip():
                    report(f"/cast/{j}", "name_empty", "可见人物需要名称，避免用内部 ID 充当姓名。")
        for j, prop in enumerate(shot["props"]):
            obj = objects.get(prop["id"])
            path = f"/props/{j}"
            if not obj:
                report(path + "/id", "missing_object", "找不到此物件的档案。")
            elif prop["visible"] and obj.get("status") in ("absent", "conflict"):
                report(path + "/visible", "object_conflict", "物件已明确不存在或来源冲突，不能入镜。")
            if prop.get("holder") is not None:
                if prop["holder"] not in cast:
                    report(path + "/holder", "missing_holder", "持有人不在本幕参与者中。")
                location = prop.get("location")
                if location in ("shelf", "page", "ground") or (location in ids and location != prop["holder"]):
                    report(path + "/location", "location_conflict", "物件位置与持有人不一致。请核对本幕位置或清空持有人。")
            elif prop.get("location") == "hand":
                report(path + "/holder", "missing_holder", "物件标记在手中，请指定唯一持有人。")
            if prop.get("identity") == "unknown" and has_previous(doc, shot):
                relation = "同册关系未知" if obj and obj.get("kind") == "book" else "无法确定是否为同一物件"
                report(path + "/identity", "unknown_instance", relation + "。请核对前一幕，不自动沿用外观。",
                       "warning", "continuity")
        for j, key in enumerate(shot.get("mustShow", [])):
            if key not in visible:
                report(f"/mustShow/{j}", "must_hidden", "必画对象不可见或不在本幕。")
        if set(shot.get("must", [])) & set(shot.get("forbid", [])):
            report("/forbid", "shot_conflict", "同一要求不能同时必画和禁止。")
        place = effective_place(doc, shot)
        if doc["place"].get("status") == "absent":
            report("/overrides", "place_absent", "地点档案标明此处不存在。请先核对地点或切换到有效的地点档案。")
        elif doc["place"].get("status") == "conflict":
            report("/overrides", "place_conflict", "地点依据有冲突。请先修正档案。")
        if place.get("kind") == "roof":
            if place.get("rail") is None or not place.get("railBase") or (
                    place["railBase"] == "curb" and place.get("curb") is None):
                report("/overrides", "rail_unknown", "缺少护栏高度或参照面，本幕无法核算护栏。", "warning", "geometry")
            elif place["railBase"] == "floor" and place.get("curb") is not None and place["curb"] > place["rail"]:
                report("/overrides", "rail_conflict", "护栏总高低于挡台。请核对参照面。")
        _fact_issues(doc, shot, report, ids)
    return dict(valid=not any(i["level"] == "error" for i in issues), issues=issues)


def convert_units(doc, unit):
    """Rescale all and only fields measured in the project's unit. *_cm facts remain centimetres."""
    structure(doc)
    check(type(unit) is str and unit in UNITS, "允许单位为 mm、cm 和 m。", "scene_unit")
    if unit == doc["unit"]:
        return deepcopy(doc)
    from decimal import Decimal
    factor = Decimal(str(UNITS[doc["unit"]])) / Decimal(str(UNITS[unit]))
    output = deepcopy(doc)
    output["unit"] = unit

    def convert(row, names):
        for key in names.split():
            if row.get(key) is not None:
                raw = Decimal(str(row[key])) * factor
                row[key] = int(raw) if raw == raw.to_integral_value() else float(raw)

    convert(output["place"], "floor curb rail railDepth shelf")
    for person in output["people"]:
        convert(person, "height reach")
    for s in output["shots"]:
        convert(s.get("camera", {}), "height distance")
        convert(s.get("overrides", {}), "curb rail railDepth shelf")
        for actor in s["cast"]:
            convert(actor, "support x depth shoe heightOverride toeLift")
    return structure(output)
