"""E3 / C3. Real Google and OpenAI wire format, synthetic first-person prompt and local-only facts."""
from __future__ import annotations

import argparse
import base64
from copy import deepcopy
import json
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
from p07_review_lab import Lab, packed, digest
from atelier2.common import Fault


def test(lab):
    lab.setup()
    result=dict(transport="isolated-loopback-https",cases=[],denied=[],realCalls=0)
    api=lab.api
    def save():
        lab.save("guide.json",result)
    def deny(path,body,*codes):
        before=len(lab.rows())
        code=lab.deny(path,body,*codes)
        assert len(lab.rows())==before
        result["denied"].append(dict(op=path,code=code,added=0))
        save()
    item=api("scene/new",dict(id="plates",sample="library"))
    doc=item["doc"]
    doc["people"][0]["name"]="HIDDEN-OBS"
    doc["people"][0]["appearance"]="HIDDEN-OUTFIT"
    shot=doc["shots"][0]
    shot["facts"]=[dict(id="private",subject="copy-a",property="内页暗记",value=lab.secret,
                        status="confirmed",source="不外传",use="local_only")]
    shot["request"]="镜头约束。"+shot["request"]
    item=api("scene/save",dict(id="plates",rev=1,doc=doc))
    work=api("new",dict(id="platesTest",template="shot-model-guide",name="引导图可逆接线"))
    g=work["graph"]
    node=lambda graph:next(x for x in graph["nodes"] if x["id"]=="draw")["data"]
    node(g).update(model="greenEdit",promptPrefix="[main]")
    def rev(graph):
        nonlocal work
        work=api("save",dict(flow=work["id"],name=work["name"],rev=work["rev"],graph=graph))
        return work["rev"]
    def inputs(variant):
        return dict(flow=work["id"],rev=work["rev"],scene=dict(id="plates",rev=item["rev"],shot="reach",
                                                                  variant=variant,outcome="main"))
    rev(g)
    lab.case("restricted","main")
    deny("estimate",inputs("D"),"scene_restricted")
    assert not lab.rows()
    doc=item["doc"]
    doc["distribution"]="reviewed"
    item=api("scene/save",dict(id="plates",rev=item["rev"],doc=doc))
    assert lab.secret.encode() not in packed(api("scene/export",dict(id="plates",rev=item["rev"])))
    lab.event("private scene ready",revision=item["rev"])
    expected=api("scene/compile",dict(doc=item["doc"],shot="reach",image="guide",variant="D"))
    assert expected["ready"] and expected["externalAllowed"]
    expected_img=expected.pop("image")
    lab.save("guide.png",base64.b64decode(expected_img["png"]))
    for mark in (lab.secret,"HIDDEN-OBS","HIDDEN-OUTFIT"):
        assert mark.encode() not in packed(expected)
    original=deepcopy(work["graph"])
    bypass=deepcopy(original)
    bypass["nodes"]=[n for n in bypass["nodes"] if n["id"]!="guide"]
    bypass["edges"]=[e for e in bypass["edges"] if e["source"]!="guide" and e["target"]!="guide"]
    node(bypass).update(useDraft=False)
    rev(bypass)
    deny("estimate",inputs("D"),"guide_required")
    def exercise(label,variant,protocol):
        data=inputs(variant)
        lab.case(label,"main",blockedFields=["private","observer","clothing"],
                 blocked=[lab.secret,"HIDDEN-OBS","HIDDEN-OUTFIT"])
        p=api("estimate",data)
        assert len(p["actions"])==1 and p["count"]==1 and p["images"]==1
        assert not lab.rows() and lab.secret.encode() not in packed(p)
        c=p["scenePlan"]["compiled"]
        assert ("attachment" in p["scenePlan"]) == (variant=="D")
        assert all("HIDDEN-OBS" not in c[k] and "HIDDEN-OUTFIT" not in c[k] for k in ("director","draw","judge"))
        assert all(x["id"]!="taozi" for x in c["selection"])
        assert ("尺度" in c["draw"])==(variant!="A")
        assert ("临时布局" in c["draw"])==(variant in ("C","D"))
        permit=dict(data,approval=p["approval"],acceptCost="count")
        if protocol=="google":
            permit["acceptOutput"]="variable"
        deny("preview",dict(data,quickRun=True),"scene_scope")
        deny("preview",data,"approval","cost","approval_required","unapproved","approval_missing","accept_cost")
        item=api("preview",permit)
        run=lab.wait(item)
        rows=lab.rows()
        lab.save(label+"-receipts.json",rows)
        print(label,run["state"],run.get("code"),run.get("error"),len(rows),flush=True)
        assert run["state"]=="delivered" and len(rows)==1
        got=rows[0]
        assert got["protocol"]==protocol and got["hasRequest"] and got["authOk"] and not got["privacyLeak"]
        assert got["kind"]==("edit" if variant=="D" else "image")
        assert len(got["images"])==int(variant=="D")
        guides=[step for step in run["trace"] if step["id"]=="guide" and step["status"]=="completed"]
        assert len(guides)==int(variant=="D")
        if guides:
            sent=got["images"][0]
            ref=guides[0]["outputs"]["image"]
            assert p["scenePlan"]["attachment"]=={k:ref[k] for k in ("width","height","bytes","sha256")}
            assert sent["size"]==[1200,800] and sent["sha256"]==ref["sha256"]==expected_img["sha256"],(
                sent,ref["sha256"],expected_img["sha256"])
        result["cases"].append(dict(label=label,variant=variant,protocol=protocol,digest=c["digest"],
               revision=run["rev"],scene=run["sceneBinding"]["snapshot"]["digest"],
               graph=run["hash"],guide=bool(guides),count=p["count"],images=p["images"],
               prompt=got["promptHash"],plannedText=digest(c["draw"].encode()),
               hasActor=any(x["id"]=="qingxi" for x in c["selection"]),
               hasObserver=False,bodyBytes=got["bodyBytes"],actual=len(rows),output=run["sha256"]))
        save()
        return p,run
    for v in "ABC":
        exercise("plain"+v,v,"google")
    rev(original)
    p,used=exercise("guideD","D","google")
    assert result["cases"][2]["plannedText"]==result["cases"][3]["plannedText"]
    deny("estimate",inputs("C"),"guide_required")
    deny("plan",dict(flow=work["id"],rev=work["rev"],probeRun=used["id"]),"scene_private")
    rev(bypass)
    exercise("bypassC","C","google")
    rev(original)
    exercise("reconnectD","D","google")
    blue=deepcopy(original)
    node(blue)["model"]="blueEdit"
    rev(blue)
    exercise("blueD","D","openai")
    api("provider/change", dict(kind="model",id="noPlate",connection="green",modelId="gemini-no-plate",
            capability="image",builtin=False,aspect_ratios=[""],image_sizes=[""],max_refs=0))
    unsupported=deepcopy(original)
    node(unsupported)["model"]="noPlate"
    rev(unsupported)
    deny("estimate",inputs("D"),"provider_refs","capability")
    rev(original)
    data=inputs("D")
    approval=api("estimate",data)["approval"]
    doc=item["doc"]
    doc["distribution"]="local_only"
    api("scene/save",dict(id="plates",rev=item["rev"],doc=doc))
    deny("preview",dict(data,approval=approval,acceptCost="count",acceptOutput="variable"),
         "scene_revoked","scene_restricted")
    result.update(passed=True)
    save()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--temp",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--port",type=int,required=True)
    with Lab(parser.parse_args()) as client:
        test(client)
