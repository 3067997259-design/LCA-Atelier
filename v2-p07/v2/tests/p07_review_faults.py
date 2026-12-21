"""Historical route reproduction, review boundary cases and interrupted grants."""
from __future__ import annotations

from copy import deepcopy
import secrets

from p07_review_assert import check_chain, digest, fingerprint
from p07_review_baseline import graph, historic_wires


def clone(lab, label, document):
    doc = lab.api("new", dict(id=label, name=label, graph=document))
    return dict(flow=doc["id"], rev=doc["rev"], sceneBody=lab.body)


def data(g, key):
    return next(n["data"] for n in g["nodes"] if n["id"] == key)


def old_graph(lab):
    """Historical fallback edges parsed as literals. Keep today's provider setup, never execute the old script."""
    g = deepcopy(lab.doc["graph"])
    data(g, "out").update(reviewed=False)
    data(g, "fb_refine_brief").update(slotCount=2, template="{in1}\n\n【本轮锁定参考】\n{in2}")
    g["nodes"] = [n for n in g["nodes"] if n["id"] not in ("fb_candidates", "fb_anonymize", "fb_jury", "fb_verdict", "draft_brief")]
    g["edges"] = [e for e in g["edges"] if not e["id"].startswith("fb_link_")
                  and e["target"] != "draft_brief"
                  and (e["target"], e["targetHandle"]) != ("repair_gate", "text")]
    for e in g["edges"]:
        if e["source"] == "draft_brief":
            e["source"] = "director"
        if (e["target"], e["targetHandle"]) == ("jury", "text"):
            e["source"] = "director"
    g["edges"] += [graph.edge(*wire) for wire in historic_wires()]
    return g


def wire_summary(g):
    return {"nodeTypes": {n["id"]: n["type"] for n in g["nodes"]},
            "edges": [[e["source"],e["sourceHandle"],e["target"],e["targetHandle"]] for e in g["edges"]],
            "reviewed": data(g,"out")["reviewed"]}


def prior(lab):
    g = old_graph(lab)
    args = clone(lab, "beforeRoute", g)
    notes = {}
    for case, params, n, old in (("A1-original", args, 10, True), ("A1-fixed", lab.args, 11, False)):
        lab.case(case, "fallback")
        est, run = lab.preview(params)
        assert est["count"] == n, est["count"]
        check_chain(lab, run, case, stage="fallback", sends=n, old=old, plan=est)
        notes[case] = dict(opinionSha=digest(lab.active["critique"].encode()), receipts=len(lab.rows()),
                           critiqueInRebuild=lab.rows()[8]["hasCritique"], critiqueInRefine=lab.rows()[9]["hasCritique"],
                           refineImage=run["actions"][9]["image"]["sha256"],
                           reviewed=run["receipt"].get("finalReview"),
                           graph=wire_summary(run["graph"]), plan=est["reservations"])
    assert notes["A1-original"]["opinionSha"] != notes["A1-fixed"]["opinionSha"]
    lab.save("A1-wiring.json", dict(result="通过", comparison=notes, oldFallbackAssembly="source AST literals",
             scope="按旧脚本还原兜底接线，沿用本轮假服务和参考图，不代表真实画面变化的唯一成因。"))
    public = lab.publish(run, 11)
    target = public["target"]
    before = fingerprint(lab.rows())
    lab.api("activate", {"release":"V1", "epoch":target["epoch"]})
    fallback = lab.http("/v1/capabilities")[1]["target"]
    assert fallback["mode"] == "local" and fallback["release"] == "V1"
    lab.api("activate", {"release":target["release"], "epoch":fallback["epoch"]})
    renewed = lab.http("/v1/capabilities")[1]["target"]
    assert renewed["mode"] == "external" and renewed["release"] == target["release"]
    status, error = lab.http("/v1/renders", public, secrets.token_hex(16))
    assert status == 409 and error["code"] == "target_changed"
    assert before == fingerprint(lab.rows())
    lab.event("A1-switch", publish=target, rollback=fallback, back=renewed, addedReceipts=0)


def static_paths(lab):
    lab.case("A04-paths", "malformed")
    tests = []
    for key, attrs in (("fb_jury", dict(model="")), ("jury", dict(model2="")),
                       ("jury", dict(requireAllSeats=False)), ("repair_gate", dict(rejudgeModel=""))):
        g = deepcopy(lab.doc["graph"])
        data(g, key).update(**attrs)
        tests.append((key+"-"+next(iter(attrs)), g))
    for op in ("Tone", "Signature"):
        g = deepcopy(lab.doc["graph"])
        g["nodes"].append(graph.node(op, "changed", 6500, 300))
        next(e for e in g["edges"] if e["target"] == "out")["target"] = "changed"
        g["edges"].append(graph.edge("unchecked", "changed", "image", "out", "image"))
        tests.append(("added"+op, g))
    g = old_graph(lab)
    data(g,"out")["reviewed"] = True
    tests.append(("wrongwire", g))
    checks = []
    for i, (case, g) in enumerate(tests):
        doc = clone(lab, "path"+str(i), g)
        estimate = lab.deny("estimate", doc, "review_path")
        publish = lab.deny("plan", dict(flow=doc["flow"], rev=doc["rev"]), "review_path")
        checks.append({"problem":case,"estimate":estimate,"plan":publish})
    assert not lab.rows()
    lab.event("A04-paths", cases=checks, receipts=0)


def verdicts(lab):
    seed = secrets.token_hex(12)
    paired = {}
    for label, mode, hard, stage, sends, decision in (
        ("A04-malformed", "malformed", False, None, 11, "unknown"),
        ("A08-required", "unknown", False, None, 11, "unknown"),
        ("A08-optional", "optional", False, "main", 6, "pass"),
        ("A08-ordinary", "shelf", False, "main", 6, "pass"),
        ("A08-sixth", "shelf", True, None, 11, "fail"),
    ):
        body = dict(lab.body, request=lab.body["request"] + ("必须够第六层。" if hard else ""))
        lab.case(label, mode, **({"seed":seed} if mode == "shelf" else {}))
        est, run = lab.preview(dict(lab.args, sceneBody=body))
        evidence = check_chain(lab,run,label,stage=stage,sends=sends,state="delivered" if stage else "rejected",plan=est)
        assert evidence["batches"][-1]["decision"]["outcome"] == decision
        if mode == "malformed":
            last = evidence["batches"][-1]["seats"][0]
            assert last["status"] == "abstained" and last["code"] == "judge_malformed"
            assert "有效判词" in run["error"]
        else:
            for batch in evidence["batches"]:
                assert all(s["status"] == "ok" and s["reasons"]["A"] for s in batch["seats"])
                if mode in ("unknown","shelf"):
                    assert all(s["scores"]["A"] == 99 for s in batch["seats"])
                if mode == "optional":
                    assert all(s["checks"]["A"]["optional"] == "unknown" for s in batch["seats"])
        if mode == "shelf":
            paired[label] = dict(sha256=evidence["batches"][0]["candidates"][0]["sha256"],
                                 decision=evidence["batches"][0]["decision"]["outcome"],
                                 hardShelf=hard, score=evidence["batches"][0]["seats"][0]["scores"]["A"])
    assert paired["A08-ordinary"]["sha256"] == paired["A08-sixth"]["sha256"]
    assert paired["A08-ordinary"]["decision"] != paired["A08-sixth"]["decision"]
    lab.event("A08-same-image", examples=paired)
    g = deepcopy(lab.doc["graph"])
    for key in ("jury", "fb_jury"):
        data(g,key).update(optionalUnknown="reject")
    args = clone(lab,"strictOptional",g)
    lab.case("A08-optional-stop","optional")
    est,run = lab.preview(args)
    evidence = check_chain(lab,run,"A08-optional-stop",stage=None,sends=11,state="rejected",plan=est)
    assert evidence["batches"][-1]["decision"]["outcome"] == "unknown"


def permit(lab, enabled, *, conn="green"):
    m = lab.materials["qing-face"]
    return lab.api("provider/change", dict(kind="permission", connection=conn, material=m["id"],
                                          version=m["version"], enabled=enabled))


def judge(lab, refs, *, conn="blue"):
    return lab.api("provider/change", dict(kind="judge_permission", connection=conn, enabled=True,
                                          allowCandidates=True, allowReferences=refs))


def revocations(lab, hold):
    lab.case("A06-dry","main")
    est = lab.api("estimate",lab.args)
    args = dict(lab.args, approval=est["approval"], acceptCost="count", acceptOutput="variable")
    disabled = permit(lab, False)
    first = lab.deny("preview",args,"approval","material_denied")
    enabled = permit(lab, True)
    second = lab.deny("preview",args,"approval")
    est = lab.api("estimate",lab.args)
    args["approval"] = est["approval"]
    judge(lab,False)
    third = lab.deny("preview",args,"judge_denied")
    judge(lab,True)
    fourth = lab.deny("preview",args,"approval")
    assert not lab.rows()
    lab.event("A06-before-send", receipts=0, permitRevisions=[disabled["rev"],enabled["rev"]],
              denied=[first,second,third,fourth])
    lab.case("A06-mid","fallback",holdAt=7)
    est = lab.api("estimate",lab.args)
    args["approval"] = est["approval"]
    item = lab.api("preview",args)
    try:
        hold(lab,7)
        changed = judge(lab,False)
    finally:
        lab.rpc(op="release")
    run = lab.wait(item)
    result = check_chain(lab,run,"A06-mid",stage=None,sends=7,state="failed",plan=est)
    assert result["errorCode"] in ("judge_denied","not_authorized","disabled"), result["errorCode"]
    assert result["node"] == "repair_gate" and not changed["allowReferences"]
    judge(lab,True)
    lab.case("A06-mid-restore","fallback",holdAt=4)
    est = lab.api("estimate",lab.args)
    args["approval"] = est["approval"]
    item = lab.api("preview",args)
    try:
        hold(lab,4)
        permit(lab,False)
        permit(lab,True)
    finally:
        lab.rpc(op="release")
    run = lab.wait(item)
    result = check_chain(lab,run,"A06-mid-restore",stage=None,sends=4,state="failed",plan=est)
    assert result["errorCode"] in ("material_denied","not_authorized"), result["errorCode"]


def faults(lab, hold):
    prior(lab)
    static_paths(lab)
    verdicts(lab)
    revocations(lab,hold)
