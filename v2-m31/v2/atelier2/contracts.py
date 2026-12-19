"""Resolve metadata forward from graph edges and compile dynamic downstream capabilities."""
from __future__ import annotations

from . import capabilities as caps, structure
from .common import MAX_PROMPT, check, encode, text_value


def tag(node):
    return node["type"].rsplit(".", 1)[1]


def ancestors(key, links):
    """Yield all text-flow ancestor nodes (including PromptFormat in1..in4 and LLM dynamic text ports)."""
    seen = set()
    stack = [key]
    while stack:
        cur = stack.pop()
        for slot in ("text", "in1", "in2", "in3", "in4"):
            if (cur, slot) in links:
                src = links[cur, slot][0]
                if src not in seen:
                    seen.add(src)
                    yield src
                    stack.append(src)


def destinations(nodes, links, key):
    targets = [item for item, node in nodes.items()
               if tag(node) == "Generate" and key in ancestors(item, links)]
    for (sink, port), (src, _) in links.items():
        if src == key and port == "ratio" and tag(nodes[sink]) == "Generate" and sink not in targets:
            targets.append(sink)
    check(len(targets) >= 1,
          "同步下游能力至少需要连接到一个图像生成节点。",
          "downstream", 409, node=key)
    return targets


def destination(nodes, links, key):
    return destinations(nodes, links, key)[0]


def needs(nodes, scope, links):
    extra = set()
    for key, node in scope.items():
        if tag(node) == "LLM" and node["data"].get("readDownstream") and not node["data"].get("pinnedAction"):
            try:
                extra.update(destinations(nodes, links, key))
            except Exception:
                pass
    for (sink, port), (source, _) in links.items():
        if source in scope and port == "ratio" and tag(nodes[sink]) == "Generate":
            extra.add(sink)
    return extra - set(scope)


def scalar_source(nodes, links, key, slot):
    src, handle = links[key, slot]
    candidates = [item for item in ancestors(key, links) if tag(nodes[item]) in ("LLM", "FixedText")]
    check(candidates and src == candidates[0],
          f"{key}.{slot} 需来自同一条文本路径上的改写节点。", "field_source", 409, node=key)
    row = next((row for row in structure.schema(nodes[src]["data"]) if handle == "f_" + row["id"]), None)
    check(row, f"找不到源字段 {src}.{handle}。", "unknown_port", node=key)
    return src, handle, row


def validate_links(nodes, links):
    for key, node in nodes.items():
        if tag(node) == "Detail":
            scalar_source(nodes, links, key, "value")
        elif tag(node) == "Generate" and node["data"]["aspect_ratio"] == "upstream":
            _, _, row = scalar_source(nodes, links, key, "ratio")
            check(row["type"] == "enum" and row["required"], "画幅端口需连接必填枚举字段。", "field_source", node=key)
        if tag(node) == "LLM" and node["data"]["readDownstream"] and not node["data"].get("pinnedAction"):
            destinations(nodes, links, key)


def _bind(nodes, links, all_specs, frozen, key, spec):
    source, port, row = scalar_source(nodes, links, key, "ratio")
    model_ratios = [r for r in spec["controls"]["aspect_ratios"] if r]
    # In built-in layout mode, inherit the downstream model's full ratio list directly
    # (including newly added custom ratios like 4:1 / 10:3); in custom schema mode, intersect.
    if nodes[source]["data"].get("field") == "layout" and model_ratios:
        allowed = list(model_ratios)
    else:
        allowed = [r for r in row["options"] if r in model_ratios] if model_ratios else list(row["options"])
    check(spec["protocol"] == caps.GOOGLE and allowed,
          "图像模型与上游画幅枚举没有共同可用的比例。", "capability", 409, node=key)
    fixed = source in frozen
    binding = dict(node=source, port=port, allowed=allowed, pending=not fixed)
    spec["ratioBinding"] = binding
    spec["aspect_ratio"] = ""
    spec["parameterSources"]["aspect_ratio"] = "upstream"
    if fixed:
        candidate = frozen[source]["values"].get(row["id"])
        check(candidate in allowed, "固定输出中的画幅不在当前模型支持范围内。", "fixed_input", 409, node=key)
        spec["aspect_ratio"] = candidate
    elif source in all_specs:
        upstream = all_specs[source]
        group = upstream.setdefault("restricted", {})
        if row["id"] in group:
            allowed = [r for r in allowed if r in group[row["id"]]]
        check(allowed, "多个下游模型的可用比例没有交集。", "capability", 409, node=source)
        group[row["id"]] = allowed


def _public_contract(spec):
    """Expose downstream model's real capabilities (ratios, 1K/2K/4K, refs) to upstream LLM."""
    fields = {}
    for k in (("aspect_ratio", "image_size") if spec["protocol"] == caps.GOOGLE else ("size", "quality")):
        current = spec[k]
        binding = spec.get("ratioBinding") if k == "aspect_ratio" else None
        if binding:
            fields[k] = dict(locked=False, allowed=binding["allowed"])
        else:
            fields[k] = dict(locked=True, value=current or None, omitted=not current,
                             supported=[v for v in spec["controls"].get(caps.OPTIONS[k][0], []) if v])
    return dict(
        model=spec["model"],
        operation=spec["kind"],
        fields=fields,
        output="one final image",
        references=dict(
            allowed=spec["controls"]["max_refs"],
            selected=len(spec["refs"]),
            dynamic=bool(spec.get("dynamicRefs")),
        ),
    )


def compile_contracts(nodes, links, all_specs, frozen):
    for key, spec in all_specs.items():
        if (spec["kind"] not in ("text", "vision_text", "judge", "repair")
                and nodes[key]["data"].get("aspect_ratio") == "upstream"):
            _bind(nodes, links, all_specs, frozen, key, spec)
    for key, spec in all_specs.items():
        if spec["kind"] not in ("text", "vision_text"):
            continue
        chunks = [spec["system"]]
        if spec["readDownstream"]:
            targets = [t for t in destinations(nodes, links, key) if t in all_specs]
            if len(targets) == 1:
                spec["downstream"] = _public_contract(all_specs[targets[0]])
                chunks.append("下游绘图模型能力与参数约束（请严格遵循允许的枚举值，已锁定项保持默认）：\n"
                              + encode(spec["downstream"]))
            elif len(targets) > 1:
                spec["downstream"] = [_public_contract(all_specs[t]) for t in targets]
                chunks.append("下游多阶段绘图模型能力与参数约束（请兼顾各阶段允许的枚举值，已锁定项保持默认）：\n"
                              + encode(spec["downstream"]))
        chunks.append(structure.output_instruction(spec))
        spec["system"] = text_value("\n\n".join(c for c in chunks if c), MAX_PROMPT,
                                    "合并后的系统提示词", lines=True, empty=True)


def actual_ratio(spec, value):
    link = spec.get("ratioBinding")
    if link is None:
        check(value is None, "当前画幅未开启上游绑定。", "binding", 409)
        return spec["aspect_ratio"]
    check(type(value) is dict and value.get("kind") == "enum" and value.get("node") == link["node"]
          and value.get("port") == link["port"] and value.get("value") in link["allowed"]
          and (link["pending"] or value["value"] == spec["aspect_ratio"]),
          "上游输出的画幅值不在允许范围内。", "binding", 409)
    return value["value"]
