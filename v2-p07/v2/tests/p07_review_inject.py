"""A05 fault injection in a brand new local workspace. No external models or socket connections."""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
import secrets
import sys
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_review_baseline import fresh_studio, graph, offline_vision, wait  # noqa: E402
from p07_review_lab import isolated, digest, packed, snapshot  # noqa: E402
from atelier2 import common, engine, modules, operations, review_guard  # noqa: E402
from atelier2.catalog import PREFIX  # noqa: E402


def data(g, node):
    return next(n["data"] for n in g["nodes"] if n["id"] == node)


def with_effect(g, effect):
    doc = deepcopy(g)
    doc["nodes"].append(graph.node(effect, "altered", 1200, 40))
    next(e for e in doc["edges"] if e["target"] == "out")["target"] = "altered"
    doc["edges"].append(graph.edge("unreviewed", "altered", "image", "out", "image"))
    return doc


def test_material(ctx, data, inputs):
    """Use real local Paint, add only the fixture verdict tags and a raw-file copy for loss checks."""
    result = operations.paint(ctx, data, inputs)
    for i, item in enumerate(result["batch"]["items"]):
        raw = ctx.archive.data(item)
        item["original"], item["raw_size"] = ctx.archive.keep(raw), len(raw)
        item["simulation"] = dict(verdict="pass" if i == 1 else "fail", optionalVerdict="pass",
                                  reason="仅第二张候选符合本次合成标记。")
    return result


@contextmanager
def temporarily_unavailable(path, home):
    """Interrupt access only to this test's own bytes, then verify the restored data."""
    assert home.resolve().parent.name.startswith("inject") and home.resolve().parents[1].name == "review"
    assert path.resolve().is_relative_to(home.resolve()) and path.is_file() and not path.is_symlink()
    archived = path.with_suffix(".held")
    assert not archived.exists()
    checksum = digest(path.read_bytes())
    path.rename(archived)
    try:
        yield
    finally:
        assert not path.exists()
        archived.rename(path)
        assert digest(path.read_bytes()) == checksum


class Probe:
    def __init__(self, args):
        self.guard = isolated(args)
        self.activity = Counter()
        sys.addaudithook(self.audit_event)
        self.temp, self.out = args.temp, args.out
        self.home = self.temp / "test"
        self.events = []
        self.evidence = self.out / "checks.json"
        snapshot(lambda name,values: (self.out/name).write_bytes(packed(values)))

    def emit(self, label, **details):
        self.events.append(dict(case=label, **details))
        self.evidence.write_text(json.dumps(self.events, ensure_ascii=False, indent=2), encoding="utf-8")
        print(label, flush=True)

    def audit_event(self, event, _):
        if event in ("atelier.dispatch", "atelier.external_send", "atelier.external_reply"):
            self.activity[event] += 1

    def start_workspace(self, app, tag):
        # A new Studio publishes its local sample once, before any injection. Keep that
        # check distinct from the successful controls and the failed trial orders.
        with app.db.tx(False) as tx:
            seeds = tx.execute("SELECT id, mode, flow, state FROM runs").fetchall()
        assert len(seeds) == 1
        seed = dict(seeds[0])
        assert (seed["mode"],seed["flow"],seed["state"]) == ("check","sample","delivered")
        self.workspace = dict(name=tag, initialOrder=seed)

    def ledger(self, app):
        # Record totals only. Do not persist bodies, keys, grants, or account information.
        with app.db.tx(False) as tx:
            counts = dict(tx.execute("""
                SELECT (SELECT COUNT(*) FROM runs) AS orders,
                       (SELECT COUNT(*) FROM runs WHERE state='delivered') AS delivered,
                       (SELECT COUNT(*) FROM runs WHERE state='failed') AS failed,
                       (SELECT COUNT(*) FROM provider_grants) AS grants,
                       (SELECT COALESCE(SUM(cap),0) FROM provider_grants) AS authorized,
                       (SELECT COUNT(*) FROM external_actions) AS actions,
                       (SELECT COUNT(*) FROM external_actions WHERE request IS NOT NULL) AS requests,
                       (SELECT COUNT(*) FROM external_actions WHERE receipt IS NOT NULL) AS receipts,
                       (SELECT COUNT(*) FROM provider_events) AS providerEvents
            """).fetchone())
        return dict(**counts, dispatches=self.activity["atelier.dispatch"],
                    sends=self.activity["atelier.external_send"], replies=self.activity["atelier.external_reply"],
                    sockets=sum(self.guard.values()))

    def measurement(self, app, before, check, *, run=None, expect_node=None, actual_node=None, source=None,
                    scope="检查", injection=None):
        after = self.ledger(app)
        delta = {k: after[k]-v for k, v in before.items()}
        assert not any(after[k] for k in ("grants","authorized","actions","requests","receipts",
                                          "sends","replies","sockets")), (check, after)
        assert expect_node == actual_node, (check, expect_node, actual_node)
        expected = dict.fromkeys(before, 0)
        if run:
            expected.update(orders=1, dispatches=1)
            expected[run["state"]] = 1
        assert delta == expected, (check, expected, delta)
        current = dict(run=None, state="拒绝", delivery=False, reason="检查阶段拒绝，没有建立新订单。")
        if scope in ("纯函数", "档案"):
            current.update(run=None, delivery=None, reason=f"{scope}校验，订单、交付、请求与账本不适用。仅核对外围计数未变。")
        if run:
            steps = run["trace"]
            current = dict(run=run["id"], mode=run["mode"], state=run["state"], delivery=run["ready"],
                           sha256=run.get("sha256"),
                           steps=[s["id"] for s in steps], counts=steps[-1]["counts"], actions=len(run["actions"]))
            assert current["delivery"] == (run["state"] == "delivered") == bool(current["sha256"])
            assert not current["actions"]
            try:
                fingerprint = digest(app.image(run["id"]))
            except common.Fault as exc:
                assert exc.code == "not_ready" and not current["delivery"]
                current["imageCheck"] = exc.code
            else:
                assert fingerprint == current["sha256"]
                current["imageCheck"] = "sha256"
            paint = next((s for s in steps if s["id"] == "paint"), None)
            if paint and "batch" in paint["outputs"]:
                batch = paint["outputs"]["batch"]
                assert batch["run"] == run["id"]
                current.update(batch=batch["id"], candidateNode=batch["node"],
                               candidates=[dict(id=i["id"], sha256=i["sha256"]) for i in batch["items"]])
                if source:
                    assert batch["id"] != source["batch"] and run["id"] != source["run"]
        return dict(scope=scope, check=check, workspace=self.workspace, expectedNode=expect_node, observedNode=actual_node,
                    injectedAt=injection, source=source, current=current, requests=delta["sends"],
                    before=before, after=after, change=delta)

    def deny(self, app, label, action, *allowed, check, scope="检查", source=None, expect_node=None, injection=None):
        before = self.ledger(app)
        try:
            action()
        except common.Fault as exc:
            assert exc.code in allowed, (label, exc.code, str(exc))
            audit = self.measurement(app, before, check, scope=scope, source=source,
                                     expect_node=expect_node, actual_node=exc.body.get("node"), injection=injection)
            self.emit(label, result="通过", expected=list(allowed), observed=exc.code, reason=str(exc), audit=audit)
            return
        raise AssertionError((label, "accepted unexpectedly"))

    def execution(self, app, before, run, node="out", injection=None, source=None):
        return self.measurement(app, before, "studio.preview", run=run, scope="本机试跑", expect_node=node,
                                actual_node=run.get("errorNode") or run["trace"][-1]["id"],
                                injection=injection, source=source)

    def draft(self, app, g):
        doc = app.db.new(dict(name="隔离定点注入", graph=g))
        return dict(flow=doc["id"], rev=doc["rev"], request="校准样张 "+secrets.token_hex(5))

    def modules(self, app, g):
        for effect in ("Tone", "Signature"):
            encapsulated = modules.encapsulate_selection(with_effect(g, effect), ["altered"], {"id":"wrapped"+effect})
            reg = app.providers.change(encapsulated["module"])
            assert reg["enabled"]
            bad = self.draft(app,encapsulated["replacedGraph"])
            node = "mod_wrapped"+effect+"__altered"
            self.deny(app, "module-"+effect, lambda: app.estimate(bad), "review_path",
                      check="studio.estimate", expect_node=node, injection=node)
            self.deny(app,"module-plan-"+effect, lambda: app.plan(dict(flow=bad["flow"],rev=bad["rev"])),
                      "review_path", check="studio.plan", expect_node=node, injection=node)
        encapsulated = modules.encapsulate_selection(g, ["hide","judge","select"], {"id":"guarded"})
        assert app.providers.change(encapsulated["module"])["enabled"]
        good = self.draft(app,encapsulated["replacedGraph"])
        assert app.estimate(good)["count"] == 0
        before = self.ledger(app)
        accepted = wait(app,app.preview(good))
        assert accepted["ready"] and accepted["receipt"]["finalReview"]["original"] == accepted["sha256"]
        self.emit("module-reviewed", result="通过", graphHash=accepted["hash"], run=accepted["id"],
                  original=accepted["sha256"], expandedSteps=[s["id"] for s in accepted["trace"]],
                  audit=self.execution(app, before, accepted))
        branch = graph.template("branch")
        data(branch, "out")["reviewed"] = True
        # Keep one unreviewed branch. The text selects the other, fully reviewed side at runtime.
        branch["nodes"] += [graph.node("Pair","single",count=1),graph.node("BlindAnonymize","hidden"),
                            graph.node("VisionJudge","panel",localProfile="scenario",requireAllSeats=True),
                            graph.node("VisionAggregate","decision")]
        next(e for e in branch["edges"] if e["source"] == "coast")["source"] = "decision"
        branch["edges"] += [graph.edge("side", "coast","image","single","first"),
                            graph.edge("hidden1","single","batch","hidden","batch"),
                            graph.edge("blind1","hidden","batch","panel","batch"),
                            graph.edge("decide1","panel","ballots","decision","ballots")]
        self.deny(app,"merge-unreviewed-arm", lambda: graph.normalize(branch, complete=True), "review_path",
                  check="graph.normalize", scope="纯函数", expect_node="sky", injection="sky")
        direct = graph.template("direct")
        direct = with_effect(direct,"Signature")
        before = self.ledger(app)
        simple = wait(app, app.preview(self.draft(app,direct)))
        assert simple["ready"] and not simple["receipt"].get("finalReview")
        self.emit("direct-opt-out",result="通过",run=simple["id"],state=simple["state"],sha256=simple["sha256"],
                  audit=self.execution(app, before, simple))

    def injected(self, app, params, label, kind, fn, *codes, node, source=None):
        before = self.ledger(app)
        with patch.dict(operations.TOOLS, {PREFIX+kind:fn}):
            run = wait(app, app.preview({**params,"request":params["request"]+" "+secrets.token_hex(3)}))
        assert run["state"] == "failed" and not run["ready"] and run.get("code") in codes, (
            label, run["state"], run.get("error"), run.get("code"))
        assert not run["actions"] and "sha256" not in run
        changed = next(s["id"] for s in run["trace"] if s["type"] == PREFIX+kind)
        self.emit(label,result="通过",injectedAt=kind,run=run["id"],expected=list(codes),
                  observed=run["code"],state=run["state"],errorNode=run.get("errorNode"),reason=run["error"],
                  audit=self.execution(app, before, run, node=node, injection=changed, source=source))

    def run(self, app):
        g = offline_vision()
        data(g,"out").update(reviewed=True)
        data(g,"judge").update(localProfile="scenario",requireAllSeats=True)
        self.modules(app,g)
        params = self.draft(app,g)
        before = self.ledger(app)
        preview = wait(app,app.preview(params))
        assert preview["state"] == "delivered" and preview["ready"]
        record = app.db.item(preview["id"], trace=True)
        review_guard.verify_probe(record,app.archive)
        votes = next(s["outputs"]["ballots"] for s in record["trace"] if s["id"] == "judge")
        batch = votes["batch"]
        candidate = batch["items"][1]
        assert preview["sha256"] == candidate["sha256"] and len(batch["items"]) == 3
        assert len({x["sha256"] for x in batch["items"]}) == 3
        final = preview["receipt"]["finalReview"]
        self.emit("baseline",result="通过",run=preview["id"],final=final,counts=preview["counts"],
                  mapping=votes["mapping"],fixture="真实本机 Paint，注入第二图通过的判据和原件 .bin 记录",
                  audit=self.execution(app, before, preview))
        def source(index=1):
            item = batch["items"][index]
            return dict(run=record["id"], state=record["state"], mode=record["mode"], batch=batch["id"], node=batch["node"],
                        targetCandidate=item["id"], targetSha256=item["sha256"], judge=final["judge"],
                        aggregate=final["node"], chosen=final["candidate"], deliveredSha256=preview["sha256"])
        self.origin = source()
        assert self.origin["targetCandidate"] == self.origin["chosen"]

        def swap(ctx, cfg, inputs):
            image = dict(operations.output(ctx,cfg,inputs)["png"])
            other = ctx.archive.put(Image.new("RGB",(image["width"],image["height"]),(75,68,91)))
            image.update(other)
            return {"png":image}

        def wrong_alias(ctx,cfg,inputs):
            result = operations.blind_anonymize(ctx,cfg,inputs)
            indexes = result["batch"]["aliasToIndex"]
            indexes["A"], indexes["B"] = indexes["B"], indexes["A"]
            return result

        def stale(ctx,cfg,inputs):
            return {"ballots":deepcopy(votes)}

        def wrong_decision(ctx,cfg,inputs):
            result = operations.vision_aggregate(ctx,cfg,inputs)
            ctx.note["decision"]["threshold"] += 1
            return result

        def signed_mismatch(ctx,cfg,inputs):
            result = operations.vision_judge(ctx,cfg,inputs)
            result["ballots"]["seats"][0]["input"]["candSha"].reverse()
            return result

        self.injected(app,params,"swap-final","Output",swap,"review_mismatch",node="out")
        self.injected(app,params,"alias-pixels","BlindAnonymize",wrong_alias,"bad_votes",node="judge")
        self.injected(app,params,"old-approved-ticket","VisionJudge",stale,"reuse","review_mismatch",
                      node="out",source=self.origin)
        self.injected(app,params,"old-rule","VisionAggregate",wrong_decision,"review_mismatch",node="out")
        self.injected(app,params,"seat-order","VisionJudge",signed_mismatch,"bad_votes",node="select")

        frozen = dict(id=record["id"],mode="aggregate",batchNode="select")
        def reuse():
            return engine.review_plan(record,frozen,app.archive,app.implementation)

        assert reuse()["reuse"] == votes
        damaged = deepcopy(record)
        damaged["trace"][0]["detail"]["syntheticFlag"] = "modified"
        self.deny(app,"history-trace",lambda:engine.review_plan(damaged,frozen,app.archive,app.implementation),
                  "reuse", check="engine.review_plan", source=source(), injection=damaged["trace"][0]["id"])
        old = deepcopy(votes)
        old.pop("version")
        self.deny(app,"legacy-votes",lambda:review_guard.verify_votes(old),"bad_votes",
                  check="review_guard.verify_votes", scope="纯函数", source=source(), injection=final["judge"])
        for case, path in (
                ("missing-raw", app.archive.raw / candidate["original"][:2] / (candidate["original"]+".bin")),
                ("missing-normalized", app.archive.path(candidate["sha256"])),
                ("missing-other-candidate", app.archive.path(batch["items"][2]["sha256"]))):
            target = source(2 if case == "missing-other-candidate" else 1)
            assert digest(path.read_bytes()) == target["targetSha256"]
            with temporarily_unavailable(path,self.home):
                self.deny(app,case+"-plan",lambda:review_guard.verify_probe(record,app.archive),"file_missing",
                          check="review_guard.verify_probe", source=target, injection=case)
                self.deny(app,case+"-history",reuse,"file_missing", check="engine.review_plan",
                          source=target, injection=case)
            assert digest(path.read_bytes()) == target["targetSha256"]
            assert reuse()["reuse"] == votes
            review_guard.verify_probe(record,app.archive)
            assert digest(app.image(record["id"])) == preview["sha256"]
            target["restoredAndVerified"] = True

        before = self.ledger(app)
        large = app.archive.put(Image.new("RGB",(3360,1120),(123,45,67)))
        scaled = app.archive.put_public_delivery(large)
        valid = app.archive.verify_delivery(large,scaled,public=True)
        assert scaled["deliveryOrigin"]["sha256"] == large["sha256"] != valid["sha256"]
        mislabeled = dict(scaled)
        mislabeled.update(app.archive.put(Image.new("RGB",(scaled["width"],scaled["height"]),(65,78,43))))
        artifact = dict(run=None, node=None, sha256=large["sha256"], expected=valid["sha256"])
        self.deny(app,"conversion-with-wrong-source",lambda:app.archive.verify_delivery(large,mislabeled,public=True),
                  "review_mismatch", check="archive.verify_delivery", scope="档案",
                  source=dict(artifact, supplied=mislabeled["sha256"]), injection="conversion")
        with temporarily_unavailable(app.archive.path(large["sha256"]),self.home):
            self.deny(app,"conversion-without-source",lambda:app.archive.data(scaled),"file_missing",
                      check="archive.data", scope="档案", source=artifact, injection="source")
        assert digest(app.archive.data(scaled)) == valid["sha256"]
        artifact["restoredAndVerified"] = True
        audit = self.measurement(app, before, "archive.put_public_delivery", scope="档案", source=artifact)
        audit["current"].update(state="转换通过", sha256=valid["sha256"])
        self.emit("controlled-scale",result="通过",source=large["sha256"],converted=valid,audit=audit)
        assert not app.providers.actions(record["id"])
        return frozen


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--temp",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    p.add_argument("--port",type=int,default=19314)
    args = p.parse_args()
    assert args.temp.name.startswith("inject")
    probe = Probe(args)
    with fresh_studio(probe.home) as app, patch.dict(operations.TOOLS,{PREFIX+"Paint":test_material}):
        probe.start_workspace(app, "primary")
        frozen = probe.run(app)
        first = app.db.workspace_id
    with fresh_studio(probe.temp / "second") as second:
        assert first != second.db.workspace_id
        probe.start_workspace(second, "secondary")
        probe.deny(second,"foreign-workspace",lambda:second.fork(frozen),"not_found","missing_run",
                   check="studio.fork", source=dict(probe.origin, otherWorkspace=True), injection="workspace")
    assert not probe.guard
    assert len(probe.events) == 25 and all("audit" in row for row in probe.events)
    probe.emit("end",result="通过",socketAudit=dict(probe.guard),externalActions=0,closed=True,
               checks=len(probe.events), actualRequests=probe.activity["atelier.external_send"],
               replay="tests/p07_review_inject.py",
               accounting="每个新库含一笔 sample 预检。dispatches、sends、replies、sockets 按进程累计，"
                          "其余列取自当前库。source 指此前已交付的基线或本机档案，current 仅记录本次结果。")


if __name__ == "__main__":
    main()
