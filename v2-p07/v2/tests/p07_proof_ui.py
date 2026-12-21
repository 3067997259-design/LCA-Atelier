"""Read, compare and judge again on real historical batches after a cold restart."""
from pathlib import Path
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parent))
from p07_ui import browser, snap, close, submit, guide, click, App, work, evidence_arg, write_json, hash_value, version


def test(root,out):
    app=App(root,19263)
    report=dict(version=version(),calls=app.calls,checks=[],forks=[])
    def save():
        if out:write_json(out/"history.json",report)
    cli=app.cli
    try:
        with app:
            cli("scene","new","--sample","library","--id","page")
            def run(outcome):
                j=cli("scene","run","page","--rev",1,"--shot","offer","--flow","shot_audit","--outcome",outcome)
                row=cli("run","show",j["id"],"--wait","55")
                assert row["state"]==("delivered" if outcome=="fallback" else "rejected"),row.get("error")
                return row
            rejected=run("reject")
            base=run("fallback")
            cli("scene","edit","page","--expect",1,"--set","people.1.height=165")
            cli("node","move","shot_audit","main","1460","165","--expect",1)
            app.restart()
            def lineage(rev,flow,outcome="fallback",run=False):
                args=("page","--rev",rev,"--shot","offer","--flow",flow,"--from-run",base["id"],
                      "--outcome",outcome)
                preview=cli("scene","estimate",*args)
                assert preview["count"]==0
                branch=preview["scenePlan"]["branch"]
                log=report.setdefault("branches",[])
                phase={"rev":rev,"flow":flow,"plan":branch}
                log.append(phase)
                if run:
                    child=cli("run","show",cli("scene","run",*args)["id"],"--wait",60)
                    assert child["state"]=="delivered" and child["sceneBinding"]["fromRun"]==base["id"]
                    snap0=child["sceneBinding"]["snapshot"]
                    assert snap0["rev"]==rev and snap0["compiled"]["geometry"]["people"][1]["nominalCm"]==155
                    assert not child["actions"]
                    phase.update(id=child["id"],counts=child["counts"],sha=child["sha256"],source=snap0["digest"])
                    if flow=="shot_audit":
                        assert child["sha256"]==base["sha256"] and len(child["reviewBatches"])==3
                    else:
                        assert len(child["trace"])==4 and not child.get("reviewBatches")
                save()
                return branch
            old=lineage(1,"shot_audit",run=True)
            assert old["graphChanged"]["moved"]==["main"] and old["unchanged"]==old["rerun"]
            assert not old["direct"] and not old["downstream"] and not old["changed"]
            route=lineage(1,"shot_card",run=True)
            assert not route["changed"] and route["graphChanged"]["removed"]
            assert "card" in route["graphChanged"]["added"] and "card" in [q["id"] for q in route["direct"]]
            latest=lineage(2,"shot_audit")
            assert "geometry" in latest["changed"]
            assert {q["id"] for q in latest["direct"]}>={"brief","draft"}
            assert "out" in [q["id"] for q in latest["downstream"]]
            with browser(app,root/"wide",report,out,1720,960) as p:
                def select(row):
                    p.locator('#runRows [data-job="'+row["id"]+'"]').click()
                    p.locator("#detail .proof-batch").nth(2).wait_for()
                    assert "155 cm" in p.locator("#detail .proof-head").inner_text()
                p.locator('[data-tab=history]').click()
                select(base)
                images=p.locator("#detail .proof-film img")
                assert images.count()>=5
                for j in range(images.count()):images.nth(j).evaluate("im=>im.decode()")
                p.locator('[data-act=proof-compare]').click()
                p.locator(".proof-lens img").last.evaluate("im=>im.decode()")
                assert p.locator(".proof-choose").nth(0).input_value()=="1"
                snap(p,out,"pair")
                p.locator("#proof-scale").focus()
                p.keyboard.press("ArrowRight")
                assert p.locator("#proof-scale-label").inner_text()=="125%"
                p.locator(".proof-choose").first.select_option("0")
                p.locator(".proof-lens img").first.evaluate("im=>im.decode()")
                snap(p,out,"zoom")
                close(p)
                report["checks"].append("wide browser compares draft, main and fallback")
                save()
                def decide(row,mode,idx):
                    b=row["reviewBatches"][idx]
                    btn=p.locator(".proof-batch").nth(idx).locator("[data-act=proof-"+mode+"]")
                    btn.scroll_into_view_if_needed()
                    snap(p,out,mode+str(idx)+"-source")
                    btn.click()
                    if mode=="aggregate":
                        p.locator("#recount-threshold").fill("99")
                        p.locator("#recount-rule").select_option("weighted")
                        p.locator("#recount-seat1Weight").fill("69")
                    else:
                        p.locator("#modal select[name=profile]").select_option("scenario")
                    snap(p,out,mode+str(idx)+"-change")
                    submit(p)
                    p.locator('dialog[open] :text("0 外发")').first.wait_for()
                    snap(p,out,mode+str(idx)+"-estimate")
                    submit(p)
                    p.locator('dialog[open]').wait_for(state="hidden",timeout=20000)
                    p.locator('#detail [data-act=history-open][data-job="'+row["id"]+'"]').first.wait_for(timeout=35000)
                    p.locator("#detail .proof-batch").first.wait_for(timeout=30000)
                    cid=p.locator("#runRows .selected").get_attribute("data-job")
                    fork=cli("run","show",cid)
                    assert fork["parent"]==row["id"]
                    group=fork["reviewBatches"][0]
                    measured=dict(parent=row["id"],id=cid,original=b["id"],mode=mode,sha=[x["sha256"] for x in group["candidates"]],
                                  state=fork["state"],counts=fork["counts"],actions=len(fork["actions"]),tickets=group["ticketsHash"])
                    report["forks"].append(measured);save()
                    assert measured["sha"]==[x["sha256"] for x in b["candidates"]]
                    assert fork["counts"]["draws"]==0 and not fork["actions"]
                    assert fork["counts"]["judges"]==(3 if mode=="review" else 0)
                    if mode=="aggregate":
                        assert group["threshold"]==99 and group["ticketsHash"]==b["ticketsHash"]
                    else:
                        assert group["ticketsHash"]!=b["ticketsHash"]
                    assert hash_value(cli("run","show",row["id"])["trace"])==hash_value(row["trace"])
                decide(base,"aggregate",2)
                select(rejected)
                assert not p.locator(".history-art").count()
                decide(rejected,"review",0)
                select(base)
                decide(base,"review",2)
                select(base)
                p.locator("[data-act=proof-latest]").click()
                guide(p)
                click(p,"group","people")
                assert p.locator('[data-path="people.1.height"]').input_value()=="165"
                click(p,"estimate")
                p.locator("dialog[open] .sc-sheet").first.wait_for()
                assert base["id"][:8] in p.locator("dialog[open]").inner_text()
                summary=p.locator("#modal .sc-impact").inner_text()
                assert all(v in summary for v in ("r1 → r2","构图与尺度","brief","draft","位置变动"))
                assert "输入一致" not in summary
                snap(p,out,"branch")
                submit(p)
                p.locator("dialog[open]").wait_for(state="hidden")
                p.locator("#detail .proof-head").filter(has_text="165 cm").wait_for(timeout=40000)
                cid=p.locator("#runRows .selected").get_attribute("data-job")
                updated=cli("run","show",cid)
                assert updated["sceneBinding"]["fromRun"]==base["id"] and updated["sha256"]!=base["sha256"]
                assert len(updated["reviewBatches"])==3 and updated["state"]=="delivered"
                assert updated["sceneBinding"]["snapshot"]["rev"]==2 and not updated["actions"]
                assert hash_value(cli("run","show",base["id"])["trace"])==hash_value(base["trace"])
                report["branches"][-1].update(id=cid,counts=updated["counts"],sha=updated["sha256"],
                                          oldSha=base["sha256"],oldTrace=hash_value(base["trace"]))
                snap(p,out,"latest-child")
                report["checks"].append("latest revision 165, historic 155, distinct new branch")
                assert not report["sessions"][-1]["http"]
                report["passed"]=True
    finally:
        report["stopped"]=app.pid is None
        save()
        print(report["checks"],len(report["forks"]),report.get("passed",False))


if __name__=="__main__":
    out=evidence_arg(sys.argv)
    with work() as t:test(t,out)
