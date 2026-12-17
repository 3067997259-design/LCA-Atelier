"""Resolve metadata forward from actual graph edges. Never execute a node here."""
from __future__ import annotations

from . import capabilities as caps, structure
from .common import MAX_PROMPT, check, encode, text_value


def tag(node):
    return node["type"].rsplit(".", 1)[1]


def ancestors(key, links):
    while (key, "text") in links:
        key = links[key, "text"][0]
        yield key


def destination(nodes, links, key):
    targets = [item for item, node in nodes.items()
               if tag(node) == "Generate" and key in ancestors(item, links)]
    check(len(targets) == 1,
          "读取下游绘图能力需要唯一的已连线图像节点。请检查断线或分叉，或关闭能力读取。",
          "downstream", 409, node=key)
    return targets[0]


def needs(nodes, scope, links):
    """A partial step may read a drawing contract without authorizing a drawing request."""
    extra = set()
    for key, node in scope.items():
        if tag(node) == "LLM" and node["data"]["readDownstream"]:
            extra.add(destination(nodes, links, key))
    for (sink, port), (source, _) in links.items():
        if source in scope and port == "ratio" and tag(nodes[sink]) == "Generate":
            extra.add(sink)
    return extra - set(scope)


def scalar_source(nodes, links, key, slot):
    src, handle = links[key, slot]
    candidates = [item for item in ancestors(key, links)
                  if tag(nodes[item]) in ("LLM", "FixedText")]
    check(candidates and src == candidates[0],
          f"{key}.{slot} 必须来自当前文字路径上最近的同一个改写或固定节点。", "field_source", 409, node=key)
    row = next((row for row in structure.schema(nodes[src]["data"]) if handle == "f_" + row["id"]), None)
    check(row, f"找不到原字段 {src}.{handle}，请重新接线。", "unknown_port", node=key)
    return src, handle, row


def validate_links(nodes, links):
    for key, node in nodes.items():
        if tag(node) == "Detail":
            scalar_source(nodes, links, key, "value")
        elif tag(node) == "Generate" and node["data"]["aspect_ratio"] == "upstream":
            _, _, row = scalar_source(nodes, links, key, "ratio")
            check(row["type"] == "enum" and row["required"], "画幅只可连接必填的枚举端口。", "field_source", node=key)
        if tag(node) == "LLM" and node["data"]["readDownstream"]:
            destination(nodes, links, key)


def _bind(nodes, links, all_specs, frozen, key, spec):
    source, port, row = scalar_source(nodes, links, key, "ratio")
    allowed = [r for r in spec["controls"]["aspect_ratios"]
               if r and r in row["options"] and caps.supported_frame(r, spec["image_size"], spec["kind"])]
    check(spec["protocol"] == caps.GOOGLE and allowed,
          "此图像模型不接受上游画幅，或没有共同可用的比例。请检查分辨率、模型和连线。",
          "capability", 409, node=key)
    fixed = source in frozen
    binding = dict(node=source, port=port, allowed=allowed, pending=not fixed)
    spec["ratioBinding"] = binding
    spec["aspect_ratio"] = ""
    spec["parameterSources"]["aspect_ratio"] = "upstream"
    if fixed:
        candidate = frozen[source]["values"].get(row["id"])
        check(candidate in allowed, "固定画幅超出新模型或分辨率的范围，不能复用。", "fixed_input", 409, node=key)
        spec["aspect_ratio"] = candidate
    elif source in all_specs:
        upstream = all_specs[source]
        group = upstream.setdefault("restricted", {})
        if row["id"] in group:
            allowed = [r for r in allowed if r in group[row["id"]]]
        check(allowed, "多个下游的可用比例无交集，请调整模型或连线。", "capability", 409, node=source)
        group[row["id"]] = allowed


def _public_contract(spec):
    """Positive allowlist. Do not copy provider objects, model names, assets, tags or skills."""
    fields = {}
    for k in (("aspect_ratio", "image_size") if spec["protocol"] == caps.GOOGLE else ("size", "quality")):
        current = spec[k]
        binding = spec.get("ratioBinding") if k == "aspect_ratio" else None
        if binding:
            fields[k] = dict(locked=False, allowed=binding["allowed"])
        else:
            fields[k] = dict(locked=True, value=current or None, omitted=not current)
    return dict(operation=spec["kind"], fields=fields, output="one final image",
                references=dict(allowed=spec["controls"]["max_refs"], selected=len(spec["refs"])))


def compile_contracts(nodes, links, all_specs, frozen):
    for key, spec in all_specs.items():
        if spec["kind"] != "text" and nodes[key]["data"]["aspect_ratio"] == "upstream":
            _bind(nodes, links, all_specs, frozen, key, spec)
    for key, spec in all_specs.items():
        if spec["kind"] != "text":
            continue
        chunks = [spec["system"]]
        if spec["readDownstream"]:
            target = destination(nodes, links, key)
            spec["downstream"] = _public_contract(all_specs[target])
            chunks.append("当前绘图约束。只按要求的输出结构回答。已锁定的绘图参数由画室填写，同名输出不会覆盖它们。\n"
                          + encode(spec["downstream"]))
        chunks.append(structure.output_instruction(spec))
        spec["system"] = text_value("\n\n".join(c for c in chunks if c), MAX_PROMPT,
                                    "合并后的系统提示", lines=True, empty=True)


def actual_ratio(spec, value):
    link = spec.get("ratioBinding")
    if link is None:
        check(value is None, "未授权动态画幅输入。", "binding", 409)
        return spec["aspect_ratio"]
    check(type(value) is dict and value.get("kind") == "enum" and value.get("node") == link["node"]
          and value.get("port") == link["port"] and value.get("value") in link["allowed"]
          and (link["pending"] or value["value"] == spec["aspect_ratio"]),
          "画幅来源、类型或取值与预演不符，未发出绘图请求。", "binding", 409)
    return value["value"]
