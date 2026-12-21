"""Longitudinal B1/B2 fixture for the real API and author CLI."""
from __future__ import annotations

from copy import deepcopy
import secrets

from p07_review_assert import artifact, digest, fingerprint, reconcile, resized
from p07_review_baseline import offline_vision
from p07_review_lab import raster


def originals(run):
    return [{"id": b["batchId"], "node": b["id"], "stage": b["stage"],
             "candidates": b["candidates"], "mapping": b["mapping"],
             "votes": b["ticketsHash"], "seatsHash": fingerprint(b["seats"])} for b in run["reviewBatches"]]


def three(lab, label="three", *, existing=None, distinct_seats=False):
    if existing is None:
        g = offline_vision()
        if distinct_seats:
            panel = next(n["data"] for n in g["nodes"] if n["id"]=="judge")
            panel.update(rubric="第一席核对物体空间与承重。",rubric2="第二席核对服装与身份。")
        doc = lab.api("new", dict(name="合成三图原批次", id="ordinary", graph=g))
    else:
        doc = existing
    lab.case(label, "three")
    args = dict(flow=doc["id"], rev=doc["rev"], request="三张馆藏卡·" + secrets.token_hex(6))
    run = lab.wait(lab.api("preview", args), "delivered")
    assert not lab.rows() and len(run["reviewBatches"]) == 1
    b = run["reviewBatches"][0]
    assert len(b["candidates"]) == len({c["sha256"] for c in b["candidates"]}) == 3
    for i, img in enumerate(b["candidates"], 1):
        pixels = artifact(lab, run, img["sha256"])
        if label == "three" and lab.out.name.startswith("history"):
            lab.save(f"{label}-{i}.png", pixels)
    lab.save(label+".json", dict(originals=originals(run), run=run["id"], counts=run["counts"],
                                 graph=run["hash"], revision=run["rev"], state=run["state"]))
    lab.event(label, parent=run["id"], candidates=len(b["candidates"]), receipts=len(lab.rows()))
    return doc, run


def move(lab, doc):
    g = deepcopy(doc["graph"])
    g["nodes"][0]["ui_properties"]["position"]["x"] += 57
    current = lab.api("save", dict(flow=doc["id"], name=doc["name"], rev=doc["rev"], graph=g))
    assert current["rev"] == doc["rev"] + 1 and current["graph"] != doc["graph"]
    return current


def old_history(lab, source, silent=True):
    before = fingerprint(lab.rows())
    current = lab.api("runs/"+source["id"])
    via_cli = lab.cli("atelier.py", "run", "show", source["id"])
    assert current == source and originals(current) == originals(via_cli)
    for b in current["reviewBatches"]:
        for c in b["candidates"]:
            artifact(lab, current, c["sha256"])
    assert before == fingerprint(lab.rows())
    if not silent:
        lab.event("history", id=current["id"], runsHash=fingerprint(originals(current)),
                  revision=current["rev"], receipts=len(lab.rows()), unchangedViaApiCli=True)


def isolate(lab, label, outcome):
    lab.case(label, outcome, denyBlind=[*lab.forbidden_text, "pixel-editor", "gemini-3.1-flash-image",
                                       "gemini-3.5-flash", "plain-critic", "blueText", "greenText",
                                       "draft_paint", "repair_gate", "fallback_refine"])


def summarize(lab, source, b, label, *, cli=True, reject=False):
    isolate(lab, label, "aggregate")
    settings = dict(rule="weighted", seat1Weight=60, seat2Weight=30, seat3Weight=10)
    if reject:
        settings.update(threshold=100)
    options = dict(id=source["id"], mode="aggregate", batchNode=b["id"], batchId=b["batchId"], **settings)
    est = lab.api("fork/estimate", options)
    assert est["count"] == est["images"] == 0 and "approval" not in est
    if cli:
        argv = ["run", "aggregate", source["id"], "--batch-node", b["id"], "--batch-id", b["batchId"],
                "--rule", "weighted", "--seat1-weight", "60", "--seat2-weight", "30",
                "--seat3-weight", "10", "--wait", "60"]
        if reject:
            argv += ["--threshold", "100"]
        reply = lab.cli("atelier.py", *argv, check=False)
        assert "id" in reply, (reply.get("code"), reply.get("error"))
    else:
        reply = lab.api("fork", options)
    child = lab.wait(reply)
    expected = "delivered" if not reject and b["accepted"] else "rejected"
    assert child["state"] == expected, (child.get("code"), child.get("error"), expected)
    info = reconcile(lab, child, label)
    assert child["mode"] == "aggregate" and child["parent"] == source["id"]
    assert child["counts"]["draws"] == child["counts"]["judges"] == len(lab.rows()) == 0
    assert child["counts"]["aggregations"] == 1 and not child["actions"]
    assert originals(child) == [dict(next(item for item in originals(source) if item["node"] == b["id"]),
                                    node="decision")]
    assert child["reviewBatches"][0]["rule"] == "weighted"
    assert all(child["reviewBatches"][0]["settings"][k] == v for k,v in settings.items())
    assert child["reviewBatches"][0]["policyHash"] != b["policyHash"]
    assert [s["id"] for s in child["trace"]] == ["source", "decision", "delivery"]
    old_history(lab, source)
    lab.save(label+".json", dict(info, result="通过", expected=expected, method="cli" if cli else "api",
                                immutableBeforeAfter=fingerprint(originals(source))))
    lab.event(label, source=source["id"], batch=b["id"], child=child["id"], state=child["state"],
              counts=child["counts"], receipts=len(lab.rows()))
    return child


def replace(lab, source, b, label, *, models, cli=False, reject=False, subset=None):
    isolate(lab, label, "reject" if reject else "three")
    params = dict(id=source["id"], mode="review", batchNode=b["id"], batchId=b["batchId"], models=models)
    opts = ["run", "rereview", source["id"], "--batch-node", b["id"], "--batch-id", b["batchId"]]
    for mid in models:
        opts += ["--model", mid]
    candidates = b["candidates"]
    if subset:
        candidates = [candidates[i] for i in subset]
        params["candidateIds"] = [c.get("selectionId",c["id"]) for c in candidates]
        for c in candidates:
            opts += ["--candidate", c.get("selectionId",c["id"])]
    est = lab.cli("atelier.py", *opts, "--estimate") if cli else lab.api("fork/estimate", params)
    assert est["images"] == 0 and est["count"] == len(models)
    assert {a["kind"] for a in est["reservations"]} == {"judge"}
    assert est["candidates"] == [c["sha256"] for c in candidates]
    assert est["parent"] == source["id"] and est["batchId"] == b["batchId"]
    assert not lab.rows()
    lab.deny("fork", params, "cost_unknown", "approval")
    lab.deny("fork", dict(params, acceptCost="count"), "approval")
    lab.deny("fork", dict(params, approval=est["approval"]), "cost_unknown")
    changed = ["greenText"] if models[0] == "blueText" else ["blueText"]
    lab.deny("fork", dict(params, models=changed, acceptCost="count", approval=est["approval"]), "approval")
    assert not lab.rows()
    if cli:
        accepted = lab.cli("atelier.py", *opts, "--approval", est["approval"], "--accept-cost", "count",
                           "--wait", "60", check=False)
        assert "id" in accepted, (accepted.get("code"), accepted.get("error"))
    else:
        accepted = lab.api("fork", dict(params, approval=est["approval"], acceptCost="count"))
    child = lab.wait(accepted)
    expected = "rejected" if reject else "delivered"
    assert child["state"] == expected, (child.get("code"), child.get("error"), len(lab.rows()))
    lab.deny("fork", dict(params, approval=est["approval"], acceptCost="count"), "approval_used")
    proof = reconcile(lab, child, label, planned=est)
    rows = lab.rows()
    assert len(rows) == len(models) and all(r["kind"] == "judge" for r in rows)
    assert child["counts"]["draws"] == 0 and child["counts"]["judges"] == len(models)
    assert child["counts"]["aggregations"] == 1
    assert child["parent"] == source["id"] and child["mode"] == "review"
    assert [s["id"] for s in child["trace"]] == ["source", "blind", "panel", "decision", "delivery"]
    fresh = child["reviewBatches"][0]
    assert fresh["candidates"] == candidates and fresh["ticketsHash"] != b["ticketsHash"]
    assert len(fresh["seats"]) == len(models) and fresh["accepted"] != reject
    assert all(r["authOk"] and not r["hasCritique"] and not r["hasDirector"] for r in rows)
    original_by_alias = [artifact(lab, source, v["sha256"]) for v in fresh["mapping"]]
    for row in rows:
        got = row["images"][:len(candidates)]
        assert [pic["sha256"] for pic in got] == [digest(resized(raw, 1024)) for raw in original_by_alias]
        if b["judgeMode"] == "local_sim" or not any(s["input"].get("hasPrompt") for s in b["seats"]):
            assert len(row["images"]) == len(candidates) and not row["hasRequest"]
        else:
            assert row["hasRequest"]
            if len(models) == 1:
                refs = next(s["input"]["refSha"] for s in b["seats"] if s["input"]["refCount"])
                assert [pic["sha256"] for pic in row["images"][len(candidates):]] == refs
    if not reject:
        winner = candidates[fresh["decision"]["winner"]-1]
        assert child["sha256"] == winner["sha256"]
    else:
        assert not child["ready"] and "sha256" not in child
    old_history(lab, source)
    lab.save(label+".json", dict(proof, result="通过", expected=expected, method="cli" if cli else "api",
                                originalBeforeAfter=originals(source), preflight=est["reservations"],
                                candidateDisclosure=est["candidates"], blocked=["缺预演", "缺计次确认", "改收件人", "复用凭据"]))
    lab.event(label, source=source["id"], batch=b["id"], child=child["id"], state=child["state"],
              counts=child["counts"], receipts=len(lab.rows()))
    return child


def history(lab, baseline, *, setup_only=False):
    _, multi = baseline(lab)
    lab.forbidden_text = [lab.active["director"], lab.active["critique"], multi["id"]]
    document, three_run = three(lab,distinct_seats=setup_only)
    lab.forbidden_text.append(three_run["id"])
    m = multi["reviewBatches"]
    assert [b["id"] for b in m] == ["repair_gate", "repair_gate:repair", "fb_verdict"]
    assert [b["stage"] for b in m] == ["main", "repair", "fallback"]
    assert [b["accepted"] for b in m] == [False, False, True]
    t = three_run["reviewBatches"][0]
    first = lab.publish(multi, 11)["target"]
    second = lab.publish(multi, 11)["target"]
    assert first["release"] != second["release"]
    moved = move(lab, document)
    moved_multi = move(lab, lab.doc)
    old = lab.materials["qing-face"]
    other = lab.api("material/import", dict(id=old["id"], version=old["version"], purpose="face",
                                            label="new-library-face", data=raster("#153a80")))
    changed = lab.api("semantic/binding", dict(id=lab.bindings[1], rev=1, material_version=other["version"]))
    assert changed["material_version"] != old["version"] and old["image"]["sha256"] != other["image"]["sha256"]
    _, newer = three(lab, "three-current", existing=moved)
    assert not {c["sha256"] for c in t["candidates"]}.intersection(
        c["sha256"] for c in newer["reviewBatches"][0]["candidates"])
    lab.event("workspace-changes", before=first, after=second, oldAsset=old["image"]["sha256"],
              currentAsset=other["image"]["sha256"], binding=changed["rev"], revisions=[moved["rev"], moved_multi["rev"]])
    pid = lab.server.pid
    lab.stop()
    lab.start()
    assert lab.server.pid != pid and lab.http("/v1/capabilities")[1]["target"] == second
    assert not lab.rows()
    old_history(lab, multi, silent=False)
    old_history(lab, three_run, silent=False)
    if setup_only:
        return multi, three_run
    history_cases(lab, multi, m, three_run, t)


def single(lab):
    lab.forbidden_text = []
    _, source = three(lab)
    batch = source["reviewBatches"][0]
    replace(lab, source, batch, "B1-single", models=["greenText"], cli=True)
    replace(lab, source, batch, "B1-double", models=["blueText", "greenText"])


def history_cases(lab, multi, m, three_run, t):
    base = dict(id=multi["id"], mode="review", models=["greenText"])
    blocked = [lab.deny("fork/estimate", base, "review_batch")]
    for arg, code in ((dict(batchNode="madeUp"), "review_batch"),
                      (dict(batchNode=m[0]["id"], batchId=m[1]["batchId"]), "review_batch"),
                      (dict(batchNode=m[0]["id"], candidateIds=[m[2]["candidates"][0]["id"]]), "review_batch"),
                      (dict(batchNode=m[0]["id"], candidateIds=[t["candidates"][0]["id"]]), "review_batch"),
                      (dict(batchNode=m[0]["id"], ballots={"score":99}), "extra_field"),
                      (dict(batchNode=m[0]["id"], models=[]), "review_choice")):
        blocked.append(lab.deny("fork/estimate", {**base, **arg}, code))
    assert not lab.rows()
    lab.event("B1-invalid", blocked=blocked, receipts=len(lab.rows()))
    summarize(lab, three_run, t, "B1-ordinary-weights")
    replace(lab, three_run, t, "B1-ordinary", models=["blueText", "greenText"], cli=True)
    rejected = replace(lab, three_run, t, "B1-all-rejected", models=["greenText"], reject=True)
    summarize(lab, rejected, rejected["reviewBatches"][0], "B1-still-rejected", cli=False)
    replace(lab, rejected, rejected["reviewBatches"][0], "B1-after-reject", models=["blueText"], cli=True)
    replace(lab, three_run, t, "B1-subset", models=["greenText"], cli=True, subset=[0,2])
    for i, (b, model) in enumerate(zip(m, ("greenText", "greenText", "blueText"))):
        summarize(lab, multi, b, "B1-weights-"+b["stage"], cli=i != 1)
        replace(lab, multi, b, "B1-referee-"+b["stage"], models=[model], cli=i != 0)
    old_history(lab, multi, silent=False)
    old_history(lab, three_run, silent=False)
