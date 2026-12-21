"""Independent static-material tests. Run against a new isolated loopback pair and synthetic data."""
from __future__ import annotations

import argparse
from pathlib import Path
import secrets
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_review_assert import reconcile  # noqa: E402
from p07_review_baseline import graph  # noqa: E402
from p07_review_lab import Lab, common, raster  # noqa: E402
from p07_review_permissions import install, input_graph, reevaluate, withhold  # noqa: E402


def recipe(lab, name, *, kinds, director=False, composite=False, direct=False, override=None):
    node = graph.node
    selection = []
    for kind in kinds:
        mat = lab.materials[kind]
        selection.append(f"{mat['id']}@{mat['version']}:{override or mat['purpose']}")
    nodes = [node("Request","input"), node("Materials","assets",selection=",".join(selection),emitRefs=not direct)]
    wires = [("input","text","assets","text")]
    text = "input"
    if director:
        nodes.append(node("LLM","director",model="blueText"))
        wires.append(("input","text","director","text"))
        text = "director"
    if direct:
        nodes.append(node("Generate","draw",model="greenEdit",promptPrefix="[main]"))
        wires.append(("assets","text","draw","text"))
    elif composite:
        for kind in ("actor","face"):
            k = kind+"_image"
            nodes += [node("RefsSelect",kind,useText=False,includePurposes=kind),
                      node("ImageGrid",k,sourceMode="refs",cellMaxSide=256)]
            wires += [("assets","refs",kind,"refs"), (kind,"refs",k,"refs")]
        nodes += [node("ImagePadResize","padded",mode="contain_pad",targetWidth=256,targetHeight=256),
                  node("ImageMask","mask",shape="ellipse"), node("ImageComposite","overlay"),
                  node("Frame","border"), node("Tone","tone"),
                  node("Generate","draw",model="greenEdit",promptPrefix="[main]",useDraft=True)]
        wires += [("actor_image","image","padded","image"), ("padded","image","mask","image"),
                  ("padded","image","overlay","base"), ("face_image","image","overlay","overlay"),
                  ("mask","image","overlay","mask"), ("overlay","image","border","image"),
                  ("border","image","tone","image"), ("tone","image","draw","draft"),
                  (text,"text","draw","text")]
    else:
        nodes += [node("RefsSelect","visible",useText=False,includePurposes="actor"),
                  node("Generate","draw",model="greenEdit",promptPrefix="[main]",refMode="port",requireRefs=True)]
        wires += [("assets","refs","visible","refs"), ("visible","refs","draw","refs"),
                  (text,"text","draw","text")]
    nodes.append(node("Output","deliver"))
    wires.append(("draw","image","deliver","image"))
    doc = dict(nodes=nodes,edges=[graph.edge("c"+str(i),*w) for i, w in enumerate(wires)])
    return install(lab, doc, name)


def exercise(lab):
    lab.setup()
    api = lab.api
    records = []
    actor = lab.materials["qing-actor"]
    face = lab.materials["qing-face"]
    actor_hash,face_hash = (m["image"]["sha256"] for m in (actor,face))

    def record(label, ok, **info):
        receipts = lab.rpc(op="status")["rows"]
        if receipts:
            lab.save(label+"-receipts.json", receipts)
        row = dict(case=label,passed=bool(ok),count=len(receipts),**info)
        records.append(row)
        lab.save("static.json",records)
        lab.event(label,passed=bool(ok),receipts=len(receipts))
        print(label,bool(ok),len(receipts),info.get("code"),flush=True)

    def grant(connection, material, allow):
        saved = api("provider/change",dict(kind="permission",connection=connection,
                     material=material["id"],version=material["version"],enabled=allow))
        assert saved["enabled"] is allow

    def check_ungranted(params, name):
        lab.case(name,"main")
        try:
            estimate = api("estimate",params)
        except common.Fault as exc:
            record(name,exc.code=="material_denied" and not lab.rows(),code=exc.code,stage="estimate")
            return
        permit = dict(params,approval=estimate["approval"],acceptCost="count",acceptOutput="variable")
        try:
            run = lab.wait(api("preview",permit))
        except common.Fault as exc:
            record(name,False,code=exc.code,stage="preview",acceptedEstimate=True)
            return
        record(name,False,code=run.get("code"),state=run["state"],stage="execution",acceptedEstimate=True)

    def test_overlay():
        args = recipe(lab,"layers",kinds=["qing-actor","qing-face"],composite=True)
        lab.case("composition","main")
        estimate = api("estimate",args)
        draw = estimate["actions"][0]
        materials = [m["image"]["sha256"] for m in draw.get("pixelSources", [])]
        assert set(materials)=={actor_hash,face_hash} and not draw["refs"]
        stale = dict(args,approval=estimate["approval"],acceptCost="count",acceptOutput="variable")
        grant("green",face,False)
        check_ungranted(args,"compositionBlocked")
        blocked = lab.deny("preview",stale,"material_denied","approval")
        grant("green",face,True)
        restored = lab.deny("preview",stale,"approval")
        assert not lab.rows()
        lab.case("composition","main")
        plan, trial = lab.preview(args)
        assert trial["state"]=="delivered", (trial["state"],trial.get("code"),trial.get("error"))
        output = next(x for x in trial["trace"] if x["id"]=="tone")["outputs"]["image"]
        retained = [m["image"]["sha256"] for m in output["provenance"]]
        assert len(lab.rows())==1 and len(lab.rows()[0]["images"])==1
        wire = lab.rows()[0]["images"][0]["sha256"]
        lab.save("layers.json",reconcile(lab,trial,"layers",planned=plan))
        record("composition",set(retained)==set(materials) and wire==output["sha256"],
               submitted=wire,sources=materials,outputSources=retained,blocked=blocked,restored=restored)

    def no_transitive_grant():
        # The same normalized pixels at a new version do not inherit a direct per-version
        # grant. A standing project allowance is not a permission for arbitrary static inputs.
        clone = api("material/import",dict(id=actor["id"],version=actor["version"],label="repeat",
                    purpose="actor",data=raster("#448866")))
        assert clone["version"]==actor["version"]+1 and clone["image"]["sha256"]==actor_hash
        lab.materials["copy"] = clone
        world = dict(kind="world_permission",connection="green",scopeType="world",scopeTarget="*",
                     allowJudge=True)
        api("provider/change",dict(world,enabled=True))
        check_ungranted(recipe(lab,"mirror",kinds=["copy"]),"unboundVersion")
        sel = f"{clone['id']}@{clone['version']}:actor"
        nodes = [graph.node("Request","entry"),graph.node("Materials","refs",emitRefs=True,selection=sel),
                 graph.node("LLM","director",model="greenText",useRefs=True),
                 graph.node("Generate","paint",model="greenEdit",promptPrefix="[main]"),
                 graph.node("Output","end")]
        wires = [("entry","text","refs","text"), ("entry","text","director","text"),
                 ("refs","refs","director","refs"), ("director","text","paint","text"),
                 ("paint","image","end","image")]
        vision = dict(nodes=nodes,edges=[graph.edge("e"+str(i),*w) for i,w in enumerate(wires)])
        check_ungranted(install(lab,vision,"viewer"), "visionDirector")
        api("provider/change",dict(world,enabled=False))

    def history_source():
        lab.case("boardOriginal","main")
        args = install(lab,input_graph(lab),"historySource")
        est,trial = lab.preview(args)
        assert trial["state"]=="delivered" and len(lab.rows())==2
        lab.save("boardOriginal.json",reconcile(lab,trial,"boardOriginal",planned=est))
        candidate = trial["sha256"]
        record("boardOriginal",True,candidate=candidate)
        lab.case("missingSource","main")
        fork = reevaluate(trial,"greenText")
        before = api("fork/estimate",fork)
        expected = {actor_hash,face_hash}
        assert expected=={r["image"]["sha256"] for r in before["actions"][0]["pixelSources"]}
        assert before["count"]==1 and not before["images"] and not lab.rows()
        with withhold(lab,face["image"]):
            denied = lab.deny("estimate",args,"file_missing")
            try:
                api("fork/estimate",fork)
            except common.Fault as error:
                planned = error.code
            else:
                planned = "allowed"
            try:
                retrial = lab.wait(api("fork",dict(fork,approval=before["approval"],acceptCost="count")))
            except common.Fault as error:
                code,state = error.code,"denied"
            else:
                code,state = retrial.get("code"),retrial["state"]
            record("missingSource",not lab.rows() and code=="file_missing" and state in ("denied","failed"),
                   estimate=denied,historyEstimate=planned,historyState=state,code=code,
                   missing=face["image"]["original"],candidate=candidate)
        lab.case("recoveredSource","main")
        fresh = api("fork/estimate",fork)
        child = lab.wait(api("fork",dict(fork,approval=fresh["approval"],acceptCost="count")),"delivered")
        assert child["sha256"]==candidate and child["counts"]["draws"]==0
        assert len(lab.rows())==1 and lab.rows()[0]["kind"]=="judge"
        lab.save("recoveredSource.json",reconcile(lab,child,"recoveredSource",planned=fresh))
        record("recoveredSource",True,child=child["id"],candidate=candidate,draws=0)

    def project():
        args = recipe(lab,"cross",kinds=["qing-actor","qing-face"],director=True)
        def publish(label):
            lab.case(label,"main")
            est, trial = lab.preview(args)
            assert trial["state"]=="delivered", (trial["state"],trial.get("code"),trial.get("error"))
            assert est["count"]==2 and est["images"]==1 and len(lab.rows())==2
            assert [x["kind"] for x in lab.rows()]==["text","edit"]
            assert not lab.rows()[0]["images"] and [x["sha256"] for x in lab.rows()[1]["images"]]==[actor_hash]
            lab.save(label+".json",reconcile(lab,trial,label,planned=est))
            scope = dict(flow=trial["flow"],rev=trial["rev"],probeRun=trial["id"])
            plan = api("plan",scope)
            assert plan["canPublish"] and not plan["uncovered"]
            sealed = dict(scope,epoch=plan["epoch"],approval=plan["approval"],
                          grant=dict(cap=10,parallel=1,hours=1,acceptCost="count",acceptOutput="variable"))
            release = api("publish",sealed)["active"]
            record(label,True,sentOrder=[[],[actor_hash]],filteredOut=face_hash,release=release)
            return scope,release
        def public(label, wanted):
            lab.case(label,"main")
            status,answer = lab.http("/v1/renders",dict(request="合成观察"),secrets.token_hex(16))
            code = answer.get("code")
            if status==202:
                run = lab.wait(answer)
                code = run.get("code")
                assert run["state"]=="delivered", (run["state"],code)
                assert [x["kind"] for x in lab.rows()]==["text","edit"]
                assert not lab.rows()[0]["images"] and [x["sha256"] for x in lab.rows()[1]["images"]]==[actor_hash]
            ok = status==wanted and len(lab.rows())==(2 if wanted==202 else 0)
            record(label,ok,expected=wanted,http=status,code=code,release=release)
        scope,release = publish("publishedInput")
        public("original",202)
        grant("blue",actor,False)  # Blue saw only text.
        public("textOnlyRecipient",202)
        grant("blue",actor,True)
        scope,release = publish("filterOnly")
        grant("green",face,False)  # RefsSelect removed face.
        public("excludedMaterial",202)
        grant("green",face,True)
        scope,release = publish("actualInput")
        grant("green",actor,False)  # Actual receiver and actual material.
        public("actualRecipient",409)
        lab.case("approvalAfterRevocation","main")
        result = {}
        try:
            later = api("plan",scope)
        except common.Fault as exc:
            result["replanCode"]=exc.code
            result["canPublish"]=False
        else:
            result["canPublish"]=later["canPublish"]
        record("approvalAfterRevocation",not result["canPublish"] and not lab.rows(),**result)
        grant("green",actor,True)
        public("restoredGrant",409)

    check_ungranted(recipe(lab,"direct",kinds=["tao-actor"],direct=True),"directBlocked")
    check_ungranted(recipe(lab,"refs",kinds=["tao-actor"]),"portBlocked")
    check_ungranted(recipe(lab,"changed",kinds=["qing-face"],override="actor"),"wrongPurpose")
    test_overlay()
    history_source()
    project()
    no_transitive_grant()
    assert all(r["passed"] for r in records), [r["case"] for r in records if not r["passed"]]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--temp", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    with Lab(parser.parse_args()) as client:
        exercise(client)
