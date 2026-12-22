"""M2.7 Blind Review (E1), Controlled Workflow Experiments (E2), Multi-Candidate Batches (E3),
and Replaceable Multimodal Vision Judge Helpers (E4).
"""
from __future__ import annotations

from io import BytesIO
import random
import statistics
import threading
from typing import Any

from PIL import Image

from .common import (
    RUN_ID,
    Fault,
    check,
    digest,
    encode,
    fail,
    fields,
    identifier,
    parse,
    sha,
    text_value,
    uid,
    utc,
)
from .provider_data import bounded, store, update, verified


def _strip_png(image: Image.Image) -> bytes:
    """Re-encode a clean metadata-free RGB PNG so blind images leak zero provenance."""
    clean = Image.new("RGB", image.size)
    clean.paste(image.convert("RGB"))
    buf = BytesIO()
    clean.save(buf, "PNG", compress_level=6)
    return buf.getvalue()


def _blind_row(db, raw) -> dict:
    row = verified(db, "blind_reviews", raw)
    payload = parse(row.pop("payload"))
    return {**payload, **row}


def _ballot_row(db, raw) -> dict:
    row = verified(db, "blind_ballots", raw)
    payload = parse(row.pop("payload"))
    return {**payload, **row}


def _exp_row(db, raw) -> dict:
    row = verified(db, "experiments", raw)
    payload = parse(row.pop("payload"))
    return {**payload, **row}


class ExperimentLab:
    """Manage E1 blind reviews, E2 A/B/C comparisons, and E3 multi-candidate batches."""

    def __init__(self, db, archive, studio):
        self.db = db
        self.archive = archive
        self.studio = studio

    # ------------------------------------------------------------------
    # E1: Blind Review of Existing Delivered Runs (0 new draws/requests)
    # ------------------------------------------------------------------

    def list_blind(self) -> dict:
        with self.db.tx(False) as tx:
            rows = [_blind_row(self.db, r) for r in tx.execute("SELECT * FROM blind_reviews ORDER BY rowid DESC LIMIT 50")]
            out = []
            for r in rows:
                ballots = [_ballot_row(self.db, b) for b in tx.execute("SELECT * FROM blind_ballots WHERE review_id=?", (r["id"],))]
                out.append({
                    "id": r["id"], "status": r["status"], "question": r["question"],
                    "created": r["created"], "updated": r["updated"],
                    "seats": r["seats"], "votedSeats": sorted(b["seat"] for b in ballots),
                    "itemCount": len(r["items"]), "rubric": r["rubric"],
                })
            return {"reviews": out}

    def create_blind(self, params: dict) -> dict:
        fields(params, ["question", "runs", "seats", "rubric", "seed"], ["question", "runs"])
        question = text_value(params["question"], 400, "评审问题", lines=True).strip()
        run_ids = params["runs"]
        check(type(run_ids) is list and 2 <= len(run_ids) <= 3 and all(type(x) is str for x in run_ids)
              and len(set(run_ids)) == len(run_ids),
              "盲评需选择 2–3 笔不重复的已交付运行。")
        seats = params.get("seats") or ["seat_a", "seat_b"]
        check(type(seats) is list and 1 <= len(seats) <= 4 and all(type(x) is str for x in seats)
              and len(set(seats)) == len(seats),
              "评审席位需 1–4 个不重复标识。")
        seats = [identifier(s, "评审席位") for s in seats]
        rubric = params.get("rubric") or ["身份一致", "镜头构图", "氛围表现"]
        check(type(rubric) is list and 1 <= len(rubric) <= 6, "评分维度需 1–6 项。")
        rubric = [text_value(x, 32, "评分维度").strip() for x in rubric]
        check(len(set(rubric)) == len(rubric), "评分维度不能重复。")
        seed = bounded(params.get("seed", int(uid()[:6], 16) % 100000), 0, 2_147_483_647, "盲评种子")

        entries = []
        for rid in run_ids:
            check(type(rid) is str and RUN_ID.fullmatch(rid), "运行号无效")
            item = self.db.item(rid)
            check(item["state"] == "delivered" and item["result"] and item["result"].get("image"),
                  f"运行 {rid} 尚未交付图片，无法加入盲评。", "not_ready", 409)
            im = self.archive.get(item["result"]["image"])
            clean_bytes = _strip_png(im)
            clean_sha = sha(clean_bytes)
            # Store stripped blind PNG in archive so download NEVER leaks original PNG chunks or filename
            blind_rec = self.archive.put(Image.open(BytesIO(clean_bytes)))
            # Gather hidden provenance (NEVER returned until unblinded!)
            actions = self.studio.providers.actions(rid)
            models = sorted({a["spec"].get("model", "") for a in actions if a.get("spec")})
            entries.append({
                "run": rid,
                "flow": item["flow"],
                "rev": item["rev"],
                "mode": item["mode"],
                "created": item["created"],
                "models": models,
                "origSha256": item["result"]["image"]["sha256"],
                "blindImage": blind_rec,
                "blindSha256": clean_sha,
            })

        rng = random.Random(seed)
        order = list(range(len(entries)))
        rng.shuffle(order)
        aliases = ["A", "B", "C"][:len(entries)]
        items = []
        for alias, idx in zip(aliases, order):
            items.append({"alias": alias, **entries[idx]})

        # Per-seat independent viewing order so seats cannot even infer order from position
        seat_orders = {}
        for s in seats:
            so = list(aliases)
            random.Random(f"{seed}:{s}").shuffle(so)
            seat_orders[s] = so

        rid_new = uid()
        now = utc()
        payload = {
            "question": question,
            "rubric": rubric,
            "seats": seats,
            "seatOrders": seat_orders,
            "seed": seed,
            "items": items,
            "unblindedAt": None,
            "note": "同机人工分席仅用于独立记录不同评审视角，不冒充独立真实评委；盲审无法隐藏画面内容本身的风格线索。",
        }
        with self.db.tx() as tx:
            store(self.db, tx, "blind_reviews", dict(
                id=rid_new, created=now, updated=now, status="open", payload=encode(payload)
            ))
        return self.get_blind(rid_new)

    def get_blind(self, review_id: str, *, seat: str | None = None) -> dict:
        check(type(review_id) is str and RUN_ID.fullmatch(review_id), "盲评 ID 无效")
        with self.db.tx(False) as tx:
            raw = tx.execute("SELECT * FROM blind_reviews WHERE id=?", (review_id,)).fetchone()
            check(raw is not None, "未找到该盲评会话", "not_found", 404)
            rev = _blind_row(self.db, raw)
            ballots = [
                _ballot_row(self.db, b)
                for b in tx.execute("SELECT * FROM blind_ballots WHERE review_id=? ORDER BY seat", (review_id,))
            ]
        unblinded = rev["status"] == "unblinded"
        voted_seats = {b["seat"] for b in ballots}

        if seat is not None:
            check(seat in rev["seats"], f"席位 {seat} 不在本次盲评中", "invalid")

        # STRICT BLIND ISOLATION: before unblinding, strip run/flow/model/created/origSha256!
        # AND an unvoted seat CANNOT see other seats' ballots!
        view_order = rev["seatOrders"].get(seat, [i["alias"] for i in rev["items"]]) if seat else [i["alias"] for i in rev["items"]]
        by_alias = {i["alias"]: i for i in rev["items"]}
        public_items = []
        for al in view_order:
            it = by_alias[al]
            entry = {
                "alias": al,
                "imageUrl": f"/api/blind/{review_id}/image/{al}",
                "width": it["blindImage"]["width"],
                "height": it["blindImage"]["height"],
            }
            if unblinded:
                entry.update({
                    "run": it["run"], "flow": it["flow"], "rev": it["rev"],
                    "mode": it["mode"], "created": it["created"], "models": it["models"],
                    "origSha256": it["origSha256"],
                })
            public_items.append(entry)

        # Seat selection is a view, not authentication. Switching back to a voted
        # seat must not expose that ballot to a reviewer sharing the device.
        visible_ballots = ballots if unblinded else []

        summary = None
        if unblinded:
            agg = {}
            for it in rev["items"]:
                al = it["alias"]
                totals = []
                for b in ballots:
                    sc = b["scores"].get(al, {})
                    if sc:
                        totals.append(sum(sc.values()) / len(sc))
                agg[al] = {
                    "alias": al, "run": it["run"], "flow": it["flow"], "models": it["models"],
                    "meanScore": round(statistics.mean(totals), 2) if totals else None,
                    "adoptedVotes": sum(1 for b in ballots if b.get("decision") == al),
                    "rejectAllVotes": sum(1 for b in ballots if b.get("decision") == "reject_all"),
                }
            summary = {
                "byAlias": agg,
                "allRejected": bool(ballots) and all(b.get("decision") == "reject_all" for b in ballots),
                "newDraws": 0,
                "newExternalRequests": 0,
            }

        return {
            "id": rev["id"], "status": rev["status"], "question": rev["question"],
            "rubric": rev["rubric"], "seats": rev["seats"], "votedSeats": sorted(voted_seats),
            "seat": seat, "items": public_items, "ballots": visible_ballots,
            "unblinded": unblinded, "unblindedAt": rev.get("unblindedAt"),
            "summary": summary, "note": rev.get("note", ""),
            "created": rev["created"], "updated": rev["updated"],
        }

    def blind_image(self, review_id: str, alias: str) -> bytes:
        check(type(review_id) is str and RUN_ID.fullmatch(review_id), "盲评 ID 无效")
        check(alias in ("A", "B", "C"), "匿名代号无效", "not_found", 404)
        with self.db.tx(False) as tx:
            raw = tx.execute("SELECT * FROM blind_reviews WHERE id=?", (review_id,)).fetchone()
            check(raw is not None, "未找到该盲评会话", "not_found", 404)
            rev = _blind_row(self.db, raw)
        item = next((i for i in rev["items"] if i["alias"] == alias), None)
        check(item is not None, "未找到对应匿名候选图", "not_found", 404)
        return self.archive.data(item["blindImage"])

    def vote_blind(self, params: dict) -> dict:
        fields(params, ["review_id", "seat", "scores", "ranking", "decision", "reasons", "comment"],
               ["review_id", "seat", "scores", "decision"])
        rid = params["review_id"]
        check(type(rid) is str and RUN_ID.fullmatch(rid), "盲评 ID 无效")
        seat = identifier(params["seat"], "评审席位")
        with self.db.tx() as tx:
            raw = tx.execute("SELECT * FROM blind_reviews WHERE id=?", (rid,)).fetchone()
            check(raw is not None, "未找到该盲评会话", "not_found", 404)
            rev = _blind_row(self.db, raw)
            check(rev["status"] == "open", "该盲评已揭盲，不可再改票。", "settled", 409)
            check(seat in rev["seats"], f"席位 {seat} 不在本次盲评中", "invalid")
            aliases = [i["alias"] for i in rev["items"]]
            scores = params["scores"]
            check(type(scores) is dict and set(scores) == set(aliases), "需为每个匿名候选打分")
            clean_scores = {}
            for al in aliases:
                dim_map = scores[al]
                check(type(dim_map) is dict and set(dim_map) == set(rev["rubric"]), f"候选 {al} 缺少评分维度")
                clean_scores[al] = {d: bounded(dim_map[d], 0, 100, f"{al}.{d}") for d in rev["rubric"]}
            decision = params["decision"]
            check(decision in (*aliases, "reject_all"), "采用决定须为候选代号或 reject_all")
            ranking = params.get("ranking") or sorted(
                aliases, key=lambda a: -sum(clean_scores[a].values())
            )
            check(type(ranking) is list and all(type(x) is str for x in ranking)
                  and set(ranking) == set(aliases) and len(ranking) == len(aliases),
                  "排序须包含全部候选代号")
            reasons = params.get("reasons")
            check(type(reasons) is dict and set(aliases) <= set(reasons) <= {*aliases, "overall"},
                  "请为每张候选图说明采用或落选理由。")
            clean_reasons = {k: text_value(v, 300, "理由", empty=k == "overall", lines=True)
                             for k, v in reasons.items()}
            comment = text_value(params.get("comment", ""), 400, "总评", empty=True, lines=True)
            payload = {
                "scores": clean_scores, "ranking": ranking, "decision": decision,
                "reasons": clean_reasons, "comment": comment,
            }
            existing = tx.execute("SELECT 1 FROM blind_ballots WHERE review_id=? AND seat=?", (rid, seat)).fetchone()
            check(existing is None, f"席位 {seat} 已投过票，不可重复覆盖。", "duplicate", 409)
            store(self.db, tx, "blind_ballots", dict(
                review_id=rid, seat=seat, created=utc(), payload=encode(payload)
            ))
        return self.get_blind(rid, seat=seat)

    def unblind(self, params: dict) -> dict:
        fields(params, ["id"], ["id"])
        rid = params["id"]
        check(type(rid) is str and RUN_ID.fullmatch(rid), "盲评 ID 无效")
        with self.db.tx() as tx:
            raw = tx.execute("SELECT * FROM blind_reviews WHERE id=?", (rid,)).fetchone()
            check(raw is not None, "未找到该盲评会话", "not_found", 404)
            rev = _blind_row(self.db, raw)
            if rev["status"] != "unblinded":
                voted = {r[0] for r in tx.execute("SELECT seat FROM blind_ballots WHERE review_id=?", (rid,))}
                check(set(rev["seats"]).issubset(voted), "需所有评审席位完成投票后才能揭盲。", "vote_required", 409)
                row = verified(self.db, "blind_reviews", raw)
                payload = parse(row["payload"])
                payload["unblindedAt"] = utc()
                update(self.db, tx, "blind_reviews", row, status="unblinded", updated=utc(), payload=encode(payload))
        return self.get_blind(rid)

    # ------------------------------------------------------------------
    # E2: Controlled A/B/C Workflow Comparison Experiment
    # ------------------------------------------------------------------

    def list_experiments(self) -> dict:
        with self.db.tx(False) as tx:
            rows = [_exp_row(self.db, r) for r in tx.execute("SELECT * FROM experiments ORDER BY rowid DESC LIMIT 50")]
        return {"experiments": rows}

    def get_experiment(self, exp_id: str) -> dict:
        check(type(exp_id) is str and RUN_ID.fullmatch(exp_id), "实验 ID 无效")
        with self.db.tx(False) as tx:
            raw = tx.execute("SELECT * FROM experiments WHERE id=?", (exp_id,)).fetchone()
            check(raw is not None, "未找到实验记录", "not_found", 404)
            exp = _exp_row(self.db, raw)
        if exp["kind"] == "batch":
            # Refresh live child states cleanly
            children = []
            for cid in exp.get("childRuns", []):
                try:
                    c = self.studio.status(cid)
                    children.append({
                        "run": cid, "state": c["state"], "ready": c["ready"],
                        "width": c.get("width"), "height": c.get("height"), "sha256": c.get("sha256"),
                        "error": c.get("error"),
                    })
                except Fault:
                    children.append({"run": cid, "state": "missing"})
            exp["childrenStatus"] = children
            exp["deliveredCount"] = sum(1 for c in children if c["state"] == "delivered")
            exp["failedCount"] = sum(1 for c in children if c["state"] in ("failed", "rejected", "missing"))
            exp["unknownCount"] = sum(1 for c in children if c["state"] == "unknown")
            exp["pendingCount"] = sum(1 for c in children if c["state"] in ("queued", "running"))
        return exp

    def create_ab(self, params: dict) -> dict:
        """Create a controlled E2 comparison grouping existing runs across routes (0 new draws)."""
        fields(params, ["name", "problem", "routes", "rule", "threshold", "budgetNote"], ["name", "problem", "routes"])
        name = text_value(params["name"], 80, "实验名称").strip()
        problem = text_value(params["problem"], 400, "固定题目", lines=True).strip()
        routes = params["routes"]
        check(type(routes) is list and 2 <= len(routes) <= 4, "对照实验需 2–4 条路线。")
        rule = params.get("rule", "mean")
        check(rule in ("mean", "median", "floor"), "路线实验支持平均、中位或最低分。分席加权请在视觉评审批次中使用。")
        threshold = bounded(params.get("threshold", 50), 0, 100, "通过门槛")

        records = []
        for idx, entry in enumerate(routes):
            check(type(entry) is dict, "路线条目须为对象")
            fields(entry, ["label", "routeKind", "run", "scores", "adopted", "manualInterventions"],
                   ["label", "routeKind", "run"])
            rid = entry["run"]
            check(type(rid) is str and RUN_ID.fullmatch(rid), "路线运行号无效")
            check(not any(r["run"] == rid for r in records), "同一运行不能重复作为对照路线。")
            check(type(entry.get("adopted", False)) is bool, "采用状态须使用布尔值。")
            item = self.db.item(rid, trace=True)
            actions = self.studio.providers.actions(rid)
            total_ms = sum(int(s.get("ms", 0)) for s in item.get("trace", []))
            scores = entry.get("scores")
            if scores is None:
                scores = []
            check(type(scores) is list and all(type(x) in (int, float) and 0 <= x <= 100 for x in scores),
                  "评分须为 0–100 数值列表")
            records.append({
                "slot": chr(65 + idx),
                "label": text_value(entry["label"], 64, "路线名"),
                "routeKind": text_value(entry["routeKind"], 32, "路线类型"),
                "run": rid, "flow": item["flow"], "rev": item["rev"],
                "state": item["state"], "deliverable": item["state"] == "delivered",
                "scores": scores, "adopted": bool(entry.get("adopted", False)),
                "manualInterventions": bounded(entry.get("manualInterventions", 0), 0, 2147483647, "人工介入次数"),
                "latencyMs": total_ms,
                "externalActions": len(actions),
                "costSource": "本地免费合成（0 费用）" if not actions else f"隔离账本记录 {len(actions)} 次外部动作（真实费用未知）",
            })

        metrics = self._compute_ab_metrics(records, rule, threshold)
        eid = uid()
        now = utc()
        payload = {
            "name": name, "problem": problem, "rule": rule, "threshold": threshold,
            "budgetNote": text_value(params.get("budgetNote", "成本未知 / 本地离线合成"), 120, "预算说明", empty=True),
            "routes": records, "metrics": metrics, "reaggregateCount": 0, "newDrawsSinceCreate": 0,
        }
        with self.db.tx() as tx:
            store(self.db, tx, "experiments", dict(
                id=eid, created=now, updated=now, kind="ab", status="active", payload=encode(payload)
            ))
        return self.get_experiment(eid)

    @staticmethod
    def _compute_ab_metrics(records: list[dict], rule: str, threshold: int) -> dict:
        fn = {"mean": statistics.mean, "median": statistics.median, "floor": min}[rule]
        scored = []
        for r in records:
            val = round(float(fn(r["scores"])), 2) if r["scores"] else None
            passed = val is not None and val >= threshold and r["deliverable"]
            scored.append({**r, "aggregateScore": val, "passed": passed})
        generated = len(records)
        deliverable = sum(1 for r in records if r["deliverable"])
        reviewed = sum(1 for r in records if r["deliverable"] and r["scores"])
        adopted = sum(1 for r in records if r["deliverable"] and r["scores"] and r["adopted"])
        rejected = sum(1 for r in records if r["state"] == "rejected")
        unknown = sum(1 for r in records if r["state"] == "unknown")
        winner = None
        eligible = [s for s in scored if s["passed"]]
        if eligible:
            eligible.sort(key=lambda s: (-s["aggregateScore"], s["slot"]))
            winner = eligible[0]["slot"]
        return {
            "rule": rule, "threshold": threshold, "winnerSlot": winner,
            "counts": {
                "generated": generated, "deliverable": deliverable, "reviewed": reviewed,
                "adopted": adopted, "rejected": rejected, "unknown": unknown,
                "manualInterventions": sum(r["manualInterventions"] for r in records),
            },
            "adoptionRate": round(adopted / reviewed, 4) if reviewed else "分母为零（尚未完成人工采用评估）",
            "costPerAdopted": "成本未知（未发生真实供应商计费）",
            "anonymousTable": [
                {"slot": s["slot"], "aggregateScore": s["aggregateScore"], "passed": s["passed"],
                 "deliverable": s["deliverable"], "latencyMs": s["latencyMs"], "costSource": s["costSource"]}
                for s in scored
            ],
        }

    def reaggregate_ab(self, params: dict) -> dict:
        """Re-aggregate an E2 experiment under a new rule/threshold with ZERO new draws or model calls."""
        fields(params, ["id", "rule", "threshold"], ["id", "rule", "threshold"])
        eid = params["id"]
        check(type(eid) is str and RUN_ID.fullmatch(eid), "实验 ID 无效")
        rule = params["rule"]
        check(rule in ("mean", "median", "floor"), "路线实验支持平均、中位或最低分。分席加权请在视觉评审批次中使用。")
        threshold = bounded(params["threshold"], 0, 100, "通过门槛")
        with self.db.tx() as tx:
            raw = tx.execute("SELECT * FROM experiments WHERE id=?", (eid,)).fetchone()
            check(raw is not None, "未找到实验", "not_found", 404)
            row = verified(self.db, "experiments", raw)
            check(row["kind"] == "ab", "仅对照实验支持重汇总")
            payload = parse(row["payload"])
            payload["rule"] = rule
            payload["threshold"] = threshold
            payload["metrics"] = self._compute_ab_metrics(payload["routes"], rule, threshold)
            payload["reaggregateCount"] = int(payload.get("reaggregateCount", 0)) + 1
            payload["newDrawsSinceCreate"] = 0
            update(self.db, tx, "experiments", row, updated=utc(), payload=encode(payload))
        return self.get_experiment(eid)

    # ------------------------------------------------------------------
    # E3: Controlled Multi-Candidate Batch (Parent Budget + Isolated Sub-Runs)
    # ------------------------------------------------------------------

    def create_batch(self, params: dict) -> dict:
        """Orchestrate 2–3 isolated single-image child preview runs under one parent budget cap.

        Never modifies public /v1/renders single-image delivery.
        """
        fields(params, ["name", "flow", "rev", "body", "count", "maxParallel", "parentBudgetCap",
                        "approvals", "quickRun", "acceptCost", "acceptOutput"],
               ["name", "flow", "rev", "body", "count"])
        name = text_value(params["name"], 80, "批次名称").strip()
        count = bounded(params["count"], 2, 3, "候选数量")
        max_parallel = bounded(params.get("maxParallel", 1), 1, 2, "批次并发上限")
        budget_cap = bounded(params.get("parentBudgetCap", count), 1, 6, "父预算上限")
        check(count <= budget_cap, f"候选数 {count} 超过父预算上限 {budget_cap}。", "budget", 429)

        doc = self.db.current(params["flow"], params["rev"])
        body = params["body"]
        check(type(body) is dict and "request" in body, "批次意图须包含有效请求体")
        approvals = params.get("approvals", [])
        parent_id = uid()
        check(type(approvals) is list, "批次授权须为列表。")
        check(not params.get("quickRun"), "批排不支持智能直跑，外发请逐单预演授权。", "approval", 409)
        check(not approvals or (len(approvals) == count and all(type(a) is str and a for a in approvals)
                                and len(set(approvals)) == count), "请为每份候选提供独立的试跑授权。", "approval", 409)
        # One common intent, separately preflighted per child. No implicit consent from
        # the parent cap, no quick run, and no permits in the persisted experiment.
        consent = {key: params[key] for key in ("acceptCost", "acceptOutput") if key in params}
        check(not consent or approvals, "确认外发前，请为每份候选分别预演并提供授权。", "approval", 409)
        gate = threading.BoundedSemaphore(max_parallel)
        sub_keys = [f"batch.{parent_id[:12]}.c{idx}" for idx in range(1, count + 1)]
        now = utc()
        payload = {
            "name": name, "flow": doc["id"], "rev": doc["rev"],
            "intentHash": digest(body), "count": count, "maxParallel": max_parallel,
            "parentBudgetCap": budget_cap, "plannedActions": 0, "subKeys": sub_keys, "childRuns": [],
            "decision": "pending", "boundary": "仅支持作者受控实验批排，公开 /v1/renders 仍严格保持每单一张交付图。",
        }
        with self.db.tx() as tx:
            store(self.db, tx, "experiments", dict(
                id=parent_id, created=now, updated=now, kind="batch", status="submitting", payload=encode(payload)
            ))

        def link_child(tx, item):
            raw = tx.execute("SELECT * FROM experiments WHERE id=?", (parent_id,)).fetchone()
            row = verified(self.db, "experiments", raw)
            check(row["status"] == "submitting", "批次已停止接单。", "settled", 409)
            current = parse(row["payload"])
            if item["bundle"]["lock"].get("providers"):
                cost = tx.execute("SELECT count(*) FROM external_actions WHERE run=?", (item["id"],)).fetchone()[0]
                check(current["plannedActions"] + cost * (count - len(current["childRuns"])) <= budget_cap,
                      "本批次外发总动作数超过父预算上限。", "budget", 429)
                current["plannedActions"] += cost
            fingerprint = digest([item["bundle"]["seal"], item.get("orderResolution")])
            check(current.setdefault("inputSeal", fingerprint) == fingerprint,
                  "批次内工作流、参考或接收方发生变化，已停止接单。", "conflict", 409)
            current["childRuns"].append(item["id"])
            update(self.db, tx, "experiments", row, updated=utc(), payload=encode(current))

        failure = None
        for idx in range(count):
            trial_params: dict[str, Any] = {
                "flow": doc["id"], "rev": doc["rev"], "request": body["request"],
            }
            if "schema" in body:
                trial_params["sceneBody"] = body
            elif "context" in body:
                trial_params["context"] = body["context"]
            if idx < len(approvals) and approvals[idx]:
                trial_params["approval"] = approvals[idx]
                trial_params.update(consent)
            try:
                self.studio.preview(trial_params, on_accept=link_child, gate=gate)
            except Fault as err:
                failure = {"slot": idx + 1, "code": err.code, "error": err.body.get("error", "子单提交未完成")}
                break

        with self.db.tx() as tx:
            raw = tx.execute("SELECT * FROM experiments WHERE id=?", (parent_id,)).fetchone()
            row = verified(self.db, "experiments", raw)
            if row["status"] == "submitting":
                current = parse(row["payload"])
                status = "running"
                if failure is not None:
                    current["submissionError"] = failure
                    status = "partial" if current["childRuns"] else "failed"
                update(self.db, tx, "experiments", row, status=status, updated=utc(), payload=encode(current))
        return self.get_experiment(parent_id)

    def cancel_batch(self, params: dict) -> dict:
        fields(params, ["id"], ["id"])
        eid = params["id"]
        check(type(eid) is str and RUN_ID.fullmatch(eid), "批次 ID 无效")
        providers = self.studio.providers
        with providers.send_lock, self.db.tx() as tx:
            raw = tx.execute("SELECT * FROM experiments WHERE id=?", (eid,)).fetchone()
            check(raw is not None, "未找到批次", "not_found", 404)
            row = verified(self.db, "experiments", raw)
            check(row["kind"] == "batch", "仅多候选批次支持取消子单")
            check(row["status"] not in ("decided", "rejected"), "批次已有最终决定。", "settled", 409)
            payload = parse(row["payload"])
            cancelled = set(payload.get("cancelledChildren", []))
            for cid in payload["childRuns"]:
                child = self.db._item(tx, cid)
                if cid in cancelled or child["state"] not in ("queued", "running"):
                    continue
                if child["state"] == "queued":
                    self.db._finish(tx, cid, {"state": "failed", "code": "cancelled", "error": "批次已取消。"})
                    cancelled.add(cid)
                elif child["bundle"]["lock"].get("providers"):
                    pending = tx.execute("SELECT * FROM external_actions WHERE run=? AND state='reserved'", (cid,)).fetchall()
                    for action in pending:
                        providers._transition(tx, action, "released", fault=encode({"code": "cancel"}))
                    providers.audit(tx, cid, "cancel", {"note": "batch_cancel"})
                    if pending:
                        cancelled.add(cid)
            payload["cancelledChildren"] = sorted(cancelled)
            update(self.db, tx, "experiments", row, status="cancelled", updated=utc(), payload=encode(payload))
        return self.get_experiment(eid)

    def decide_batch(self, params: dict) -> dict:
        """Record final adopt or reject_all decision for an E3 batch (reject_all delivers 0 images)."""
        fields(params, ["id", "decision", "reason"], ["id", "decision"])
        eid = params["id"]
        check(type(eid) is str and RUN_ID.fullmatch(eid), "批次 ID 无效")
        with self.db.tx() as tx:
            raw = tx.execute("SELECT * FROM experiments WHERE id=?", (eid,)).fetchone()
            check(raw is not None, "未找到批次", "not_found", 404)
            row = verified(self.db, "experiments", raw)
            check(row["kind"] == "batch" and row["status"] in ("running", "partial", "cancelled"),
                  "批次尚未完成接单或已决定。", "settled", 409)
            payload = parse(row["payload"])
            decision = params["decision"]
            check(decision == "reject_all" or decision in payload["childRuns"], "决定须为子单运行号或 reject_all")
            for cid in payload["childRuns"]:
                child = self.db._item(tx, cid)
                check(child["state"] not in ("queued", "running"), "请先等待子单结束或取消批次。", "busy", 409)
                if cid == decision:
                    check(child["state"] == "delivered", "仅可采用已交付子单。", "no_delivery", 409)
                    self.archive.data(child["result"]["image"])
            payload["decision"] = decision
            payload["decisionReason"] = text_value(params.get("reason", ""), 240, "决定理由", empty=True)
            status = "rejected" if decision == "reject_all" else "decided"
            update(self.db, tx, "experiments", row, status=status, updated=utc(), payload=encode(payload))
        return self.get_experiment(eid)


# ----------------------------------------------------------------------
# E4: Structured Multimodal Vision Judge Verdict Parser & Aggregator
# ----------------------------------------------------------------------

def parse_vision_verdict(raw_text: str, aliases: list[str], *, require_checks=False) -> dict:
    """Strictly parse structured JSON verdict from a multimodal vision judge model."""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 3 and lines[-1].strip() == "```":
            cleaned = "\n".join(lines[1:-1]).strip()
    obj = parse(cleaned)
    check(type(obj) is dict and "scores" in obj and set(obj) <= {"scores", "reasons", "rejectAll", "checks"}
          and type(obj.get("rejectAll", False)) is bool, "视觉评委判词字段或类型无效", "judge_malformed", 409)
    scores = obj["scores"]
    check(type(scores) is dict and set(scores) == set(aliases), "视觉评委打分集合与候选代号不匹配", "judge_malformed", 409)
    clean_scores = {}
    for al in aliases:
        v = scores[al]
        check(type(v) in (int, float) and 0 <= v <= 100, f"候选 {al} 分数越界（须 0–100）", "judge_range", 409)
        clean_scores[al] = round(float(v), 2)
    reasons = obj.get("reasons", {})
    check(type(reasons) is dict and set(reasons) <= set(aliases) and all(type(v) is str for v in reasons.values()),
          "视觉评委理由无效", "judge_malformed", 409)
    clean_reasons = {al: reasons.get(al, "")[:200] for al in aliases}
    reject_all = obj.get("rejectAll", False)
    result = {"scores": clean_scores, "reasons": clean_reasons, "rejectAll": reject_all}
    if require_checks:
        check("rejectAll" in obj and all(v.strip() for v in clean_reasons.values()),
              "受审路线须逐张说明判断依据并给出全拒决定", "judge_malformed", 409)
    if require_checks or "checks" in obj:
        checks = obj.get("checks")
        check(type(checks) is dict and set(checks) == set(aliases),
              "评委缺少对应候选的必要项与偏好判断", "judge_malformed", 409)
        for key, row in checks.items():
            check(type(row) is dict and set(row) == {"required", "optional"} and
                  all(v in ("pass", "fail", "unknown") for v in row.values()),
                  f"候选 {key} 应分别标明必要项与偏好为 pass、fail 或 unknown", "judge_malformed", 409)
        result["checks"] = checks
    return result


def _blocking_checks(ballots):
    blocked = {}
    for al in ballots["aliases"]:
        for seat in ballots["seats"]:
            checks = seat.get("checks", {}).get(al, {})
            if checks.get("required") == "fail":
                blocked[al] = ("fail", "必要项明确不合格")
            elif (checks.get("required") == "unknown"
                  or (ballots.get("requireChecks") and not checks)):
                blocked.setdefault(al, ("unknown", "必要项无法判断"))
            elif checks.get("optional") == "unknown" and ballots.get("optionalUnknown") == "reject":
                blocked.setdefault(al, ("unknown", "按当前策略，偏好无法判断时暂停选中"))
    return blocked


def aggregate_vision_ballots(
    ballots: dict,
    rule: str,
    threshold: int,
    tie_policy: str = "reject",
    *,
    reject_all_policy: str = "majority",
    require_all_seats: bool = False,
    seat_mins: tuple[int, int, int] | dict = (0, 0, 0),
    seat_weights: tuple[int, int, int] | dict | None = None,
) -> dict:
    """Keep each original's independent decision even if the entire panel abstains or rejects."""
    blocked = _blocking_checks(ballots)
    result = _aggregate_vision(
        ballots, rule, threshold, tie_policy,
        reject_all_policy=reject_all_policy, require_all_seats=require_all_seats,
        seat_mins=seat_mins, seat_weights=seat_weights, blocked=blocked,
    )
    if result["winner"] is None and "bestRejectedIndex" not in result and ballots.get("aliases"):
        first = (result.get("tied") or ballots["aliases"])[0]
        ok_seats = [s for s in ballots.get("seats", []) if s.get("status") == "ok"]
        critique_lines = [
            f"[{s.get('seat', '评委')}] {(s.get('reasons') or {}).get(first, '')}"
            for s in ok_seats
            if (s.get("reasons") or {}).get(first, "")
        ]
        result.update(
            bestRejectedAlias=first,
            bestRejectedIndex=ballots["aliasToIndex"][first],
            critique="\n".join(critique_lines) if critique_lines else result.get("critique", ""),
        )
    rows = []
    for al in ballots["aliases"]:
        idx = ballots["aliasToIndex"][al]
        positive = al == result.get("winnerAlias")
        score = result["scores"].get(al)
        if positive:
            verdict, reason = "pass", f"通过各席检查，{score:g} 分达到门槛 {threshold}，按 {rule} 入选。"
        elif al in blocked:
            verdict, reason = blocked[al]
        elif result.get("abstainedSeats") or result.get("zeroEffectiveWeight"):
            verdict, reason = "unknown", result["reason"]
        elif score is not None and score < threshold:
            verdict, reason = "fail", f"{score:g} 分低于门槛 {threshold}。"
        elif al in result.get("seatFloorFailed", {}):
            verdict, reason = "fail", result["seatFloorFailed"][al]
        elif result["winner"] is not None:
            verdict, reason = "pass", "达到门槛，按分数和同分策略未入选。"
        else:
            verdict, reason = ("unknown" if result.get("tied") else "fail"), result["reason"]
        rows.append({"alias": al, "index": idx + 1, "score": score, "selected": positive,
                     "verdict": verdict, "reason": reason,
                     "opinions": [s.get("reasons", {}).get(al, "") or s.get("error", "") for s in ballots["seats"]]})
    result.update(candidateResults=rows, ticketsHash=digest(ballots), threshold=threshold, rule=rule,
                  outcome=("pass" if result["winner"] is not None else
                           "unknown" if any(r["verdict"] == "unknown" for r in rows) else "fail"))
    return result


def _aggregate_vision(ballots, rule, threshold, tie_policy, *, reject_all_policy,
                      require_all_seats, seat_mins, seat_weights, blocked):
    """Aggregate multi-seat vision judge ballots with optional strict quorum, per-seat floor, and any-veto."""
    aliases = ballots["aliases"]
    seats = ballots.get("seats", [])
    abstained = [s for s in seats if s.get("status") != "ok"]
    if require_all_seats and abstained:
        failed_names = ", ".join(str(s.get("seat", "?")) for s in abstained)
        return {
            "winner": None, "winnerAlias": None, "scores": {},
            "reason": f"必过评委席（{failed_names}）未返回有效判词，按严格守门策略拦截（不按弃权放行）。",
            "validSeats": len(seats) - len(abstained), "allRejectVotes": 0, "abstainedSeats": len(abstained),
        }

    ok_seats = [s for s in seats if s.get("status") == "ok"]
    valid_seats = [s for s in ok_seats if not s.get("rejectAll")]
    all_reject_votes = sum(1 for s in ok_seats if s.get("rejectAll"))

    def _collect_critique(target_al: str) -> str:
        lines = []
        for s in ok_seats:
            r_txt = (s.get("reasons") or {}).get(target_al, "")
            if r_txt:
                lines.append(f"[{s.get('seat', '评委')}] {r_txt}")
        return "\n".join(lines)

    if not valid_seats:
        first_al = aliases[0] if aliases else ""
        return {
            "winner": None, "winnerAlias": None, "scores": {},
            "critique": _collect_critique(first_al) if first_al else "",
            "reason": "所有有效评委席均拒绝或缺席，未交付图片。",
            "validSeats": 0, "allRejectVotes": all_reject_votes,
        }
    if reject_all_policy == "any" and all_reject_votes >= 1:
        first_al = aliases[0] if aliases else ""
        return {
            "winner": None, "winnerAlias": None, "scores": {},
            "critique": _collect_critique(first_al) if first_al else "",
            "reason": f"触发守门评委一票否决（{all_reject_votes} 席判定全拒），未交付图片。",
            "validSeats": len(valid_seats), "allRejectVotes": all_reject_votes,
        }
    if all_reject_votes > len(valid_seats):
        first_al = aliases[0] if aliases else ""
        return {
            "winner": None, "winnerAlias": None, "scores": {},
            "critique": _collect_critique(first_al) if first_al else "",
            "reason": "多数评委判定全拒，未交付图片。",
            "validSeats": len(valid_seats), "allRejectVotes": all_reject_votes,
        }

    if rule == "weighted":
        valid_with_idx = [(idx_s + 1, s) for idx_s, s in enumerate(seats) if s.get("status") == "ok" and not s.get("rejectAll")]
        def _w_for(s_num: int) -> float:
            if seat_weights is None:
                return 1.0
            if isinstance(seat_weights, dict):
                return float(max(0, seat_weights.get(s_num, seat_weights.get(s_num - 1, 1))))
            return float(max(0, seat_weights[s_num - 1])) if (s_num - 1) < len(seat_weights) else 1.0
        raw_ws = [_w_for(s_num) for s_num, _ in valid_with_idx]
        w_sum = sum(raw_ws)
        if w_sum <= 0:
            return {"winner": None, "winnerAlias": None, "scores": {}, "zeroEffectiveWeight": True,
                    "reason": "有效席位的总权重为零，无法汇总。请调整权重或改为平均分。",
                    "critique": "", "validSeats": len(valid_seats), "allRejectVotes": all_reject_votes}
        totals = {
            al: round(sum(w * s["scores"][al] for w, (_, s) in zip(raw_ws, valid_with_idx)) / w_sum, 2)
            for al in aliases
        }
    else:
        fn = {"mean": statistics.mean, "median": statistics.median, "floor": min}[rule]
        totals = {al: round(float(fn([s["scores"][al] for s in valid_seats])), 2) for al in aliases}

    # Filter aliases failing per-seat independent minimum floors (seat1Min, seat2Min, seat3Min)
    seat_floor_failed: dict[str, str] = {}
    for idx_s, s in enumerate(seats[:3]):
        if isinstance(seat_mins, dict):
            s_min = int(seat_mins.get(idx_s + 1, seat_mins.get(idx_s, 0)))
        else:
            s_min = int(seat_mins[idx_s]) if idx_s < len(seat_mins) else 0
        if s_min <= 0 or s.get("status") != "ok":
            continue
        for al in aliases:
            sc = s.get("scores", {}).get(al, 0)
            if s.get("rejectAll"):
                seat_floor_failed.setdefault(al, f"席位 {idx_s + 1} 已设独立守门线且明确全拒，不能用分数替代合格判断")
            elif sc < s_min:
                seat_floor_failed.setdefault(al, f"席位 {idx_s + 1} 得分 {sc} 低于独立及格线 {s_min}")

    eligible = [al for al in aliases if totals[al] >= threshold and al not in seat_floor_failed and al not in blocked]
    if not eligible:
        best_al = max(aliases, key=lambda a: totals[a])
        best_score = totals[best_al]
        if best_al in blocked:
            why_fail = f"候选 {best_al}（总分 {best_score}）{blocked[best_al][1]}，没有合格候选。"
        elif best_al in seat_floor_failed:
            why_fail = f"候选 {best_al}（总分 {best_score}）未过分席守门线：{seat_floor_failed[best_al]}。"
        else:
            why_fail = f"最高分 {best_score} 低于门槛 {threshold}，未交付图片。"
        # Attach consolidated critique reasons for BoundedRepair downstream!
        critiques = []
        for s in ok_seats:
            r_txt = (s.get("reasons") or {}).get(best_al, "")
            if r_txt:
                critiques.append(f"[{s.get('seat', '评委')}] {r_txt}")
        return {
            "winner": None, "winnerAlias": None, "bestRejectedAlias": best_al,
            "bestRejectedIndex": ballots["aliasToIndex"][best_al],
            "critique": "\n".join(critiques),
            "scores": totals, "reason": why_fail, "seatFloorFailed": seat_floor_failed,
            "validSeats": len(valid_seats), "allRejectVotes": all_reject_votes,
        }

    best_score = max(totals[al] for al in eligible)
    top = [al for al in eligible if totals[al] == best_score]
    if len(top) > 1 and tie_policy == "reject":
        return {"winner": None, "winnerAlias": None, "scores": totals, "tied": top,
                "seatFloorFailed": seat_floor_failed,
                "reason": f"出现平票（{'/'.join(top)} 均为 {best_score} 分），按策略不交付。",
                "validSeats": len(valid_seats), "allRejectVotes": all_reject_votes}
    chosen_alias = top[0]
    orig_index = ballots["aliasToIndex"][chosen_alias]
    return {"winner": orig_index + 1, "winnerAlias": chosen_alias, "scores": totals,
            "seatFloorFailed": seat_floor_failed,
            "validSeats": len(valid_seats), "allRejectVotes": all_reject_votes}
