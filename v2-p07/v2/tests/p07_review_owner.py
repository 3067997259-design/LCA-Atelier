"""Empty workspace to a published RC1 order through CLI only, with synthetic files and loopback TLS.

The isolated fixture uses its owner API for server lifecycle and identity checks.
During author actions it forbids direct API calls by the driver. Provider test keys
exist only in the test peer and the hidden stdin stream of 'connection add'.
"""
from __future__ import annotations

import argparse
import base64
from pathlib import Path
import secrets
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_review_lab import Lab, PRODUCT, digest, packed, raster  # noqa: E402
from p07_review_assert import PLAN  # noqa: E402


def exercise(lab):
    log = []
    lab.case("owner","fallback")

    def no_direct_access(*args, **kwargs):
        raise RuntimeError("owner test uses the CLI only")

    lab.api = lab.http = no_direct_access

    def cli(*args, name="atelier.py", body=None, key=False, fail=None):
        assert name in ("atelier.py","render.py") and not (body and key)
        if key:
            assert args[:2] == ("connection","add") and "--key-stdin" in args
        argv = list(map(str,args))
        if name=="atelier.py":
            visible = [name]
            for i, word in enumerate(argv):
                if i and argv[i-1] in ("--approval","--private-notes","--name"):
                    word = "<omitted>"
                elif word.startswith("promptPrefix=") or word.startswith("repairPrefix="):
                    word = word.partition("=")[0]+"<test marker plus original prefix>"
                elif word.startswith(str(lab.temp)):
                    word = "<temp>/"+Path(word).name
                visible.append(word)
        else:
            visible = [name,argv[0]]
        proc = subprocess.run([sys.executable,"-I","-B","-X","utf8",str(PRODUCT/name),*argv,"--json"],
                              cwd=lab.temp,env=lab.env,creationflags=subprocess.CREATE_NO_WINDOW,
                              capture_output=True,timeout=115,input=(lab.key.encode()+b"\n" if key else
                                                                   packed(body) if body else b""))
        assert lab.key.encode() not in proc.stdout+proc.stderr and lab.secret.encode() not in proc.stderr
        import json
        result = json.loads(proc.stdout)
        event = dict(argv=visible, rc=proc.returncode, ok=result.get("ok",False))
        event.update({k:v for k,v in result.items() if k in ("code","rev","state","count","images","canPublish")})
        log.append(event)
        lab.save("calls.json",log)
        if fail:
            assert proc.returncode != 0 and not result["ok"] and result["code"] in fail, event
        else:
            assert proc.returncode == 0 and result["ok"], (event,result.get("error"))
        return result

    assert not cli("connection","list")["connections"] and not cli("material","list")["materials"]
    for conn,protocol,path in (("green","google","/v1beta"),("blue","openai","/v1")):
        c = cli("connection","add",conn,"--protocol",protocol,"--base",f"https://127.0.0.1:{lab.port+1}"+path,
                "--direct","--enable","--key-stdin", key=True)
        assert c["configured"] and c["rev"]==1
        baseline = cli("connection","permissions",conn)
        assert all(not baseline[k] for k in ("world_permissions","judge_permissions","permissions"))
        cli("connection","world",conn,"--world","demo","--with-judge","--expect",0,"--connection-rev",1)
    for mid,conn,model,cap in (("greenText","green","gemini-3.5-flash","text"),
                               ("blueText","blue","plain-critic","text"),
                               ("greenEdit","green","gemini-3.1-flash-image","edit"),
                               ("blueEdit","blue","pixel-editor","edit")):
        args = ["--max-refs","10"] if cap=="edit" else []
        m = cli("model","add",mid,"--connection",conn,"--connection-rev",1,"--model-id",model,
                "--capability",cap,"--manual","--enable",*args)
        assert m["enabled"]
    assert not lab.rows()
    lab.event("configured", modelCount=4, connections=2, receipts=0)

    for eid,kind,name,ext in (("qing","character","晴汐","qingxi"),("room","place","图书馆","library"),
                              ("tao","character","HIDDEN-OBS","taozi")):
        cli("entity","create","--id",eid,"--kind",kind,"--name",name,"--map",ext,
            "--world","demo","--private-notes",lab.secret)
    for mid,entity,purpose,tone in (("actor","qing","actor","#448866"),("aisle","room","wide","#d9b16e"),
                                    ("closeup","qing","face","#c5649a"),("hidden","tao","actor","#461145")):
        file = lab.temp/(mid+".png")
        file.write_bytes(base64.b64decode(raster(tone)))
        mat = cli("material","import",mid,"--file",file,"--label",mid,"--purpose",purpose,"--expect",0)
        assert mat["version"]==1 and mat["purpose"]==purpose
        opts = ["--variant","summer"] if entity!="room" else []
        b = cli("binding","create","--id",mid+"Link","--entity",entity,"--material",mid,
                "--version",1,"--purpose",purpose,"--status","adopted",*opts)
        assert b["status"]=="adopted" and b["purpose"]==purpose
    b = cli("binding","update","closeupLink","--expect",1,"--purpose","face","--priority",60)
    assert b["rev"]==2
    lab.event("materials", legacy=["actor","wide"], added="face", bindings=4, receipts=len(lab.rows()))

    request = dict(schema="lca.scene/1", workflow="lca-scene", request="镜头约束，晴汐踮脚够高处的书。",
                   scene=dict(world_id="demo",branch_id="main",event_id="evt",id="aisle",revision=1,
                              place="library",time="午后"),
                   camera=dict(perspective="first_person",observer="taozi"),
                   characters=[dict(id="taozi",visible=False),
                               dict(id="qingxi",visible=True,action="踮脚伸手",outfit="summer")])
    source = lab.temp/"shot.json"
    source.write_bytes(packed(request))
    flow = "reviewed"
    doc = cli("flow","new","从空库搭起","--id",flow,"--template","scene-reviewed-studio")
    graph = cli("flow","show",flow)["graph"]
    assert doc["rev"]==1 and len(graph["nodes"])==26 and len(graph["edges"])==44
    configs = {n["id"]:n["data"] for n in graph["nodes"]}
    rev = doc["rev"]
    nodes = [("director", ["model=greenText"]),
             ("jury",["model=blueText","model2=greenText","model3=blueText"]),
             ("fb_jury",["model=greenText"])]
    for node, role, model in (("draft_paint","draft","blueEdit"),("refine_paint","main","greenEdit"),
                              ("fallback_draft","rebuild","blueEdit"),("fallback_refine","fallback","greenEdit"),
                              ("repair_gate","repair","greenEdit")):
        field = "repairPrefix" if node=="repair_gate" else "promptPrefix"
        params = ["model="+model,field+"=["+role+"] "+configs[node][field]]
        if node=="repair_gate":
            params.append("rejudgeModel=blueText")
        nodes.append((node,params))
    for node,params in nodes:
        result = cli("node","set",flow,node,*params,"--expect",rev)
        assert result["rev"] == rev+1
        rev += 1
    cli("scene","resolve","--file",source,"--flow",flow)
    runargs = [flow,"--scene-file",source,"--expect",rev]
    cli("run","estimate",*runargs,fail={"judge_denied"})
    for conn in ("blue","green"):
        grant = cli("connection","judge",conn,"--connection-rev",1,"--expect",0,"--with-references")
        assert grant["enabled"] and grant["allowReferences"]
    est = cli("run","estimate",*runargs)
    assert est["count"] == 11 and est["images"] == 5 and est["variableOutput"]
    assert not lab.rows()
    lab.event("estimate", rev=rev, nodes=len(graph["nodes"]), receipts=0, worst=est["count"])
    trial = cli("run","preview",*runargs,"--approval",est["approval"],"--accept-cost","count",
                "--accept-output","variable","--wait",80)
    assert trial["state"]=="delivered" and len(lab.rows())==11
    lab.save("trial-receipts.json", lab.rows())
    old = cli("run","show",trial["id"])
    assert [b["stage"] for b in old["reviewBatches"]]==["main","repair","fallback"]
    assert all(a["authOk"] and not a["privacyLeak"] for a in lab.rows())
    assert [a["kind"] for a in lab.rows()] == [a[2] for a in PLAN]
    assert "face" in [i["role"] for a in lab.rows() if a.get("role")=="main" and a["kind"]=="edit" for i in a["images"]]
    lab.event("trial", state=trial["state"], draws=old["counts"]["draws"], receipts=11)

    scope = [flow,"--expect",rev,"--probe-run",trial["id"],"--scope-entities","qing,room",
             "--scope-bindings","actorLink,aisleLink,closeupLink"]
    plan = cli("flow","plan",*scope)
    assert plan["canPublish"],plan.get("reason")
    public = cli("release","publish",*scope,"--approval",plan["approval"],"--epoch",plan["epoch"],
                 "--cap",11,"--parallel",1,"--hours",1,"--accept-cost","count","--accept-output","variable")
    assert public["ok"] and len(lab.rows())==11
    target = cli("--capabilities",name="render.py")["capabilities"]["target"]
    assert target["mode"]=="external"
    lab.event("published",release=target["release"], extraReceipts=len(lab.rows())-11)
    lab.case("published","main")
    body = dict(request,target=target)
    key = secrets.token_hex(16)
    order = cli("--body-stdin","--key",key,"--submit-only",name="render.py",body=body)
    file = lab.temp/"result.png"
    delivered = cli("--id",order["id"],"--out",file,"--timeout",80,name="render.py")
    png = file.read_bytes()
    assert delivered["job"]["sha256"] == digest(png)
    checked = cli("--body-stdin","--lookup","--key",key,name="render.py",body=body)
    assert checked["id"]==order["id"] and len(lab.rows())==6
    lab.save("published-receipts.json", lab.rows())
    lab.save("published.png",png)
    ledger, = [g for g in cli("action","grants")["grants"] if g["scope"]=="api" and g["target"]==target["release"]]
    assert ledger["remaining"]==5 and ledger["confirmed"]==6 and ledger["released"]==5
    registered = cli("binding","register-run","--run",order["id"],"--entity","qing","--purpose","face")
    assert registered["binding"]["status"]=="candidate" and registered["material"]["purpose"]=="face"
    assert len(lab.rows())==6
    lab.event("pass",cliCalls=len(log), receipts=[11,6], confirmed=6,released=5,remaining=5,
              image=digest(png), candidateOnly=True, privateProductCallsByDriver=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--temp", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    with Lab(parser.parse_args()) as client:
        try:
            exercise(client)
        finally:
            del client.api,client.http
