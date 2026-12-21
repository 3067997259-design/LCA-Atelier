"""Execute the four scene templates with real NodeTool, then reopen the same private run."""
from __future__ import annotations
import sys
from pathlib import Path
import time
sys.path.insert(0,str(Path(__file__).resolve().parent))
from p07_support import App, work, version, hash_value, evidence_arg, write_json


def test(root, out):
    def save():
        if out:
            write_json(out/"shots.json", report)
    app = App(root,19264)
    report = dict(version=version(), tests=[], calls=app.calls)
    cli = app.cli
    try:
        with app:
            doc = cli("scene","new","--sample","library","--id","volume")
            args = ("volume","--rev",1,"--shot","offer")
            fallback = None
            for flow, variant, outcome, state, n in [
                ("shot_card","C","main","delivered",0),("shot_relay","C","main","delivered",0),
                ("shot_audit","C","main","delivered",1),("shot_audit","C","repair","delivered",2),
                ("shot_audit","C","fallback","delivered",3),("shot_audit","C","reject","rejected",3),
                ("shot_audit","C","unknown","rejected",3),("shot_guided","D","fallback","delivered",3),
                ("shot_audit","A","optional","delivered",1),("shot_audit","B","main","delivered",1)]:
                begin = time.monotonic()
                job = cli("scene","run",*args,"--flow",flow,"--outcome",outcome,"--variant",variant)
                row = cli("run","show",job["id"],"--wait","45")
                actual = row["state"]
                groups = row.get("reviewBatches",[])
                test = dict(flow=flow,variant=variant,outcome=outcome,expected=state,actual=actual,
                            id=job["id"],elapsedMs=round(1000*(time.monotonic()-begin)),
                            image=row.get("sha256"),counts=row["counts"],external=len(row["actions"]),
                            error=row.get("error"),code=row.get("code"),
                            steps=[dict(node=t["id"],status=t["status"],ms=t["ms"],
                                        image=t["outputs"].get("image",{}).get("sha256"))
                                   for t in row["trace"]],
                            batches=[dict(node=b["id"],accepted=b["accepted"],seats=b["seatCount"],
                                          votes=b["ticketsHash"],images=[c["sha256"] for c in b["candidates"]])
                                     for b in groups])
                report["tests"].append(test)
                print(flow, variant, outcome, actual, test["counts"], test["error"],flush=True)
                save()
                assert actual == state and len(groups)==n and not row["actions"],test
                assert row["sceneBinding"]["snapshot"]["digest"] == doc["digest"]
                if groups:
                    assert all(g["seatCount"] == 3 for g in groups)
                    if state=="delivered":
                        assert groups[-1]["candidates"][0]["sha256"]==row["sha256"]
                    else:
                        assert not any(b["accepted"] for b in groups)
                if outcome == "fallback" and variant=="C":
                    fallback = row
                    if out:
                        import os
                        os.environ["ATELIER_V2_HOME"] = str(app.home)
                        sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
                        from atelier2.control import visit
                        for t in test["steps"]:
                            if t["image"] and t["node"] in ("draft","main","repair","fallback_draft","fallback_refine"):
                                data,mime=visit(app.home, "/api/runs/"+job["id"]+"/artifacts/"+t["image"])
                                import hashlib
                                assert mime=="image/png" and hashlib.sha256(data).hexdigest()==t["image"]
                                (out/(t["node"]+".png")).write_bytes(data)
                        write_json(out/"judgements.json", [dict(stage=g["stage"], decision=g["decision"],
                                                  seats=g["seats"], mapping=g["mapping"]) for g in groups])
            assert fallback
            trace = hash_value(fallback["trace"])
            parent = fallback["id"]
            cli("scene","edit","volume","--expect",1,"--set","people.1.height=165")
            cli("node","move","shot_audit","main","1480","160","--expect",1)
            app.restart()
            batch = fallback["reviewBatches"][-1]
            opts = (parent,"--batch-node",batch["id"],"--batch-id",batch["batchId"])
            report["forks"]=[]
            for mode, opts2 in (("aggregate",("--threshold","99")),("rereview",("--profile","scenario"))):
                estimate = cli("run",mode,*opts,*opts2,"--estimate")
                assert estimate["count"]==0
                ref = cli("run",mode,*opts,*opts2)
                result = cli("run","show",ref["id"],"--wait")
                report["forks"].append(dict(mode=mode,state=result["state"],counts=result["counts"],
                    actions=len(result["actions"]),parent=result["parent"],id=result["id"],error=result.get("error")))
                print(mode,result["state"],result["counts"],result.get("error"),flush=True)
                save()
                assert result["parent"]==parent and result["counts"]["draws"]==0 and not result["actions"]
                assert (result["counts"]["judges"]>0)==(mode=="rereview")
            old = cli("run","show",parent)
            assert trace==hash_value(old["trace"])
            assert old["sceneBinding"]["snapshot"]["compiled"]["geometry"]["people"][1]["nominalCm"]==155
            report.update(originalTrace=trace, passAll=True)
    finally:
        report.update(stopped=app.pid is None)
        save()


if __name__=="__main__":
    out=evidence_arg(sys.argv)
    with work() as root:
        test(root,out)
