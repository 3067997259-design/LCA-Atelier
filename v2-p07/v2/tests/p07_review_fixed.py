"""C3 / C4 authorization regression for reusing an author-only model result in a plain graph."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_review_scope import Scope, Lab, common  # noqa: E402
from p07_review_permissions import input_graph, install  # noqa: E402
from p07_review_assert import check_chain  # noqa: E402


def positive(lab):
    """A repair path that remains unused is not an unvisited request arm."""
    lab.case("ordinaryMain", "main")
    estimate, trial = lab.preview()
    assert estimate["count"] == 11 and not estimate["skipped"]
    proof = check_chain(lab, trial, "ordinaryMain", stage="main", sends=6, plan=estimate)
    lab.save("ordinaryMain-receipts.json", lab.rows())
    probe = dict(flow=trial["flow"], rev=trial["rev"], probeRun=trial["id"], scopeApproval=lab.scope)
    plan = lab.api("plan", probe)
    assert plan["canPublish"] and not plan["uncovered"] and not plan["outbound"]["skipped"]
    assert plan["outbound"]["count"] == 11 and len(lab.rows()) == 6
    report = dict(flow=trial["flow"], rev=trial["rev"], probeRun=trial["id"], canPublish=True, published=False,
                  receipts=len(lab.rows()), skipped=plan["outbound"]["skipped"], uncovered=plan["uncovered"],
                  stages=proof["actionStates"], planned=plan["outbound"]["count"])
    lab.event("ordinaryPublishPlan", **report)
    lab.case("ordinaryPinned", "main")
    fixed = next(a for a in trial["actions"] if a["node"] == "refine_paint")
    params = install(lab, input_graph(lab, fixed=fixed), "ordinaryPositivePin")
    est, reused = lab.preview(params)
    assert est["count"] == 2 and est["images"] == 0 and len(lab.rows()) == 2
    assert reused["state"] == "delivered" and reused["sha256"] == fixed["image"]["sha256"]
    assert all(r["kind"] == "judge" and r["authOk"] for r in lab.rows())
    report["ordinaryPinned"] = dict(source=trial["id"], action=fixed["id"], run=reused["id"],
                                    image=reused["sha256"], receipts=2, images=0)
    lab.save("ordinaryPinned-receipts.json", lab.rows())
    lab.save("positive.json", report)
    lab.event("ordinaryPinned", **report["ordinaryPinned"])


def main(lab):
    scope = Scope(lab)
    scope.setup()
    scope.change("reviewed")
    scope.case("sceneSeed")
    item = lab.wait(lab.api("preview", scope.permit(scope.args())), "delivered")
    first = item["actions"][0]
    assert first["state"] == "confirmed" and first["kind"] == "edit"
    assert len(lab.rows()) == 1
    lab.save("sceneSeed-receipts.json", lab.rows())
    source = dict(id=item["id"], hash=first["image"]["sha256"], revision=scope.item["rev"],
                  scene=scope.item["digest"], action=first["id"])
    lab.event("private_result", **source)
    scope.case("ordinary")
    ordinary = install(lab, input_graph(lab, fixed=first), "ordinaryPin")
    observations = []
    def record(name, **info):
        rows = lab.rows()
        if rows:
            lab.save(name+"-receipts.json", rows)
        obs = dict(case=name, receipts=len(rows), **info)
        observations.append(obs)
        lab.event(name, **info, receipts=len(rows))
        lab.save("fixed.json", dict(source=source, observations=observations))
        print(name, len(rows), info.get("state", info.get("code")), flush=True)

    def estimate(name):
        try:
            estimate = lab.api("estimate", ordinary)
        except common.Fault as exc:
            assert exc.code in ("scene_private", "scene_local", "scene_restricted", "scene_scope",
                                "scene_revoked", "fixed_input"), exc.code
            record(name, code=exc.code, state="denied")
            return
        assert not lab.rows()
        assert estimate["count"] == 2 and estimate["images"] == 0
        record(name, state="permittedToPreview", count=estimate["count"], exposesScene="scenePlan" in estimate)
        return dict(ordinary, approval=estimate["approval"], acceptCost="count")

    def submit(name, approval):
        scope.case(name)
        try:
            done = lab.wait(lab.api("preview", approval))
        except common.Fault as exc:
            record(name, state="denied", code=exc.code)
            return
        picks = [i["sha256"] for b in done.get("reviewBatches", []) for i in b["candidates"]]
        rows = lab.rows()
        assert all(not x["hasRequest"] and x["kind"] == "judge" for x in rows)
        record(name, id=done["id"], state=done["state"], code=done.get("code"), candidates=picks,
               sameCandidate=picks == [source["hash"]], approval="另行确认两席，不使用场景生图令牌。",
               activeScope=scope.item["doc"]["distribution"])
        if done["state"] == "delivered":
            try:
                meta = lab.api("plan", dict(flow=ordinary["flow"], rev=ordinary["rev"], probeRun=done["id"]))
            except common.Fault as exc:
                record(name+"Plan", state="denied", code=exc.code, published=False)
            else:
                record(name+"Plan", state="readOnly", canPublish=meta.get("canPublish"), published=False)

    pending = estimate("beforeWithdraw")
    scope.change("local_only")
    assert not lab.rows()
    if pending:
        submit("retainedApproval", pending)
    scope.case("newPreview")
    fresh = estimate("afterWithdraw")
    if fresh:
        submit("newApproval", fresh)
    assert all(x["receipts"] == 0 for x in observations), "撤权后的私有作品仍可从普通工作流送交评委"
    assert all(x.get("code") == "scene_private" for x in observations)
    positive(lab)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--temp", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    with Lab(parser.parse_args()) as client:
        main(client)
