"""Declarative, source-lock-free Custom Sub-Graph Modules (`custom_module` & `atelier.local.Module`).

Authors can encapsulate any connected subgraph into a versioned workspace `custom_module`
(`provider_settings` kind='custom_module') with typed input/output port mappings and exposed
parameter knobs, and reuse it across workflows without editing Python source code or touching
`media.code_lock()`.

At bundle compilation (`studio._prepare`), `expand_graph` deterministically flattens `Module`
nodes into underlying managed primitives so static action projection (`outbound.project`),
ledger reservation (`providers.reserve`), material provenance checks, and NodeTool execution
all verify the full inner DAG with zero hidden network calls.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Callable

from .bridge import safe_parameter_text
from .common import Fault, check, digest, encode, fail, fields, identifier, parse, text_value
from .wire_formats import looks_like_key

MAX_MODULE_DEPTH = 3
PORT_KINDS = ("text", "image", "batch", "ballots", "scene", "refs", "enum", "string", "bool", "number")


def _scoped_id(prefix: str, inner: str) -> str:
    candidate = f"{prefix}__{inner}"
    if len(candidate) <= 48:
        return identifier(candidate, "展开节点 ID")
    short = f"{prefix[:16]}__{inner[:16]}_{digest([prefix, inner])[:8]}"
    return identifier(short, "展开节点 ID")


def parse_interface_spec(raw: str) -> dict:
    """Parse cached `interfaceJson` on an `atelier.local.Module` node for pure DB-free port typing."""
    if not raw or not raw.strip():
        return {"inputs": [], "outputs": []}
    obj = parse(text_value(raw, 8192, "模块端口声明", lines=True))
    check(type(obj) is dict, "模块端口声明须为 JSON 对象", "module_interface")
    fields(obj, ["inputs", "outputs"], label="模块端口声明")
    out: dict[str, list[dict]] = {"inputs": [], "outputs": []}
    for side in ("inputs", "outputs"):
        items = obj.get(side, [])
        check(type(items) is list and len(items) <= 16, f"模块 {side} 端口最多 16 个", "module_interface")
        seen = set()
        for entry in items:
            check(type(entry) is dict, "端口项须为对象", "module_interface")
            fields(entry, ["key", "kind", "label"], ["key", "kind"], label="模块端口")
            k = identifier(entry["key"], "模块端口名")
            check(k not in seen, f"模块端口名 {k} 重复", "module_interface")
            seen.add(k)
            kind = entry["kind"]
            check(kind in PORT_KINDS, f"不支持的模块端口类型 {kind}", "module_interface")
            lbl = text_value(entry.get("label", k), 40, "端口标签")
            out[side].append({"key": k, "kind": kind, "label": lbl})
    return out


def interface_json_from_module(mod: dict) -> str:
    return encode({
        "inputs": [{"key": p["port"], "kind": p["kind"], "label": p.get("label", p["port"])}
                   for p in mod.get("inputs", [])],
        "outputs": [{"key": p["port"], "kind": p["kind"], "label": p.get("label", p["port"])}
                    for p in mod.get("outputs", [])],
    })


def validate_module_definition(db, tx, incoming: dict, data: dict) -> None:
    """Validate and canonicalize a `custom_module` record before saving to `provider_settings`."""
    from . import catalog, graph as graph_mod
    from .provider_data import bounded, setting

    source, rev = incoming.get("source"), incoming.get("sourceRev")
    data.pop("source", None)
    data.pop("sourceRev", None)
    if "source" in incoming or "sourceRev" in incoming:
        identifier(source, "模块来源")
        bounded(rev, 1, 2_147_483_646, "源版本")
        raw = tx.execute(
            "SELECT * FROM provider_settings WHERE kind='custom_module' AND id=? AND rev=?",
            (source, rev),
        ).fetchone()
        check(raw is not None, "找不到对应的自定义模块版本。", "module_source", 409)
        from .provider_data import verified
        src = parse(verified(db, "provider_settings", raw)["payload"])
        for k in ("description", "subgraph", "inputs", "outputs", "params"):
            if k not in incoming and k in src:
                data[k] = deepcopy(src[k])
        data.update(source=source, sourceRev=rev)
        if "name" not in incoming:
            data["name"] = src["name"]

    desc = text_value(data.get("description", ""), 512, "模块说明", empty=True, lines=True).strip()
    check(safe_parameter_text(desc) and not looks_like_key(desc), "模块说明包含不支持的路径或凭据特征", "unsafe_field")
    data["description"] = desc

    sub = data.get("subgraph")
    check(type(sub) is dict, "自定义模块必须包含 subgraph 子图定义", "module_invalid")
    norm_sub = graph_mod.normalize(sub, complete=False)
    check(1 <= len(norm_sub["nodes"]) <= 32, "自定义模块内部需包含 1–32 个节点", "module_invalid")
    by_id = {n["id"]: n for n in norm_sub["nodes"]}
    for nid, n in by_id.items():
        check(
            n["type"] not in (catalog.PREFIX + "Request", catalog.PREFIX + "SceneInput", catalog.PREFIX + "Output"),
            f"模块内部节点 {nid} 不能包含顶层入口或最终交付节点",
            "module_boundary",
        )
        if n["type"] == catalog.PREFIX + "Module":
            child_id = n["data"].get("moduleId", "")
            check(child_id and child_id != data["id"], "自定义模块不能自引用递归", "module_cycle")
            setting(db, tx, "custom_module", child_id)

    internal_in_edges = {(e["target"], e["targetHandle"]): (e["source"], e["sourceHandle"])
                         for e in norm_sub["edges"]}

    # Validate module inputs
    raw_inputs = data.get("inputs", [])
    check(type(raw_inputs) is list and len(raw_inputs) <= 16, "模块输入端口最多 16 个", "module_interface")
    clean_inputs = []
    seen_in_ports: set[str] = set()
    mapped_targets: set[tuple[str, str]] = set()
    for item in raw_inputs:
        check(type(item) is dict, "模块输入定义须为对象", "module_interface")
        fields(item, ["port", "kind", "label", "targets"], ["port", "kind", "targets"], label="模块输入")
        p_name = identifier(item["port"], "模块输入端口名")
        check(p_name not in seen_in_ports, f"重复的模块输入端口 {p_name}", "module_interface")
        seen_in_ports.add(p_name)
        p_kind = item["kind"]
        check(p_kind in PORT_KINDS, f"不支持的端口类型 {p_kind}", "module_interface")
        p_label = text_value(item.get("label", p_name), 40, "输入端口标签")
        targets = item["targets"]
        check(type(targets) is list and 1 <= len(targets) <= 16, f"输入端口 {p_name} 至少需映射 1 个内部节点端口", "module_interface")
        clean_targets = []
        for t in targets:
            check(type(t) is list and len(t) == 2, "输入映射目标须为 [nodeId, portKey]", "module_interface")
            tnid, tport = identifier(t[0], "内部节点 ID"), identifier(t[1], "内部端口名")
            check(tnid in by_id, f"输入端口映射的内部节点 {tnid} 不存在", "module_interface")
            in_ports = graph_mod.ports(by_id[tnid], "inputs")
            check(tport in in_ports, f"内部节点 {tnid} 没有输入端口 {tport}", "module_interface")
            check(in_ports[tport] == p_kind, f"模块输入 {p_name} ({p_kind}) 与 {tnid}.{tport} ({in_ports[tport]}) 类型不符", "port_type")
            check((tnid, tport) not in internal_in_edges, f"内部端口 {tnid}.{tport} 已连接内部连线，不能同时作为模块外部输入", "port_busy")
            check((tnid, tport) not in mapped_targets, f"内部端口 {tnid}.{tport} 已被其他模块输入映射", "port_busy")
            mapped_targets.add((tnid, tport))
            clean_targets.append([tnid, tport])
        clean_inputs.append({"port": p_name, "kind": p_kind, "label": p_label, "targets": clean_targets})

    # Verify all required internal input ports are either wired internally or exposed as module inputs
    for nid, n in by_id.items():
        for pkey in graph_mod.ports(n, "inputs"):
            check(
                (nid, pkey) in internal_in_edges or (nid, pkey) in mapped_targets,
                f"模块内部节点 {nid} 的输入端口 {pkey} 既未接内部连线，也未暴露为模块输入口",
                "unbound",
            )

    # Validate module outputs
    raw_outputs = data.get("outputs", [])
    check(type(raw_outputs) is list and 1 <= len(raw_outputs) <= 16, "模块需声明 1–16 个输出端口", "module_interface")
    clean_outputs = []
    seen_out_ports: set[str] = set()
    for item in raw_outputs:
        check(type(item) is dict, "模块输出定义须为对象", "module_interface")
        fields(item, ["port", "kind", "label", "source"], ["port", "kind", "source"], label="模块输出")
        p_name = identifier(item["port"], "模块输出端口名")
        check(p_name not in seen_out_ports, f"重复的模块输出端口 {p_name}", "module_interface")
        seen_out_ports.add(p_name)
        p_kind = item["kind"]
        check(p_kind in PORT_KINDS, f"不支持的端口类型 {p_kind}", "module_interface")
        p_label = text_value(item.get("label", p_name), 40, "输出端口标签")
        src = item["source"]
        check(type(src) is list and len(src) == 2, "输出映射来源须为 [nodeId, portKey]", "module_interface")
        snid, sport = identifier(src[0], "内部节点 ID"), identifier(src[1], "内部输出端口名")
        check(snid in by_id, f"输出映射的内部节点 {snid} 不存在", "module_interface")
        out_ports = graph_mod.ports(by_id[snid], "outputs")
        check(sport in out_ports, f"内部节点 {snid} 没有输出端口 {sport}", "module_interface")
        check(out_ports[sport] == p_kind, f"模块输出 {p_name} ({p_kind}) 与 {snid}.{sport} ({out_ports[sport]}) 类型不符", "port_type")
        clean_outputs.append({"port": p_name, "kind": p_kind, "label": p_label, "source": [snid, sport]})

    # Validate exposed parameter knobs
    raw_params = data.get("params", [])
    check(type(raw_params) is list and len(raw_params) <= 24, "模块暴露参数最多 24 项", "module_params")
    clean_params = []
    seen_param_keys: set[str] = set()
    for item in raw_params:
        check(type(item) is dict, "暴露参数定义须为对象", "module_params")
        fields(item, ["key", "label", "target", "default"], ["key", "target"], label="模块参数")
        pkey = identifier(item["key"], "模块参数名")
        check(pkey not in seen_param_keys, f"重复的模块参数名 {pkey}", "module_params")
        seen_param_keys.add(pkey)
        tgt = item["target"]
        check(type(tgt) is list and len(tgt) == 2, "参数映射目标须为 [nodeId, fieldKey]", "module_params")
        tnid, tfield = identifier(tgt[0], "内部节点 ID"), identifier(tgt[1], "内部字段名")
        check(tnid in by_id, f"参数映射的内部节点 {tnid} 不存在", "module_params")
        node_spec = catalog.TYPES[by_id[tnid]["type"]]
        field_spec = next((f for f in node_spec["fields"] if f["key"] == tfield), None)
        check(field_spec is not None, f"内部节点 {tnid} 没有参数字段 {tfield}", "module_params")
        # Reject exposing dynamic port-changing toggles so module outer ports remain stable!
        check(
            tfield not in ("useDraft", "useMask", "refMode", "aspect_ratio", "count", "slotCount",
                           "usePrompt", "useRefs", "useImage", "field", "structure", "valueType",
                           "moduleId", "interfaceJson"),
            f"参数 {tnid}.{tfield} 会改变内部端口拓扑，不能作为动态覆盖参数暴露",
            "module_params",
        )
        default_val = item.get("default", by_id[tnid]["data"][tfield])
        # Trial-validate default_val against node_spec
        graph_mod._data(node_spec, {**by_id[tnid]["data"], tfield: default_val})
        plabel = text_value(item.get("label", field_spec["label"]), 40, "参数标签")
        clean_params.append({
            "key": pkey,
            "label": plabel,
            "kind": field_spec["kind"],
            "default": default_val,
            "target": [tnid, tfield],
        })

    data["subgraph"] = norm_sub
    data["inputs"] = clean_inputs
    data["outputs"] = clean_outputs
    data["params"] = clean_params
    raw_str = encode({"subgraph": norm_sub, "inputs": clean_inputs, "outputs": clean_outputs, "params": clean_params})
    check(not looks_like_key(raw_str), "模块定义不能包含任何 API 密钥信息", "unsafe_field")
    data["sha256"] = digest([norm_sub, clean_inputs, clean_outputs, clean_params])


def expand_graph(
    doc_graph: dict,
    lookup_module: Callable[[str, int], dict],
    *,
    _depth: int = 0,
    _stack: tuple[str, ...] = (),
) -> tuple[dict, dict[str, dict]]:
    """Deterministically expand all `atelier.local.Module` nodes into flat primitives.

    Returns (expanded_graph, locked_modules_manifest).
    If doc_graph has no Module nodes, returns (doc_graph, {}) untouched.
    """
    from . import catalog, graph as graph_mod

    mod_type = catalog.PREFIX + "Module"
    if not any(n.get("type") == mod_type for n in doc_graph.get("nodes", [])):
        return doc_graph, {}

    check(_depth < MAX_MODULE_DEPTH, f"自定义模块嵌套层级不能超过 {MAX_MODULE_DEPTH} 层", "module_depth", 409)
    norm = graph_mod.normalize(doc_graph, complete=False)

    new_nodes: list[dict] = []
    mod_defs: dict[str, dict] = {}
    locked_manifest: dict[str, dict] = {}

    for n in norm["nodes"]:
        if n["type"] != mod_type:
            new_nodes.append(deepcopy(n))
            continue
        nid = n["id"]
        mid = identifier(n["data"].get("moduleId", ""), "模块 ID")
        check(mid not in _stack, f"检测到自定义模块循环引用：{' → '.join((*_stack, mid))}", "module_cycle", 409)
        wanted_rev = int(n["data"].get("moduleRev", 0) or 0)
        mod = lookup_module(mid, wanted_rev)
        check(mod is not None and mod.get("enabled", True), f"自定义模块 {mid} 不存在或已停用", "module_disabled", 409)

        # Verify node's cached interface matches resolved module interface
        expected_iface = parse_interface_spec(interface_json_from_module(mod))
        actual_iface = parse_interface_spec(n["data"].get("interfaceJson", ""))
        check(
            actual_iface == expected_iface,
            f"节点 {nid} 的模块端口声明与模块 {mid}@r{mod['rev']} 不一致，请同步更新模块端口。",
            "module_interface_changed",
            409,
            node=nid,
        )

        # Apply overridesJson onto inner subgraph copy
        inner_sub = deepcopy(mod["subgraph"])
        raw_ov = (n["data"].get("overridesJson") or "").strip()
        if raw_ov:
            ov_map = parse(text_value(raw_ov, 4096, "模块参数覆盖", lines=True))
            check(type(ov_map) is dict, "模块参数覆盖须为 JSON 对象", "module_params", node=nid)
            param_defs = {p["key"]: p for p in mod.get("params", [])}
            check(set(ov_map) <= set(param_defs), f"节点 {nid} 含有未暴露的模块覆盖参数", "module_params", node=nid)
            inner_by_id = {in_n["id"]: in_n for in_n in inner_sub["nodes"]}
            for pkey, pval in ov_map.items():
                tnid, tfield = param_defs[pkey]["target"]
                target_node = inner_by_id[tnid]
                target_node["data"][tfield] = pval
                target_node["data"] = graph_mod._data(catalog.TYPES[target_node["type"]], target_node["data"])

        # Recursively expand nested Module nodes inside inner_sub if any
        expanded_sub, nested_locks = expand_graph(
            inner_sub, lookup_module, _depth=_depth + 1, _stack=(*_stack, mid)
        )
        mod_defs[nid] = {
            "mod": mod,
            "expanded_sub": expanded_sub,
            "inputs": {p["port"]: p for p in mod["inputs"]},
            "outputs": {p["port"]: p for p in mod["outputs"]},
        }
        locked_manifest[nid] = {
            "id": mod["id"],
            "rev": mod["rev"],
            "sha256": mod["sha256"],
            **({"nested": nested_locks} if nested_locks else {}),
        }
        base_pos = n.get("ui_properties", {}).get("position", {"x": 0, "y": 0})
        for idx, inner_n in enumerate(expanded_sub["nodes"]):
            cloned = deepcopy(inner_n)
            cloned["id"] = _scoped_id(nid, inner_n["id"])
            cloned["ui_properties"] = {
                "position": {
                    "x": max(-50000, min(50000, int(base_pos["x"]) + idx * 12)),
                    "y": max(-50000, min(50000, int(base_pos["y"]) + idx * 12)),
                }
            }
            new_nodes.append(cloned)

    # Helper to resolve output/input endpoints when inner subgraph itself had nested modules
    # Note: nested modules were already flattened inside expanded_sub, except if mod["inputs"]/["outputs"]
    # pointed directly to a nested Module node. Map cleanly:
    new_edges: list[dict] = []
    # 1. Internal edges of each expanded module
    for nid, info in mod_defs.items():
        for e in info["expanded_sub"]["edges"]:
            new_edges.append({
                "id": _scoped_id(nid, e["id"]),
                "source": _scoped_id(nid, e["source"]),
                "sourceHandle": e["sourceHandle"],
                "target": _scoped_id(nid, e["target"]),
                "targetHandle": e["targetHandle"],
                "edge_type": "data",
            })

    # Helper to resolve final source (node_id, port) for an edge leaving `src_node.src_port`
    def _resolve_source(src_id: str, src_port: str) -> tuple[str, str]:
        if src_id not in mod_defs:
            return src_id, src_port
        out_spec = mod_defs[src_id]["outputs"].get(src_port)
        check(out_spec is not None, f"模块节点 {src_id} 缺少输出口 {src_port}", "unknown_port", 409)
        in_nid, in_port = out_spec["source"]
        return _scoped_id(src_id, in_nid), in_port

    # Helper to resolve final list of (target_node_id, target_port) for an edge entering `dst_node.dst_port`
    def _resolve_targets(dst_id: str, dst_port: str) -> list[tuple[str, str]]:
        if dst_id not in mod_defs:
            return [(dst_id, dst_port)]
        in_spec = mod_defs[dst_id]["inputs"].get(dst_port)
        check(in_spec is not None, f"模块节点 {dst_id} 缺少输入口 {dst_port}", "unknown_port", 409)
        return [(_scoped_id(dst_id, t[0]), t[1]) for t in in_spec["targets"]]

    # 2. Outer edges (including Module -> Primitive, Primitive -> Module, and Module -> Module!)
    for e in norm["edges"]:
        real_src, real_src_port = _resolve_source(e["source"], e["sourceHandle"])
        targets = _resolve_targets(e["target"], e["targetHandle"])
        for idx, (real_dst, real_dst_port) in enumerate(targets):
            eid = e["id"] if len(targets) == 1 else _scoped_id(e["id"], f"t{idx + 1}")
            new_edges.append({
                "id": eid,
                "source": real_src,
                "sourceHandle": real_src_port,
                "target": real_dst,
                "targetHandle": real_dst_port,
                "edge_type": "data",
            })

    return {"nodes": new_nodes, "edges": new_edges}, locked_manifest


def encapsulate_selection(doc_graph: dict, selected_ids: list[str], meta: dict) -> dict:
    """Turn a selected set of nodes in `doc_graph` into a `custom_module` payload + replaced outer graph."""
    from . import catalog, graph as graph_mod

    norm = graph_mod.normalize(doc_graph, complete=False)
    sel = {identifier(x, "选中节点 ID") for x in selected_ids}
    by_id = {n["id"]: n for n in norm["nodes"]}
    check(1 <= len(sel) < len(by_id) and sel <= set(by_id), "请选择图内的一部分有效节点进行封装", "module_selection")
    for nid in sel:
        check(
            by_id[nid]["type"] not in (catalog.PREFIX + "Request", catalog.PREFIX + "SceneInput", catalog.PREFIX + "Output"),
            "顶层入口与交付节点不能封装进子模块",
            "module_boundary",
        )

    inner_nodes = [deepcopy(n) for n in norm["nodes"] if n["id"] in sel]
    inner_edges = [deepcopy(e) for e in norm["edges"] if e["source"] in sel and e["target"] in sel]
    in_boundary = [e for e in norm["edges"] if e["source"] not in sel and e["target"] in sel]
    out_boundary = [e for e in norm["edges"] if e["source"] in sel and e["target"] not in sel]
    check(len(out_boundary) >= 1, "选中的子图至少需要一条连向下游的输出连线", "module_selection")

    # Check convexity: no path from sel -> outside -> sel!
    outside_adj: dict[str, set[str]] = {k: set() for k in by_id}
    for e in norm["edges"]:
        outside_adj[e["source"]].add(e["target"])
    reachable_outside: set[str] = set()
    stack = [e["target"] for e in out_boundary]
    while stack:
        cur = stack.pop()
        if cur in reachable_outside:
            continue
        reachable_outside.add(cur)
        for nxt in outside_adj.get(cur, ()):
            if nxt in sel:
                fail("选中的节点集合不是凸子图（存在流出模块后又流回模块的路径），请将中间节点一并选中。", "module_convexity")
            stack.append(nxt)

    # Group incoming boundary edges by (source, sourceHandle) so shared upstream fan-out becomes 1 clean module input port!
    in_groups: dict[tuple[str, str], list[dict]] = {}
    for e in in_boundary:
        in_groups.setdefault((e["source"], e["sourceHandle"]), []).append(e)

    mod_inputs = []
    outer_in_edges = []
    mod_node_id = identifier(meta.get("nodeId") or f"mod_{meta['id'][:16]}", "模块实例节点 ID")
    check(mod_node_id not in (set(by_id) - sel), f"模块节点 ID {mod_node_id} 与现有外部节点冲突", "duplicate_node")

    for idx, ((src_id, src_handle), group) in enumerate(in_groups.items(), 1):
        p_kind = graph_mod.ports(by_id[src_id], "outputs")[src_handle]
        base_name = group[0]["targetHandle"] if len(in_groups) == 1 else f"in{idx}_{src_handle}"
        port_key = identifier(base_name[:32], "模块输入口")
        targets = [[e["target"], e["targetHandle"]] for e in group]
        mod_inputs.append({
            "port": port_key,
            "kind": p_kind,
            "label": f"{port_key} ({p_kind})",
            "targets": targets,
        })
        outer_in_edges.append({
            "id": group[0]["id"],
            "source": src_id,
            "sourceHandle": src_handle,
            "target": mod_node_id,
            "targetHandle": port_key,
            "edge_type": "data",
        })

    # Group outgoing boundary edges by (source, sourceHandle)
    out_groups: dict[tuple[str, str], list[dict]] = {}
    for e in out_boundary:
        out_groups.setdefault((e["source"], e["sourceHandle"]), []).append(e)

    mod_outputs = []
    outer_out_edges = []
    for idx, ((src_id, src_handle), group) in enumerate(out_groups.items(), 1):
        p_kind = graph_mod.ports(by_id[src_id], "outputs")[src_handle]
        base_name = src_handle if len(out_groups) == 1 else f"out{idx}_{src_handle}"
        port_key = identifier(base_name[:32], "模块输出口")
        mod_outputs.append({
            "port": port_key,
            "kind": p_kind,
            "label": f"{port_key} ({p_kind})",
            "source": [src_id, src_handle],
        })
        for e in group:
            outer_out_edges.append({
                "id": e["id"],
                "source": mod_node_id,
                "sourceHandle": port_key,
                "target": e["target"],
                "targetHandle": e["targetHandle"],
                "edge_type": "data",
            })

    avg_x = round(sum(n["ui_properties"]["position"]["x"] for n in inner_nodes) / len(inner_nodes))
    avg_y = round(sum(n["ui_properties"]["position"]["y"] for n in inner_nodes) / len(inner_nodes))

    module_payload = {
        "kind": "custom_module",
        "id": identifier(meta["id"], "模块 ID"),
        "name": text_value(meta.get("name", meta["id"]), 64, "模块名称").strip(),
        "description": text_value(meta.get("description", ""), 512, "模块说明", empty=True, lines=True).strip(),
        "enabled": True,
        "subgraph": {"nodes": inner_nodes, "edges": inner_edges},
        "inputs": mod_inputs,
        "outputs": mod_outputs,
        "params": meta.get("params", []),
    }
    iface_str = interface_json_from_module(module_payload)
    mod_instance = graph_mod.node(
        "Module",
        mod_node_id,
        avg_x,
        avg_y,
        moduleId=module_payload["id"],
        moduleRev=0,
        interfaceJson=iface_str,
        overridesJson="",
    )
    remaining_nodes = [deepcopy(n) for n in norm["nodes"] if n["id"] not in sel] + [mod_instance]
    remaining_edges = [
        deepcopy(e) for e in norm["edges"] if e["source"] not in sel and e["target"] not in sel
    ] + outer_in_edges + outer_out_edges
    replaced_graph = {"nodes": remaining_nodes, "edges": remaining_edges}
    return {"module": module_payload, "replacedGraph": replaced_graph, "moduleNodeId": mod_node_id}
