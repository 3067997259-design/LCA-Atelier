"""Validation and authoring of the single NodeTool graph document. No runtime scheduling."""
from __future__ import annotations

from copy import deepcopy
from graphlib import CycleError, TopologicalSorter
import secrets

from . import acg_layout, capabilities, contracts, modules, proof_nodes, structure
from .bridge import safe_parameter_text
from .catalog import PREFIX, TYPES, describe, interface
from .common import (CARD_WIDTH, MAX_BRIEF, MAX_SIDE, MAX_PROMPT, Fault, check, digest, encode, fail,
                     fields, identifier, text_value)

MAX_NODES = 64
MAX_EDGES = 128
MAX_DRAWS = 16
NAMES = ("sample", "blank", "jury", "direct", "branch", "model", "rewrite", "reference", "layout",
         "scene-local", "scene-edit", "scene-relay-jury", "scene-adaptive-studio", "scene-reviewed-studio")
NAMES += (*proof_nodes.TEMPLATES, "shot-model-guide")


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
            if key in ("preset", "skill", "model", "model2", "model3", "rejudgeModel", "styleSlot", "moduleId") and v:
                identifier(v, caption)
            if key == "temperature" and v:
                try:
                    tv = float(v)
                    check(0.0 <= tv <= 2.0, "采样温度须在 0.0 至 2.0 之间")
                except ValueError:
                    fail("采样温度须为 0.0 至 2.0 之间的数值")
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
            if key == "template":
                cleaned_tpl = v.replace("{{", "").replace("}}", "")
                for slot_i in range(1, 5):
                    cleaned_tpl = cleaned_tpl.replace(f"{{in{slot_i}}}", "")
                check(not (set(cleaned_tpl) & {"{", "}"}),
                      "多路模板仅允许 {in1}..{in4} 占位符（JSON 字面量花括号请写为 {{ 和 }}）")
            if key == "interfaceJson" and v:
                modules.parse_interface_spec(v)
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
    """Prove mutual exclusion from typed edges. Supports 1..4 Switch/SceneRoute + Merge pairs.

    Passive semantic metadata streams (`refs`, `scene`) from the unconditional trunk may
    safely feed into branched consumers without breaking branch isolation.
    """
    switch_types = {PREFIX + "Switch", PREFIX + "SceneRoute"}
    switches = [k for k, n in nodes.items() if n["type"] in switch_types]
    merges = [k for k, n in nodes.items() if n["type"] == PREFIX + "Merge"]
    if not switches and not merges:
        return
    check(
        1 <= len(switches) == len(merges) <= 4,
        "每个条件分流（Switch / SceneRoute）都需要配对一个分支汇合（Merge），最多 4 对",
        "branch_shape",
    )
    sw_index = {sw: idx for idx, sw in enumerate(switches)}
    all_mask = (1 << (2 * len(switches))) - 1
    # In unconditional state, every switch i has both bits (0b11 << 2*i) active -> all_mask
    guards: dict[tuple[str, str], int] = {}
    used_switch_pairs: set[int] = set()

    for k in order:
        n = nodes[k]
        in_ports = ports(n, "inputs")
        masks = {slot: guards[links[k, slot]] for slot in in_ports}
        if k in merges:
            h_mask, m_mask = masks["hit"], masks["miss"]
            matched_idx = None
            for idx in range(len(switches)):
                shift = 2 * idx
                hit_bit = 1 << shift
                miss_bit = 2 << shift
                pair_bits = 3 << shift
                if ((h_mask & pair_bits) == hit_bit and (m_mask & pair_bits) == miss_bit
                        and (h_mask & ~pair_bits) == (m_mask & ~pair_bits)):
                    matched_idx = idx
                    value = (h_mask & ~pair_bits) | pair_bits
                    break
            check(matched_idx is not None and matched_idx not in used_switch_pairs,
                  f"节点 {k} 需要分别接入同一分流节点的命中与其他分支", "branch_shape", node=k)
            used_switch_pairs.add(matched_idx)
        else:
            # Passive `refs` and `scene` ports from unconditional trunk (`all_mask`) may feed a branched consumer
            active_masks = [
                m for slot, m in masks.items()
                if not (in_ports[slot] in ("refs", "scene") and m == all_mask)
            ]
            if not active_masks and masks:
                active_masks = list(masks.values())
            inputs = set(active_masks)
            check(len(inputs) <= 1,
                  (f"节点 {k} 混用了分支内外的输入，请从同一分流端口接入，或先汇合再组合"
                   if all_mask in inputs else f"节点 {k} 同时依赖互斥分支，请先汇合"),
                  "branch_shape", node=k)
            value = next(iter(inputs), all_mask)
        if k in sw_index:
            idx = sw_index[k]
            shift = 2 * idx
            pair_bits = 3 << shift
            check((value & pair_bits) == pair_bits, f"分流节点 {k} 不能嵌套在自身分支内", "branch_shape", node=k)
            for slot in ports(n, "outputs"):
                arm_bit = (1 if slot == "hit" else 2) << shift
                guards[k, slot] = (value & ~pair_bits) | arm_bit
        else:
            for slot in ports(n, "outputs"):
                guards[k, slot] = value


def _capacity(nodes, links, order, providers=None):
    """Static bounds only. Account for both arms even when the probe selects one.

    Track both axes. A pair keeps both sizes so a fixed Pick doesn't
    inherit the larger one. Check effective provider sizes again at binding.
    """
    widths, extra = {}, {}
    card_sources = set()
    for key in reversed(order):
        kind = TYPES[nodes[key]["type"]]["key"]
        if kind in ("Card", "Paint", "Agent") or (key in card_sources and kind in ("Template", "References", "Switch", "SceneRoute")):
            if (key, "text") in links:
                card_sources.add(links[key, "text"][0])
    for key in order:
        n = nodes[key]
        kind, params = TYPES[n["type"]]["key"], n["data"]
        sources = {slot: links[key, slot][0] for slot in ports(n, "inputs")}
        if "text" in sources:
            extra[key] = extra[sources["text"]]
        elif kind == "PromptFormat":
            extra[key] = sum(extra.get(sources.get(f"in{i}", ""), 0) for i in range(1, int(params.get("slotCount", 2)) + 1))
        else:
            extra[key] = 0
        if kind in ("Template", "Agent", "LLM"):
            extra[key] += len(params["pattern"]) - len("{text}")
        elif kind == "PromptFormat":
            extra[key] += len(params["template"])
        limit = MAX_BRIEF if kind in ("Card", "Paint", "Agent") or (
            key in card_sources and kind == "Template") else MAX_PROMPT
        check(extra[key] < limit,
                  f"节点 {key} 的累计固定文字已达 {extra[key]} 字，转写上限 {limit} 字，请缩短模板。",
                  "text_capacity", node=key)
        if kind in ("LLM", "FixedText"):
            extra[key] = 0
        if kind in ("Request", "SceneInput", "IdentityResolve", "AssetRetrieve", "AssetCompose",
                    "RefsSelect", "References", "Switch", "SceneRoute", "Template", "PromptFormat",
                    "Detail", "LLM", "FixedText", "Materials", "ShotBrief", "ShotDirector"):
            continue
        if kind == "Module":
            widths[key] = ((1024, 1024),)
            continue
        if kind in ("ShotPaint", "ShotGuide"):
            width = ((1200, 800),)
        elif kind in ("Card", "Paint", "Agent", "ScenePreview"):
            width = ((CARD_WIDTH, 768),) * params.get("count", 1)
        elif kind in ("Generate", "BoundedRepair"):
            spec = (providers or {}).get(key)
            size = spec["size"] if spec else params.get("size", "")
            bound = MAX_SIDE if spec else 1024
            if spec and spec.get("protocol") == capabilities.GOOGLE:
                from .gemini import bounds
                width = (bounds(spec),)
            else:
                width = (tuple(map(int, size.split("x"))) if size and size not in ("auto", "omit") else (bound, bound),)
        elif kind == "ImageCrop":
            up = int(params.get("upscaleTo", 0) or 0)
            if up > 0:
                width = ((up, up),)
            else:
                src_w, src_h = widths[sources["image"]][0]
                width = ((max(1, src_w * params["wPct"] // 100), max(1, src_h * params["hPct"] // 100)),)
        elif kind == "ImagePadResize":
            mode = params["mode"]
            if mode == "contain_pad":
                width = ((params["targetWidth"], params["targetHeight"]),)
            elif mode == "resize_max":
                m_side = params["targetWidth"]
                width = ((m_side, m_side),)
            else:
                src_w, src_h = widths[sources["image"]][0]
                width = ((((src_w + 63) // 64) * 64, ((src_h + 63) // 64) * 64),)
        elif kind == "ImageGrid":
            c = int(params.get("count", 2)) if params.get("sourceMode") != "refs" else 4
            cell = int(params.get("cellMaxSide", 1024))
            gap = int(params.get("gapPx", 16))
            cols = 2 if c >= 2 else 1
            rows = (c + 1) // 2
            width = ((cols * cell + (cols + 1) * gap, rows * cell + (rows + 1) * gap),)
        elif kind == "ImageComposite":
            width = widths[sources["base"]]
        elif kind == "Pair":
            slots = ("first", "second", "third", "fourth")[:int(params.get("count", 2))]
            width = tuple(widths[sources[slot]][0] for slot in slots)
            if params["reverse"] and len(width) > 1:
                width = width[::-1]
        elif kind == "Pick":
            width = (widths[sources["batch"]][params["index"]-1],)
        elif kind in ("Judge", "BlindAnonymize", "VisionJudge"):
            width = widths[sources["batch"]]
        else:
            img_sources = [src for slot, src in sources.items() if src in widths]
            pad = 2 * params["width"] if kind == "Frame" else 0
            width = (tuple(max(pair[i] for src in img_sources for pair in widths[src]) + pad
                           for i in (0, 1)),) if img_sources else ((1024, 1024),)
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
                origin = source
                seen_batch = {origin}
                while nodes[origin]["type"] == PREFIX + "BlindAnonymize":
                    check((origin, "batch") in links, f"节点 {origin} 的 batch 端口还没接线", "unbound", node=origin)
                    origin, _ = links[origin, "batch"]
                    if origin in seen_batch:
                        break
                    seen_batch.add(origin)
                batch = nodes[origin]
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
        from .review_guard import validate_weights
        validate_weights(nodes, links)
        if nodes[ends["Output"]]["data"].get("reviewed"):
            from .review_guard import validate_paths
            validate_paths(nodes, links, ends["Output"])
        _capacity(nodes, links, order, providers)
        check(draw_limit(nodes.values()) <= MAX_DRAWS, f"单次最多绘制 {MAX_DRAWS} 张，请减少绘制节点或候选数",
              "limits")
    result = dict(nodes=list(nodes.values()), edges=list(edges.values()))
    check(len(encode(result).encode()) <= 384 * 1024, "工作流超过 384 KiB，请减少固定文字。", "limits")
    return result


def draw_limit(nodes):
    single_draw = {PREFIX + k for k in ("Card", "Generate", "ScenePreview", "ShotPaint", "ShotFinish", "ShotGuided")}
    total = 0
    for n in nodes:
        if n["type"] in single_draw:
            total += 1
        elif n["type"] == PREFIX + "BoundedRepair":
            total += 1 if n["data"].get("enableRepair", True) else 0
        elif n["type"] in (PREFIX + "Paint", PREFIX + "Agent"):
            total += int(n["data"].get("count", 0))
    return total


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


def has_external_branch(ns):
    """Also works on an incomplete draft without a request or delivery yet."""
    return any(
        n["type"] in (PREFIX + "Generate", PREFIX + "LLM")
        or (n["type"] == PREFIX + "VisionJudge" and n["data"].get("judgeMode") == "model")
        or (n["type"] == PREFIX + "BoundedRepair" and n["data"].get("enableRepair", True))
        for n in ns
    )


WORKBENCH_COMPARISON = frozenset({
    "Request", "ShotBrief", "ShotPaint", "ShotDirector", "ShotFinish", "ShotGuide", "ShotGuided",
    "VisionJudge", "VisionAggregate", "BoundedRepair", "FallbackImage", "BlindAnonymize",
    "Pair", "Output", "Tone", "Frame", "Template", "Pick", "Switch", "Merge",
})


def accepts_workbench_model(kinds, nodes):
    return kinds <= {"Request", "Template", "Generate", "Output", "ShotGuide"} and sum(
        n["type"] == PREFIX + "Generate" for n in nodes) == 1


def scene_traits(nodes):
    """Offer plausible drafts to the author. Admission still validates the full locked graph."""
    kinds = {n["type"][len(PREFIX):] for n in nodes}
    external = has_external_branch(nodes)
    common = {"Request", "Output"} <= kinds and not kinds & {"SceneInput", "References", "Agent"}
    return {
        "guide": "ShotGuide" in kinds,
        "external": external,
        "scenario": any(n["type"] == PREFIX + "VisionJudge" and
                        n["data"].get("localProfile") == "scenario" for n in nodes),
        "compatible": common and (not external or accepts_workbench_model(kinds, nodes)),
        "comparable": common and not external and "ShotBrief" in kinds and kinds <= WORKBENCH_COMPARISON,
    }


def describe_graph(g):
    ns = g["nodes"]
    entry = next(n for n in ns if n["type"] in (PREFIX + "Request", PREFIX + "SceneInput"))
    exit_id = next(n["id"] for n in ns if n["type"] == PREFIX + "Output")
    has_external = has_external_branch(ns)
    return dict(
        hash=digest(g),
        executionHash=digest(execution_graph(g)),
        entry=entry["id"],
        exit=exit_id,
        supportsScene=entry["type"] == PREFIX + "SceneInput",
        hasExternalBranch=has_external,
        reviewed=any(n["type"] == PREFIX + "Output" and n["data"].get("reviewed", False) for n in ns),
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


def _reviewed_studio():
    """Editable, deliberately unbound model template. No historical library or provider IDs."""
    result = template("scene-adaptive-studio")
    by_id = {n["id"]: n for n in result["nodes"]}
    # Both drawing steps receive the author's constraints even if the text-only director omits them.
    # Attachment numbers are assigned to each request by the sender, never by the director.
    by_id["compose"]["data"].update(
        cameraPreset="auto", topologyGuard="auto", projectVisualSpec=True, projectAssetPrompt=True,
    )
    by_id["refine_paint"]["data"]["bypassOnAcgFaceSkip"] = True
    director = by_id["director"]["data"]
    director["instruction"] = acg_layout.DIRECTOR_SYSTEM_COPY
    by_id["refine_brief"]["data"]["template"] = (
        "【原镜头与必要条件，优先于导演建议】\n{in2}\n\n【导演建议，冲突时以原镜头为准】\n{in1}")
    by_id["refine_paint"]["data"]["promptPrefix"] = (
        "精修上游构图底稿。保留符合原镜头的机位透视、人物站位与遮挡，对照人物和面部参考校准"
        "五官、服装与配饰，统一笔触和色彩。")
    for key in ("stage1_refs", "director", "draft_paint"):
        by_id[key]["ui_properties"]["position"]["y"] = -180
    by_id["jury_refs"]["ui_properties"]["position"]["y"] = 450
    by_id["out"]["data"]["reviewed"] = True
    by_id["out"]["ui_properties"]["position"] = {"x": 6600, "y": 0}
    by_id["jury"]["data"].update(
        minimumSeats=3, requireAllSeats=True,
        rubric3="核对场景、人物、物品及动作时点。只把原题明示的层位当作硬条件，不能从遮挡推断缺失。")
    by_id["repair_gate"]["data"].update(
        emitFallbackText=True, rule="weighted", threshold=76, seat1Min=58, seat2Min=60,
        seat3Min=72, seat1Weight=20, seat2Weight=25, seat3Weight=55,
        rejudgeRubric="独立核验镜头动作、人物及物件关系、承重与遮挡。不能由画面确认的必画条件请标为未知。")
    result["edges"] = [e for e in result["edges"] if e["target"] != "out"]
    for e in result["edges"]:
        if e["target"] == "jury" and e["targetHandle"] == "text":
            e["source"] = "compose"  # Director choices are suggestions, not author requirements.
        elif e["target"] == "draft_paint" and e["targetHandle"] == "text":
            e["source"] = "draft_brief"
    result["nodes"].extend([
        node("PromptFormat", "fb_draft_brief", 3870, 400, slotCount=2,
             template="{in1}\n\n【重新构图，全身与环境对照】\n{in2}"),
        node("Generate", "fallback_draft", 4210, 400,
             refMode="port", requireRefs=True, inlineRoleLabels=True,
             promptPrefix="从头建立新的空间布局，保留原镜头、必要动作和人物关系，按缺陷清单修正。"),
        node("PromptFormat", "fb_refine_brief", 4220, 700, slotCount=1,
             template="【锁定原镜头与角色对位】\n{in1}\n保持新底稿的场所、机位、动作和物件状态，仅修正五官、服装细节与笔触。"),
        node("Generate", "fallback_refine", 4560, 400,
             useDraft=True, bypassOnAcgFaceSkip=True, draftOrder="draft-first", refMode="port", requireRefs=True,
             inlineRoleLabels=True, promptPrefix="在已选底稿上局部精修，锁住场景和空间关系。"),
        node("Pair", "fb_candidates", 4900, 400, count=1),
        node("BlindAnonymize", "fb_anonymize", 5240, 400),
        node("VisionJudge", "fb_jury", 5580, 400, judgeMode="model", reviewStage="fallback",
             usePrompt=True, useRefs=True, refsSeats="all", requireAllSeats=True, refMaxSide=1280,
             rubric="独立核验原镜头、承重、角色及服装、人物与物件关系。对看不清的必要项请明确给出未知。"),
        node("VisionAggregate", "fb_verdict", 5920, 400, threshold=76, rejectAllPolicy="any"),
        node("FallbackImage", "fallback_join", 6260, 0),
    ])
    wires = [
        ("repair_gate", "fallbackText", "fb_draft_brief", "in1"),
        ("stage1_refs", "text", "fb_draft_brief", "in2"),
        ("fb_draft_brief", "text", "fallback_draft", "text"),
        ("stage1_refs", "refs", "fallback_draft", "refs"),
        ("stage2_refs", "text", "fb_refine_brief", "in1"),
        ("fb_refine_brief", "text", "fallback_refine", "text"),
        ("fallback_draft", "image", "fallback_refine", "draft"),
        ("stage2_refs", "refs", "fallback_refine", "refs"),
        ("fallback_refine", "image", "fb_candidates", "first"),
        ("fb_candidates", "batch", "fb_anonymize", "batch"),
        ("fb_anonymize", "batch", "fb_jury", "batch"),
        ("compose", "text", "fb_jury", "text"),
        ("jury_refs", "refs", "fb_jury", "refs"),
        ("fb_jury", "ballots", "fb_verdict", "ballots"),
        ("repair_gate", "image", "fallback_join", "primary"),
        ("fb_verdict", "image", "fallback_join", "fallback"),
        ("fallback_join", "image", "out", "image"),
    ]
    result["edges"].extend(edge("fb_link_" + str(i), *wire) for i, wire in enumerate(wires))
    for n in result["nodes"]:
        pos = n["ui_properties"]["position"]
        if pos["x"] >= 1900:
            pos["x"] += 340
    result["nodes"].append(node("PromptFormat", "draft_brief", 1900, -180, slotCount=2,
        template="【原镜头与必要条件，优先于导演建议】\n{in1}\n\n【导演建议，冲突时以原镜头为准】\n{in2}"))
    result["edges"].extend([
        edge("draft_author", "stage1_refs", "text", "draft_brief", "in1"),
        edge("draft_director", "director", "text", "draft_brief", "in2"),
    ])
    return normalize(result)


def template(key):
    check(key in NAMES, "未找到工作流模板")
    if key in proof_nodes.TEMPLATES:
        return proof_nodes.template(key)
    if key == "shot-model-guide":
        return normalize(dict(nodes=[
            node("Request", "start", 0, 20),
            node("ShotGuide", "guide", 370, 310),
            node("Generate", "draw", 740, 20, useDraft=True, draftOrder="draft-first"),
            node("Output", "out", 1110, 20),
        ], edges=[
            edge("text", "start", "text", "draw", "text"),
            edge("compose", "start", "text", "guide", "text"),
            edge("image", "guide", "image", "draw", "draft"),
            edge("delivery", "draw", "image", "out", "image"),
        ]))
    if key == "blank":
        return {"nodes": [], "edges": []}
    if key == "scene-reviewed-studio":
        return _reviewed_studio()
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
            node("LLM", "rewrite", 1360, 0,
                 instruction="将输入场景改写为简洁清晰的插画提示词，严格保留原始视角、观察者不入镜约束、"
                             "参考图序号与人物或场景的对应关系、人物外观与左右朝向约束、站位与动作交接方向以及环境光线。"
                             "不要编造未提及的角色或额外道具，不要要求生成设定页、色卡、拼版或文字标签。直接输出改写后的提示词。"),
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
    elif key == "scene-relay-jury":
        ns = [
            node("SceneInput", "scene_in", 0, 120, defaultWorld="demo"),
            node("IdentityResolve", "identity", 320, 120),
            node("AssetRetrieve", "retrieve", 640, 120,
                 missingActor="stop", missingClose="stop", missingPlace="stop"),
            node("AssetCompose", "compose", 960, 120,
                 order="actor-first", maxRefs=4, projectRefOrder=True, requireImageForEdit=True),
            node("LLM", "director", 1300, 0,
                 instruction=(
                     "你是空间与人体力学导演。在写出最终插画提示词前，严格完成四项物理与视觉消歧，直接输出供下游绘制的清晰提示词：\n"
                     "1. 机位与景别：拒绝死正面全身标本照；倚靠、翻书或交谈优先采用斜向纵深膝上或七分身中景以放大面部占比并展开倾斜纵深，仅在需要交代脚尖受力时使用斜向全身。\n"
                     "2. 遮挡序与支撑力线：显式写明从镜头由近到远的遮挡层次（如镜头在内侧地面时，人物双脚实踩地面且栏杆位于人物后方，绝不悬空于栏杆外侧）；指明承重支点与一条连续斜向力线，禁止上下半身反向硬扭或双腿僵直并拢。\n"
                     "3. 左右朝向换算：结合人物朝向，将角色自身左右的不对称配饰（如丝带、发夹）直接换算为画面左侧、画面右侧或位于头部远侧被遮挡不可见，不在提示词中保留需模型自行换算的解剖学左右。\n"
                     "4. 图号与约束保留：严格保留原始视角、观察者不入镜约束、参考图序号与人物或场景的对应关系，不编造额外角色、设定页文字、色卡或拼版。"
                 )),
            node("Generate", "draft_paint", 1660, 0,
                 refMode="port", requireRefs=True,
                 promptPrefix="【第一阶段：空间大体与自然肌理底稿】优先确立准确的三维空间透视、人物承重骨架姿态、前后遮挡层次与非赛璐珞的自然绘画笔触光影："),
            node("Generate", "refine_paint", 2020, 80,
                 useDraft=True, draftOrder="draft-first", refMode="port", requireRefs=True,
                 promptPrefix="【第二阶段：忠实锁脸与色彩统合精修】严格保持参考图 1（构图底稿）的机位透视、人物骨架重心、遮挡关系与自然笔触肌理，对照后续参考图校准五官脸型、不对称发饰位置与服装细节，消除塑料平涂感并统合全图色彩："),
            node("Pair", "candidates", 2360, 120, count=1),
            node("BlindAnonymize", "anonymize", 2680, 120),
            node("VisionJudge", "jury", 3000, 80,
                 judgeMode="model", usePrompt=True, useRefs=True, refsSeats="seat2_plus", maxSide=1024,
                 rubric=(
                     "作为物理与空间骨架安检席，忽略画风甜美度，严格按题面约束检查火柴人骨架与物理常识："
                     "1. 人物与栏杆、书架、地面的前后遮挡是否合理，有无凭虚御空或穿模；"
                     "2. 重心支点是否站稳，有无拧脖子、橡胶扭腰或畸形腿；"
                     "3. 第一人称观察者是否误入镜、人数是否正确。"
                     "任一硬伤直接给 50 分以下，全部合格按空间自然度给 70-100 分。"
                 ),
                 rubric2=(
                     "作为角色身份与细节主审席，对照题面约束与后附参考图严格核验："
                     "1. 面部五官、发色、瞳色是否还原角色特征而未退化为路人脸；"
                     "2. 服装款式与配色是否准确无串装；"
                     "3. 发夹、丝带等不对称配饰在画面左右或遮挡状态上是否符合题面换算结果；"
                     "4. 画面无拼版字、色卡或明显塑料崩坏。"
                     "任一硬伤给 55 分以下，合格给 70-100 分。"
                 )),
            node("VisionAggregate", "verdict", 3340, 120, rule="floor", threshold=70, tiePolicy="reject"),
            node("Output", "out", 3680, 120),
        ]
        wires = [
            ("scene_in", "scene", "identity", "scene"),
            ("identity", "scene", "retrieve", "scene"),
            ("retrieve", "scene", "compose", "scene"),
            ("retrieve", "refs", "compose", "refs"),
            ("compose", "text", "director", "text"),
            ("director", "text", "draft_paint", "text"),
            ("compose", "refs", "draft_paint", "refs"),
            ("director", "text", "refine_paint", "text"),
            ("draft_paint", "image", "refine_paint", "draft"),
            ("compose", "refs", "refine_paint", "refs"),
            ("refine_paint", "image", "candidates", "first"),
            ("candidates", "batch", "anonymize", "batch"),
            ("anonymize", "batch", "jury", "batch"),
            ("director", "text", "jury", "text"),
            ("compose", "refs", "jury", "refs"),
            ("jury", "ballots", "verdict", "ballots"),
            ("verdict", "image", "out", "image"),
        ]
    elif key == "scene-adaptive-studio":
        ns = [
            node("SceneInput", "scene_in", 0, 140, defaultWorld="demo"),
            node("IdentityResolve", "identity", 300, 140, matchObjectsInText=True),
            node("AssetRetrieve", "retrieve", 600, 140,
                 characterSlots="adaptive", maxExtraPerActor=2,
                 missingActor="stop", missingClose="fallback_wide", missingPlace="omit"),
            node("AssetCompose", "compose", 900, 140,
                 order="actor-first", maxRefs=10, projectRefOrder=True, requireImageForEdit=True),
            node("RefsSelect", "stage1_refs", 1220, -40,
                 useText=True, includePurposes="actor,body,wide,close,medium,object", maxRefs=4, order="actor-first"),
            node("RefsSelect", "stage2_refs", 1220, 160,
                 useText=True, includePurposes="face,expression,detail,actor,body,close,wide", maxRefs=7, order="face-first"),
            node("RefsSelect", "jury_refs", 1220, 360,
                 useText=False, includePurposes="actor,body,face,detail,wide,close", maxRefs=5, order="actor-first"),
            node("LLM", "director", 1560, -40,
                 instruction=(
                     "你是空间、人体力学与表演自然度导演。结合题面和第一阶段全身/场景参考图序号，完成五项消歧并直接输出插画提示词：\n"
                     "1. 机位与景别：拒绝死正面标本立正照；优先斜向纵深七分身或膝上中景，仅在交代脚尖受力或全身倚靠时用斜向全身。\n"
                     "2. 遮挡序与支撑力线：写明由近到远的遮挡层次、现实建筑比例尺与承重支点，严禁凭虚御空、反向硬扭腰或双腿僵直。\n"
                     "3. 情境情绪与动作松弛度匹配：肢体张力必须贴合故事氛围与人物关系——日常轻松场景采用非对称、松弛随意的自然生活化小动作（拒绝双手对称端平递接的仪式感『端着』摆拍），紧张/拘谨/突发情境才展现相应的肩背紧绷或克制姿态。\n"
                     "4. 左右配饰与骨相气质：将发夹、丝带等直接换算为画面左右或远侧遮挡；用纯美术几何语言锁定年龄骨相与三维体块厚度。\n"
                     "5. 保持观察者不入镜约束与参考图序号，严禁要求设定页文字、色卡或拼版。"
                 )),
            node("Generate", "draft_paint", 1900, -60,
                 refMode="port", requireRefs=True, inlineRoleLabels=True,
                 promptPrefix="【第一阶段：空间大体与承重姿态底稿】优先确立三维透视、人物承重骨架与前后遮挡层次："),
            node("PromptFormat", "refine_brief", 1900, 160,
                 slotCount=2,
                 template="【导演空间与姿态布局】\n{in1}\n\n【本阶段锁脸与换装参考对位】\n{in2}"),
            node("Generate", "refine_paint", 2240, 120,
                 useDraft=True, draftOrder="draft-first", refMode="port", requireRefs=True, inlineRoleLabels=True,
                 promptPrefix="【第二阶段：多角度锁脸、换装与笔触统合】严格保持参考图 1（底稿）的机位透视与骨架站位，对照后续角度匹配的脸部、表情、配饰与服装参考图精修五官与质感，消除塑料赛璐珞平涂感："),
            node("Pair", "candidates", 2580, 140, count=1),
            node("BlindAnonymize", "anonymize", 2880, 140),
            node("VisionJudge", "jury", 3180, 140,
                 judgeMode="model", usePrompt=True, useRefs=True, refsSeats="seat2_plus",
                 maxSide=1024, refMaxSide=1280, requireAllSeats=True,
                 rubric=(
                     "作为物理空间与动作表演自然度安检席，严格检查："
                     "1. 人物与栏杆、书架、地面前后遮挡与建筑比例是否合理，有无悬空、穿模或多余肢体；"
                     "2. 重心支点是否站稳，有无畸形腿或生硬扭腰；"
                     "3. 动作张力是否贴合故事环境与人物情绪（日常熟络/轻松环境下肢体应松弛自然、有非对称生活感，若出现僵硬对称仪式化『端着』摆拍须扣分并指出如何放松手肩；紧张/拘谨情境则应体现合理紧绷感）；"
                     "4. 第一人称观察者是否误入镜。"
                     "硬伤给 50 分以下，生硬端着摆拍扣至 65-72 分并在 reasons 指明具体部位，自然合格给 78-100 分。"
                 ),
                 rubric2=(
                     "作为角色身份、换装与配饰主审席，对照参考图核验："
                     "1. 五官脸型、发色、瞳色是否还原角色；"
                     "2. 服装款式是否与本单季节/造型一致无串装；"
                     "3. 发夹与丝带朝向是否正确，无设定表文字残留。"
                     "硬伤给 55 分以下并在 reasons 指明具体偏差，合格给 75-100 分。"
                 )),
            node("BoundedRepair", "repair_gate", 3520, 140,
                 rule="floor", threshold=72, rejectAllPolicy="any",
                 seat1Min=65, seat2Min=70, requireAllSeats=True,
                 enableRepair=True, useRefs=True),
            node("Output", "out", 3860, 140),
        ]
        wires = [
            ("scene_in", "scene", "identity", "scene"),
            ("identity", "scene", "retrieve", "scene"),
            ("retrieve", "scene", "compose", "scene"),
            ("retrieve", "refs", "compose", "refs"),
            ("compose", "refs", "stage1_refs", "refs"),
            ("compose", "text", "stage1_refs", "text"),
            ("compose", "refs", "stage2_refs", "refs"),
            ("compose", "text", "stage2_refs", "text"),
            ("compose", "refs", "jury_refs", "refs"),
            ("stage1_refs", "text", "director", "text"),
            ("director", "text", "draft_paint", "text"),
            ("stage1_refs", "refs", "draft_paint", "refs"),
            ("director", "text", "refine_brief", "in1"),
            ("stage2_refs", "text", "refine_brief", "in2"),
            ("refine_brief", "text", "refine_paint", "text"),
            ("draft_paint", "image", "refine_paint", "draft"),
            ("stage2_refs", "refs", "refine_paint", "refs"),
            ("refine_paint", "image", "candidates", "first"),
            ("candidates", "batch", "anonymize", "batch"),
            ("anonymize", "batch", "jury", "batch"),
            ("director", "text", "jury", "text"),
            ("jury_refs", "refs", "jury", "refs"),
            ("jury", "ballots", "repair_gate", "ballots"),
            ("stage2_refs", "text", "repair_gate", "text"),
            ("jury_refs", "refs", "repair_gate", "refs"),
            ("repair_gate", "image", "out", "image"),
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
