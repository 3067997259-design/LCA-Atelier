"""Recount from a tied pair wired to the same original, or recover a rejected classic ballot."""
from pathlib import Path
import json
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from p07_ui import browser, close, submit, snap
from p07_support import App, work, evidence_arg, write_json, version, hash_value, V
sys.path.insert(0,str(V))
from atelier2 import graph, experiments, common


def pair():
    nodes=[graph.node("Request","start"), graph.node("Card","sketch",340),
           graph.node("Pair","both",680),graph.node("BlindAnonymize","anon",1020),
           graph.node("VisionJudge","jury",1360,requireAllSeats=True),
           graph.node("BoundedRepair","pick",1700,enableRepair=False,useRefs=False,threshold=0),
           graph.node("Output","out",2040)]
    edges=[("start","text","sketch","text"),("sketch","image","both","first"),
           ("sketch","image","both","second"),("both","batch","anon","batch"),
           ("anon","batch","jury","batch"),("jury","ballots","pick","ballots"),
           ("start","text","pick","text"),("pick","image","out","image")]
    return graph.normalize(dict(nodes=nodes,edges=[graph.edge(f"e{i}",*v) for i,v in enumerate(edges)]),complete=True)


def weights():
    def ballot(n,s,reject=False):
        return dict(seat=f"model_seat_{n}",status="ok",scores={"A":s},rejectAll=reject,reasons={"A":"独立席"})
    votes=dict(seats=[ballot(1,95,True),ballot(2,85),ballot(3,95)],aliases=["A"],aliasToIndex={"A":0})
    result=experiments.aggregate_vision_ballots(votes,"mean",40,seat_mins=[60,60,60])
    reason=result["candidateResults"][0]["reason"]
    assert result["winner"] is None and "全拒" in reason and "低于" not in reason,reason
    missing=experiments.aggregate_vision_ballots(votes,"weighted",40,seat_weights=[80,0,0])
    assert missing["winner"] is None and missing["outcome"]=="unknown" and "总权重为零" in missing["reason"]
    g=pair()
    next(n for n in g["nodes"] if n["id"]=="pick")["data"].update(rule="weighted",seat1Weight=0,seat2Weight=0)
    try:
        graph.normalize(g,complete=True)
        raise AssertionError("wrong seat counted")
    except common.Fault as exc:
        assert exc.code=="review_weights"
    return dict(highScoreVeto=reason,noRemainingWeight=missing["reason"],noActiveWeight="review_weights")


def test(root,out):
    app=App(root,19268)
    cli=app.cli
    report=dict(version=version(),checks=weights(),calls=app.calls,forks=[])
    def keep():
        if out:write_json(out/"recount.json",report)
    def detail(job):
        return cli("run","show",job,"--wait",40)
    def take(row,node):
        cli("flow","new",node,"--id",node)
        path=root/(node+".json")
        write_json(path,row)
        check=cli("flow","inspect",node,"--file",path)
        cli("flow","save",node,"--file",path,"--sha256",check["file_sha256"],"--expect",1)
        expected="run_rejected" if node=="allreject" else None
        return detail(cli("run","preview",node,"窗边的一片银杏叶","--wait",40,error=expected)["id"])
    def human(*args):
        proc=subprocess.run([sys.executable,"-I","-B","-X","utf8",V/"atelier.py",*args],capture_output=True,
                            env=app.env,cwd=V,timeout=30)
        assert proc.returncode==0 and not proc.stderr
        return proc.stdout.decode()
    def record(label,row,source,draw=0,judge=0):
        assert row["parent"]==source["id"] and not row["actions"]
        assert row["counts"]["draws"]==draw and row["counts"]["judges"]==judge
        report["forks"].append(dict(case=label,id=row["id"],parent=row["parent"],state=row["state"],
                             source=row.get("reviewSource"),counts=row["counts"],sha=row.get("sha256")))
        keep()
    try:
        with app:
            base=take(pair(),"twins")
            assert base["state"]=="delivered",base.get("error")
            batch=base["reviewBatches"][0]
            candidates=batch["candidates"]
            sha=base["sha256"]
            keys=[c["selectionId"] for c in candidates]
            old=candidates[0]["id"]
            assert keys==[old+".1",old+".2"] and all(c["id"]==old and c["sha256"]==sha for c in candidates)
            assert batch["settings"]["tiePolicy"]=="first"
            assert batch["decision"]["winnerAlias"]=="A"
            report["base"]=dict(id=base["id"],sha=sha,keys=keys,tickets=batch["ticketsHash"],
                               mapping=batch["mapping"],tie=batch["settings"]["tiePolicy"])
            keep()
            desc=human("run","show",base["id"])
            assert all("--candidate "+key in desc for key in keys)
            cli("run","rereview",base["id"],"--candidate",old,"--estimate",error="review_batch")
            cli("run","aggregate",base["id"],"--rule","weighted","--seat1-weight",0,
                "--seat2-weight",0,"--estimate",error="review_weights")
            for case,selected in [("both",keys),("second",[keys[1]])]:
                args=["run","rereview",base["id"],"--profile","light"]
                for key in selected:args.extend(["--candidate",key])
                plan=cli(*args,"--estimate")
                assert plan["candidates"]==[sha]*len(selected) and plan["sourceSelections"]==selected
                assert not plan["count"] and plan["seatCount"]==2
                assert all("--candidate "+slot in human(*args,"--estimate") for slot in selected)
                job=detail(cli(*args,"--wait",40)["id"])
                assert job["reviewSource"]["sourceSelections"]==selected and job["sha256"]==sha
                record("CLI "+case,job,base,judge=2)
            classic=graph.template("jury")
            next(n for n in classic["nodes"] if n["id"]=="select")["data"]["threshold"]=100
            reject=take(classic,"allreject")
            assert reject["state"]=="rejected" and reject["canReview"]
            app.restart()
            with browser(app,root/"profile",report,out,1366,768) as p:
                p.locator("[data-tab=history]").click()
                def choose(row,key):
                    p.locator('#runRows [data-job="'+row["id"]+'"]').click()
                    p.locator('#detail [data-act="'+key+'"]').first.click()
                def child(parent):
                    p.locator("dialog[open]").wait_for(state="hidden",timeout=20000)
                    p.locator('#detail [data-act=history-open][data-job="'+parent["id"]+'"]').first.wait_for(timeout=30000)
                    return detail(p.locator("#runRows .selected").get_attribute("data-job"))
                choose(reject,"aggregate")
                p.locator("#fork-threshold").fill("0")
                submit(p)
                saved=child(reject)
                assert saved["state"]=="delivered" and saved["ready"]
                record("legacy reject to pass",saved,reject)
                choose(base,"proof-aggregate")
                assert p.locator("#recount-tiePolicy").input_value()=="first"
                assert p.locator("#recount-seat3Weight").is_disabled()
                submit(p)
                p.locator('#modal :text("复用原票 × 2")').first.wait_for()
                assert "平票按匿名首位" in p.locator("#modal").inner_text()
                snap(p,out,"tie")
                submit(p)
                recount=child(base)
                assert recount["state"]=="delivered" and recount["sha256"]==sha
                fresh=recount["reviewBatches"][0]
                assert fresh["decision"]["winner"]==batch["decision"]["winner"]
                assert batch["ticketsHash"]==fresh["ticketsHash"]
                record("GUI unchanged tie",recount,base)
                choose(base,"proof-review")
                p.locator('#modal select[name=profile]').select_option("color")
                p.locator('#modal input[name=candidate]').first.uncheck()
                p.locator("#recount-rule").select_option("weighted")
                p.locator("#recount-seat1Weight").fill("60")
                p.locator("#recount-seat2Weight").fill("40")
                assert p.locator("#recount-seat3Weight").is_disabled()
                submit(p)
                p.locator('#modal :text("本机模拟评审")').first.wait_for()
                body=p.locator("#modal").inner_text()
                for desc in ("色彩统计 × 2","权重 60 / 40","原稿 2","绘制 0 次"):assert desc in body,desc
                snap(p,out,"second")
                submit(p)
                selected=child(base)
                assert selected["reviewSource"]["sourceSelections"]==[keys[1]]
                assert selected["sha256"]==sha
                record("GUI only second",selected,base,judge=2)
                assert not report["sessions"][-1]["http"]
            app.restart()
            assert detail(selected["id"])["reviewSource"]==selected["reviewSource"]
            assert hash_value(detail(base["id"])["trace"])==hash_value(base["trace"])
            assert detail(reject["id"])["state"]=="rejected"
            report["passed"]=True
    finally:
        report["stopped"]=app.pid is None
        keep()
        print("recount",len(report["forks"]),report.get("passed",False))


if __name__=="__main__":
    target=evidence_arg(sys.argv)
    with work() as root:test(root,target)
