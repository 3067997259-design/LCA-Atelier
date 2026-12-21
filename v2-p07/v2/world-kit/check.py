"""W1 synthetic offline conformance exercises. Python 3.11+, standard library only."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LIMIT = 524_288
DRAFT = "visual-snapshot-draft/0"
RC1 = "lca.scene/1"
IDS = r"[A-Za-z0-9][A-Za-z0-9._:-]{0,95}"
UNSAFE = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\ud800-\udfff\u202a-\u202e\u2066-\u2069]")
STEPS = ["01-reach", "02-take", "03-offer", "04-catch"]
CASES = STEPS + ["05-other", "05-unknown", "02-branch", "minimal", "roof"]
BAD = {
    "double-holder": ("/facts/5", "unique_property"),
    "observer-visible": ("/view/observer", "observer_hidden"),
    "new-version": ("/format", "unsupported_version"),
    "ungranted": ("/distribution", "local_only"),
}


class Problem(ValueError):
    def __init__(self, path, rule, detail, status=422):
        super().__init__(detail)
        self.record = {"ok": False, "path": path or "/", "rule": rule,
                       "detail": detail, "status": status}


def require(ok, path, rule, detail, status=422):
    if not ok:
        raise Problem(path, rule, detail, status)


def wire(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


def fingerprint(obj):
    return hashlib.sha256(wire(obj).encode()).hexdigest()


def equal(got, want, path):
    # Literal JSON comparison distinguishes 1, true and 1.0.
    require(wire(got) == wire(want), path, "expectation", "与预期不符，请对照样例及预期表。")


def parse(raw):
    def unique(pairs):
        obj = {}
        for k, v in pairs:
            require(k not in obj, "/", "duplicate_key", "JSON 含重复键。")
            obj[k] = v
        return obj

    def finite(value):
        n = float(value)
        require(math.isfinite(n), "/", "nonfinite", "只接受有限数。")
        return n

    require(0 < len(raw) <= LIMIT, "/", "length", "文件为空或超过 512 KiB。")
    try:
        obj = json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                         parse_float=finite, parse_constant=finite)
        require(type(obj) is dict, "/", "root", "顶层须是对象。")
        wire(obj).encode("utf-8")
        return obj
    except Problem:
        raise
    except (UnicodeError, ValueError, RecursionError):
        raise Problem("/", "json", "需要无 BOM 的 UTF-8 JSON 对象，检查编码、转义和嵌套。") from None


def read(path):
    # No path or URL is ever resolved from an entity, fact or snapshot.
    require(path.is_file() and not path.is_symlink(), "/", "file", "需要普通本地 JSON 文件。")
    with path.open("rb") as stream:
        return parse(stream.read(LIMIT + 1))


def shape(obj, path, required, optional="", rule="shape"):
    require(type(obj) is dict, path, rule, "这里须是对象。")
    missing = set(required.split()) - obj.keys()
    unknown = obj.keys() - set((required + " " + optional).split())
    if missing:
        raise Problem(path + "/" + min(missing), rule, "缺少必填字段。")
    if unknown:
        raise Problem(path + "/" + min(unknown), rule, "含未约定字段，须先协商格式。")


def string(value, path, limit=240, *, multiline=False, rule="text"):
    require(type(value) is str and value.strip() and len(value) <= limit and not UNSAFE.search(value)
            and (value.count("\n") <= 127 if multiline else "\n" not in value),
            path, rule, "文字为空、超限或含禁止字符。")


def identifier(value, path, rule="id", pattern=IDS):
    require(type(value) is str and re.fullmatch(pattern, value), path, rule, "标识格式无效。")


def integer(value, path, rule="positive_integer", top=2_147_483_647):
    require(type(value) is int and 1 <= value <= top, path, rule, "需要正整数，不能用小数、指数或布尔值。")


def array(value, path, limit=128, rule="array"):
    require(type(value) is list and len(value) <= limit, path, rule, "数组类型或长度不符合要求。")
    return enumerate(value)


def texts(value, path):
    for i, item in array(value, path):
        string(item, f"{path}/{i}", 512)
    require(len(value) == len(set(value)), path, "duplicate", "列表内出现重复条目。")


def draft(z):
    require(z.get("format") == DRAFT, "/format", "unsupported_version", "仅支持 visual-snapshot-draft/0。")
    shape(z, "", "format snapshot_id scope moment scene view request entities facts shot distribution", "continuity")
    require(z["distribution"] == "local_only", "/distribution", "local_only", "离线草案不能授予发送权限。")
    identifier(z["snapshot_id"], "/snapshot_id")
    string(z["request"], "/request", 8192, multiline=True)
    shape(z["scope"], "/scope", "world branch")
    shape(z["moment"], "/moment", "event step day local_time history_revision")
    shape(z["scene"], "/scene", "id revision place")
    for group, keys in (("scope", ("world", "branch")), ("moment", ("event",)), ("scene", ("id", "place"))):
        for k in keys:
            identifier(z[group][k], f"/{group}/{k}")
    for k in ("step", "day", "history_revision"):
        integer(z["moment"][k], "/moment/" + k)
    integer(z["scene"]["revision"], "/scene/revision")
    identifier(z["moment"]["local_time"], "/moment/local_time", "clock", r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")
    entities = {}
    for i, e in array(z["entities"], "/entities"):
        p = f"/entities/{i}"
        shape(e, p, "id kind state", "name visible")
        identifier(e["id"], p + "/id")
        require(e["id"] not in entities, p + "/id", "unique_entity", "实体 ID 重复。")
        require(e["kind"] in ("person", "place", "book_copy", "bookmark", "rail"),
                p + "/kind", "kind", "未协商实体类型。")
        integer(e["state"], p + "/state")
        if "name" in e:
            string(e["name"], p + "/name", 96)
        if e["kind"] == "person" or "visible" in e:
            require(type(e.get("visible")) is bool, p + "/visible", "visibility", "入镜须为布尔值。")
        entities[e["id"]] = e

    def ref(value, path, kinds=()):
        identifier(value, path)
        require(value in entities and (not kinds or entities[value]["kind"] in kinds), path,
                "entity_ref", "本幕缺少所引用的实体或类型不符。")
        return entities[value]

    ref(z["scene"]["place"], "/scene/place", ("place",))
    v = z["view"]
    shape(v, "/view", "mode intent", "observer")
    require(v["intent"] == "event", "/view/intent", "intent", "只处理事件镜头。")
    if v["mode"] == "first_person":
        require(ref(v.get("observer"), "/view/observer", ("person",))["visible"] is False,
                "/view/observer", "observer_hidden", "第一人称观察者须在本幕且不入镜。")
    else:
        require(v["mode"] == "third_person" and "observer" not in v, "/view", "perspective",
                "第三人称不带观察者，其他未协商视角不支持。")

    props = {"standing_height_cm": ("person",), "rail_top_cm": ("rail",),
             "held_by": ("book_copy", "bookmark"), "owner": ("book_copy", "bookmark"),
             "location": ("book_copy", "bookmark"), "cover_color": ("book_copy",)}
    fact_ids = set()
    facts = {}
    for i, f in array(z["facts"], "/facts"):
        p = f"/facts/{i}"
        shape(f, p, "id subject property status", "basis value use")
        identifier(f["id"], p + "/id")
        require(f["id"] not in fact_ids, p + "/id", "unique_fact", "事实编号重复。")
        fact_ids.add(f["id"])
        prop, state = f["property"], f["status"]
        require(type(prop) is str and prop in props, p + "/property", "property", "未知属性或单位。")
        ref(f["subject"], p + "/subject", props[prop])
        key = f["subject"], prop
        require(key not in facts, p, "unique_property", "同一时点同一实体的属性重复，冲突须单列为 conflict。")
        facts[key] = f
        require(f.get("use", "visible") in ("local_only", "visible"), p + "/use", "fact_use", "用途未协商。")
        require(state in ("confirmed", "absent", "unknown", "estimated", "conflict", "unavailable"),
                p + "/status", "status", "事实状态未协商。")
        if "basis" in f or state in ("confirmed", "absent", "estimated"):
            identifier(f.get("basis"), p + "/basis")
        if state not in ("confirmed", "estimated"):
            require("value" not in f, p + "/value", "no_implied_value", "该状态不允许猜值或补空值。")
            continue
        value = f.get("value")
        q = p + "/value"
        if prop.endswith("_cm"):
            require(type(value) in (int, float) and 0 < value <= 1000, q, "distance_cm", "厘米值须在 (0, 1000]。")
        elif prop == "cover_color":
            string(value, q, 64)
        else:
            ref(value, q, ("person",) if prop == "held_by" else ("person", "place"))

    for entity in entities:
        loc = facts.get((entity, "location"), {})
        holder = facts.get((entity, "held_by"), {})
        if loc.get("status") == "confirmed":
            value = loc["value"]
            if holder.get("status") == "confirmed":
                require(holder["value"] == value, "/facts", "holder_location", "位置须为携带者，不能又留在架上。")
            if holder.get("status") == "absent":
                require(entities[value]["kind"] == "place", "/facts", "absent_holder", "明确无人持有时地点不能是人。")

    shot = z["shot"]
    shape(shot, "/shot", "must_show must_not_show performance artistic_freedom", "may_occlude")
    for k, items in shot.items():
        texts(items, "/shot/" + k)
    for i, id_ in enumerate(shot["must_show"]):
        p = f"/shot/must_show/{i}"
        require(ref(id_, p).get("visible", True) and id_ not in shot["must_not_show"], p,
                "visibility_conflict", "必画对象不可隐藏或同时列为禁画。")
    if "continuity" in z:
        c = z["continuity"]
        shape(c, "/continuity", "previous", "same_instances different_instances unknown_instances")
        identifier(c["previous"], "/continuity/previous")
        require(c["previous"] != z["snapshot_id"], "/continuity/previous", "self_link", "不可引用自己。")
        seen = set()
        for k in ("same_instances", "different_instances", "unknown_instances"):
            items = c.get(k, [])
            texts(items, "/continuity/" + k)
            for i, id_ in enumerate(items):
                p = f"/continuity/{k}/{i}"
                ref(id_, p)
                require(id_ not in seen, p, "identity_conflict", "同一实体不可同时声明不同延续关系。")
                seen.add(id_)
    return z


def pair(a, b):
    draft(a)
    draft(b)
    require(a["scope"] == b["scope"], "/scope", "scope_mismatch", "跨世界或分支，不能沿用同一实例。")
    require(b.get("continuity", {}).get("previous") == a["snapshot_id"],
            "/continuity/previous", "previous_mismatch", "前序编号不匹配。")
    x, y = a["moment"], b["moment"]
    require(x["event"] == y["event"] and x["step"] < y["step"] and x["history_revision"] <= y["history_revision"]
            and (x["day"], x["local_time"]) <= (y["day"], y["local_time"]),
            "/moment", "chronology", "本练习仅核对同事件的向前延续。")
    older = {e["id"]: e for e in a["entities"]}
    current = {e["id"]: e for e in b["entities"]}
    out = {}
    for rel in ("same", "different", "unknown"):
        key = rel + "_instances"
        for id_ in b["continuity"].get(key, []):
            if rel == "same":
                require(id_ in older and older[id_]["kind"] == current[id_]["kind"]
                        and older[id_]["state"] <= current[id_]["state"],
                        "/continuity/" + key, "identity_mismatch", "同一实例需保留身份与有效版本。")
            else:
                require(id_ not in older, "/continuity/" + key, "reused_identity", "不同册或未知同册须另用标识。")
            out[id_] = rel
    return out

def rc1(z, target=None):
    """Independent request check, including restrictions beyond the offline schema."""
    bad = "bad_scene"
    require(z.get("schema") == RC1, "/schema", "unsupported_schema", "公开接口只接受 lca.scene/1 场景单。")
    fields = "schema workflow target request scene camera characters"
    require(not z.keys() - set(fields.split()), "/", "extra_field", "RC1 顶层不接收额外字段。")
    shape(z, "", fields, rule=bad)
    require(z["workflow"] == "lca-scene", "/workflow", "forbidden", "入口不匹配。", 403)
    string(z["request"], "/request", 8192, multiline=True, rule="bad_text")
    t = z["target"]
    shape(t, "/target", "workspace_id release epoch mode", rule=bad)
    identifier(t["workspace_id"], "/target/workspace_id", bad, r"[0-9a-f]{32}")
    identifier(t["release"], "/target/release", bad, r"V[1-9][0-9]{0,9}")
    integer(t["epoch"], "/target/epoch", bad)
    require(t["mode"] in ("local", "external"), "/target/mode", bad, "未知模式。")
    s = z["scene"]
    shape(s, "/scene", "world_id branch_id event_id id revision", "time place encounter", bad)
    for k in ("world_id", "branch_id", "event_id", "id", "place"):
        if k in s:
            identifier(s[k], "/scene/" + k, bad)
    integer(s["revision"], "/scene/revision", bad)
    if "time" in s:
        string(s["time"], "/scene/time", 64, rule=bad)
    if "encounter" in s:
        integer(s["encounter"], "/scene/encounter", bad, 9999)
    people = {}
    for i, person in array(z["characters"], "/characters", 8, bad):
        p = f"/characters/{i}"
        shape(person, p, "id visible", "action outfit", bad)
        identifier(person["id"], p + "/id", bad)
        require(type(person["visible"]) is bool and person["id"] not in people, p, bad, "人物重复或可见性错误。")
        people[person["id"]] = person["visible"]
        if "action" in person:
            string(person["action"], p + "/action", rule=bad)
        if "outfit" in person:
            identifier(person["outfit"], p + "/outfit", bad)
    cam = z["camera"]
    shape(cam, "/camera", "perspective", "observer", bad)
    if cam["perspective"] == "first_person":
        identifier(cam.get("observer"), "/camera/observer", bad)
        require(people.get(cam["observer"]) is False, "/camera/observer", bad, "观察者须登记且不入镜。")
    else:
        require(cam["perspective"] == "third_person" and "observer" not in cam, "/camera", bad, "视角不合法。")
    require(target is None or t == target, "/target", "target_changed", "目标已切换，不自动改投。", 409)
    return z


def exercise_rc1():
    fx = read(ROOT / "rc1/fixtures.json")
    target = fx["capabilities"]["target"]
    accepted = [name for name, item in fx["orders"].items() if rc1(item, target)]
    accepted += ["loopback-only"] if rc1(read(ROOT / "rc1/loopback-only.json"), target) else []
    errors = []
    for n, case in enumerate(fx["invalidRequests"]):
        body = deepcopy(fx["orders"]["aisle"])
        cursor = body
        keys = case["pointer"].split("/")[1:]
        for k in keys[:-1]:
            cursor = cursor[int(k) if type(cursor) is list else k]
        cursor[keys[-1]] = case["value"]
        try:
            rc1(body, target)
        except Problem as exc:
            got = [exc.record["status"], exc.record["rule"]]
            equal(got, [case["http"], case["code"]], f"/rc1/invalidRequests/{n}")
            errors.append([case["pointer"], *got])
        else:
            raise Problem(case["pointer"], "expected_rejection", "错误样例应按 RC1 拒绝。")
    return {"valid": accepted, "invalid": errors}


def route(z, required, capabilities):
    # Local routing simulation. No downgrade, prompt conversion or transport.
    if z.get("format") == DRAFT:
        draft(z)
        return "local_distribution"
    if "instance" in required and "instance" not in capabilities:
        return "instance_not_supported"
    if "permission" in required and "permission" not in capabilities:
        return "permission_not_supported"
    require(RC1 in capabilities, "/capabilities", "no_rc1", "本地停止。")
    rc1(z)
    return "rc1_valid"


def visible_export(world, observer, revoked=()):
    """Project only allowed observations, with independent checks for photo contents."""
    frame = world["views"][observer]
    knowledge = [k for k in world["knowledge"] if observer in k["knows"]]
    visible = {k["id"]: k["body"] for k in knowledge if observer in k["show"]}
    refs = [p["id"] for p in world["photos"]
            if p["subject"] in frame["subjects"] and p["subject"] != observer
            and p["use"] == "allowed" and p["id"] not in revoked
            and set(p["contains"]) <= visible.keys()]
    shot = {"subjects": frame["subjects"], "visible": list(visible.values())}
    return {"observer": observer, "frame": shot, "request": frame["text"], "attachments": refs,
            "prompt": "。".join([frame["text"], *visible.values()]),
            "review": {"required": shot, "attachments": refs}, "outbound": []}


def resolve(rows):
    if not rows:
        return "unknown"
    if any(r.get("index_revision", 0) < r.get("required_revision", 0) for r in rows):
        return "unavailable"
    if len({wire([r.get("absent", False), r.get("value")]) for r in rows}) > 1:
        return "conflict"
    return "absent" if rows[0].get("absent") else "confirmed"


def bookmark(history, query):
    candidates = [row for row in history if row["day"] <= query["day"] and row["revision"] <= query["revision"]]
    require(candidates, "/bookmark", "no_history", "缺少该时点的依据。")
    return max(candidates, key=lambda row: (row["day"], row["revision"]))


def timeline(world):
    return {"clock": deepcopy(world["clock"]), "seed": world["decision_seed"],
            "copies": deepcopy(world["copies"]), "events": [], "pages": [],
            "seen": {id_: [k["body"] for k in world["knowledge"] if id_ in k["knows"]]
                     for id_ in world["views"]}}


def advance(state, event, n):
    # Synthetic deterministic reducer, with no input from the presentation log.
    require(len(state["events"]) == n - 1, "/steps", "order", "缺步或重复。")
    a = state["copies"][event["copy"]]
    op, actor = event["op"], event["actor"]
    if op in ("reach", "take"):
        require(a["holder"] is None and a["location"] == "shelf-a",
                "/steps", "shelf", "伸手或取下前必须在架上。")
    elif op == "offer":
        require(actor == a["holder"] and event["to"] != actor, "/steps", "offer", "须由持有人递出。")
    elif op == "catch":
        require(event["from"] == a["holder"] and state["events"][-1].get("to") == actor,
                "/steps", "recipient", "接收者或原持有人不匹配。")
    else:
        raise Problem("/steps", "operation", "本练习未定义该动作。")
    if op in ("take", "catch"):
        a.update(holder=actor, location=actor, state=a["state"] + 1)
    state["events"].append(event)
    for who in event["witnesses"]:
        state["seen"][who].append([n, event["time"], op, event["copy"]])
    state["pages"].append([event["time"], op, a["owner"], a["holder"], a["location"], a["state"]])


def slot(state, n):
    return [state["clock"]["world"], state["clock"]["branch"], state["clock"]["event"],
            "aisle-" + state["events"][n - 1]["op"], n, 1, "page", 1]


def receive(intent, current, log):
    log["accepted" if current == intent else "archived"].append(intent[4])


def experiment(world, mode, *, stage=None, checkpoint=None):
    if checkpoint is None:
        state, pending = timeline(world), None
        log = {"submitted": 0, "accepted": [], "archived": [], "resumes": 0}
    else:
        equal(checkpoint, experiment(world, "delayed_restart", stage="pause"), "/checkpoint")
        state, pending, log = deepcopy((checkpoint["state"], checkpoint["pending"], checkpoint["visual"]))
        log["resumes"] += 1
    for n, event in enumerate(world["steps"], start=1):
        if n <= len(state["events"]):
            continue
        advance(state, event, n)
        if n == 1 and mode != "off":
            pending = slot(state, 1)
            log["submitted"] += 1
            if mode == "immediate":
                receive(pending, slot(state, n), log)
                pending = None
        if n == 2 and mode == "delayed_restart" and log["resumes"] == 0:
            saved = {"format": "w1-synthetic-checkpoint/1", "state": state,
                     "pending": pending, "visual": log, "input": fingerprint(world)}
            if stage == "pause":
                return saved
            return experiment(world, mode, checkpoint=parse(wire(saved).encode()))
        if n == 3 and mode == "delayed_restart":
            receive(pending, slot(state, n), log)
            pending = None
    require(pending is None, "/visual", "pending", "迟到结果未处理。")
    return {"state": state, "state_sha256": fingerprint(state), "visual": log}


def check_snapshots():
    samples = {key: draft(read(ROOT / f"snapshots/{key}.json")) for key in CASES}
    errors = {}
    for name, (path, rule) in BAD.items():
        try:
            draft(read(ROOT / f"invalid/{name}.json"))
        except Problem as exc:
            equal([exc.record[k] for k in ("path", "rule")], [path, rule], "/invalid/" + name)
            errors[name] = exc.record
        else:
            raise Problem("/invalid/" + name, "expected_rejection", "损坏文件被意外接受。")
    for a, b in zip(STEPS, STEPS[1:]):
        equal(pair(samples[a], samples[b]), {"copy-a": "same"}, "/continuity/" + b)
    return samples, errors


def compare_steps(samples, world, expected):
    for i, key in enumerate(STEPS):
        z = samples[key]
        clock, phase = world["clock"], z["moment"]
        equal(z["scope"], {k: clock[k] for k in ("world", "branch")}, f"/{key}/scope")
        equal([phase["day"], phase["event"], phase["history_revision"], phase["step"]],
              [clock["day"], clock["event"], 25 + i, i + 1], f"/{key}/moment")
        facts = {f["property"]: f for f in z["facts"] if f["subject"] == "copy-a"}
        a = next(e for e in z["entities"] if e["id"] == "copy-a")
        holder = facts["held_by"]
        # Step 3 is the original draft. Carrier location is derived for the exercise only.
        position = facts.get("location", holder)
        equal([facts["owner"]["status"], holder["status"], position["status"]],
              ["confirmed", "confirmed" if i else "absent", "confirmed"], f"/{key}/facts")
        got = [phase["local_time"], world["steps"][i]["op"], facts["owner"]["value"],
               holder.get("value"), position["value"], a["state"]]
        equal(got, expected[i], f"/{key}")
    first = samples[STEPS[0]]
    equal(first["view"], {"observer": "taozi", "intent": "event", "mode": "first_person"}, "/01/view")
    equal(first["shot"]["must_show"], ["qingxi", "copy-a"], "/01/shot")
    require("continuity" not in first and not any(term in wire(first) for term in
            ("catch-04", "take-02", "递向", "接住", "handoff", "略有停顿")),
            "/01", "future_leak", "首幕不得出现未来持有依据、画面或表演线索。")
    equal(samples["03-offer"]["facts"][2]["value"], "qingxi", "/03/holder")
    equal(samples["04-catch"]["facts"][2]["value"], "taozi", "/04/holder")


def replay(world, expected, samples):
    results = {}
    copies = deepcopy(world["copies"])
    a, b = copies["copy-a"], copies["copy-b"]
    equal(a["edition"], b["edition"], "/E01/edition")
    a["location"], b["location"] = b["location"], a["location"]
    a["title"], b["title"] = (world["rename_and_exchange"][k] for k in ("a", "b"))
    rels = [pair(samples[p], samples[q]) for p, q in [
        ("03-offer", "04-catch"), ("04-catch", "05-other"), ("04-catch", "05-unknown")]]
    results["E01"] = {"after": [[key, copies[key]["title"], copies[key]["location"], copies[key]["corner"]]
                                for key in sorted(copies)],
                      "relation": [next(iter(row.values())) for row in rels]}
    runs = {mode: experiment(world, mode) for mode in ("off", "immediate", "delayed_restart")}
    base = runs["off"]["state"]
    results["E02"] = base["pages"]
    compare_steps(samples, world, expected["E02"])
    equal(base["copies"]["copy-b"], world["copies"]["copy-b"], "/E02/other")
    answers = [(q["intent"], bookmark(world["bookmark"], q)) for q in world["bookmark_queries"]]
    equal(len({row["id"] for _, row in answers}), 1, "/E03/instance")
    results["E03"] = [[key, row["state"], row["crease"], row["hole"], row["basis"]]
                      for key, row in answers]
    branch = world["branch_fixture"]
    old = slot(base, 1)
    old[1] = "branch-A"
    current = deepcopy(old)
    current[1] = "branch-B"
    late = {"accepted": [], "archived": []}
    receive(old, current, late)
    results["E04"] = {"A": branch["branch-A"]["desk"], "B": branch["branch-B"]["desk"],
                      "late": "archive" if late["archived"] == [1] else "current"}
    lookup_input = deepcopy(world["lookup"])
    results["E05"] = {prop: resolve(rows) for prop, rows in lookup_input.items()}
    equal(lookup_input, world["lookup"], "/E05/no_write")
    exports = {key: visible_export(world, key) for key in ("taozi", "qingxi")}
    for key, export in exports.items():
        want = expected["E06"][key]
        equal(export["frame"]["visible"], want["visible"], f"/E06/{key}/visible")
        equal(export["attachments"], want["refs"], f"/E06/{key}/refs")
        require(key not in export["frame"]["subjects"], f"/E06/{key}/subjects", "observer", "观察者误入镜。")
        for token in want["forbidden"] + expected["E06"]["never"]:
            require(token not in wire(export), f"/E06/{key}", "hidden_content", "隐蔽资料进入了导出内容。")
        equal(export["outbound"], [], f"/E06/{key}/outbound")
    require("私人便条-W1-94" in base["seen"]["qingxi"] and "私人便条-W1-94" not in base["seen"]["taozi"],
            "/E06/knowledge", "wrong_audience", "知情范围错误。")
    results["E06"] = exports
    equal([branch[k]["window"] for k in ("branch-A", "branch-B")], ["west", "west"], "/E07/window")
    roof = samples["roof"]
    equal([f["value"] for f in roof["facts"]], [161, 155, 110], "/E07/standards")
    results["E07"] = {"window": "west", "desk_checked": True, "projection": "not_tested"}
    results["E08"] = ["free" if r["must"] is None else "insufficient" if r["observed"] is None
                      else "match" if r["must"] == r["observed"] else "reject"
                      for r in world["level_fixture"]]
    for name, record in runs.items():
        equal(record["state"], base, "/E09/" + name)
    results["E09"] = {name: rec["visual"] for name, rec in runs.items()}
    results["E10"] = {"data_only": True, "proposal_count": len(world["proposals"])}
    after = visible_export(world, "taozi", [world["revoke"]])
    proposal = world["proposals"][0]
    results["E11"] = {"reuse": "blocked" if world["revoke"] in exports["taozi"]["attachments"]
                      and world["revoke"] not in after["attachments"] else "unsafe",
                      "proposal": "stale" if proposal["based_on"] != proposal["current"] else "current"}
    body = read(ROOT / "rc1/loopback-only.json")
    caps = [RC1]
    results["E12"] = {"draft": route(samples["03-offer"], [], caps),
                      "identity": route(body, ["instance"], caps),
                      "restricted": route(body, ["permission"], caps),
                      "ordinary": route(body, [], caps)}
    attempts = [name for name, status in results["E12"].items() if status == "rc1_valid"]
    results["E12"]["downgrade"] = len([name for name in attempts if name != "ordinary"])
    for key in ("E01", "E02", "E03", "E04", "E05", "E08", "E09", "E11", "E12"):
        equal(results[key], expected[key], "/" + key)
    return {"exercises": results, "seen_and_state": base, "after_revocation": after,
            "state_sha256": {key: record["state_sha256"] for key, record in runs.items()}}


def manifest():
    path = ROOT / "SHA256SUMS"
    checks = {}
    for row in path.read_text(encoding="utf-8").splitlines():
        sha, sep, name = row.partition("  ")
        require(sep and re.fullmatch(r"[a-z0-9A-Z_.-]+(?:/[a-z0-9A-Z_.-]+)*", name)
                and not {".", ".."}.intersection(name.split("/")) and name not in checks
                and re.fullmatch("[0-9a-f]{64}", sha), "/SHA256SUMS", "line", "清单行无效。")
        checks[name] = sha
    paths = [p for p in ROOT.rglob("*") if p.is_file() and p != path and "__pycache__" not in p.parts]
    equal(sorted(checks), sorted(p.relative_to(ROOT).as_posix() for p in paths), "/SHA256SUMS/files")
    for p in paths:
        name = p.relative_to(ROOT).as_posix()
        require(not p.is_symlink() and p.resolve().is_relative_to(ROOT) and p.stat().st_size <= LIMIT,
                "/" + name, "file", "包内仅允许小型普通文件。")
        require(hashlib.sha256(p.read_bytes()).hexdigest() == checks[name],
                "/" + name, "digest", "文件摘要不符，请重新复制原包。")
    return len(checks)


def main():
    parser = argparse.ArgumentParser(description="W1 离线样例检查。只读，标准输出为 JSON。")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--check", type=Path, metavar="JSON", help="校验单份快照或 RC1 订单结构")
    actions.add_argument("--pair", type=Path, nargs=2, metavar=("EARLY", "LATE"), help="检查同事件相邻快照")
    actions.add_argument("--trace", action="store_true", help="输出完整合成对照结果")
    actions.add_argument("--pause", action="store_true", help="输出第 2 步的合成检查点")
    actions.add_argument("--resume", type=Path, metavar="CHECKPOINT", help="验证检查点后继续第 3 步和第 4 步")
    actions.add_argument("--manifest", action="store_true", help="比对本目录与随包 SHA256SUMS")
    args = parser.parse_args()
    if args.check:
        obj = read(args.check)
        if "format" in obj:
            draft(obj)
            return {"ok": True, "format": DRAFT, "distribution": "local_only",
                    "facts": len(obj["facts"]), "entities": len(obj["entities"])}
        rc1(obj)
        return {"ok": True, "format": RC1, "scope": "request_shape_only"}
    if args.pair:
        return {"ok": True, "relations": pair(*[read(path) for path in args.pair])}
    if args.manifest:
        return {"ok": True, "files": manifest()}
    world = read(ROOT / "simulation/world.json")
    expected = read(ROOT / "simulation/expected.json")
    equal(world["format"], "w1-exercise/1", "/world/format")
    equal(expected["format"], "w1-expectations/1", "/expected/format")
    if args.pause:
        return experiment(world, "delayed_restart", stage="pause")
    if args.resume:
        result = experiment(world, "delayed_restart", checkpoint=read(args.resume))
        equal(result["state"], experiment(world, "off")["state"], "/E09/resume/state")
        equal(result["visual"], expected["E09"]["delayed_restart"], "/E09/resume/log")
        return {"ok": True, **result}
    samples, invalid = check_snapshots()
    vectors = exercise_rc1()
    result = replay(world, expected, samples)
    summary = {"ok": True, "version": "w1-kit/1", "synthetic": True,
               "draft_valid": len(samples), "draft_rejected": len(invalid),
               "rc1_valid": len(vectors["valid"]), "rc1_rejected": len(vectors["invalid"]),
               "world_state_sha256": result["state_sha256"]["off"],
               "no_downgrade": result["exercises"]["E12"]["downgrade"] == 0,
               "not_tested": ["LCA", "network", "actual_transactions", "art"]}
    if args.trace:
        return {**summary, **result, "invalid": invalid, "rc1": vectors}
    return summary


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False, indent=2))
    except Problem as exc:
        print(json.dumps(exc.record, ensure_ascii=False, indent=2))
        sys.exit(2)
    except (OSError, ValueError, KeyError, TypeError, IndexError, StopIteration, RecursionError):
        print(json.dumps({"ok": False, "path": "/", "rule": "package",
                          "detail": "文件不可读或结构不完整，核对 --manifest 及样例格式。"}, ensure_ascii=False))
        sys.exit(2)
