"""Build review-only NodeTool graphs from a selected, sealed vision batch.

The only graph source is the signed history. No caller-supplied path, image,
ballot, request text, grant or current canvas selection becomes a source.
"""

from __future__ import annotations

from . import review_guard, semantics
from .catalog import PREFIX, TYPES
from .common import check, digest
from .graph import edge, node
from .media import implementation

FROZEN = PREFIX + "Frozen"
AGGREGATION = {f["key"] for f in TYPES[PREFIX + "VisionAggregate"]["fields"]} - {"requireAllSeats"}
OPTIONS = {"id", "mode", "batchNode", "batchId", "candidateIds", "profile", "models", *AGGREGATION}


def batches(trace):
    for step in trace:
        if step["type"] not in review_guard.PANELS or step["status"] != "completed":
            continue
        votes = step["inputs"]["ballots"]
        if not votes.get("vision"):
            continue
        yield {"id": step["id"], "ballots": votes, "data": step["data"],
               "decision": step["detail"]["decision"], "step": step}
        if "repairReview" in step["detail"]:
            yield {**step["detail"]["repairReview"], "step": step, "inline": True}


def _settings(group):
    data = {k: v for k, v in group["data"].items() if k in AGGREGATION}
    # A permissive jury can feed a mandatory gate. A recount uses a new
    # VisionAggregate but may not silently drop the original gate's quorum.
    data["requireAllSeats"] = bool(group["data"].get("requireAllSeats") or
                                   group["ballots"]["requireAllSeats"])
    if group["step"]["type"] == PREFIX + "BoundedRepair":
        data.setdefault("tiePolicy", "first")
    return data


def _candidate_ids(items):
    # Two ports can point at the same original. Preserve their positions and
    # the original image IDs without letting the UI select the wrong slot.
    ids = [image["id"] for image in items]
    return [key if ids.count(key) == 1 else f"{key}.{i}" for i, key in enumerate(ids, 1)]


def info(trace):
    items = []
    for group in batches(trace):
        votes = group["ballots"]
        if votes.get("version") != review_guard.VERSION:
            continue
        batch, decision, data = votes["batch"], group["decision"], group["data"]
        keys = _candidate_ids(batch["items"])
        items.append({
            "id": group["id"], "batchId": batch["id"], "stage": votes["reviewStage"],
            "judgeMode": votes["judgeMode"], "judge": votes["node"], "seatCount": len(votes["seats"]),
            "accepted": decision["winner"] is not None, "decision": decision,
            "candidates": [dict({k: image[k] for k in ("id", "node", "sha256", "width", "height")},
                                selectionId=key) for key, image in zip(keys, batch["items"])],
            "rule": data["rule"], "threshold": data["threshold"], "ticketsHash": decision["ticketsHash"],
            "settings": _settings(group),
            "localProfile": votes["judgeData"].get("localProfile", "balanced"),
            "minimumSeats": votes["judgeData"].get("minimumSeats", 1),
            "mapping": votes["mapping"], "seats": votes["seats"],
            "basisHash": votes["basisHash"], "policyHash": decision["policyHash"],
        })
    return items


def _select(groups, params):
    check("batchNode" in params or len(groups) == 1,
          "此运行包含多个评审批次，请从运行详情选择 batchNode。", "review_batch", 409)
    matches = [g for g in groups if g["id"] == params.get("batchNode", g["id"])]
    check(len(matches) == 1, "找不到这次运行中的指定评审批次。", "review_batch", 409)
    group = matches[0]
    batch = group["ballots"]["batch"]
    check(params.get("batchId", batch["id"]) == batch["id"],
          "指定批次编号与历史节点不符，请重新选择。", "review_batch", 409)
    return group


def _plain(batch):
    return {k: v for k, v in batch.items() if k not in ("anonymized", "aliases", "aliasToIndex", "anonItems")}


def _verify(parent, group, archive, startup):
    check(parent["result"]["receipt"]["traceHash"] == digest(parent["trace"]),
          "历史步骤不完整或与回执不一致。", "reuse", 409)
    check(parent["bundle"]["lock"]["implementation"] == startup == implementation(),
          "绘制实现或依赖已变化，请恢复配套版本后核对。", "dependency", 409)
    if parent["state"] == "delivered":
        archive.get(parent["result"]["image"])
    votes = group["ballots"]
    review_guard.verify_votes(votes, archive=archive, body=parent["body"])
    batch, step = votes["batch"], group["step"]
    expected = review_guard.decide(votes, group["data"], repair=not group.get("inline")
                                   and step["type"] == PREFIX + "BoundedRepair")
    check(expected == group["decision"], "该批的规则或原票已变化。", "bad_votes", 409)
    if parent["mode"] == "aggregate":
        check(parent["bundle"]["reuse"] == votes, "复用原票与历史封印不符。", "reuse", 409)
        return
    check((votes["run"], votes["job"]) == (parent["id"], parent["job"]),
          "票据来自其他运行。", "reuse", 409)
    if group.get("inline"):
        check(batch["items"] == [step["detail"]["repairOriginal"]] and
              (batch["run"], batch["job"]) == (parent["id"], parent["job"]),
              "返修作业与复审原件不符。", "reuse", 409)
        return
    steps = {s["id"]: s for s in parent["trace"] if s["status"] == "completed"}
    judge = steps.get(votes["node"])
    check(judge and judge["type"] == PREFIX + "VisionJudge" and judge["outputs"]["ballots"] == votes
          and judge["inputs"]["batch"] == batch and judge["data"] == votes["judgeData"]
          and review_guard.brief_inputs(judge["inputs"]) == votes["basis"],
          "找不到该批对应的原始选片与评审输入。", "reuse", 409)
    if parent["mode"] == "review":
        check(_plain(batch) == parent["bundle"]["reuse"], "复评引用的原件已变化。", "reuse", 409)
    else:
        check((batch["run"], batch["job"]) == (parent["id"], parent["job"]) and
              steps.get(batch["node"], {}).get("outputs", {}).get("batch") == _plain(batch),
              "原候选与历史作业不符。", "reuse", 409)


def _panel(votes, params):
    settings = dict(votes["judgeData"])
    if "models" in params:
        models = params["models"]
        check("profile" not in params and type(models) is list and 1 <= len(models) <= 3
              and all(type(m) is str and m for m in models),
              "换模型评委请提供一至三个本机模型编号，不可同时选择本机模拟。", "review_choice", 409)
        settings.update(judgeMode="model", model=models[0], model2=models[1] if len(models) > 1 else "",
                        model3=models[2] if len(models) > 2 else "", minimumSeats=len(models),
                        requireAllSeats=True)
        # A local-only run has never granted permission to disclose its assessment inputs.
        if votes["judgeMode"] != "model":
            settings.update(usePrompt=False, useRefs=False)
        elif settings.get("useRefs"):
            settings["useRefs"] = any(s.get("input", {}).get("refCount") for s in votes["seats"])
            if settings["useRefs"] and len(models) == 1:
                settings["refsSeats"] = "all"
    else:
        check("profile" in params or votes["judgeMode"] != "model",
              "请指定本机模拟侧重或新的评委模型。更换模型须先预演并确认。", "review_choice", 409)
        settings.update(judgeMode="local_sim", model="", model2="", model3="",
                        localProfile=params.get("profile", settings.get("localProfile", "balanced")))
    return node("VisionJudge", "panel", 516, 0, **settings)


def plan(parent, groups, params, archive, startup):
    group = _select(groups, params)
    _verify(parent, group, archive, startup)
    votes, original = group["ballots"], parent["bundle"]["lock"]
    slot = "batch" if params["mode"] == "review" else "ballots"
    frozen = _plain(votes["batch"]) if slot == "batch" else votes
    keys = _candidate_ids(votes["batch"]["items"])
    if "candidateIds" in params:
        selected = params["candidateIds"]
        check(slot == "batch" and type(selected) is list and 1 <= len(selected) <= 4
              and all(type(v) is str for v in selected) and len(set(selected)) == len(selected),
              "更换评委才可指定一至四张互不重复的历史原件。", "review_batch", 409)
        items = [v for k,v in zip(keys, frozen["items"]) if k in selected]
        check(len(items) == len(selected), "候选不属于该历史批次。", "review_batch", 409)
        keys = [k for k in keys if k in selected]
        frozen = {**frozen, "items": items}
    elif slot == "ballots":
        check("profile" not in params and "models" not in params, "复用原票不能更换评委。")
    if "models" in params:
        check("scene" not in original,
              "本机场景的历史材料不能转给模型。请另开分支预演。", "scene_local", 409)
    if parent.get("orderResolution"):
        providers = archive.providers
        with providers.db.tx(False) as tx:
            semantics.check_live_revocations(providers.db, tx, parent["orderResolution"], [], archive=archive)

    first = {"id": "source", "type": FROZEN, "data": {"fingerprint": digest(frozen)},
             "ui_properties": {"position": {"x": 0, "y": 0}}}
    nodes, edges, basis, snapshot = [first], [], {}, {}
    if slot == "batch":
        panel = _panel(votes, params)
        nodes.extend([node("BlindAnonymize", "blind", 258, 0), panel])
        edges.extend([edge("originals", "source", "batch", "blind", "batch"),
                      edge("anonymous", "blind", "batch", "panel", "batch")])
        for port, flag in (("text", "usePrompt"), ("refs", "useRefs")):
            if panel["data"][flag]:
                check(port in votes["basis"], "原批次缺少评审依据。", "reuse", 409)
                basis[port] = votes["basis"][port]
                edges.append(edge("old_" + port, "source", port, "panel", port))
        if "models" in params:
            snapshot = archive.providers.snapshot({"nodes": [panel], "edges": []})
            check(set(snapshot.get("providers", {})) == {"panel"}
                  and snapshot["providers"]["panel"]["kind"] == "judge",
                  "仅允许新评委，不得重新绘制。", "unapproved", 403)

    options = _settings(group)
    options.update({k: params[k] for k in AGGREGATION if k in params})
    edges += [edge("votes", nodes[-1]["id"], "ballots", "decision", "ballots"),
              edge("chosen", "decision", "image", "delivery", "image")]
    nodes += [node("VisionAggregate", "decision", 774, 0, **options),
              node("Output", "delivery", 1032, 0, reviewed=bool(votes["requireChecks"]))]
    count = review_guard.seat_count(panel["data"]) if slot == "batch" else len(votes["seats"])
    review_guard.check_weights(nodes[-2]["data"], count, "decision")
    document = {"nodes": nodes, "edges": edges}
    meta = {"hash": digest(document), "entry": "source", "exit": "delivery", "assets": {},
            "implementation": startup, "parent": parent["id"], "job": parent["job"],
            "sourceHash": digest(frozen), "slot": slot, "sourcePorts": [slot, *basis], "basis": basis,
            "sourceNode": group["id"], "batchId": votes["batch"]["id"], "parentTickets": digest(votes),
            "requireChecks": votes["requireChecks"], "sourceSelections": keys, "reviewSeatCount": count,
            "candidateHashes": [p["sha256"] for p in (frozen if slot == "batch" else votes["batch"])["items"]],
            **snapshot}
    if "scene" in original:
        meta["scene"] = original["scene"]
    if slot == "batch":
        sources = {digest(r): r for c in frozen["items"] for r in c.get("provenance", [])}
        if sources:
            meta["candidateMaterials"] = list(sources.values())
    return {"graph": document, "lock": meta, "seal": digest(meta), "reuse": frozen, "options": params}
