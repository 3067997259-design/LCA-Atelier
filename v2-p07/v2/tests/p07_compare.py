"""Exercise real, local comparisons. Verify the wire surface, storage, report and denominators separately."""
from pathlib import Path
import sys, json, base64, sqlite3, struct, hashlib
from contextlib import closing
sys.path.insert(0,str(Path(__file__).resolve().parent))
from p07_support import App,work,version,evidence_arg,write_json,V
sys.path.insert(0,str(V))
from atelier2.control import visit
from atelier2.common import Fault


def png_chunks(raw):
    assert raw.startswith(b"\x89PNG\r\n\x1a\n")
    pos=8
    names=[]
    while pos<len(raw):
        n=struct.unpack_from(">I",raw,pos)[0]
        name=raw[pos+4:pos+8].decode("ascii")
        names.append(name)
        pos+=12+n
    assert pos==len(raw) and set(names)=={"IHDR","IDAT","IEND"}
    return names


def test(root,out):
    app=App(root,19266)
    cli=app.cli
    results=dict(version=version(),calls=app.calls,rounds=[],checks=[])
    def save():
        if out:write_json(out/"rounds.json",results)
    def get(url,params=None):return visit(app.home,url,params)
    public={"size","aliases","state","id","rev","project","revision","shot","created","ok"}
    def safe(row):
        assert set(row)<=public
        for secret in ("shot_audit","shot_card","shot_relay","candidate","judge","model","sha256","score","state.json"):
            assert secret not in json.dumps(row)
    def reject(url,req=None):
        try:get(url,req)
        except Fault as f:
            return f.code
        raise AssertionError("unconcealed before voting")
    def count():
        with closing(sqlite3.connect((app.home/"atelier.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
            return dict(db.execute("SELECT id,state FROM runs"))
    try:
        with app:
            cli("scene","new","--id","anonymous","--sample","library")
            initial=get("/api/runs")["total"]
            options=("anonymous","--rev",1,"--shot","offer","--route","shot_card@1","--route","shot_relay@1",
                     "--route","shot_audit@1/fallback")
            for i,choice in enumerate(["B","reject_all","abstain",None]):
                before=count()
                args=options if i==0 else options[:-1]+("shot_audit@1/reject",)
                plan=cli("compare","plan",*args)
                assert plan["count"]==0 and count()==before
                key=plan["id"]
                opts=("compare","new",*args,"--round",key,"--approval",plan["approval"])
                if not i:
                    cli(*opts[:-1],"not-authorized",error="approval")
                    assert count()==before
                safe(cli(*opts))
                safe(cli(*opts))
                state=cli("compare","show",key,"--wait",55)
                safe(state)
                assert state["state"]=="open" and state["aliases"]==list("ABC" if not i else "AB")
                ids=set(count())-before.keys()
                assert len(ids)==3
                if not i:app.restart()
                assert get("/api/runs")["total"]==initial+3*i
                assert not ids&set(get("/api/state")["latestPreviews"].values())
                assert not ids&{r["id"] for r in get("/api/scene/runs",{"id":"anonymous"})["runs"]}
                for rid in ids:
                    assert reject("/api/runs/"+rid)=="compare_blind"
                    assert reject("/api/runs/"+rid+"/image")=="compare_blind"
                if not i:
                    # Simulate knowing otherwise hidden run IDs. Even indirect author
                    # operations cannot reveal the flow, material or original file.
                    pair=sorted(ids)[:2]
                    branch=dict(id="anonymous",rev=1,shot="offer",fromRun=pair[0])
                    checks={
                        "estimate":dict(flow="shot_card",rev=1,scene=branch),
                        "fork/estimate":dict(id=pair[0],mode="aggregate"),
                        "experiments/create":dict(name="私有",problem="遮蔽",
                            routes=[dict(label="目标",routeKind="case",run=x) for x in pair]),
                        "blind/create":dict(runs=pair,question="复用时仍应匿名"),
                        "semantic/register-run":dict(run=pair[0],purpose="actor",entity_id="art"),
                    }
                    for path,data in checks.items():
                        try:
                            get("/api/"+path,data)
                            code="allowed"
                        except Fault as e:
                            code=e.code
                        results["checks"].append(dict(action=path,expected="compare_blind",actual=code))
                    save()
                    assert all(x["actual"]=="compare_blind" for x in results["checks"]),results["checks"]
                assert reject("/api/compare/report",{"id":key})=="compare_blind"
                assert reject("/api/compare/vote",{"id":key,"source":"simulated","choice":"Z","rev":1})=="compare_candidate"
                images={}
                for alias in state["aliases"]:
                    anon=get("/api/compare/image",{"id":key,"alias":alias})
                    assert set(anon)=={"alias","png"}
                    raw=base64.b64decode(anon["png"],validate=True)
                    chunks=png_chunks(raw)
                    images[alias]=hashlib.sha256(raw).hexdigest()
                    if not i and out:(out/(alias+".png")).write_bytes(raw)
                row=dict(key=key,state=state,visibleBefore=i*3,anonymous=images,metadata=sorted(set(chunks)))
                results["rounds"].append(row)
                if choice:
                    action=("compare","vote",key,"--expect",1,"--source","simulated","--choice",choice)
                    report=cli(*action)
                    cli(*action,error="compare_locked")
                    assert report["state"]=="revealed" and report["vote"]["source"]=="simulated"
                    assert report["realFee"] is None and report["calls"]==0
                    if choice!="abstain":
                        assert report["vote"]["anonymous"]==images
                    assert {x["run"] for x in report["candidates"]}==ids
                    if not i:
                        for owner,world,branch in (("lib","atelier-example","main"),("other","other","main"),
                                                   ("spare","atelier-example","other")):
                            get("/api/semantic/entity",dict(id=owner,world_id=world,kind="character",name="同名",
                                strictBranch=True,externalMappings=[dict(externalId="qingxi",branchId=branch)]))
                        def mats():
                            with closing(sqlite3.connect((app.home/"atelier.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
                                return db.execute("SELECT count(*) FROM materials").fetchone()[0]
                        start=mats()
                        original=next(c["run"] for c in report["candidates"] if c["selected"])
                        for target,reason in (("missing","entity_missing"),("other","scene_scope"),("spare","scene_scope")):
                            assert reject("/api/semantic/register-run",dict(run=original,purpose="actor",entity_id=target))==reason
                            assert mats()==start
                        registered=get("/api/semantic/register-run",dict(run=original,purpose="actor",entity_id="lib"))
                        assert mats()==start+1 and registered["binding"]["conditions"]=={"branchId":"main"}
                        assert registered["binding"]["status"]=="candidate"
                        results["scope"]={"sameNameTargets":3,"rejected":3,"accepted":1,
                                          "materialDifference":mats()-start,"adopted":False}
                    for c in report["candidates"]:
                        run=get("/api/runs/"+c["run"])
                        assert run["state"]==c["state"] and run["sha256"]==c["sha256"] if c["alias"] else run["state"]=="rejected"
                        assert not run["actions"] and run["seal"]==c["seal"]
                        snap=run["sceneBinding"]["snapshot"]
                        assert hashlib.sha256(json.dumps(snap,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()==report["frozen"]
                    row["report"]=report
                    path=root/("report"+str(i)+".json")
                    cli("compare","report",key,"--file",path)
                    assert json.loads(path.read_bytes())["vote"]==report["vote"]
                print("comparison",i,len(ids),state["aliases"],choice,flush=True)
                save()
            summary=cli("compare","summary")
            results["summary"]=summary
            assert summary["total"]==4 and summary["unrevealed"]==1 and summary["revealed"]==3
            assert summary["runs"]==9 and summary["delivered"]==7 and summary["adopted"]==0
            assert summary["rounds"]["simulated"]==dict(selected=1,rejectedAll=1,abstained=1,decisions=2,selectionRate=.5)
            assert summary["rounds"]["author"]["selectionRate"] is None
            assert summary["costPerAdoptedImage"] is summary["adoptionRate"] is None
            assert get("/api/runs")["total"]==initial+9
            results.update(passed=True)
    finally:
        results["stopped"]=app.pid is None
        print("passed",results.get("passed",False));save()


if __name__=="__main__":
    out=evidence_arg(sys.argv)
    with work() as tmp:test(tmp,out)
