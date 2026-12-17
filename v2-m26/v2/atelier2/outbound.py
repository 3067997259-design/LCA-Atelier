"""Static projection of outbound text/ref ports, and runtime checks of actual NodeTool inputs.

This module never dispatches nodes. An unresolved upstream LLM yields an explicit
hole. A switch cannot spend against an unresolved predicate. Runtime always uses
the data produced by the native graph, not the projected text.
"""

from __future__ import annotations

import re
from . import capabilities, gemini, structure, transport
from .catalog import TYPES
from .common import MAX_PROMPT, Fault, check, digest, encode, fail, parse, text_value
from .provider_data import PURPOSES


def selection(value):
    groups = []
    for token in value.split(","):
        m = re.fullmatch(r"([a-zA-Z][a-zA-Z_0-9-]{0,47})@([1-9][0-9]{0,8}):([a-z]+)", token.strip())
        check(
            m and m[3] in PURPOSES,
            "请按顺序选择具体素材版本和用途，例如 q@2:actor,lib@1:wide。",
            "material_missing",
        )
        groups.append((m[1], int(m[2]), m[3]))
    check(1 <= len(set(groups)) == len(groups) <= 8, "请选择 1–8 张不重复的参考图。", "material_missing")
    return groups


def context_keys(data):
    return [k.strip() for k in data["contextKeys"].split(",")] if data["contextKeys"] else []


def assemble(spec, text, body):
    """Compute exactly the fields sent to a provider. Never forward context or scene JSON wholesale."""
    keys = spec["contextKeys"]
    context = body.get("context", {}) if isinstance(body, dict) else {}
    subset = {k: context[k] for k in keys if k in context}
    prompt = spec["pattern"].replace("{text}", text)
    parts = [spec["prefix"], prompt, encode(subset) if subset else ""]
    prompt = "\n".join(p for p in parts if p)
    return text_value(prompt, MAX_PROMPT, "外发提示词", lines=True)


def source_hash(body, incoming, *, semantic_hash="", skill_hash=""):
    """Semantic input fingerprint for fixed/pinned LLM outputs.

    Even when request text is identical, changing world/branch/character/perspective/
    outfit/selected-refs/skill produces a distinct hash so stale outputs are never reused.
    """
    return digest([
        body.get("schema", "legacy"),
        body["request"],
        body.get("context", {}),
        body.get("scene"),
        body.get("camera"),
        body.get("characters"),
        incoming,
        semantic_hash,
        skill_hash,
    ])


def selected_text(result, spec, body, incoming, *, semantic_hash=""):
    raw = result["text"]
    field = spec["field"]
    skill_hash = (spec.get("skill") or {}).get("sha256", "")
    origin = source_hash(body, incoming, semantic_hash=semantic_hash, skill_hash=skill_hash)
    if field in structure.SPECIAL:
        return structure.parse_output(raw, spec, origin)
    if field != "text":
        try:
            obj = parse(raw)
            check(
                type(obj) is dict and set(obj) == {"prompt", "camera", "notes"},
                "结构化文字需要 prompt、camera、notes。",
            )
            for key, value in obj.items():
                text_value(value, MAX_PROMPT, key, lines=True, empty=key != field)
            value = obj[field]
        except Fault:
            fail(
                "文字已返回，但未通过 JSON 校验。需要且仅需要 prompt、camera、notes 三个文字字段，"
                "选中项不能为空。下游已停止。",
                "schema_output",
                409,
            )
    else:
        value = raw
    text_value(value, MAX_PROMPT, "文字结果", lines=True)
    return dict(text=value, field=field, response=raw, inputHash=origin, hash=digest([origin, field, value]))


def fixed(record, incoming, body, *, semantic_hash="", skill_hash=""):
    check(
        record["inputHash"] == source_hash(body, incoming, semantic_hash=semantic_hash, skill_hash=skill_hash)
        and structure.output_hash(record) == record["hash"],
        "固定文字的来源输入（场景、人物、视角、选图或 Skill）已变化，请取消固定或重新运行。",
        "fixed_input",
        409,
    )
    return record["text"]


def project(graph, lock, body, stop=None, *, resolution=None):
    """Trace static inputs *backwards* from each possible outbound node."""
    nodes = {n["id"]: n for n in graph["nodes"]}
    links = {(e["target"], e["targetHandle"]): (e["source"], e["sourceHandle"]) for e in graph["edges"]}
    providers = lock.get("providers", {})
    if stop is not None:
        check(
            type(stop) is str and stop in providers and providers[stop]["kind"] == "text",
            "只可运行到指定的文字模型。",
            "partial",
        )
    stage = lock.get("stage", {})
    check(not stage or stage["target"] == stop, "分步快照不能在其他步骤执行。", "partial", 409)

    order, cache, skipped, items = {}, {}, list(stage.get("skipped", [])), []
    for key in providers:
        spec = providers[key]
        if spec["kind"] == "judge":
            order[key] = list(nodes.keys())  # judge runs after image generation
            continue
        source = links[key, "text"][0]
        chain = []
        seen = set()
        while (source, "text") in links and source not in seen:
            seen.add(source)
            chain.append(source)
            source = links[source, "text"][0]
        order[key] = chain
    allowed = set(order[stop] + [stop]) if stop else None

    sem_hash = (resolution or {}).get("resolutionHash", "")
    dyn_refs = (resolution or {}).get("selectedRefs", [])

    def trace(src, port):
        if (src, port) in cache:
            return cache[src, port]
        node = nodes[src]
        kind, params = TYPES[node["type"]]["key"], node["data"]
        if kind in ("Request", "SceneInput"):
            return body["request"], True, False
        if kind == "AssetCompose":
            if resolution is not None:
                if resolution.get("blockingFault"):
                    bf = resolution["blockingFault"]
                    fail(bf["error"], bf["code"], 409, node=src)
                value = resolution["shotText"]
            else:
                value = body["request"]
            cache[src, port] = (value, True, False)
            return value, True, False
        value, taken, pending = trace(*links[src, "text"])
        if taken:
            if kind == "Template":
                value = text_value(
                    params["pattern"].replace("{text}", value), MAX_PROMPT, "转写结果", lines=True
                )
            elif kind == "Detail":
                origin, source_port = links[src, "value"]
                record = lock.get("frozen", {}).get(origin)
                if record:
                    part = structure.values(record, origin)[source_port]
                    value = structure.detail(value, part, params)
                else:
                    value += "\n" + params["caption"] + " " + f"⟪待生成 · {origin} → {source_port}⟫"
                    pending = True
            elif kind == "Switch":
                check(not pending, "不能根据尚未产生的文字选择外发分支。请先固定文字。", "branch_cost")
                taken = (params["keyword"] in value) == (port == "hit")
            elif kind == "FixedText":
                check(not pending, "请先固定前面的文字步骤。", "fixed_input")
                value = fixed(lock["frozen"][src], value, body, semantic_hash=sem_hash)
            elif kind == "LLM":
                if src in lock.get("frozen", {}):
                    skill_sha = ""
                    value = fixed(lock["frozen"][src], value, body, semantic_hash=sem_hash, skill_hash=skill_sha)
                else:
                    value = f"⟪待生成 · {src} → {providers[src]['field']}⟫"
                    pending = True
            elif kind == "References":
                fail("合成色卡仅供本机绘制。请使用「版本参考图」或语义资产检索与图片编辑模型。", "capability", node=src)
        cache[src, port] = (value, taken, pending)
        return value, taken, pending

    for key in sorted(providers, key=lambda k: len(order[k])):
        spec = dict(providers[key])
        try:
            if allowed is not None and key not in allowed:
                skipped.append(key)
                continue
            if spec["kind"] == "judge":
                seats = spec.get("seats", [])
                items.append(dict(
                    spec,
                    prompt=spec.get("rubric", ""),
                    pending=True,
                    previewText=f"多模态评委（{len(seats)} 席，仅发送匿名候选图）",
                    images=0,
                    actionCount=len(seats),
                ))
                continue
            value, active, pending = trace(*links[key, "text"])
            if not active:
                skipped.append(key)
                continue
            if spec.get("dynamicRefs"):
                refs = [
                    {
                        "id": r["material_id"], "version": r["material_version"],
                        "label": r["label"], "purpose": r["purpose"],
                        "image": r["image"], "permissionRev": r.get("permissionRev", 0),
                        "entity_name": r.get("entity_name", ""), "variant": r.get("variant", ""),
                        "binding_id": r.get("binding_id", ""),
                    }
                    for r in dyn_refs
                ]
                if spec.get("requireRefs") and not refs:
                    fail("参考图编辑至少需要 1 张有效参考图，已停止（不降级文生图）。", "asset_unavailable", 409, node=key)
                spec["refs"] = refs
                spec["kind"] = "edit" if refs else "image"
                if spec["protocol"] == capabilities.GOOGLE:
                    spec["referenceLabels"] = gemini.reference_labels([r["purpose"] for r in refs])
                if refs:
                    check(len(refs) <= max(spec["controls"]["max_refs"], 1),
                          f"本场选中 {len(refs)} 张参考图，超过模型上限 {spec['controls']['max_refs']} 张。",
                          "provider_refs", 409, node=key)
            planned = assemble(spec, value, body)
            details = {}
            if spec["protocol"] == capabilities.GOOGLE:
                try:
                    refs = spec["refs"]
                    ratio = spec["aspect_ratio"]
                    if spec.get("ratioBinding", {}).get("pending"):
                        ratio = max(spec["ratioBinding"]["allowed"], key=len)
                    details["bodyBytes"] = gemini.request_bytes(
                        "🟦" * MAX_PROMPT if pending else planned,
                        kind=spec["kind"], system=spec["system"], aspect_ratio=ratio,
                        image_size=spec["image_size"], lengths=[r["image"]["bytes"] for r in refs],
                        purposes=[r["purpose"] for r in refs])
                    details["boundOnly"] = pending
                except transport.TransportError as err:
                    fail(err.message, err.code)
            items.append(
                dict(
                    spec, **details,
                    prompt=None if pending else planned,
                    pending=pending,
                    previewText=planned,
                    images=int(spec["kind"] not in ("text", "judge")),
                )
            )
        except Fault as exc:
            exc.body.setdefault("node", key)
            raise
    check(stop is None or (items and items[-1]["node"] == stop), "本次请求未选择这一步。", "partial", 409)
    images = sum(i["images"] for i in items)
    total_actions = sum(i.get("actionCount", 1) for i in items)
    check(images <= 4 and total_actions <= 10, "单次运行最多包含 4 张模型图、10 次模型调用。", "limits")
    return dict(
        actions=items,
        count=total_actions,
        images=images,
        variableOutput=any(q["protocol"] == capabilities.GOOGLE and q["images"] for q in items),
        skipped=skipped,
        fixedInput=bool(lock.get("frozen")),
        cost=f"{total_actions} 次请求" if total_actions else "离线本机",
        stopAt=stop,
        resolution=resolution,
    )
