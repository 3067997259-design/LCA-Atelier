"""One native NodeTool job per invocation. Python implements the approved node operations."""
from __future__ import annotations

from collections import Counter
import time

from . import bridge, review_guard, review_history
from .catalog import PREFIX, TYPES, bindings, interface
from .common import RUN_ID, Fault, check, digest, fail, fields, uid, utc
from .graph import edge, node
from .media import check_bundle, implementation
from .operations import TOOLS

FROZEN = PREFIX + "Frozen"
FORKS = {"review", "aggregate"}
FINISHING = {PREFIX + key for key in ("Signature", "Tone", "Frame")}


class _StopAtPort(Exception):
    """Intentional end of an authorized partial preview."""


def finishing_steps(document, start):
    """Keep a linear, local finishing chain. Never assume a second selection or merge."""
    by_id = {n["id"]: n for n in document["nodes"]}
    steps = []
    cursor = start
    for _ in range(len(by_id)):
        outgoing = [e for e in document["edges"] if e["source"] == cursor]
        check(len(outgoing) == 1, "选片后有分叉，不支持只重评。", "reuse", 409)
        cursor = outgoing[0]["target"]
        op = by_id[cursor]
        if op["type"] == PREFIX + "Output":
            return steps
        check(op["type"] in FINISHING, "仅支持选片后直接交付，或经过装裱、调色、署名后交付。", "reuse", 409)
        steps.append(op)
    fail("找不到选片后的交付出口。", "reuse", 409)


def _valid_batch(batch, archive, body):
    check(batch["kind"] == "batch" and batch["requestHash"] == digest(body) and
          1 <= len(batch["items"]) <= 4, "批次与旧请求不一致", "reuse", 409)
    for photo in batch["items"]:
        check(photo["run"] == batch["run"] and photo["job"] == batch["job"],
              "原图与生成作业不符", "reuse", 409)
        archive.get(photo)


def _one(trace, key):
    found = [step for step in trace if step["type"] == PREFIX + key and step["status"] == "completed"]
    check(len(found) == 1, "仅支持一组已完成的盲审和汇总，未识别到唯一目标。", "reuse", 409)
    return found[0]


def review_plan(parent, params, archive, startup):
    """Generate a read-only subgraph with zero drawing operators. Only accepts sealed history."""
    fields(params, review_history.OPTIONS, ["id", "mode"])
    check(params["id"] == parent["id"] and parent["state"] in ("delivered", "rejected"),
          "原运行不可复用", "reuse", 409)
    mode = params["mode"]
    check(type(mode) is str and mode in FORKS, "未知的复用模式")
    check(mode != "aggregate" or "profile" not in params, "复用原票不能更换评委")
    groups = list(review_history.batches(parent["trace"]))
    if groups:
        return review_history.plan(parent, groups, params, archive, startup)
    fields(params, ["id", "mode", "profile", "threshold", "rule"], ["id", "mode"])
    sink = _one(parent["trace"], "Select")
    suffix = finishing_steps(parent["bundle"]["graph"], sink["id"])
    if parent["state"] == "delivered":
        archive.get(parent["result"]["image"])
    votes = sink["inputs"]["ballots"]
    batch = votes["batch"]
    _valid_batch(batch, archive, parent["body"])

    check(votes["batchHash"] == digest(batch) and
          sink["detail"]["decision"]["ticketsHash"] == digest(votes), "原件或票据顺序已变", "reuse", 409)
    if parent["mode"] != "aggregate":
        panel = _one(parent["trace"], "Judge")
        check(panel["outputs"]["ballots"] == votes and panel["inputs"]["batch"] == batch
              and (votes["run"], votes["job"], votes["node"]) == (parent["id"], parent["job"], panel["id"]),
              "原票与作业不符", "reuse", 409)
    if parent["mode"] not in FORKS:
        check((batch["run"], batch["job"]) == (parent["id"], parent["job"]) and
              any(s["id"] == batch["node"] and s["outputs"].get("batch") == batch for s in parent["trace"]),
              "原候选与历史作业不符", "reuse", 409)
    lock = implementation()
    check(lock == startup == parent["bundle"]["lock"]["implementation"],
          "原运行的实现或依赖已变化，请恢复版本后复核。", "dependency", 409)
    slot = "batch" if mode == "review" else "ballots"
    frozen = batch if slot == "batch" else votes
    first = {"id": "source", "type": FROZEN, "data": {"fingerprint": digest(frozen)},
             "ui_properties": {"position": {"x": 0, "y": 0}}}
    nodes = [first]
    edges = []
    if mode == "review":
        nodes.append(node("Judge", "panel", 258, 0, profile=params.get("profile", votes["profile"])))
        edges.append(edge("pictures", "source", "batch", "panel", "batch"))
    old = sink["data"]
    edges.append(edge("votes", nodes[-1]["id"], "ballots", "decision", "ballots"))
    nodes.append(node("Select", "decision", 516, 0, rule=params.get("rule", old["rule"]),
                      threshold=params.get("threshold", old["threshold"])))
    for index, old_step in enumerate(suffix):
        key = "finish" + str(index + 1)
        edges.append(edge("post" + str(index + 1), nodes[-1]["id"], "image", key, "image"))
        nodes.append(node(old_step["type"], key, 774 + index * 258, 0, **old_step["data"]))
    edges.append(edge("deliver", nodes[-1]["id"], "image", "delivery", "image"))
    nodes.append(node("Output", "delivery", 774 + len(suffix) * 258, 0))
    graph = {"nodes": nodes, "edges": edges}
    meta = {"hash": digest(graph), "entry": "source", "exit": "delivery", "assets": {},
            "implementation": lock, "parent": parent["id"], "job": parent["job"],
            "sourceHash": digest(frozen), "slot": slot}
    return {"graph": graph, "lock": meta, "seal": digest(meta), "reuse": frozen, "options": params}


def fork(studio, params, *, estimate=False):
    """Author-only history action. Derive a fresh one-use permit only for replacement model seats."""
    fields(params, review_history.OPTIONS | {"approval", "acceptCost"}, ["id", "mode"])
    check(type(params["id"]) is str and RUN_ID.fullmatch(params["id"]), "运行号无效。")
    parent = studio.db.item(params["id"], trace=True)
    if "scene" in parent["bundle"]["lock"]:
        studio.scenes.verify(parent["bundle"])
    options = {k: v for k, v in params.items() if k in review_history.OPTIONS}
    bundle = review_plan(parent, options, studio.archive, studio.implementation)
    meta = {"id": parent["flow"], "rev": parent["rev"]}
    resolution = parent.get("orderResolution")
    external = bool(bundle["lock"].get("providers"))
    if estimate:
        impact = (studio.providers.estimate(meta, bundle, parent["body"], None, resolution=resolution)
                  if external else dict(actions=[], images=0, count=0, cost="仅本机计算", seal=bundle["seal"]))
        return dict(impact, mode=params["mode"], parent=parent["id"], batchNode=bundle["lock"].get("sourceNode"),
                    batchId=bundle["lock"].get("batchId"), candidates=bundle["lock"].get("candidateHashes", []),
                    sourceSelections=bundle["lock"].get("sourceSelections", []),
                    seatCount=bundle["lock"].get("reviewSeatCount"))
    check(external or not ({"approval", "acceptCost"} & set(params)),
          "本地复评或汇总不需要外发批准，请移除外发参数。", "approval", 409)
    item = studio.db.trial(params["mode"], meta, bundle, parent["body"], parent=parent["id"],
                           permit=params if external else None, resolution=resolution)
    studio._schedule(item)
    return studio._status(item)


def review_info(trace, state, document):
    if state not in ("delivered", "rejected"):
        return {"canReview": False}
    vision = review_history.info(trace)
    if vision:
        return {"canReview": True, "visionAggregateOnly": False, "reviewBatches": vision, "finishing": []}
    try:
        sink = _one(trace, "Select")
        chain = finishing_steps(document, sink["id"])
    except Fault as error:
        return {"canReview": False, "reviewUnavailable": str(error)}
    return {
        "canReview": True,
        "visionAggregateOnly": False,
        "finishing": [TYPES[step["type"]]["label"] for step in chain],
    }


class Execution:
    def __init__(self, item, archive, event):
        self.archive = archive
        self.event = event
        self.body = item["body"]
        self.run = item["id"]
        self.job = item["job"]
        self.item = item
        self.providers = getattr(archive, "providers", None)
        self.stop = self.providers.stop_at(self.run) if item["mode"] == "step" else None
        self.lock = item["bundle"]["lock"]
        self.graph = item["bundle"]["graph"]
        self.order_resolution = item.get("orderResolution")
        self.nodes = {n["id"]: n for n in self.graph["nodes"]}
        self.reviewed = bool(self.nodes[self.lock["exit"]]["data"].get("reviewed"))
        self.routes = {(e["target"], e["targetHandle"]): (e["source"], e["sourceHandle"])
                       for e in self.graph["edges"]}
        self.origins = {}
        self.final_review = None
        self.types = bindings((n["type"] for n in self.nodes.values() if n["type"] in TYPES),
                              nodes=self.nodes.values())
        self.operations = dict(TOOLS)
        if item["mode"] in FORKS:
            allowed_fork = FINISHING | {PREFIX + "Judge", PREFIX + "Select", PREFIX + "VisionAggregate", PREFIX + "Output"}
            if item["mode"] == "review":
                allowed_fork.update({PREFIX + "BlindAnonymize", PREFIX + "VisionJudge"})
            self.operations = {k: v for k, v in self.operations.items() if k in allowed_fork}
            if item["mode"] == "aggregate":
                self.operations.pop(PREFIX + "Judge", None)
            self.types[FROZEN] = {"inputs": [], "outputs": self.lock.get("sourcePorts", [self.lock["slot"]])}
            self.operations[FROZEN] = self._pinned
        check(set(self.types) <= set(self.operations) and all(n["type"] in self.types for n in self.nodes.values()),
              "图含有权限范围外的操作", "unapproved", 403)
        self.handles = {}
        self.counts = Counter(draws=0, judges=0, aggregations=0)
        self.trace = []
        self.current = None
        self.note = {}

    @staticmethod
    def _pinned(ctx, data, values):
        old = ctx.item["bundle"]["reuse"]
        check(not values and digest(old) == ctx.lock["sourceHash"] == data["fingerprint"],
              "旧原件未通过身份校验", "reuse", 409)
        ctx.note["parent"] = ctx.lock["parent"]
        return {ctx.lock["slot"]: old, **ctx.lock.get("basis", {})}

    def count(self, kind, amount=1):
        self.counts[kind] += amount

    def picture(self, image, slot=0):
        return dict(self.archive.put(image), id=uid(), run=self.run, job=self.job,
                    node=self.current, slot=slot)

    def _operate(self, n, inputs):
        kind = n["type"]
        keys = bridge.node_ports(self.types, kind, n["id"])["outputs"]
        if self.stop and n["id"] not in self.lock["stage"]["path"]:
            self.note["why"] = "不在本次分段范围"
            return "skipped", {k: {"kind": "skipped", "node": n["id"]} for k in keys}
        if kind == PREFIX + "FallbackImage":
            prim_in = inputs.get("primary", {})
            fb_in = inputs.get("fallback", {})
            if prim_in.get("kind") == "image":
                stopped = None
            elif prim_in.get("kind") == "skipped":
                stopped = prim_in
            elif fb_in.get("kind") == "skipped":
                stopped = {"kind": "rejected", "reason": "主线未通过，兜底没有完成本次评审。"}
            else:
                stopped = None
        else:
            stopped = next((v for v in inputs.values() if v["kind"] == "rejected"), None)
            if not stopped and kind != PREFIX + "Merge":
                stopped = next((v for v in inputs.values() if v["kind"] == "skipped"), None)
        if stopped:
            self.note["why"] = stopped
            return "skipped", {k: stopped for k in keys}
        checked = None
        if self.reviewed and kind == PREFIX + "Output":
            checked = review_guard.accepted(self, inputs["image"])
        result = self.operations[kind](self, n["data"], inputs)
        # A crop, signature or colour adjustment of a board still contains its local source material.
        picture = result.get("image")
        if (picture and picture.get("node") == n["id"] and not picture.get("provenance")
                and kind not in (PREFIX + "Generate", PREFIX + "BoundedRepair")):
            sources = {digest(r): r for source in inputs.values() for r in source.get("provenance", ())}
            if sources:
                picture["provenance"] = list(sources.values())
        if checked is not None:
            check(inputs["image"]["sha256"] == checked["original"], "原图在交付期间发生变化。", "review_mismatch", 409)
            checked["delivery"] = self.archive.verify_delivery(
                inputs["image"], result["png"], public=self.item["mode"] == "api")
            self.final_review = self.note["finalReview"] = checked
        check(set(keys) == set(result), "节点未提供声明的输出", "output")
        if kind != FROZEN:
            for port in interface(n, "outputs"):
                actual = result[port["key"]]["kind"]
                expected = "image" if port["kind"] == "png" else port["kind"]
                check(actual in (expected, "rejected", "skipped"), "节点输出与端口类型不符", "output")
        return "completed", result

    def callback(self, key, handles):
        if self.lock.get("providers"):
            self.providers.live(self.run)
        check(key in self.nodes and all(h in self.handles for h in handles.values()),
              "收到了未经批准的节点或输入", "mapping", 409)
        if self.reviewed or self.item["mode"] in FORKS:
            check(all(self.origins[h] == (self.routes.get((key, p)), digest(self.handles[h]))
                      for p, h in handles.items()), "端口来源、候选顺序或记录在执行中发生变化。", "review_mismatch", 409)
        n = self.nodes[key]
        self.current = key
        self.note = {}
        inputs = {p: self.handles[h] for p, h in handles.items()}
        start = time.monotonic()
        step = dict(id=key, type=n["type"], data=n["data"], inputs=inputs, outputs={},
                    detail=self.note, started=utc(), status="running")
        self.event("started", step)
        try:
            step["status"], step["outputs"] = self._operate(n, inputs)
            if step["status"] == "skipped" and self.lock.get("providers") and key in self.lock["providers"]:
                released = self.providers.release_node_actions(self.run, key, reason="branch_skipped")
                if released:
                    self.note["releasedActions"] = released
        except Exception as exc:
            step.update(status="failed", error=str(exc) if isinstance(exc, Fault) else "本地操作未能完成")
            if isinstance(exc, Fault):
                exc.body["node"] = key
            raise
        finally:
            step.update(ms=round((time.monotonic() - start) * 1000), counts=dict(self.counts))
            self.trace.append(step)
            self.event("step", step)
        if key == self.stop:
            check(step["status"] == "completed", "指定步骤未执行。", "partial", 409)
            raise _StopAtPort()
        response = {}
        for port, value in step["outputs"].items():
            response[port] = handle = "ref_" + uid()
            self.handles[handle] = value
            self.origins[handle] = ((key, port), digest(value))
        return response

    def execute(self):
        budget = 300 + sum(spec["timeout"] + 10 for spec in self.lock.get("providers", {}).values())
        try:
            receipt = bridge.run_graph(self.graph, self.types, self.callback, job_id=self.job,
                                       workflow_id=self.item["flow"], timeout=min(budget, 3600))
        except _StopAtPort:
            return dict(state="partial", receipt=dict(job=self.job, graph=self.lock["hash"], exit=self.stop,
                                                     counts=dict(self.counts), traceHash=digest(self.trace)))
        except bridge.BridgeError as exc:
            fail(f"执行端未交回完整回执。{exc}", "runner_interrupted", 409)
        exit_id = self.lock["exit"]
        check(receipt["digest"] == self.lock["hash"] and set(receipt["result"]) == {exit_id}
              and len(receipt["result"][exit_id]) == 1, "实际运行图或指定出口不符", "receipt", 409)
        handle = receipt["result"][exit_id][0]
        delivered = self.handles[handle]
        check(self.origins[handle] == ((exit_id, "png"), digest(delivered)),
              "回执没有指向已校验的交付端口。", "review_mismatch", 409)
        evidence = dict(job=self.job, graph=receipt["digest"], exit=exit_id, events=receipt["events"],
                        counts=dict(self.counts), traceHash=digest(self.trace))
        if delivered["kind"] == "rejected":
            return {"state": "rejected", "error": delivered["reason"], "receipt": evidence}
        if delivered["kind"] == "skipped":
            return {"state": "rejected", "error": "本次未完成交付路径，没有合格候选。", "receipt": evidence}
        check(delivered["kind"] == "image", "指定出口未交回图片", "receipt", 409)
        if self.reviewed:
            check(self.final_review and self.final_review["delivery"]["sha256"] == delivered["sha256"],
                  "交付摘要与最终检查不符。", "review_mismatch", 409)
            evidence["finalReview"] = self.final_review
        self.archive.get(delivered)
        return {"state": "delivered", "image": delivered, "receipt": evidence}


def execute(item, archive, startup, event=lambda kind, step: None, *, parent=None):
    if item["mode"] in FORKS:
        check(parent is not None and item["body"] == parent["body"] and
              review_plan(parent, item["bundle"]["options"], archive, startup) == item["bundle"],
              "历史绑定校验失败", "reuse", 409)
        if item["bundle"]["lock"].get("providers"):
            archive.providers.preflight(item)
    else:
        check_bundle(item["bundle"], startup=startup)
        if item["bundle"]["lock"].get("frozen"):
            archive.providers.check_frozen(item["bundle"])
        if item.get("orderResolution") and not item["bundle"]["lock"].get("providers"):
            from . import semantics
            with archive.providers.db.tx(False) as tx:
                semantics.check_live_revocations(archive.providers.db, tx, item["orderResolution"], [], archive=archive)
        if item["bundle"]["lock"].get("providers"):
            archive.providers.preflight(item)
    return Execution(item, archive, event).execute()
