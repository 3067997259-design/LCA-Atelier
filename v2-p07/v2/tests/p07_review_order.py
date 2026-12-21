"""Check physical attachment identity, role labels and sender/receiver digests on a private HTTPS loopback."""
from __future__ import annotations

import argparse
from copy import deepcopy
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_review_lab import Lab, raster  # noqa: E402
from p07_review_assert import artifact, digest, reconcile, resized  # noqa: E402


PRESERVE = ["参考图顺序：作者留言，不要裁掉手和书。", "镜头约束", "踮脚伸手", "观察者本人不入镜"]
SUBJECTS = {
    "actor": ("actor", "one", "qing-actor"), "face": ("face", "one", "qing-face"),
    "actor2": ("actor", "two", "jin-actor"), "face2": ("face", "two", "jin-face"),
    "wide": ("wide", "room", "room-wide"),
}


def second_subject(lab):
    lab.api("semantic/entity", dict(id="jin", kind="character", name="榛果", world_id="demo",
                                  externalMappings=[dict(externalId="jinzi")], privateNotes=lab.secret))
    for role, rgb in (("face","#914328"),("actor","#7088c9")):
        mat = lab.api("material/import", dict(label=role+"-second", purpose=role, data=raster(rgb)))
        lab.materials["jin-"+role] = mat
        for conn in ("blue","green"):
            lab.api("provider/change", dict(kind="permission", connection=conn, material=mat["id"],
                                             version=mat["version"], enabled=True))
        lab.api("semantic/binding", dict(entity_id="jin", material_id=mat["id"], material_version=mat["version"],
                                        variant="summer", status="default", roleLabel="榛果"))
    lab.body["characters"].append(dict(id="jinzi",visible=True,action="在走道等待",outfit="summer"))
    d = deepcopy(lab.doc)
    data = {n["id"]:n["data"] for n in d["graph"]["nodes"]}
    for n in ("fallback_refine", "refine_paint"):
        data[n].update(draftOrder="refs-first", model="blueEdit")
    for n in ("draft_paint", "fallback_draft"):
        data[n].update(model="greenEdit")
    data["director"].update(model="blueText")
    data["jury"].update(model="greenText",model2="blueText",model3="greenText")
    data["fb_jury"].update(model="blueText")
    data["repair_gate"].update(model="blueEdit",rejudgeModel="greenText")
    data["jury_refs"].update(includePurposes="actor,face")
    # Two distinct selection slots for the same physical image. The next re-review picks only slot #2.
    data["candidates"].update(count=2)
    d["graph"]["edges"].append(dict(id="duplicate",source="refine_paint",sourceHandle="image",
                                    target="candidates",targetHandle="second",edge_type="data"))
    lab.doc = lab.api("save",dict(flow=d["id"],rev=d["rev"],name=d["name"],graph=d["graph"]))
    lab.args.update(rev=lab.doc["rev"],sceneBody=lab.body)


def expected_roles(two):
    # Independently specified from known raw fixture colors and manually enumerated graph connections.
    if two:
        start = ["actor","actor2","wide"]
        polish = ["face","face2","actor","actor2","wide"]
        compare = ["actor","actor2","face","face2"]
        first = ["main","main"]
    else:
        start, polish = ["actor","wide"], ["face","actor","wide"]
        compare, first = ["actor","face","wide"], ["main"]

    def with_draft(role):
        return [*polish,role] if two else [role,*polish]

    return [[],start,with_draft("draft"),first,[*first,*compare],[*first,*compare],["main",*compare],
            ["repair",*compare],start,with_draft("rebuild"),["fallback",*compare]]


def slots(roles,judge):
    result = []
    for n, role in enumerate(roles,1):
        if role in SUBJECTS:
            purpose, name, _ = SUBJECTS[role]
            result.append(dict(number=n,role=purpose,identities=[name],alias=""))
        else:
            result.append(dict(number=n,role="candidate" if judge else "draft",identities=[],
                               alias=chr(64+n) if judge else ""))
    return result


def issues(actual,expected):
    return [{k:v for k,v in label.items() if k!="digest"} for label in actual]!=expected


def prove(lab,run,roles,materials):
    rows = lab.rows()
    assert len(rows)==len(roles)
    results = []
    actions = [a for a in run["actions"] if a["state"]=="confirmed"]
    assert len(rows)==len(actions)
    for row,stamps,action in zip(rows,roles,actions):
        assert [img["role"] for img in row["images"]]==stamps
        if row["kind"]=="edit":
            original = artifact(lab,run,action["image"]["sha256"])
            materials[row["role"]] = (digest(original),digest(resized(original,1024)))
        is_judge = row["kind"]=="judge"
        observed = [im["sha256"] for im in row["images"]]
        wanted = [materials[role][int(is_judge)] for role in stamps]
        assert wanted==observed,(action["node"],stamps)
        order = row["order"]
        expected = slots(stamps,is_judge)
        bad = []
        if issues(order["labels"],expected):
            bad.append("prompt")
        if issues(order["inlines"],expected if row["protocol"]=="google" else []):
            bad.append("inline")
        if row["protocol"]=="google" and [x["digest"] for x in order["labels"]]!=[x["digest"] for x in order["inlines"]]:
            bad.append("different")
        if not all(order["preserved"]):
            bad.append("author")
        if row["kind"]=="edit":
            assert row["hasCritique"]==(row["role"] in ("repair","rebuild"))
        results.append(dict(node=action["node"],protocol=row["protocol"],kind=row["kind"],index=row["index"],
                            promptSha=row["promptHash"],bodySha=row["bodyHash"],expected=expected,
                            orderedImageSha=observed,senderAndReceiverAgree=True,errors=bad))
    return results


def material_hashes(lab):
    return {role:(lab.materials[key]["image"]["sha256"],digest(resized(data,1280)))
            for role,(_,_,key) in SUBJECTS.items() if key in lab.materials
            for data in [material_png(lab,key)]}


def material_png(lab,key):
    import base64
    colors={"qing-actor":"#448866","qing-face":"#c5649a","room-wide":"#d9b16e",
            "jin-face":"#914328","jin-actor":"#7088c9"}
    assert key in lab.materials
    return base64.b64decode(raster(colors[key]),validate=True)


def exercise(lab,baseline):
    lab.setup()
    lab.body["request"]+="\n"+PRESERVE[0]
    if not baseline:
        lab.case("length","reject")
        oversized = deepcopy(lab.doc["graph"])
        fmt = next(n for n in oversized["nodes"] if n["id"]=="draft_brief")
        fmt["data"]["template"] = "{in1}"*4 + "{in2}"
        extra = lab.api("new",dict(name="模板拼接上限",id="oversize",graph=oversized))
        body = dict(lab.body,request="常"*8100)
        code = lab.deny("estimate",dict(flow=extra["id"],rev=extra["rev"],sceneBody=body),"bad_text")
        assert not lab.rows()
        lab.event("length",refused=code,receipts=0)
    evidence = {}
    for two in (False,True):
        label = "two" if two else "one"
        if two:
            second_subject(lab)
        lab.case(label,"fallback",attachmentAudit=PRESERVE)
        estimate,run = lab.preview()
        reconcile(lab,run,label,planned=estimate)
        assert run["state"]=="delivered" and run["counts"]["draws"]==5
        materials = material_hashes(lab)
        proof = prove(lab,run,expected_roles(two),materials)
        evidence[label] = proof
        lab.save("order.json",evidence)
        lab.event(label,count=len(proof),errors=[x["index"] for x in proof if x["errors"]])
    if baseline:
        assert all([x["index"] for x in group if x["errors"] and x["index"]>=3]==list(range(3,12))
                   for group in evidence.values())
        lab.event("baseline",confirmed=True)
        return

    batch = run["reviewBatches"][0]
    pair = batch["candidates"]
    assert pair[0]["id"]==pair[1]["id"] and pair[0]["selectionId"]!=pair[1]["selectionId"]
    lab.case("subset","three",attachmentAudit=PRESERVE)
    opts = dict(mode="review",id=run["id"],batchId=batch["batchId"],batchNode=batch["id"],
                models=["greenText"],candidateIds=[pair[1]["selectionId"]])
    lab.deny("fork/estimate",dict(opts,candidateIds=[pair[1]["id"]]),"review_batch")
    args = ["run","rereview",run["id"],"--batch-id",batch["batchId"],"--batch-node",batch["id"],
            "--model","greenText","--candidate",pair[1]["selectionId"]]
    plan=lab.cli("atelier.py",*args,"--estimate")
    assert not lab.rows() and plan["count"]==1 and plan["images"]==0
    assert plan["sourceSelections"]==opts["candidateIds"]
    child=lab.wait(lab.cli("atelier.py",*args,"--approval",plan["approval"],"--accept-cost","count","--wait","60"),
                   "delivered")
    reconcile(lab,child,"subset",planned=plan)
    assert child["counts"]["draws"]==0 and len(child["reviewBatches"][0]["candidates"])==1
    evidence["subset"]=prove(lab,child,[["main","actor","actor2","face","face2"]],materials)
    lab.save("order.json",evidence)
    lab.event("subset",draws=0,reviews=1,client="cli",duplicateIdRefused=True,selectionIds=[c["selectionId"] for c in pair],
              selected=pair[1]["selectionId"])
    assert all(not row["errors"] for case in evidence.values() for row in case)
    lab.event("pass",requests=sum(map(len,evidence.values())),
              attachments=sum(len(q["expected"]) for case in evidence.values() for q in case))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--temp",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--port",type=int,required=True)
    parser.add_argument("--baseline",action="store_true")
    opts=parser.parse_args()
    with Lab(opts) as session:
        exercise(session,opts.baseline)
