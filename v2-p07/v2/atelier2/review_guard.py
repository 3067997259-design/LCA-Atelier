"""Opt-in, end-to-end review checks for ordinary NodeTool graphs.

The signed journal remains the source of truth. These hashes connect its original
records, anonymous rasters, ballots, selected edge and the one public PNG.
"""

from __future__ import annotations

from functools import lru_cache
from types import SimpleNamespace

from PIL import Image

from . import experiments
from .catalog import PREFIX
from .common import check, digest, fail, sha, uid

VERSION = "atelier.review/2"
JOINS = {PREFIX + "Merge", PREFIX + "FallbackImage"}
PANELS = {PREFIX + "VisionAggregate", PREFIX + "BoundedRepair"}


def seat_count(config):
    if config.get("judgeMode") == "model":
        return sum(bool(config.get(key)) for key in ("model", "model2", "model3"))
    return max(3 if config.get("localProfile") == "scenario" else 2, config.get("minimumSeats", 1))


def check_weights(data, count, key):
    if count and data["rule"] == "weighted":
        check(any(data[f"seat{i}Weight"] > 0 for i in range(1, count + 1)),
              f"节点 {key} · 前 {count} 席的总权重为零。请给至少一席设置正权重，或选用平均分。",
              "review_weights", 409, node=key)


def validate_weights(nodes, links):
    for key, n in nodes.items():
        if n["type"] in PANELS:
            panel = nodes[links[key, "ballots"][0]]
            if panel["type"] == PREFIX + "VisionJudge":
                check_weights(n["data"], seat_count(panel["data"]), key)


def validate_paths(nodes, links, exit_id):
    """Walk both arms of each merge after module expansion, regardless of the trial's selected arm."""
    def require(ok, key, message):
        check(ok, f"受审交付 · {key} · {message}", "review_path", 409, node=key)

    upstream = {n: [] for n in nodes}
    for (target, _), origin in links.items():
        upstream[target].append(origin)

    @lru_cache(None)
    def text_from_rejection(n, port):
        if port == "fallbackText":
            return True
        # Stop at image boundaries: a corrected draft is allowed, the old rejection text is not.
        return port not in {"image", "batch", "ballots", "refs", "scene"} and any(
            text_from_rejection(a, p) for a, p in upstream[n])

    @lru_cache(None)
    def has_external_picture(n):
        t = nodes[n]["type"]
        return (t == PREFIX + "Generate" or
                (t == PREFIX + "BoundedRepair" and nodes[n]["data"]["enableRepair"]) or
                any(has_external_picture(a) for a, _ in upstream[n]))

    for key, n in nodes.items():
        if (key, "text") not in links or not text_from_rejection(*links[key, "text"]):
            continue
        require(n["type"] != PREFIX + "VisionJudge", key, "盲评不能读取前一批意见，请改接独立的镜头依据。")
        require(n["type"] != PREFIX + "Generate" or not n["data"]["useDraft"], key,
                "历史拒稿仅可用于重新起稿，精修请改接锁定约束与底稿。")

    @lru_cache(None)
    def visit(key):
        n = nodes[key]
        if n["type"] in JOINS:
            for src, _ in upstream[key]:
                visit(src)
            return
        require(n["type"] in PANELS, key, "这条路径末次改图后尚未复核。请接匿名化、视觉评委与汇总。")
        if n["type"] == PREFIX + "BoundedRepair" and n["data"]["enableRepair"]:
            require(bool(n["data"]["rejudgeModel"]), key, "请指定返修复审评委，或关闭自动返修。")
        jury = links[key, "ballots"][0]
        require(nodes[jury]["type"] == PREFIX + "VisionJudge", jury, "须由视觉评委提供可核验的票据。")
        config = nodes[jury]["data"]
        require(config["requireAllSeats"], jury, "请开启必过守门，缺席或非法判词不得放行。")
        batch = links[jury, "batch"][0]
        require(nodes[batch]["type"] == PREFIX + "BlindAnonymize", jury, "候选组需先经过匿名化。")
        if config["judgeMode"] == "model":
            bound = [bool(config[k]) for k in ("model", "model2", "model3")]
            require(bound == sorted(bound, reverse=True) and sum(bound) >= config["minimumSeats"], jury,
                    f"请自席位一开始连续配置至少 {config['minimumSeats']} 席评委。")
        else:
            require(not has_external_picture(batch), jury, "模型绘制的受审候选不可由本机模拟判词放行。")

    visit(links[exit_id, "image"][0])


def thumbnail(im, max_side):
    """Canonical anonymous, metadata-free RGB bytes for model seats."""
    rgb = im.convert("RGB")
    w, h = rgb.size
    if max(w, h) > max_side:
        scale = max_side / max(w, h)
        rgb = rgb.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.Resampling.LANCZOS)
    return experiments._strip_png(rgb)


def verify_batch(batch, archive, body):
    check(batch.get("kind") == "batch" and batch.get("requestHash") == digest(body)
          and 1 <= len(batch.get("items", ())) <= 4, "候选与冻结请求不符。", "reuse", 409)
    originals = batch["items"]
    aliases = [chr(65 + i) for i in range(len(originals))]
    anonymous = batch.get("anonymized", False)
    indexes = batch.get("aliasToIndex") if anonymous else dict(zip(aliases, range(len(aliases))))
    check(type(indexes) is dict and set(indexes) == set(aliases)
          and all(type(i) is int for i in indexes.values())
          and sorted(indexes.values()) == list(range(len(aliases)))
          and (not anonymous or (batch.get("aliases") == aliases and
                                 [a["alias"] for a in batch.get("anonItems", ())] == aliases)),
          "匿名编号与候选顺序不符。", "bad_votes", 409)
    for slot, al in enumerate(aliases):
        record = originals[indexes[al]]
        check((record.get("run"), record.get("job")) == (batch.get("run"), batch.get("job")),
              "候选来自其他运行，不能替换原件。", "reuse", 409)
        original = archive.get(record)
        if record.get("original"):
            archive.original(record["original"], record["raw_size"])
        if anonymous:
            anon = archive.get(batch["anonItems"][slot]["image"])
            check(anon.mode == "RGB" and original.size == anon.size
                  and original.convert("RGB").tobytes() == anon.tobytes(),
                  "匿名图与登记的原件不符。", "bad_votes", 409)
    return aliases, indexes


def brief_inputs(values):
    """Retain only the prompt and ordered references actually used, never a producer's response or trace."""
    out = {}
    if "text" in values:
        out["text"] = {"kind": "text", "text": values["text"]["text"]}
    if "refs" in values:
        out["refs"] = {"kind": "refs", "items": values["refs"]["items"]}
    return out


def seal_votes(ctx, config, votes, inputs, *, node=None):
    """Seal after the seats have returned and before the graph can select anything."""
    batch = votes["batch"]
    basis = brief_inputs(inputs)
    model = votes["judgeMode"] == "model"
    checks = ctx.reviewed or ctx.lock.get("requireChecks", False)
    seats = votes["seats"]
    expected = seat_count(config)
    check(len(seats) == expected and expected >= config.get("minimumSeats", 1),
          "评委席数与预演不符，不能签发判词。", "bad_votes", 409)
    aliases = votes["aliases"]
    evidence = []
    for al in aliases:
        idx = votes["aliasToIndex"][al]
        image = batch["items"][idx]
        sent = sha(thumbnail(ctx.archive.get(image), config.get("maxSide", 1024) if model else 65535))
        evidence.append(dict(alias=al, index=idx + 1, candidateId=image["id"], sha256=image["sha256"], sentSha=sent))
    for seat in seats:
        if seat.get("status") != "ok":
            continue
        if model:
            check(seat.get("input", {}).get("candSha") == [rec["sentSha"] for rec in evidence],
                  "评审实收图与候选匿名顺序不符。", "bad_votes", 409)
        else:
            seat["input"] = {"aliases": aliases, "candSha": [rec["sentSha"] for rec in evidence],
                             "profile": config.get("localProfile", "balanced")}
    votes.update(version=VERSION, run=ctx.run, job=ctx.job, node=node or ctx.current,
                 reviewStage=config.get("reviewStage", "main"), basis=basis, judgeData=config,
                 mapping=evidence, batchHash=digest(batch), basisHash=digest(basis),
                 judgeHash=digest(config), expectedSeats=expected, requireChecks=checks,
                 optionalUnknown=config.get("optionalUnknown", "allow"))
    votes["proof"] = digest(votes)
    ctx.note["reviewVersion"] = VERSION
    return votes


def verify_votes(votes, *, archive=None, body=None):
    check(votes.get("version") == VERSION and votes.get("vision")
          and votes.get("proof") == digest({k: v for k, v in votes.items() if k != "proof"}),
          "旧票缺少完整评审依据或已变化，不能复用。", "bad_votes", 409)
    batch = votes["batch"]
    check(votes["batchHash"] == digest(batch) and votes["basisHash"] == digest(votes["basis"])
          and votes["judgeHash"] == digest(votes["judgeData"])
          and len(votes["seats"]) == votes["expectedSeats"] > 0,
          "候选、评委席、输入或核验规则不匹配。", "bad_votes", 409)
    if archive is not None:
        aliases, indexes = verify_batch(batch, archive, body)
        check(aliases == votes["aliases"] and indexes == votes["aliasToIndex"],
              "匿名票据与原图映射不符。", "bad_votes", 409)
        check([r["alias"] for r in votes["mapping"]] == aliases,
              "匿名收件映射缺项、重复或顺序不符。", "bad_votes", 409)
        size = votes["judgeData"].get("maxSide", 1024) if votes["judgeMode"] == "model" else 65535
        for row in votes["mapping"]:
            image = batch["items"][indexes[row["alias"]]]
            check(row["index"] == indexes[row["alias"]] + 1 and row["sha256"] == image["sha256"]
                  and row["candidateId"] == image["id"]
                  and row["sentSha"] == sha(thumbnail(archive.get(image), size)),
                  "原图与送审顺序不符。", "bad_votes", 409)
        for seat in votes["seats"]:
            if seat.get("status") == "ok":
                supplied = seat.get("input", {})
                check(supplied.get("aliases") == aliases
                      and supplied.get("candSha") == [r["sentSha"] for r in votes["mapping"]],
                      "该席收到的候选图与匿名编号不符。", "bad_votes", 409)
        for ref in votes["basis"].get("refs", {}).get("items", ()):
            image = ref["image"]
            archive.get(image)
            if image.get("original"):
                archive.original(image["original"], image["raw_size"])


def decide(votes, data, *, repair=False):
    verify_votes(votes)
    result = experiments.aggregate_vision_ballots(
        votes, data["rule"], data["threshold"], data.get("tiePolicy", "first" if repair else "reject"),
        reject_all_policy=data.get("rejectAllPolicy", "any" if repair else "majority"),
        require_all_seats=votes["requireAllSeats"] or bool(data.get("requireAllSeats", False)),
        seat_mins={i: data.get(f"seat{i}Min", 0) for i in range(1, 4)},
        seat_weights={i: data.get(f"seat{i}Weight", default) for i, default in enumerate((25, 25, 50), 1)},
    )
    result["policyHash"] = digest([VERSION, votes["judgeHash"], data])
    return result


def repair_vote(ctx, record, brief, refs, rubric, seat, threshold, optional_unknown="allow"):
    """Expose the inline one-seat repair as a separate, review-only history batch."""
    ctx.count("aggregations")
    key = ctx.current + ":repair"
    data = {"rule": "floor", "threshold": threshold, "rejectAllPolicy": "any", "tiePolicy": "reject"}
    config = {"judgeMode": "model", "reviewStage": "repair", "requireAllSeats": True,
              "model": ctx.nodes[ctx.current]["data"]["rejudgeModel"],
              "rubric": rubric, "usePrompt": True, "useRefs": refs is not None, "refsSeats": "all",
              "maxSide": 1024, "refMaxSide": 1280, "optionalUnknown": optional_unknown}
    batch = dict(kind="batch", id=uid(), run=ctx.run, job=ctx.job, node=key,
                 requestHash=digest(ctx.body), items=[record])
    values = {"text": brief, **({"refs": refs} if refs is not None else {})}
    votes = seal_votes(ctx, config, dict(kind="ballots", vision=True, judgeMode="model", aliases=["A"],
                                        aliasToIndex={"A": 0}, requireAllSeats=True, batch=batch, seats=[seat]),
                       values, node=key)
    decision = decide(votes, data)
    ctx.note["repairReview"] = {"id": key, "data": data, "ballots": votes, "decision": decision}
    if decision["winner"] is None:
        return {"kind": "rejected", "reason": decision["reason"] + " " + seat.get("reasons", {}).get("A", "")}
    return record


def accepted(ctx, source):
    """Reconstruct the live winner by following the selected edges, even through nested fallback joins."""
    trace = {step["id"]: step for step in ctx.trace}
    incoming = {(e["target"], e["targetHandle"]): e["source"] for e in ctx.graph["edges"]}
    key = incoming[ctx.current, "image"]
    path = []
    while key in trace:
        step = trace[key]
        check(step["status"] == "completed" and step["outputs"].get("image") == source,
              "交付路径的候选原件与实际输出不同。", "review_mismatch", 409)
        if step["type"] in JOINS:
            selected = step["detail"].get("selected")
            check(step["inputs"].get(selected) == source,
                  "条件汇合与记录的入选分支不符。", "review_mismatch", 409)
            if step["type"] == PREFIX + "FallbackImage" and selected == "fallback":
                check(step["inputs"]["primary"]["kind"] == "rejected",
                      "主线尚未明确拒绝，不能切换兜底。", "review_mismatch", 409)
            path.append({"node": key, "selected": selected})
            key = incoming[key, selected]
            continue
        if step["type"] not in PANELS:
            break
        repaired = step["detail"].get("repaired", False)
        check(not repaired or "repairReview" in step["detail"],
              "返修后没有独立复审，不能交付。", "review_mismatch", 409)
        if repaired:
            review = step["detail"]["repairReview"]
            votes, decision, policy = review["ballots"], review["decision"], review["data"]
        else:
            votes, decision, policy = step["inputs"]["ballots"], step["detail"]["decision"], step["data"]
        verify_votes(votes, archive=ctx.archive, body=ctx.body)
        if ctx.item["mode"] == "aggregate":
            check(ctx.item["bundle"]["reuse"] == votes, "复用票据与历史批次不符。", "review_mismatch", 409)
        else:
            check((votes["run"], votes["job"]) == (ctx.run, ctx.job)
                  and (repaired or trace.get(votes["node"], {}).get("outputs", {}).get("ballots") == votes),
                  "选中票据并非本次送审记录。", "review_mismatch", 409)
        check(votes["requireChecks"] and votes["requireAllSeats"] and decision["winner"] is not None
              and decision == decide(votes, policy, repair=step["type"] == PREFIX + "BoundedRepair" and not repaired)
              and source == votes["batch"]["items"][decision["winner"] - 1],
              "最终候选未通过对应原件和规则的检查。", "review_mismatch", 409)
        return {"version": VERSION, "node": key, "judge": votes["node"], "stage": votes["reviewStage"],
                "batch": votes["batch"]["id"], "candidate": source["id"], "alias": decision["winnerAlias"],
                "ticketsHash": decision["ticketsHash"], "policyHash": decision["policyHash"],
                "original": source["sha256"], "path": list(reversed(path))}
    fail("交付前缺少对应原件的有效末审，请检查被跳过的分支。", "review_mismatch", 409)


def verify_probe(record, archive):
    """Re-read actual originals and the selected path at both preflight and publication."""
    graph = record["bundle"]["graph"]
    exit_id = record["bundle"]["lock"]["exit"]
    if not any(n["id"] == exit_id and n["data"].get("reviewed") for n in graph["nodes"]):
        return
    receipt = record["result"]["receipt"]
    check(receipt.get("traceHash") == digest(record["trace"]),
          "试跑记录与末审回执不符，请重新试跑。", "probe", 409)
    steps = {step["id"]: step for step in record["trace"] if step["status"] == "completed"}
    check(exit_id in steps, "缺少试跑交付口。", "probe", 409)
    for step in steps.values():
        if step["type"] in PANELS:
            votes = step["inputs"]["ballots"]
            verify_votes(votes, archive=archive, body=record["body"])
            check(step["detail"]["decision"] == decide(
                votes, step["data"], repair=step["type"] == PREFIX + "BoundedRepair"),
                "试跑裁决与原票或规则不符。", "probe", 409)
            if step["detail"].get("repairReview"):
                review = step["detail"]["repairReview"]
                verify_votes(review["ballots"], archive=archive, body=record["body"])
                check(review["decision"] == decide(review["ballots"], review["data"]),
                      "返修原票与裁决不符。", "probe", 409)
    ctx = SimpleNamespace(current=exit_id, graph=graph, trace=record["trace"], archive=archive,
                          body=record["body"], item=record, run=record["id"], job=record["job"])
    source = steps[exit_id]["inputs"]["image"]
    final = accepted(ctx, source)
    final["delivery"] = archive.verify_delivery(source, record["result"]["image"], public=False)
    check(receipt.get("finalReview") == final, "试跑原件与最终评审回执不匹配。", "probe", 409)
