"""Static projection of outbound text/ref ports, and runtime checks of actual NodeTool inputs.

This module never dispatches nodes. An unresolved upstream LLM yields an explicit
hole. A switch cannot spend against an unresolved predicate. Runtime always uses
the data produced by the native graph, not the projected text.
"""

from __future__ import annotations

import re
from functools import lru_cache
from . import capabilities, gemini, semantics, structure, transport
from .catalog import PREFIX, TYPES
from .common import MAX_PROMPT, Fault, check, digest, encode, fail, parse, text_value
from .provider_data import purpose_label, valid_purpose
from .scene_contract import SCENE_SCHEMA

_SLOT_RE = re.compile(r"\{\{|\}\}|\{(in[1-4])\}")
_REFS_SEATS_LABELS = {
    "all": "全部席位",
    "seat2_plus": "仅席位 2–3",
    "seat1_only": "仅席位 1",
    "seat2_only": "仅席位 2",
    "seat3_only": "仅席位 3",
}


def selection(value):
    groups = []
    for token in value.split(","):
        m = re.fullmatch(r"([a-zA-Z][a-zA-Z_0-9-]{0,47})@([1-9][0-9]{0,8}):([a-z][a-z0-9_]{0,23})", token.strip())
        check(
            m and valid_purpose(m[3]),
            "请按顺序选择具体素材版本和用途，例如 q@2:actor,lib@1:wide。",
            "material_missing",
        )
        groups.append((m[1], int(m[2]), m[3]))
    check(1 <= len(set(groups)) == len(groups) <= 14, "请选择 1–14 张不重复的参考图。", "material_missing")
    return groups


def context_keys(data):
    return [k.strip() for k in data["contextKeys"].split(",")] if data.get("contextKeys") else []


def format_prompt_template(template: str, slot_values: dict[str, str]) -> str:
    """Single-pass named slot replacement ({in1}..{in4}) with {{ / }} literal unescaping."""
    def _repl(m: re.Match[str]) -> str:
        tok = m.group(0)
        if tok == "{{":
            return "{"
        if tok == "}}":
            return "}"
        slot = m.group(1)
        return slot_values[slot] if slot in slot_values else tok

    rendered = _SLOT_RE.sub(_repl, template)
    return text_value(rendered, MAX_PROMPT, "多路拼接结果", lines=True)


def evaluate_scene_route(body: dict, text: str, data: dict) -> bool:
    """Deterministic predicate shared identically by static projection and runtime SceneRoute."""
    cond = data.get("condition", "char_count_gte")
    target = str(data.get("targetValue", "")).strip()
    is_v2 = isinstance(body, dict) and body.get("schema") == "visual-snapshot/2"
    is_scene = isinstance(body, dict) and body.get("schema") == SCENE_SCHEMA
    v2_proj = None
    if is_v2:
        from .scene_contract import project_snapshot_v2_order
        v2_proj = project_snapshot_v2_order(body)
    ctx = (body.get("context") or {}) if isinstance(body, dict) else {}

    if cond in ("char_count_gte", "char_count_eq"):
        check(target.isdigit(), "人数路由目标值须为非负整数。", "route_value")
        n_val = int(target)
        if is_v2 and v2_proj is not None:
            vis = sum(1 for c in v2_proj["characters"] if c.get("visible", True))
        elif is_scene:
            vis = sum(1 for c in (body.get("characters") or []) if c.get("visible", True))
        else:
            vis = 1 if ctx.get("subject") else 0
        return (vis >= n_val) if cond == "char_count_gte" else (vis == n_val)

    if cond == "perspective_is":
        if is_v2 and v2_proj is not None:
            persp = v2_proj["camera"].get("perspective", "")
        elif is_scene:
            persp = (body.get("camera") or {}).get("perspective", "")
        else:
            persp = "first_person" if ctx.get("observer") else "third_person"
        return persp == target

    if cond == "place_is":
        if is_v2 and v2_proj is not None:
            place = v2_proj["place"]
        elif is_scene:
            place = (body.get("scene") or {}).get("place_id", "") or (body.get("scene") or {}).get("place", "")
        else:
            place = str(ctx.get("place", ""))
        return place == target

    if cond == "any_keyword":
        terms = [w.strip() for w in target.split("|") if w.strip()]
        return any(w in text for w in terms)

    fail(f"不支持的场景路由条件：{cond}", "route_value")


def rich_inline_labels(
    refs: list[dict],
    *,
    use_draft: bool = False,
    draft_order: str = "draft-first",
    use_mask: bool = False,
    aliases=(),
    include_variant: bool = True,
) -> list[str]:
    """One order for the prompt, Google part headers, and actual image slots, including anonymous images."""
    ordered = [("匿名候选图", alias) for alias in aliases]
    draft = ("构图底稿", "")
    if use_draft and draft_order == "draft-first":
        ordered.append(draft)
    for r in refs:
        # A local material name, filename, or ID is not a public character name.
        name = r.get("entity_name") or ""
        role = r.get("roleLabel") or r.get("role_label") or ""
        detail = name
        if name and include_variant and r.get("variant"):
            detail += f"[{r['variant']}]"
        if role and role != name:
            detail = f"{detail}（{role}）" if detail else role
        ordered.append((purpose_label(r["purpose"]), detail))
    if use_draft and draft_order != "draft-first":
        ordered.append(draft)
    if use_mask:
        ordered.append(("局部重绘遮罩", "仅白色区域允许重绘，黑色区域保持原图"))
    return [f"参考图 {i}（{purpose}）" + (f"= {detail}" if detail else "")
            for i, (purpose, detail) in enumerate(ordered, 1)]


def attachment_order(labels):
    return "参考图顺序：" + "；".join(labels) if labels else ""


def assemble(spec, text, body):
    """Compute exactly the fields sent to a provider. Never forward context or scene JSON wholesale."""
    keys = spec["contextKeys"]
    context = body.get("context", {}) if isinstance(body, dict) else {}
    subset = {k: context[k] for k in keys if k in context}
    prompt = spec["pattern"].replace("{text}", text)
    neg = (spec.get("negativePrompt") or "").strip()
    neg_block = f"【负面排除约束（严禁出现）】\n{neg}" if neg else ""
    parts = [spec["prefix"], prompt, attachment_order(spec.get("attachmentLabels")),
             neg_block, encode(subset) if subset else ""]
    prompt = "\n".join(p for p in parts if p)
    return text_value(prompt, MAX_PROMPT, "外发提示词", lines=True)


def source_hash(body, incoming, *, semantic_hash="", skill_hash=""):
    """Semantic input fingerprint for fixed/pinned LLM outputs.

    Even when request text is identical, changing world/branch/character/perspective/
    outfit/selected-refs/skill produces a distinct hash so stale outputs are never reused.
    """
    return digest([
        body.get("schema", "legacy"),
        body.get("request") or (body.get("snapshot") or {}).get("request", ""),
        body.get("context", {}),
        body.get("scene"),
        body.get("camera"),
        body.get("characters"),
        body.get("snapshot"),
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
        out = structure.parse_output(raw, spec, origin)
        if skill_hash:
            out["skillHash"] = skill_hash
        return out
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
    out = dict(text=value, field=field, response=raw, inputHash=origin, hash=digest([origin, field, value]))
    if skill_hash:
        out["skillHash"] = skill_hash
    return out


def fixed(record, incoming, body, *, semantic_hash="", skill_hash=""):
    eff_skill = skill_hash or record.get("skillHash", "")
    check(
        record["inputHash"] == source_hash(body, incoming, semantic_hash=semantic_hash, skill_hash=eff_skill)
        and structure.output_hash(record) == record["hash"],
        "固定文字的来源输入（场景、人物、视角、选图或 Skill）已变化，请取消固定或重新运行。",
        "fixed_input",
        409,
    )
    return record["text"]


def _norm_ref_item(r: dict) -> dict:
    mid = r.get("material_id") or r["id"]
    mver = r.get("material_version") or r["version"]
    img = r["image"]
    r_lbl = r.get("roleLabel") or r.get("role_label", "")
    return {
        "id": mid,
        "material_id": mid,
        "version": mver,
        "material_version": mver,
        "label": r.get("label", mid),
        "purpose": r["purpose"],
        "image": img,
        "sha256": r.get("sha256") or img["sha256"],
        "sourceSha256": r.get("sourceSha256") or r.get("sourceMaterialSha256") or img["sha256"],
        "permissionRev": r.get("permissionRev", 0),
        "entity_id": r.get("entity_id", ""),
        "entity_name": r.get("entity_name", ""),
        "variant": r.get("variant", ""),
        "binding_id": r.get("binding_id", ""),
        "binding_rev": r.get("binding_rev"),
        "cropBox": r.get("cropBox"),
        "orderIndex": r.get("orderIndex", 99),
        "roleGroup": r.get("roleGroup", ""),
        "roleLabel": r_lbl,
        "role_label": r_lbl,
    }


def project(graph, lock, body, stop=None, *, resolution=None):
    """Trace static inputs *backwards* from each possible outbound node."""
    nodes = {n["id"]: n for n in graph["nodes"]}
    links = {(e["target"], e["targetHandle"]): (e["source"], e["sourceHandle"]) for e in graph["edges"]}
    providers = lock.get("providers", {})
    if stop is not None:
        check(
            type(stop) is str
            and stop in providers
            and providers[stop]["kind"] in ("text", "vision_text", "image", "edit"),
            "只可运行到指定的文字或图像生成模型。",
            "partial",
        )
    stage = lock.get("stage", {})
    check(not stage or stage["target"] == stop, "分步快照不能在其他步骤执行。", "partial", 409)

    parents_of: dict[str, list[str]] = {}
    children_of: dict[str, list[str]] = {nid: [] for nid in nodes}
    in_deg: dict[str, int] = {nid: 0 for nid in nodes}
    for e in graph["edges"]:
        s_id, t_id = e["source"], e["target"]
        parents_of.setdefault(t_id, []).append(s_id)
        if s_id in children_of and t_id in in_deg:
            children_of[s_id].append(t_id)
            in_deg[t_id] += 1
    topo_queue = [nid for nid in nodes if in_deg[nid] == 0]
    topo_rank: dict[str, int] = {}
    q_idx = 0
    while q_idx < len(topo_queue):
        cur_n = topo_queue[q_idx]
        q_idx += 1
        topo_rank[cur_n] = len(topo_rank)
        for nxt in children_of.get(cur_n, ()):
            in_deg[nxt] -= 1
            if in_deg[nxt] == 0:
                topo_queue.append(nxt)

    order, cache, refs_cache, skipped, items = {}, {}, {}, list(stage.get("skipped", [])), []
    for key in providers:
        chain = []
        seen = {key}
        stack = [key]
        while stack:
            cur = stack.pop()
            for src in parents_of.get(cur, ()):
                if src not in seen:
                    seen.add(src)
                    chain.append(src)
                    stack.append(src)
        order[key] = chain
    allowed = set(order[stop] + [stop]) if stop else None

    sem_hash = (resolution or {}).get("resolutionHash", "")
    dyn_refs = [_norm_ref_item(r) for r in (resolution or {}).get("selectedRefs", [])]
    raw_request = body.get("request") or (body.get("snapshot") or {}).get("request", "")
    shot, project_order = (semantics.shot_for_attachment(resolution)
                           if resolution and "shotText" in resolution else (raw_request, False))

    def preview_aliases(key):
        # Position labels only. Shuffling determines the source of each anonymous candidate at runtime.
        src, _ = links[key, "batch"]
        while nodes[src]["type"] == PREFIX + "BlindAnonymize":
            src, _ = links[src, "batch"]
        source = nodes[src]
        count = (len(lock.get("candidateHashes", [])) if source["type"] == PREFIX + "Frozen"
                 else source["data"].get("count", 0))
        return [chr(65+i) for i in range(count)]

    def trace_refs(src, port) -> tuple[list[dict], bool]:
        if (src, port) in refs_cache:
            return refs_cache[src, port]
        node = nodes[src]
        if node["type"] == PREFIX + "Frozen":
            check(lock.get("sourcePorts") and port == "refs" and "refs" in lock["basis"],
                  "缺少该历史评审批次的参考图。", "reuse", 409)
            return ([_norm_ref_item(r) for r in lock["basis"]["refs"]["items"]], True)
        kind, params = TYPES[node["type"]]["key"], node["data"]
        if kind in ("AssetRetrieve", "AssetCompose"):
            if resolution is not None and resolution.get("blockingFault"):
                bf = resolution["blockingFault"]
                fail(bf["error"], bf["code"], 409, node=src)
            res = ([dict(r) for r in dyn_refs], True)
        elif kind == "Materials":
            static_group = [_norm_ref_item(r) for r in lock.get("materials", {}).get(src, [])]
            res = (static_group, False)
        elif kind == "RefsSelect":
            up_refs, is_dyn = trace_refs(*links[src, "refs"])
            filtered, _ = semantics.filter_refs_subset(
                up_refs,
                include_purposes=params.get("includePurposes", ""),
                exclude_purposes=params.get("excludePurposes", ""),
                max_refs=int(params.get("maxRefs", 6)),
                order=params.get("order", "keep"),
            )
            res = ([_norm_ref_item(r) for r in filtered], is_dyn)
        else:
            fail(f"节点 {src} 不提供静态可投影的有序参考图端口。", "capability", 409, node=src)
        refs_cache[src, port] = res
        return res

    @lru_cache(None)
    def raster_sources(src, output):
        """Only follow pixels copied into an image, never a generated model response or text."""
        kind = nodes[src]["type"]
        if kind == PREFIX + "Frozen" and output == "batch":
            return [_norm_ref_item(r) for r in lock.get("candidateMaterials", [])]
        if output not in ("image", "batch", "ballots") or kind == PREFIX + "Generate":
            return []
        if kind in (PREFIX + "ImageGrid", PREFIX + "ScenePreview") and (src, "refs") in links:
            sources = trace_refs(*links[src, "refs"])[0]
            return sources[:4] if kind == PREFIX + "ImageGrid" else sources
        return pixel_inputs(src)

    def pixel_inputs(key):
        return list({digest(r): r for (target, _), edge in links.items() if target == key
                     for r in raster_sources(*edge)}.values())

    def trace(src, port):
        if (src, port) in cache:
            return cache[src, port]
        node = nodes[src]
        if node["type"] == PREFIX + "Frozen":
            check(lock.get("sourcePorts") and port == "text" and "text" in lock["basis"],
                  "缺少该历史评审批次的镜头文字。", "reuse", 409)
            return lock["basis"]["text"]["text"], True, False
        kind, params = TYPES[node["type"]]["key"], node["data"]
        if kind in ("Request", "SceneInput"):
            if kind == "SceneInput" and body.get("schema") == "visual-snapshot/2":
                compiled_v2 = (resolution or {}).get("compiledSnapshotV2")
                if compiled_v2 and compiled_v2.get("director"):
                    return compiled_v2["director"], True, False
                from .scene_contract import project_snapshot_v2_order
                return project_snapshot_v2_order(body)["compiled"]["director"], True, False
            return raw_request, True, False
        if kind == "AssetCompose":
            if resolution is not None:
                if resolution.get("blockingFault"):
                    bf = resolution["blockingFault"]
                    fail(bf["error"], bf["code"], 409, node=src)
                value = shot
            else:
                value = raw_request
            cache[src, port] = (value, True, False)
            return value, True, False
        if kind == "PromptFormat":
            slot_count = int(params.get("slotCount", 2))
            slot_vals: dict[str, str] = {}
            taken = True
            pending = False
            for idx in range(1, slot_count + 1):
                sname = f"in{idx}"
                s_val, s_taken, s_pend = trace(*links[src, sname])
                if not s_taken:
                    taken = False
                slot_vals[sname] = s_val
                pending = pending or s_pend
            value = format_prompt_template(params["template"], slot_vals) if taken else ""
            cache[src, port] = (value, taken, pending)
            return value, taken, pending
        if kind == "BoundedRepair":
            base_val, taken, _ = trace(*links[src, "text"])
            value = (
                f"⟪条件拒稿重画提示（主路线过关时自动跳过并退回额度） · {src}⟫\n{base_val}"
                if taken else ""
            )
            cache[src, port] = (value, taken, True)
            return value, taken, True

        value, taken, pending = trace(*links[src, "text"])
        if taken:
            if kind == "Template":
                value = text_value(
                    params["pattern"].replace("{text}", value), MAX_PROMPT, "转写结果", lines=True
                )
            elif kind == "RefsSelect":
                # Mirror the native text port. A subset is not yet the outgoing attachment list.
                trace_refs(*links[src, "refs"])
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
            elif kind == "SceneRoute":
                if params.get("condition") == "any_keyword":
                    check(not pending, "不能根据尚未产生的文字选择关键词路由分支。请先固定文字。", "branch_cost")
                hit = evaluate_scene_route(body, value, params)
                taken = hit == (port == "hit")
            elif kind == "FixedText":
                check(not pending, "请先固定前面的文字步骤。", "fixed_input")
                rec = lock["frozen"][src]
                base_val = fixed(rec, value, body, semantic_hash=sem_hash)
                value = base_val if port == "text" else structure.values(rec, src)[port]["text"]
            elif kind == "LLM":
                if src in lock.get("frozen", {}):
                    rec = lock["frozen"][src]
                    base_val = fixed(rec, value, body, semantic_hash=sem_hash)
                    value = base_val if port == "text" else structure.values(rec, src)[port]["text"]
                else:
                    port_lbl = providers[src]["field"] if port == "text" else port
                    value = f"⟪待生成 · {src} → {port_lbl}⟫"
                    pending = True
            elif kind == "References":
                fail("合成色卡仅供本机绘制。请使用「版本参考图」或语义资产检索与图片编辑模型。", "capability", node=src)
        cache[src, port] = (value, taken, pending)
        return value, taken, pending

    for key in sorted(providers, key=lambda k: topo_rank.get(k, len(order[k]))):
        spec = dict(providers[key])
        try:
            if allowed is not None and key not in allowed:
                skipped.append(key)
                continue
            sources = pixel_inputs(key)
            if sources:
                spec["pixelSources"] = sources
            if spec["kind"] == "judge":
                seats = spec.get("seats", [])
                j_text, j_pending = "", False
                if spec.get("usePrompt") and (key, "text") in links:
                    j_text, j_active, j_pending = trace(*links[key, "text"])
                    if not j_active:
                        skipped.append(key)
                        continue
                j_refs, j_dyn = [], False
                if spec.get("useRefs") and (key, "refs") in links:
                    j_refs, j_dyn = trace_refs(*links[key, "refs"])
                    check(len(j_refs) <= 5, "附加到视觉评委的参考图最多 5 张（须预留候选图槽位）。", "provider_refs", 409, node=key)
                spec["refs"] = j_refs
                spec["semanticRefs"] = j_dyn
                note_parts = [f"多模态评委（{len(seats)} 席，候选缩略 {spec.get('maxSide', 1024)}px）"]
                if spec.get("useRefs"):
                    scope_lbl = _REFS_SEATS_LABELS.get(spec.get("refsSeats", "seat2_plus"), "指定席位")
                    note_parts.append(f"参考对照 {len(j_refs)} 张（{scope_lbl}，缩略 {spec.get('refMaxSide', 1280)}px）")
                if spec.get("usePrompt") and j_text:
                    note_parts.append("题面约束：\n" + j_text)
                elif not spec.get("usePrompt"):
                    note_parts.append("不附原题文字。")
                aliases = preview_aliases(key)
                acg_patches = (
                    (((resolution or {}).get("acgLayout") or {}).get("seatRubricPatches") or {})
                    if spec.get("applyAcgPatches", True) else {}
                )
                for idx, seat in enumerate(seats, 1):
                    notes = f"候选后附 {len(j_refs)} 张对照图" if seat.get("sendRefs") and j_refs else "不附对照图"
                    base_rub = seat.get("rubric") or spec.get("rubric", "")
                    s_patch = acg_patches.get(f"seat{idx}", "") if spec.get("usePrompt") else ""
                    eff_rub = f"{base_rub}\n{s_patch}" if (s_patch and s_patch not in base_rub) else base_rub
                    note_parts.append(f"第 {idx} 席 · {notes}\n{eff_rub}")
                    if aliases:
                        labels = rich_inline_labels(j_refs if seat.get("sendRefs") else [],
                                                    aliases=aliases, include_variant=False)
                        note_parts.append(attachment_order(labels))
                if sources:
                    note_parts.append(f"候选本身含本机素材的像素。请核对 {len(sources)} 份材料对每一席的外发许可。")
                items.append(dict(
                    spec,
                    prompt=spec.get("rubric", ""),
                    judgePromptText=None if j_pending else j_text,
                    pending=True,
                    previewText="\n".join(note_parts),
                    images=0,
                    actionCount=len(seats),
                ))
                continue

            if spec["kind"] == "repair":
                r_text, r_active, r_pending = trace(*links[key, "text"])
                if not r_active:
                    skipped.append(key)
                    continue
                r_refs, r_dyn = [], False
                if spec.get("useRefs") and (key, "refs") in links:
                    r_refs, r_dyn = trace_refs(*links[key, "refs"])
                rep_sub = dict(spec["repairSpec"])
                if sources:
                    rep_sub["pixelSources"] = sources
                max_rep_refs = rep_sub["controls"]["max_refs"]
                check(
                    1 + len(r_refs) <= max_rep_refs,
                    f"返修底图加参考图共 {1 + len(r_refs)} 张，超过模型上限 {max_rep_refs} 张。",
                    "provider_refs",
                    409,
                    node=key,
                )
                rep_sub["refs"] = r_refs
                rep_sub["semanticRefs"] = r_dyn
                rep_sub["attachmentLabels"] = rich_inline_labels(r_refs, use_draft=True, include_variant=False)
                if rep_sub["protocol"] == capabilities.GOOGLE:
                    rep_sub["referenceLabels"] = rep_sub["attachmentLabels"]
                spec["refs"] = r_refs
                spec["semanticRefs"] = r_dyn
                spec["repairSpec"] = rep_sub
                has_rejudge = spec.get("rejudgeSpec") is not None
                if has_rejudge:
                    rej_sub = dict(spec["rejudgeSpec"])
                    if spec.get("useRefs"):
                        check(len(r_refs) <= 5, "返修复审附带的参考图最多 5 张。", "provider_refs", 409, node=key)
                        rej_sub["refs"] = r_refs
                        rej_sub["semanticRefs"] = r_dyn
                    rej_sub["attachmentLabels"] = rich_inline_labels(rej_sub.get("refs", []), aliases=["A"],
                                                                     include_variant=False)
                    spec["rejudgeSpec"] = rej_sub
                action_cnt = 1 + (1 if has_rejudge else 0)
                acg_rejudge_patch = (((resolution or {}).get("acgLayout") or {}).get("seatRubricPatches") or {}).get("rejudge", "")
                eff_rejudge_rub = (
                    f"{rej_sub['rubric']}\n{acg_rejudge_patch}"
                    if (has_rejudge and acg_rejudge_patch and acg_rejudge_patch not in rej_sub["rubric"])
                    else (rej_sub["rubric"] if has_rejudge else "")
                )
                preview_note = (
                    f"【条件有界返修（初审过关立即释放额度，最多触发 1 次）】\n"
                    f"返修模型：{rep_sub['model']}（附带参考 {len(r_refs)} 张）"
                    + "\n修图会收到未通过的候选、缺陷诊断和原镜头。"
                    + (f"\n复审评委：{rej_sub['connectionName']} · {rej_sub['model']} · {rej_sub['target']}"
                       f"\n独立复核返修图和原镜头，另附 {len(rej_sub.get('refs', []))} 张参考图。"
                       f"\n{eff_rejudge_rub}" if has_rejudge else "")
                    + f"\n原镜头说明：{r_text}"
                    + ("\n两次均把待处理图片放在首位，对照顺序相同。" if has_rejudge else "")
                    + ("\n" + "；".join(rep_sub["attachmentLabels"][1:]) if r_refs else "")
                )
                items.append(dict(
                    spec,
                    prompt=None,
                    pending=True,
                    conditional=True,
                    previewText=preview_note,
                    images=1,
                    actionCount=action_cnt,
                ))
                continue

            value, active, pending = trace(*links[key, "text"])
            if not active:
                skipped.append(key)
                continue
            use_draft = bool(spec.get("useDraft"))
            if (
                use_draft
                and spec.get("bypassOnAcgFaceSkip")
                and bool(((resolution or {}).get("acgLayout") or {}).get("bypassFaceRefine"))
            ):
                skipped.append(key)
                continue
            use_mask = bool(spec.get("useMask"))
            if spec["kind"] in ("text", "vision_text"):
                purposes_list = []
                lengths_list = []
                if spec.get("useRefs") and (key, "refs") in links:
                    l_refs, l_dyn = trace_refs(*links[key, "refs"])
                    check(len(l_refs) <= 14, "看图导演参考图最多 14 张。", "provider_refs", 409, node=key)
                    spec["refs"] = l_refs
                    spec["semanticRefs"] = l_dyn
                    purposes_list.extend(r["purpose"] for r in l_refs)
                    lengths_list.extend(min(r["image"]["bytes"], 2 * 1024 * 1024) for r in l_refs)
                if spec.get("useImage"):
                    purposes_list.insert(0, "draft")
                    lengths_list.insert(0, 2 * 1024 * 1024)
            else:
                if spec.get("dynamicRefs"):
                    refs, is_dyn = trace_refs(*links[key, "refs"]) if (key, "refs") in links else (list(dyn_refs), True)
                    if spec.get("requireRefs") and not refs:
                        fail("参考图编辑至少需要 1 张有效参考图，已停止（不降级文生图）。", "asset_unavailable", 409, node=key)
                    spec["refs"] = refs
                    spec["semanticRefs"] = is_dyn
                refs = spec["refs"]
                spec["kind"] = "edit" if (refs or use_draft or use_mask) else "image"
                draft_order = spec.get("draftOrder", "draft-first")
                extra_slots = (1 if use_draft else 0) + (1 if (use_mask and spec["protocol"] == capabilities.GOOGLE) else 0)
                total_refs = len(refs) + extra_slots
                if total_refs:
                    check(
                        total_refs <= spec["controls"]["max_refs"],
                        f"本阶段输入图共 {total_refs} 张，超过模型上限 {spec['controls']['max_refs']} 张。",
                        "provider_refs",
                        409,
                        node=key,
                    )
                draft_est = min(4 * 1024 * 1024, gemini.MAX_IMAGE)
                if use_draft:
                    if draft_order == "draft-first":
                        purposes_list = ["draft", *(r["purpose"] for r in refs)]
                        lengths_list = [draft_est, *(r["image"]["bytes"] for r in refs)]
                    else:
                        purposes_list = [*(r["purpose"] for r in refs), "draft"]
                        lengths_list = [*(r["image"]["bytes"] for r in refs), draft_est]
                else:
                    purposes_list = [r["purpose"] for r in refs]
                    lengths_list = [r["image"]["bytes"] for r in refs]
                if use_mask and spec["protocol"] == capabilities.GOOGLE:
                    purposes_list.append("mask")
                    lengths_list.append(min(1024 * 1024, gemini.MAX_IMAGE))
            rich = bool(spec.get("inlineRoleLabels"))
            if purposes_list and (rich or (spec.get("semanticRefs") and project_order)):
                spec["attachmentLabels"] = rich_inline_labels(
                    spec["refs"], use_draft=use_draft or spec.get("useImage", False),
                    draft_order=spec.get("draftOrder", "draft-first"),
                    use_mask=use_mask and spec["protocol"] == capabilities.GOOGLE, include_variant=rich,
                )
            if spec["protocol"] == capabilities.GOOGLE and purposes_list:
                spec["referenceLabels"] = (spec["attachmentLabels"] if rich else
                    gemini.reference_labels(purposes_list, max_refs=14))
            planned = assemble(spec, value, body)
            details = {}
            if spec["protocol"] == capabilities.GOOGLE:
                try:
                    ratio = spec["aspect_ratio"]
                    if spec.get("ratioBinding", {}).get("pending"):
                        ratio = max(spec["ratioBinding"]["allowed"], key=len)
                    details["bodyBytes"] = gemini.request_bytes(
                        "🟦" * MAX_PROMPT if pending else planned,
                        kind=spec["kind"], system=spec["system"], aspect_ratio=ratio,
                        image_size=spec["image_size"], lengths=lengths_list,
                        purposes=purposes_list,
                        max_refs=14 if spec["kind"] == "vision_text" else spec["controls"].get("max_refs", gemini.MAX_REFS),
                        inline_labels=spec.get("referenceLabels") if spec.get("inlineRoleLabels") else None,
                    )
                    details["boundOnly"] = pending or use_draft or use_mask or bool(spec.get("useImage"))
                except transport.TransportError as err:
                    fail(err.message, err.code)
            items.append(
                dict(
                    spec, **details,
                    prompt=None if pending else planned,
                    pending=pending,
                    previewText=planned,
                    images=int(spec["kind"] not in ("text", "vision_text", "judge")),
                )
            )
        except Fault as exc:
            exc.body.setdefault("node", key)
            raise
    check(stop is None or (items and items[-1]["node"] == stop), "本次请求未选择这一步。", "partial", 409)
    images = sum(i["images"] for i in items)
    total_actions = sum(i.get("actionCount", 1) for i in items)
    conditional_sources = {e["target"] for e in graph["edges"] if e["sourceHandle"] == "fallbackText"}
    reservations = []
    for action in items:
        key = action["node"]
        conditional = bool(action.get("conditional") or key in conditional_sources or
                           conditional_sources.intersection(order[key]))
        action["conditional"] = conditional
        if action["kind"] == "judge":
            requests = [(key + ":" + seat["seat"], "judge", seat) for seat in action["seats"]]
        elif action["kind"] == "repair":
            requests = [(key + ":repair", "edit", action["repairSpec"])]
            if action.get("rejudgeSpec"):
                requests.append((key + ":rejudge", "judge", action["rejudgeSpec"]))
        else:
            requests = [(key, action["kind"], action)]
        for label, kind, spec in requests:
            reservations.append(dict(node=label, kind=kind, conditional=conditional, connection=spec["connection"],
                                     model=spec["model"], protocol=spec["protocol"]))
    limits = lock.get("limits") or {}
    max_images = int(limits.get("maxRunImages", 6))
    max_actions = int(limits.get("maxRunActions", 16))
    check(
        images <= max_images and total_actions <= max_actions,
        f"单次运行最多包含 {max_images} 张模型图、{max_actions} 次模型调用（可在安全阀调高上限）。",
        "limits",
    )
    return dict(
        actions=items,
        reservations=reservations,
        count=total_actions,
        images=images,
        variableOutput=any(q["protocol"] == capabilities.GOOGLE and q["images"] for q in items),
        skipped=skipped,
        fixedInput=bool(lock.get("frozen")),
        cost=f"{total_actions} 次请求" if total_actions else "离线本机",
        stopAt=stop,
        resolution=resolution,
    )
