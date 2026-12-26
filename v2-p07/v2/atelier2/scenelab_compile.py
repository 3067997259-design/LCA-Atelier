"""Project one frame onto independent director, drawing and audit inputs.

No generic JSON dump, internal identity lookup, credential or outbound grant is
part of these texts. A scene is data. Providers remain a separate authorization.
"""
from __future__ import annotations

from copy import deepcopy

from .common import digest
from .scenelab_exchange import prompt_appearance
from .scenelab_geometry import DEFAULT_HEIGHT, DEFAULT_WIDTH, project
from .scenelab_model import (KNOWN, NODES, by_id, effective_height, effective_place,
                             has_previous, preview_shot, rail_top, select_shot, validate)

_STATUS = dict(confirmed="已确认", absent="明确不存在", unknown="未知", estimated="估计",
               unavailable="暂时无法查询", conflict="有冲突")
_PROPERTIES = dict(held_by="持有人", location="位置", owner="所有者", cover_color="封面色",
                   standing_height_cm="标称身高（厘米）", rail_top_cm="护栏总高（厘米）")
_POSE = dict(stand="直立", lean="前倾", reach="伸手够取", offer="递出", receive="伸手接取", hold="持有")
_WALL = dict(west="西墙", east="东墙", north="北墙", south="南墙")
_SIDE = dict(left="画面左侧", right="画面右侧", centre="画面正面", behind="镜头后方")
_IDENTITY = dict(same="沿用同一实例", different="同款不同实例", unknown="同册关系未知，不可认定为同一件")
_PROP_IDENTITY = dict(same="沿用同一物件", different="为同款不同物件", unknown="无法确定是否为同一物件")
_LOCATION = dict(hand="手中", page="书页上", shelf="书架上", ground="地面")


def _fmt(value):
    return f"{value:.10g}" if type(value) in (float, int) else str(value)


def _summary(prefix, values):
    return [prefix + " · " + "。".join(values)] if values else []


def _slot(entity, kind, version, *, outfit=None, outfit_id=None):
    row = dict(id=entity["id"], kind=kind, name=entity["name"], version=version)
    if outfit:
        row["outfit"] = outfit
    if outfit_id:
        row["outfitId"] = outfit_id
    if entity.get("slot"):
        row["slot"] = deepcopy(entity["slot"])
    return row


def compile_scene(
    doc,
    shot=None,
    variant="C",
    *,
    width=DEFAULT_WIDTH,
    height=DEFAULT_HEIGHT,
    distribution_policy=None,
    rc1_compat=None,
):
    state = validate(doc)
    s = select_shot(doc, shot)
    idx = doc["shots"].index(s)
    s = preview_shot(s)
    g = project(doc, s, variant, width=width, height=height)
    issues = [item for item in state["issues"] if item["shot"] == s["id"]] + g["issues"]
    base = f"/shots/{idx}"
    actors = by_id(doc["people"])
    objects = by_id(doc["objects"])
    place = effective_place(doc, s)
    invalid_place = place.get("status") in ("absent", "conflict")
    names = {} if invalid_place else {place["id"]: place["name"]}
    for a in s["cast"] + s["props"]:
        if a["visible"]:
            names[a["id"]] = (actors.get(a["id"]) or objects.get(a["id"]) or {}).get("name", "未指定")
    known = []
    illustrative = []
    numerical = []
    placement = []
    sources = []
    selection = []
    directed = {node: [] for node in NODES}
    must = list(s.get("must", []))
    forbid = list(s.get("forbid", []))
    allowed = list(s.get("occlude", []))
    optional = list(s.get("suggestions", []))
    performance = list(s.get("performance", []))
    restricted_paths = []
    destinations = {role: set(NODES) for role in NODES}
    variant_uses_numbers = variant != "A"
    variant_uses_layout = variant in ("C", "D")
    scope = "第一人称，观察者不入镜" if s["view"] == "first_person" else "第三人称"
    if s["view"] == "first_person":
        forbid.append("把观察者的脸、衣服或身体画入镜头")
    for key in s.get("mustShow", []):
        if key in names:
            must.append(names[key] + "入镜")

    def source(field, value, path, origin, status="confirmed", priority="档案", version=None, to=NODES):
        sources.append(dict(field=field, value=value, path=path, source=origin or "未填来源", version=version,
                            priority=priority, status=status, to=list(to)))

    def actor_name(key):
        return names.get(key, "不入镜人物")

    source("题面", s["request"], base + "/request", "作者指定", priority="镜头")
    source("视角", scope, base + "/view", "作者指定", priority="镜头")
    if place["name"]:
        known.append("地点为" + place["name"])
    elif not invalid_place:
        issues.append(dict(path="/place/name", code="place_unspecified", message="未指定地点，使用简化背景。",
                           stage="geometry", level="warning", shot=s["id"]))
    if place.get("status") not in ("absent", "conflict") and place["name"]:
        selection.append(_slot(place, "place", place.get("revision", 1)))
    if g["window"] and variant_uses_layout:
        w = g["window"]
        placement.append(f"窗在{_WALL[w['wall']]}，当前位于{_SIDE[w['screen']]}，书架与窗垂直")
    pindex = {p["id"]: i for i, p in enumerate(doc["people"])}
    for j, a in enumerate(s["cast"]):
        p = actors.get(a["id"])
        if not p or not a["visible"] or p.get("status") in ("absent", "conflict"):
            continue
        name = p["name"]
        rev = p.get("revision", 1)
        selection.append(_slot(p, "person", rev, outfit=a.get("outfit"), outfit_id=a.get("outfitId")))
        status = p.get("status", "confirmed")
        appearance = p.get("appearance")
        if appearance and status == "confirmed" and list(names.values()).count(name) == 1:
            appearance = prompt_appearance(p, must)
        if appearance and status in KNOWN:
            text = f"{name}，{appearance}"
            (known if status == "confirmed" else illustrative).append(text)
        else:
            known.append(f"{name}入镜")
        path = f"{base}/cast/{j}"
        for key, label in [("outfit", "服装"), ("action", "动作"), ("emotion", "情绪提示")]:
            value = a.get(key)
            if value:
                (performance if key == "emotion" else known).append(f"{name}的{label}为{value}")
                source(f"{name} · {label}", value, path + "/" + key, "本幕录入", priority="镜头",
                       to=("director", "draw") if key == "emotion" else NODES)
        if a.get("pose"):
            known.append(name + ("踮脚伸手" if a["pose"] == "reach" and a.get("toeLift") else _POSE[a["pose"]]))
        nominal = p.get("height") if status in KNOWN else None
        effective = effective_height(p, a)
        override = "heightOverride" in a
        source(f"{name} · 标称身高", nominal, f"/people/{pindex[p['id']]}/height",
               p.get("source"), status if nominal is not None else "unknown", version=rev,
               to=("geometry", "director", "draw") if variant_uses_numbers and not override
               and nominal is not None else ("local",))
        if override:
            source(f"{name} · 临时身高", effective, path + "/heightOverride", "本幕临时覆盖",
                   "estimated", "覆盖", to=("geometry", "director", "draw") if variant_uses_numbers
                   and effective is not None else ("local",))
        if effective is not None:
            measure = f"（{p['measurement']}）" if p.get("measurement") and not override else ""
            label = "本幕暂按" if override else "估计身高" if status == "estimated" else "标称身高"
            numerical.append(f"{name}{label} {_fmt(effective)} {doc['unit']}{measure}")
        if a.get("shoe"):
            numerical.append(f"{name}鞋底增高 {_fmt(a['shoe'])} {doc['unit']}")
        if a.get("toeLift") is not None and variant_uses_layout:
            placement.append(f"{name}踮脚增高 {_fmt(a['toeLift'])} {doc['unit']}")
        if known_reach := (p.get("reach") if status in KNOWN and a.get("pose") == "reach" else None):
            numerical.append(f"{name}自然触及 {_fmt(known_reach)} {doc['unit']}，尝试不等于取下")
    # Bind by explicit stable IDs, never by a matching substring in the request.
    for j, prop in enumerate(s["props"]):
        obj = objects.get(prop["id"])
        if not prop["visible"] or not obj or obj.get("status") in ("absent", "conflict"):
            continue
        name = obj["name"]
        version = prop.get("version", obj.get("version", 1))
        selection.append(_slot(obj, obj.get("kind", "prop"), version))
        known.append(name + "入镜")
        if obj.get("kind", "prop") == "prop" and obj.get("model") and obj.get("status", "confirmed") in KNOWN:
            is_known = obj.get("status", "confirmed") == "confirmed"
            (known if is_known else illustrative).append(f"{name}款式为{obj['model']}")
            source(f"{name} · 款式", obj["model"], f"/objects/{doc['objects'].index(obj)}/model",
                   obj.get("source"), obj.get("status", "confirmed"), version=version,
                   to=NODES if is_known else ("director", "draw"))
        if obj.get("appearance") and obj.get("status", "confirmed") in KNOWN:
            (known if obj.get("status", "confirmed") == "confirmed" else illustrative).append(
                f"{name}外观为{obj['appearance']}")
        if obj.get("owner") in names:
            known.append(f"{name}归{names[obj['owner']]}所有")
        if "holder" in prop:
            holder = prop["holder"]
            value = actor_name(holder) if holder is not None else "无人持有"
            known.append(f"{name}当前由{value}持有" if holder else f"{name}当前无人持有")
            source(f"{name} · 持有人", value, f"{base}/props/{j}/holder", "本幕关系",
                   "confirmed" if holder else "absent", "镜头", version)
        if prop.get("location") in _LOCATION:
            known.append(name + "位于" + _LOCATION[prop["location"]])
        if prop.get("identity") in _IDENTITY and has_previous(doc, s):
            labels = _IDENTITY if obj.get("kind") == "book" else _PROP_IDENTITY
            known.append(name + labels[prop["identity"]])
        if prop.get("cover"):
            illustrative.append(f"{name}本幕配色 {prop['cover']}")
            source(f"{name} · 临时配色", prop["cover"], f"{base}/props/{j}/cover",
                   "镜头表现", "estimated", "覆盖", version, ("director", "draw", "geometry"))
        for key, label in (("crease", "折痕"), ("hole", "圆孔")):
            if prop.get(key) is not None:
                known.append(f"{name}{'有' if prop[key] else '无'}{label}")
    # Use a stable person → place → object ordering; preserve actor order within each group.
    selection.sort(key=lambda item: {"person": 0, "place": 1}.get(item["kind"], 2))
    for key, label in (("curb", "挡台"), ("rail", "护栏输入"), ("railBase", "护栏参照面"),
                       ("shelf", "书架触及目标"), ("railDepth", "护栏景深"), ("floor", "站立面")):
        if key in doc["place"] or key in s.get("overrides", {}):
            for overridden in (False, True):
                ref = s.get("overrides", {}) if overridden else doc["place"]
                if key not in ref:
                    continue
                priority = "覆盖" if overridden else "档案"
                path = (base + "/overrides/" if overridden else "/place/") + key
                in_use = overridden or key not in s.get("overrides", {})
                feeds = ("local",)
                if in_use and variant_uses_numbers and place.get(key) is not None:
                    if key == "shelf" and g["shelfCm"] is not None:
                        feeds = ("geometry", "director", "draw")
                    elif key in ("rail", "railBase", "curb") and g["rail"]:
                        contributes = key != "curb" or place.get("railBase") == "curb"
                        feeds = (("geometry", "director", "draw") if contributes and g["rail"]["topCm"] is not None
                                 else ("geometry",))
                    elif variant_uses_layout and (key == "floor" or (key == "railDepth" and g["rail"])):
                        feeds = ("geometry",)
                source(label, ref[key], path, "本幕临时覆盖" if overridden else place.get("source"),
                       "estimated" if overridden else place.get("status", "confirmed"), priority,
                       None if overridden else place.get("revision", 1), feeds)
    if variant_uses_numbers and g["rail"] and g["rail"]["topCm"] is not None:
        numerical.append(f"护栏顶距站立面 {_fmt(g['rail']['topCm'])} cm，已含挡台")
    if variant_uses_numbers and g["shelfCm"] is not None:
        numerical.append(f"书架目标距地面 {_fmt(g['shelfCm'])} cm")
    if variant_uses_layout:
        for p in g["people"]:
            placement.append(f"{p['name']}站在 X={_fmt(p['xCm'])} cm、Z={_fmt(p['depthCm'])} cm，"
                             f"脚底标高 {_fmt(p['supportCm'])} cm，躯干倾角 {_fmt(p['leanDeg'])}°")
        cam = g["camera"]
        if cam["mode"] == "perspective":
            pitch_note = f"，俯仰角 {_fmt(cam['pitch'])}°" if cam.get("pitch") else ""
            placement.append(f"透视镜头距原点 {_fmt(cam['distance'])} cm，机位高 {_fmt(cam['height'])} cm，"
                             f"垂直视场角 {_fmt(cam['fov'])}°{pitch_note}")
        else:
            placement.append(f"正投影，机位高 {_fmt(cam['height'])} cm")
        placement.append("反打，画面向右为西" if cam["reverse"] else "正打，画面向右为东")
    for j, fact in enumerate(s.get("facts", [])):
        subject = fact["subject"]
        use = fact.get("use", "visible")
        if use == "local_only" or subject not in names:
            continue
        receivers = fact["nodes"] if use == "nodes" else NODES
        status = fact["status"]
        key = fact["property"]
        value = fact.get("value")
        if key in ("held_by", "owner", "location") and value is not None:
            value = names.get(value, "镜头外")
        label = f"{names[subject]} · {_PROPERTIES.get(key, key)}"
        path = f"{base}/facts/{j}"
        line = f"{label}，{_STATUS[status]}" + (f" {_fmt(value)}" if status in KNOWN else "")
        if use == "nodes" and set(receivers) != set(NODES):
            restricted_paths.append(path)
            for node in receivers:
                directed[node].append(line)
                destinations[node].intersection_update(receivers)
        elif key in ("standing_height_cm", "rail_top_cm"):
            if status not in KNOWN:
                known.append(line)
            else:
                # These facts check the profile. Only the separate active
                # measurement source above contributes to numerical prompts.
                receivers = ()
                profile = actors.get(subject, {}) if key == "standing_height_cm" else doc["place"]
                measured = (profile.get("height") if key == "standing_height_cm" else
                            rail_top(profile.get("rail"), profile.get("railBase"), profile.get("curb")))
                if measured is None or profile.get("status", "confirmed") not in KNOWN:
                    issues.append(dict(path=path, code="measurement_unbound", shot=s["id"],
                                       stage="geometry", level="warning",
                                       message=f"{label}仅供本机核对。请在对应档案补齐数值与参照信息后再作标尺。"))
        elif status == "estimated":
            illustrative.append(line)
            receivers = ("director", "draw")
        else:
            known.append(line)
        source(label, value, path, fact.get("source"), status, "依据", to=receivers)
    art = doc.get("art", {})
    preferences = [art[k] for k in ("style", "palette") if art.get(k)]
    if art.get("heads"):
        preferences.append("约 " + _fmt(art["heads"]) + " 头身")
    facts = list(dict.fromkeys(known))
    start = [s["request"], scope]
    constraints = (_summary("镜头依据", facts) + _summary("必须表现", must) +
                   _summary("禁止出现", forbid) + _summary("允许遮挡", allowed))
    hints = (_summary("尺度", numerical if variant_uses_numbers else []) + _summary("临时布局", placement) +
             _summary("表演提示", performance) + _summary("临时表现与估计", illustrative) +
             _summary("画室偏好", preferences))
    director = "\n".join(start + constraints + hints + _summary("构图可选项", optional) +
                          _summary("导演依据", directed["director"]))
    draw = "\n".join(start + constraints + hints + _summary("绘制依据", directed["draw"]))
    judge = "\n".join(start + constraints + _summary("评审依据", directed["judge"]) +
                      ["仅核对已有依据与明确要求。看不清请记录无法判断，勿将临时表现或导演选择当作硬条件。"])
    checks = [dict(kind=kind, text=text, required=kind in ("must", "forbid"))
              for kind, rows in (("fact", facts), ("must", must), ("forbid", forbid), ("occlude", allowed))
              for text in rows]
    if any(len(text) > 30000 for text in (director, draw, judge)):
        issues.append(dict(path=base, shot=s["id"], code="prompt_size", level="error", stage="run",
                           message="编译后的文字过长，请精简本幕资料。"))
    ready = not any(i["level"] == "error" for i in issues)
    policy_blocks_external = distribution_policy == "local_only"
    external = (
        ready
        and not policy_blocks_external
        and doc.get("distribution") == "reviewed"
        and "w1" not in doc
        and not restricted_paths
    )
    if restricted_paths:
        issues.append(dict(path=restricted_paths[0], code="scoped_inputs", shot=s["id"], level="warning",
                           stage="external", message="单节点限定的依据无法保证下游不会转述，本幕仅可本机预览。"))
    result = dict(shot=s["id"], asOfDay=s.get("asOfDay") or s.get("day"), request=s["request"],
                  director=director, draw=draw, judge=judge,
                  checks=checks, facts=facts, sources=sources, selection=selection, geometry=g,
                  variant=variant, issues=issues, ready=ready, externalAllowed=external)
    if distribution_policy is not None:
        result["distributionPolicy"] = (
            "local_only"
            if (policy_blocks_external or doc.get("distribution") == "local_only" or bool(restricted_paths))
            else distribution_policy
        )
    if rc1_compat is not None:
        result["rc1Compat"] = rc1_compat
    if restricted_paths:
        result["restrictedTo"] = {node:sorted(destinations[node]) for node in NODES}
    return dict(result, digest=digest(result))
