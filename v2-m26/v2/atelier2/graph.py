"""Validation and authoring of the single NodeTool graph document. No runtime scheduling."""
from __future__ import annotations

from copy import deepcopy
from graphlib import CycleError, TopologicalSorter
import secrets

from . import capabilities, contracts, structure
from .bridge import safe_parameter_text
from .catalog import PREFIX, TYPES, describe, interface
from .common import (CARD_WIDTH, MAX_BRIEF, MAX_SIDE, MAX_PROMPT, Fault, check, digest, encode, fail,
                     fields, identifier, text_value)

MAX_NODES = 36
MAX_EDGES = 64
MAX_DRAWS = 9
NAMES = ("sample", "blank", "jury", "direct", "branch", "model", "rewrite", "reference", "layout",
         "scene-local", "scene-edit")


def _point(p):
    fields(p, ("x", "y"), ("x", "y"), label="节点坐标")
    check(all(type(c) is int and abs(c) <= 50_000 for c in p.values()), "节点坐标应是 ±50000 以内的整数")
    return p


def _data(spec, supplied):
    allowed = {f["key"]: f for f in spec["fields"]}
    fields(supplied, allowed, label=f'{spec["label"]}参数')
    data = {}
    for key, f in allowed.items():
        v = supplied.get(key, f["default"])
        kind = f["kind"]
        caption = f["label"]
        if kind == "text":
            text_value(v, f["max"], caption, empty=f.get("optional", False), lines=f.get("multiline", False))
            if key in ("preset", "skill", "model", "model2", "model3", "styleSlot") and v:
                identifier(v, caption)
            if key == "objectSlots" and v:
                ids_ = [identifier(k.strip(), "物件实体 ID") for k in v.split(",") if k.strip()]
                check(len(set(ids_)) == len(ids_) <= 8, "固定物件槽位最多 8 项且不可重复")
            if key == "contextKeys" and v:
                keys = [identifier(k.strip(), "上下文字段") for k in v.split(",") if k.strip()]
                check(len(set(keys)) == len(keys) <= 16, "上下文字段不能重复，最多 16 项")
            check(safe_parameter_text(v), f"{caption}包含不支持的内容", "unsafe_field")
            if key == "pattern":
                check(v.count("{text}") == 1 and not set(v.replace("{text}", "")) & {"{", "}"},
                      "模板需包含且仅包含一个 {text}")
        elif kind == "choice":
            if key in ("aspect_ratio", "image_size", "size", "quality") and type(v) is str and v:
                check(capabilities._valid_option(key, v) or v in ("omit", "upstream"), f"{caption}选项无效")
            else:
                check(type(v) is str and v in (a for a, b in f["options"]), f"{caption}选项无效")
        elif kind == "bool":
            check(type(v) is bool, f"{caption}应为开关")
        elif kind == "int":
            check(type(v) is int and f["min"] <= v <= f["max"],
                  f'{caption}需要 {f["min"]} 至 {f["max"]} 之间的整数')
        else:
            fail("未知的节点参数约束", "invalid_definition")
        data[key] = v
    if spec["key"] in ("LLM", "FixedText"):
        entries = structure.schema(data)
        if data["field"] == "custom":
            data["structure"] = encode(entries)
            check(len(data["structure"]) <= 4096, "字段声明过长。", "structure")
    return data


def node(key, id, x=0, y=0, **kwargs):
    spec = describe(key)
    return dict(id=identifier(id, "节点 ID"), type=spec["type"], data=_data(spec, kwargs),
                ui_properties={"position": _point(dict(x=x, y=y))})


def edge(id, a, src, b, dst):
    return dict(id=id, source=a, sourceHandle=src, target=b, targetHandle=dst, edge_type="data")


def ports(n, direction):
    return {p["key"]: p["kind"] for p in interface(n, direction)}


def _at(problem: Fault, id, what="节点"):
    tag = "node" if what == "节点" else "edge"
    if tag not in problem.body:
        problem.body[tag] = id
        problem.body["error"] = f"{what} {id} · {problem}"
        problem.args = (problem.body["error"],)
    raise problem


def _nodes(items):
    nodes = {}
    for n in items:
        fields(n, ("id", "type", "data", "ui_properties"), ("id", "type", "data", "ui_properties"), label="节点")
        id = identifier(n["id"], "节点 ID")
        try:
            check(id not in nodes, "节点 ID 重复", "duplicate_node")
            check(type(n["type"]) is str and n["type"] in TYPES,
                  "不能使用未批准的节点或嵌套子图", "unknown_node")
            ui = n["ui_properties"]
            fields(ui, ["position"], ["position"], label="布局")
            _point(ui["position"])
            nodes[id] = dict(n, data=_data(TYPES[n["type"]], n["data"]))
        except Fault as e:
            _at(e, id)
    return nodes


def _branch_check(nodes, links, order):
    """Prove mutual exclusion from typed edges. Never choose a route or execute a node here."""
    switch = [k for k, n in nodes.items() if n["type"] == PREFIX + "Switch"]
    merge = [k for k, n in nodes.items() if n["type"] == PREFIX + "Merge"]
    if not switch and not merge:
        return
    check(len(switch) == len(merge) == 1, "分支图需要一个文字分流和一个分支汇合", "branch_shape")
    guards = {}
    for k in order:
        n = nodes[k]
        masks = {slot: guards[links[k, slot]] for slot in ports(n, "inputs")}
        if k == merge[0]:
            check(masks == {"hit": 1, "miss": 2}, f"节点 {k} 需要分别接入命中、其他分支", "branch_shape", node=k)
            value = 3
        else:
            # A skipped input stops this actor, never its other predecessors.
            # A branch-only consumer may not pull in an unconditional source.
            inputs = set(masks.values())
            check(len(inputs) <= 1,
                  (f"节点 {k} 混用了分支内外的输入，请从同一分流端口接入，或先汇合再组合"
                   if 3 in inputs else f"节点 {k} 同时依赖互斥分支，请先汇合"),
                  "branch_shape", node=k)
            value = next(iter(inputs), 3)
        for slot in ports(n, "outputs"):
            guards[k, slot] = (1 if slot == "hit" else 2) if k == switch[0] else value


def _capacity(nodes, links, order, providers=None):
    """Static bounds only. Account for both arms even when the probe selects one.

    Track both axes. A pair keeps both sizes so a fixed Pick doesn't
    inherit the larger one. Check effective provider sizes again at binding.
    """
    widths, extra = {}, {}
    card_sources = set()
    for key in reversed(order):
        kind = TYPES[nodes[key]["type"]]["key"]
        if kind in ("Card", "Paint", "Agent") or (key in card_sources and kind in ("Template", "References", "Switch")):
            card_sources.add(links[key, "text"][0])
    for key in order:
        n = nodes[key]
        kind, params = TYPES[n["type"]]["key"], n["data"]
        sources = {slot: links[key, slot][0] for slot in ports(n, "inputs")}
        extra[key] = extra[sources["text"]] if "text" in sources else 0
        if kind in ("Template", "Agent", "LLM"):
            extra[key] += len(params["pattern"]) - len("{text}")
        limit = MAX_BRIEF if kind in ("Card", "Paint", "Agent") or (
            key in card_sources and kind == "Template") else MAX_PROMPT
        check(extra[key] < limit,
                  f"节点 {key} 的累计固定文字已达 {extra[key]} 字，转写上限 {limit} 字，请缩短模板。",
                  "text_capacity", node=key)
        if kind in ("LLM", "FixedText"):
            extra[key] = 0
        if kind in ("Request", "SceneInput", "IdentityResolve", "AssetRetrieve", "AssetCompose",
                    "References", "Switch", "Template", "Detail", "LLM", "FixedText", "Materials"):
            continue
        if kind in ("Card", "Paint", "Agent", "ScenePreview"):
            width = ((CARD_WIDTH, 768),) * params.get("count", 1)
        elif kind == "Generate":
            spec = (providers or {}).get(key)
            size = spec["size"] if spec else params["size"]
            bound = MAX_SIDE if spec else 1024
            if spec and spec.get("protocol") == capabilities.GOOGLE:
                from .gemini import bounds
                width = (bounds(spec),)
            else:
                width = (tuple(map(int, size.split("x"))) if size and size not in ("auto", "omit") else (bound, bound),)
        elif kind == "Pair":
            width = tuple(widths[sources[slot]][0] for slot in ("first", "second"))
            if params["reverse"]:
                width = width[::-1]
        elif kind == "Pick":
            width = (widths[sources["batch"]][params["index"]-1],)
        elif kind in ("Judge", "BlindAnonymize", "VisionJudge"):
            width = widths[sources["batch"]]
        else:
            pad = 2 * params["width"] if kind == "Frame" else 0
            width = (tuple(max(pair[i] for src in sources.values() for pair in widths[src]) + pad
                           for i in (0, 1)),)
        check(max(map(max, width)) <= MAX_SIDE, f"节点 {key} 的画幅可能超过 {MAX_SIDE} 像素，请指定生成尺寸或减少边框。",
              "image_size", node=key)
        widths[key] = width


def normalize(graph, *, complete=False, providers=None):
    fields(graph, ["nodes", "edges"], ["nodes", "edges"], label="图")
    check(type(graph["nodes"]) is list and len(graph["nodes"]) <= MAX_NODES and
          type(graph["edges"]) is list and len(graph["edges"]) <= MAX_EDGES,
          f"单图上限为 {MAX_NODES} 个节点、{MAX_EDGES} 条线")
    nodes = _nodes(graph["nodes"])
    edges, links, parents = {}, {}, {k: set() for k in nodes}
    keys = {"id", "source", "sourceHandle", "target", "targetHandle", "edge_type"}
    for e in graph["edges"]:
        fields(e, keys, keys, label="连线")
        id = identifier(e["id"], "连线 ID")
        try:
            check(id not in edges and id not in nodes, "连线标识重复", "duplicate_edge")
            check(e["edge_type"] == "data", "仅允许数据边", "unknown_edge")
            a, b = identifier(e["source"]), identifier(e["target"])
            x, y = identifier(e["sourceHandle"]), identifier(e["targetHandle"])
            check(a in nodes and b in nodes and a != b, f"无效连接 {a} → {b}", "invalid_edge")
            src, dst = ports(nodes[a], "outputs"), ports(nodes[b], "inputs")
            check(x in src and y in dst and nodes[a]["type"] != PREFIX + "Output",
                  f"{a}.{x} 或 {b}.{y} 不是可连接的端口", "unknown_port", node=b)
            check(src[x] == dst[y], f"{a}.{x} ({src[x]}) 与 {b}.{y} ({dst[y]}) 类型不符",
                  "port_type", node=b)
            check((b, y) not in links, f"{b}.{y} 已有输入，请先断开旧线", "port_busy", node=b)
            edges[id] = e.copy()
            links[b, y] = (a, x)
            parents[b].add(a)
        except Fault as issue:
            _at(issue, id, "连线")
    try:
        order = tuple(TopologicalSorter(parents).static_order())
    except CycleError as cycle:
        fail("请拆开循环 " + " → ".join(cycle.args[1]), "cycle", node=cycle.args[1][0])
    if complete:
        ends = {}
        entry_found = [k for k, n in nodes.items() if n["type"] in (PREFIX + "Request", PREFIX + "SceneInput")]
        check(len(entry_found) == 1, "必须恰好有一个「提示词输入」或「场景输入」节点",
              "boundary", node=entry_found[-1] if entry_found else None)
        ends["Entry"] = entry_found[0]
        out_found = [k for k, n in nodes.items() if n["type"] == PREFIX + "Output"]
        check(len(out_found) == 1, "必须恰好有一个「交付 PNG」节点",
              "boundary", node=out_found[-1] if out_found else None)
        ends["Output"] = out_found[0]
        for k, n in nodes.items():
            for x in ports(n, "inputs"):
                check((k, x) in links, f"节点 {k} 的 {x} 端口还没接线", "unbound", node=k)
            if n["type"] == PREFIX + "Pick":
                # Check both sides of a switch, even if the release probe takes only one.
                source, _ = links[k, "batch"]
                batch = nodes[source]
                size = (len(ports(batch, "inputs")) if batch["type"] == PREFIX + "Pair"
                        else batch["data"].get("count"))
                index = n["data"]["index"]
                check(size is not None, f"节点 {k} 无法确认 {source} 的候选张数", "batch_size", node=k)
                check(index <= size, f"节点 {k} 要选第 {index} 张，{source} 只有 {size} 张候选",
                      "candidate_missing", node=k)
        ancestors = {ends["Output"]}
        for k in reversed(order):
            if k in ancestors:
                ancestors.update(parents[k])
        for k in nodes:
            check(k in ancestors, f"节点 {k} 没有接向交付口，请接线或移除", "disconnected", node=k)
        contracts.validate_links(nodes, links)
        _branch_check(nodes, links, order)
        _capacity(nodes, links, order, providers)
        check(draw_limit(nodes.values()) <= MAX_DRAWS, f"单次最多绘制 {MAX_DRAWS} 张，请减少绘制节点或候选数",
              "limits")
    result = dict(nodes=list(nodes.values()), edges=list(edges.values()))
    check(len(encode(result).encode()) <= 384 * 1024, "工作流超过 384 KiB，请减少固定文字。", "limits")
    return result


def draw_limit(nodes):
    return sum(1 if n["type"] in (PREFIX + "Card", PREFIX + "Generate", PREFIX + "ScenePreview")
               else n["data"].get("count", 0) for n in nodes)


def portable(document):
    """Accept only an Atelier graph export. No run data, identity, secrets, or local paths."""
    keys = ("id", "name", "rev", "graph")
    fields(document, keys, keys, label="工作流文件")
    identifier(document["id"], "工作流 ID")
    text_value(document["name"], 40, "工作流名称")
    check(type(document["rev"]) is int and document["rev"] > 0, "工作流修订号无效", "revision_required")
    cleaned = normalize(document["graph"])
    # Strip draft-only workspace pins / local material IDs notice; verify no embedded keys or paths
    from .wire_formats import looks_like_key
    raw_text = encode(cleaned)
    check(not looks_like_key(raw_text), "导出文件不能包含密钥信息", "unsafe_field")
    return {**document, "graph": cleaned}


def execution_graph(g):
    """Strip visual layout coordinates so nudging nodes never changes execution semantics."""
    return {
        "nodes": [{"id": n["id"], "type": n["type"], "data": n["data"]} for n in g["nodes"]],
        "edges": g["edges"],
    }


def describe_graph(g):
    ns = g["nodes"]
    entry = next(n for n in ns if n["type"] in (PREFIX + "Request", PREFIX + "SceneInput"))
    exit_id = next(n["id"] for n in ns if n["type"] == PREFIX + "Output")
    has_external = any(
        n["type"] in (PREFIX + "Generate", PREFIX + "LLM")
        or (n["type"] == PREFIX + "VisionJudge" and n["data"].get("judgeMode") == "model")
        for n in ns
    )
    return dict(
        hash=digest(g),
        executionHash=digest(execution_graph(g)),
        entry=entry["id"],
        exit=exit_id,
        supportsScene=entry["type"] == PREFIX + "SceneInput",
        hasExternalBranch=has_external,
        nodes=len(ns),
        draws=draw_limit(ns),
        actions=[f'{n["id"]} · {TYPES[n["type"]]["label"]}' for n in ns],
    )


def difference(a, b):
    def table(g, key):
        return {v["id"]: v for v in g[key]}
    m, n, s, t = table(a, "nodes"), table(b, "nodes"), table(a, "edges"), table(b, "edges")
    return dict(added=sorted(n.keys() - m.keys()), removed=sorted(m.keys() - n.keys()),
                changed=sorted(k for k in m.keys() & n.keys()
                               if any(m[k][x] != n[k][x] for x in ("data", "type"))),
                moved=sorted(k for k in m.keys() & n.keys()
                             if m[k]["ui_properties"] != n[k]["ui_properties"]),
                wiresAdded=sorted(t.keys() - s.keys()), wiresRemoved=sorted(s.keys() - t.keys()),
                rewired=sorted(k for k in s.keys() & t.keys() if s[k] != t[k]))


def _pick(g, ids):
    check(type(ids) is list and 0 < len(ids) <= MAX_NODES, "请先选择要修改的节点")
    keys = {identifier(i) for i in ids}
    selected = [n for n in g["nodes"] if n["id"] in keys]
    check(len(selected) == len(keys) == len(ids), "选区有重复或不存在的节点")
    return selected


def _fresh(prefix):
    return prefix + "_" + secrets.token_hex(4)


def _replace(g, op):
    selected = _pick(g, op["ids"])
    chosen = set(op["ids"])
    incoming = [e for e in g["edges"] if e["target"] in chosen and e["source"] not in chosen]
    outgoing = [e for e in g["edges"] if e["source"] in chosen and e["target"] not in chosen]
    if (len(selected) == 1 and selected[0]["type"] == PREFIX + "LLM" and op["type"] != "bypass"
            and describe(op["type"])["key"] == "FixedText"):
        old = selected[0]
        fresh = op.get("id", _fresh("fixed"))
        check(fresh not in chosen, "固定节点请使用新 ID。")
        fields_ = {k: old["data"][k] for k in ("field", "structure")}
        fixed = node("FixedText", fresh, **old["ui_properties"]["position"], **(fields_ | op.get("data", {})))
        check(all(fixed["data"][k] == v for k, v in fields_.items()),
              "原记录与当前节点结构不同，请先切回对应修订。", "fixed_input", 409)
        for wire in incoming:
            wire["target"] = fresh
        for wire in outgoing:
            wire["source"] = fresh
        g["nodes"][g["nodes"].index(old)] = fixed
        return
    check(len(incoming) == 1 and len({(e["source"], e["sourceHandle"]) for e in outgoing}) == 1,
          "选区需要一个外部输入和一个对外输出口，同一输出可连接多条线", "boundary")
    inside = [e for e in g["edges"] if e["source"] in chosen and e["target"] in chosen]
    reached = {incoming[0]["target"]}
    for _ in selected:
        reached.update(e["target"] for e in inside if e["source"] in reached)
    tails = {outgoing[0]["source"]}
    for _ in selected:
        tails.update(e["source"] for e in inside if e["target"] in tails)
    check(chosen == reached == tails, "选区内有不属于这段路径的节点", "boundary")
    anchor = next(n for n in selected if n["id"] == incoming[0]["target"])
    ingress = incoming[0]
    add = None
    if op["type"] == "bypass":
        check("id" not in op and not op.get("data"), "旁路不接受新节点参数")
        for e in outgoing:
            e.update(source=ingress["source"], sourceHandle=ingress["sourceHandle"])
        g["edges"].remove(ingress)
    else:
        spec = describe(op["type"])
        check(len(spec["inputs"]) == len(spec["outputs"]) == 1, "请选具有一入一出的替代节点")
        attrs = {f["key"] for f in spec["fields"]}
        inherited = {}
        for n in selected:
            for k, v in n["data"].items():
                if k in attrs:
                    check(k not in inherited or v == inherited[k] or k in op.get("data", {}),
                          f"选区中的 {k} 不一致，请明确指定", "mapping")
                    inherited[k] = v
        inherited.update(op.get("data", {}))
        new_id = op.get("id", _fresh(spec["key"].lower()))
        check(new_id not in chosen, "替换节点请用新 ID")
        add = node(spec["type"], new_id, **anchor["ui_properties"]["position"], **inherited)
        ingress.update(target=new_id, targetHandle=spec["inputs"][0]["key"])
        for e in outgoing:
            e.update(source=new_id, sourceHandle=spec["outputs"][0]["key"])
    g["nodes"] = [add if n is anchor and add else n for n in g["nodes"]
                  if n["id"] not in chosen or (n is anchor and add)]
    g["edges"] = [e for e in g["edges"] if e not in inside]


def _insert(g, op):
    """Split a single data edge. Both connections and layout are one reversible edit."""
    wire = identifier(op["wire"], "连线 ID")
    link = next((e for e in g["edges"] if e["id"] == wire), None)
    check(link, "连线不存在，请先重新读取工作流。", "edge_missing", edge=wire)
    nodes = {n["id"]: n for n in g["nodes"]}
    left, right = nodes[link["source"]], nodes[link["target"]]
    spec = describe(op["type"])
    kind = ports(left, "outputs")[link["sourceHandle"]]
    check(len(spec["inputs"]) == len(spec["outputs"]) == 1 and
          spec["inputs"][0]["kind"] == spec["outputs"][0]["kind"] == kind,
          f"此处仅可插入一个输入和一个输出均为 {kind} 的节点。", "port_type", edge=wire)
    a, b = [n["ui_properties"]["position"] for n in (left, right)]
    x, y = (a["x"] + b["x"]) // 2, (a["y"] + b["y"]) // 2
    if a["x"] < b["x"] and b["x"] - a["x"] < 680:
        # Make a column of room, preserving relative positions on its right.
        column = b["x"]
        shift = 680 - (column - a["x"])
        if max(n["ui_properties"]["position"]["x"] for n in nodes.values()) + shift <= 50_000:
            for n in nodes.values():
                at = n["ui_properties"]["position"]
                if at["x"] >= column:
                    at["x"] += shift
            x = a["x"] + 340
    positions = [(n["ui_properties"]["position"], 348 if n["type"] == PREFIX + "Output" else 248)
                 for n in nodes.values()]
    for i in range(len(nodes) + 1):
        place = next((v for v in (y - i * 268, y + i * 268) if abs(v) <= 50_000 and
                     all(abs(at["x"] - x) >= width or abs(at["y"] - v) >= 260 for at, width in positions)), None)
        if place is not None:
            y = place
            break
    else:
        fail("附近没有空间，请先整理布局。", "layout", edge=wire)
    fresh = op.get("id", _fresh(spec["key"].lower()))
    new_node = node(spec["type"], fresh, x, y, **op.get("data", {}))
    g["nodes"].insert(g["nodes"].index(right), new_node)
    before = edge(_fresh("wire"), link["source"], link["sourceHandle"], fresh, spec["inputs"][0]["key"])
    g["edges"].insert(g["edges"].index(link), before)
    link.update(source=fresh, sourceHandle=spec["outputs"][0]["key"])


OPS = {
    "add": (["type"], ["id", "x", "y", "data"]),
    "set": (["id", "data"], []), "move": (["id", "x", "y"], []),
    "remove": (["ids"], []), "replace": (["ids", "type"], ["id", "data"]),
    "connect": (["source", "sourceHandle", "target", "targetHandle"], ["id"]),
    "insert": (["wire", "type"], ["id", "data"]),
    "disconnect": (["id"], []),
}


def edit(graph, op):
    graph = normalize(graph)
    g = deepcopy(graph)
    check(type(op) is dict and type(op.get("op")) is str and op["op"] in OPS, "未知编辑操作")
    name = op["op"]
    required, optional = OPS[name]
    fields(op, ["op", *required, *optional], required, label="编辑")
    if "id" in op:
        identifier(op["id"])
    check(type(op.get("data", {})) is dict and not set(op.get("data", {})) & {"id", "key", "x", "y"},
          "节点参数无效")
    if name == "add":
        spec = describe(op["type"])
        i = len(g["nodes"])
        g["nodes"].append(node(spec["key"], op.get("id", _fresh(spec["key"].lower())),
                               op.get("x", i % 5 * 340), op.get("y", i // 5 * 280), **op.get("data", {})))
    elif name in ("set", "move"):
        n = _pick(g, [op["id"]])[0]
        if name == "set":
            n["data"].update(op["data"])
        else:
            n["ui_properties"]["position"] = dict(x=op["x"], y=op["y"])
    elif name == "remove":
        ids = {n["id"] for n in _pick(g, op["ids"])}
        g["nodes"] = [n for n in g["nodes"] if n["id"] not in ids]
        g["edges"] = [e for e in g["edges"] if e["source"] not in ids and e["target"] not in ids]
    elif name == "connect":
        target_node = next((n for n in g["nodes"] if n["id"] == op["target"]), None)
        if target_node and target_node["type"] == PREFIX + "Generate":
            if op["targetHandle"] == "ratio":
                target_node["data"]["aspect_ratio"] = "upstream"
            elif op["targetHandle"] == "refs":
                target_node["data"]["refMode"] = "port"
        source_node = next((n for n in g["nodes"] if n["id"] == op["source"]), None)
        if (source_node and source_node["type"] == PREFIX + "LLM"
                and target_node and target_node["type"] == PREFIX + "Generate"
                and op["targetHandle"] == "ratio"):
            source_node["data"]["readDownstream"] = True
        g["edges"].append(edge(op.get("id", _fresh("wire")), op["source"], op["sourceHandle"],
                               op["target"], op["targetHandle"]))
    elif name == "disconnect":
        g["edges"] = [e for e in g["edges"] if e["id"] != op["id"]]
        check(len(g["edges"]) != len(graph["edges"]), "线不存在", "edge_missing")
    elif name == "replace":
        _replace(g, op)
    elif name == "insert":
        _insert(g, op)
    result = normalize(g)
    return {"graph": result, "change": difference(graph, result)}


def template(key):
    check(key in NAMES, "未找到工作流模板")
    if key == "blank":
        return {"nodes": [], "edges": []}
    if key == "scene-local":
        ns = [
            node("SceneInput", "scene_in", 0, 80, defaultWorld="demo"),
            node("IdentityResolve", "identity", 340, 80),
            node("AssetRetrieve", "retrieve", 680, 80),
            node("AssetCompose", "compose", 1020, 80),
            node("ScenePreview", "preview", 1360, 80),
            node("Output", "out", 1700, 80),
        ]
        wires = [
            ("scene_in", "scene", "identity", "scene"),
            ("identity", "scene", "retrieve", "scene"),
            ("retrieve", "scene", "compose", "scene"),
            ("retrieve", "refs", "compose", "refs"),
            ("compose", "text", "preview", "text"),
            ("compose", "refs", "preview", "refs"),
            ("preview", "image", "out", "image"),
        ]
    elif key == "scene-edit":
        ns = [
            node("SceneInput", "scene_in", 0, 80, defaultWorld="demo"),
            node("IdentityResolve", "identity", 340, 80),
            node("AssetRetrieve", "retrieve", 680, 80),
            node("AssetCompose", "compose", 1020, 80),
            node("LLM", "rewrite", 1360, 0),
            node("Generate", "paint", 1700, 80, refMode="port", requireRefs=True),
            node("Output", "out", 2040, 80),
        ]
        wires = [
            ("scene_in", "scene", "identity", "scene"),
            ("identity", "scene", "retrieve", "scene"),
            ("retrieve", "scene", "compose", "scene"),
            ("retrieve", "refs", "compose", "refs"),
            ("compose", "text", "rewrite", "text"),
            ("rewrite", "text", "paint", "text"),
            ("compose", "refs", "paint", "refs"),
            ("paint", "image", "out", "image"),
        ]
    elif key == "layout":
        ns = [node("Request", "start", 0, 0),
              node("LLM", "rewrite", 340, 0, field="layout", readDownstream=True,
                   instruction="为这幅画拟定绘图提示词，选择合适的构图比例。"),
              node("Generate", "paint", 700, 0, aspect_ratio="upstream", image_size="1K"),
              node("Output", "out", 1040, 0)]
        wires = [("start", "text", "rewrite", "text"), ("rewrite", "text", "paint", "text"),
                 ("rewrite", "f_ratio", "paint", "ratio"), ("paint", "image", "out", "image")]
    elif key == "branch":
        ns = [node("Request", "start", 0, 140), node("Switch", "split", 340, 140),
              node("Card", "coast", 680, 0, scene="coast"), node("Card", "sky", 680, 280, scene="sky"),
              node("Merge", "join", 1020, 140), node("Output", "out", 1360, 140)]
        wires = [("start", "text", "split", "text"), ("split", "hit", "coast", "text"),
                 ("split", "miss", "sky", "text"), ("coast", "image", "join", "hit"),
                 ("sky", "image", "join", "miss"), ("join", "image", "out", "image")]
    else:
        middle = {"sample": [("Card", "paint"), ("Frame", "frame")],
                  "model": [("Generate", "paint")],
                  "rewrite": [("LLM", "rewrite"), ("Generate", "paint")],
                  "reference": [("Materials", "refs"), ("Generate", "paint")],
                  "direct": [("Card", "paint")],
                  "jury": [("References", "refs"), ("Template", "shot"), ("Paint", "paint"),
                           ("Judge", "judge"), ("Select", "select")]}[key]
        chain = [("Request", "start"), *middle, ("Output", "out")]
        ns = [node(kind, id, 340 * i, 0) for i, (kind, id) in enumerate(chain)]
        wires = [(a["id"], next(iter(ports(a, "outputs"))), b["id"], next(iter(ports(b, "inputs"))))
                 for a, b in zip(ns, ns[1:])]
    return normalize({"nodes": ns, "edges": [edge("e" + str(i + 1), *wire) for i, wire in enumerate(wires)]},
                     complete=True)
