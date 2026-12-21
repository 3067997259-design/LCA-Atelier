"""Check project identity, role links, historical shot titles and two guided routes by real UI and CLI."""
from pathlib import Path
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from p07_ui import browser, snap, close, submit, click, guide
from p07_support import App, work, evidence_arg, write_json, version, hash_value, V


def open_scene(p,key):
    click(p,"open",key)
    p.locator('#sc-list .sc-project.on[data-key="'+key+'"]').wait_for()
    guide(p)


def field(p,path):
    return p.locator('[data-path="'+path+'"]')


def save(p,rev):
    click(p,"save")
    p.wait_for_selector('#sc-saved :text("r'+str(rev)+'")')
    guide(p)


def test(root,out):
    app=App(root,19269)
    cli=app.cli
    report=dict(version=version(),checks=[],calls=app.calls)
    def point(name,**details):
        report["checks"].append({"case":name,**details})
        if out:write_json(out/"revisions.json",report)
    try:
        with app:
            source=cli("scene","import","--file",V/"world-kit"/"snapshots"/"02-take.json","--id","reader")
            cli("scene","new","--sample","roof","--id","roof")
            cli("scene","edit","roof","--expect",1,"--set","place.floor=25","--set","objects.0.version=7")
            library=cli("scene","new","--sample","library","--id","library")
            args=("library","--rev",1,"--flow","shot_card","--shot","offer","--shot","catch")
            plan=cli("strip","plan",*args)
            row=cli("strip","create",*args,"--approval",plan["approval"])
            done=cli("strip","next",row["id"],"--expect",1,"--index",0,"--wait",45)
            assert done["items"][0]["state"]=="delivered"
            original=library["doc"]["shots"][2]["title"]
            new="归还之前 · 另一次相逢"
            cli("scene","edit","library","--expect",1,"--set","shots.2.title="+new)
            past=cli("scene","runs","library")["runs"][0]
            assert past["shotTitle"]==original and done["items"][0]["shotTitle"]==original
            with browser(app,root/"profile",report,out) as p:
                p.locator("[data-tab=scenes]").click()
                open_scene(p,"library")
                click(p,"all-runs")
                line=p.locator("#modal .sc-recent").first.inner_text()
                assert original in line and "试跑" in line and new not in line
                close(p)
                click(p,"multi")
                click(p,"strip-open",row["id"])
                queue=p.locator("#modal .sc-queue").first.inner_text()
                assert original in queue and new not in queue
                close(p)
                point("old title",first=original,new=new,run=past["id"],strip=row["id"])
                open_scene(p,"reader")
                click(p,"group","people")
                click(p,"entity-id","people.1")
                p.locator('#modal input[name=id]').fill("new-reader")
                submit(p)
                p.locator("dialog[open]").wait_for(state="hidden")
                save(p,2)
                changed=cli("scene","show","reader")["doc"]
                shot=changed["shots"][0]
                assert shot["cast"][1]["id"]=="new-reader"
                assert shot["props"][0]["holder"]==shot["props"][0]["location"]=="new-reader"
                assert all(f["value"]=="new-reader" for f in shot["facts"] if f["property"] in ("held_by","location"))
                assert changed["w1"]==source["doc"]["w1"] and changed["distribution"]=="local_only"
                assert cli("scene","show","reader","--rev",1)["doc"]==source["doc"]
                point("W1 rename",before=hash_value(source["doc"]),after=hash_value(changed),prop=shot["props"][0])
                open_scene(p,"roof")
                assert "110 cm" in p.locator("#sc-metrics").inner_text()
                click(p,"ruler")
                text=p.locator("dialog[open]").inner_text()
                assert "护栏顶距站立面 110 cm" in text and "站立面高程 25 cm" in text
                close(p)
                click(p,"group","props")
                click(p,"add-object")
                assert p.locator('#modal select[name=kind] option').count()==5
                close(p)
                click(p,"toggle-object","0")
                save(p,3)
                doc=cli("scene","show","roof")["doc"]
                assert "version" not in doc["shots"][0]["props"][0]
                assert doc["objects"][0]["version"]==7 and doc["shots"][1]["props"][0]["version"]==1
                click(p,"sequence")
                assert "v7" in p.locator("dialog[open]").inner_text()
                snap(p,out,"inherit")
                close(p)
                point("version fallback",dossier=7,originalShot=1,floor=25,top=110)
                click(p,"compare")
                choices=p.locator('#modal select[name=variant] option')
                choices.last.wait_for(state="attached")
                states=choices.evaluate_all("opts=>opts.map(o=>[o.value,o.disabled])")
                assert dict(states)=={"A":False,"B":False,"C":False,"D":True},states
                close(p)
                assert not report["sessions"][-1]["http"]
            cli("flow","new","第二间引导构图","--id","afterguide","--source","shot_guided","--expect",1)
            app.restart()
            with browser(app,root/"profile-two",report,out,1600,920) as p:
                p.locator("[data-tab=scenes]").click()
                open_scene(p,"library")
                click(p,"compare")
                p.locator('#modal select[name=variant]').select_option("D")
                flows=[el.input_value() for el in p.locator('#modal select[name=flow]').all()]
                assert set(flows)=={"shot_guided","afterguide",""}
                assert len(p.locator('#modal select[name=flow]').first.locator("option").all())==3
                snap(p,out,"two-guides")
                submit(p)
                p.locator('dialog[open] :text("0 外发")').first.wait_for()
                submit(p)
                p.locator('.route-card img').nth(1).wait_for(timeout=32000)
                assert p.locator(".route-card img").count()==2
                text=p.locator("#modal").inner_text()
                assert "引导" not in text and "shot_" not in text
                p.locator('[name=pick][value=abstain]').check()
                p.locator('[name=exercise]').check()
                submit(p)
                p.locator('[data-round=download]').wait_for()
                with p.expect_download() as dl:p.locator('[data-round=download]').click()
                vote=json.loads(Path(dl.value.path()).read_text(encoding="utf8"))["report"]
                assert vote["vote"]["choice"]=="abstain" and vote["vote"]["source"]=="simulated"
                assert vote["variant"]=="D" and all(c["state"]=="delivered" and not c["calls"] for c in vote["candidates"])
                point("D enabled only for two guides",flows=flows,choice="simulated abstain",runs=[c["run"] for c in vote["candidates"]])
                assert not report["sessions"][-1]["http"]
            report["passed"]=True
    finally:
        report["stopped"]=app.pid is None
        if out:write_json(out/"revisions.json",report)
        print([x["case"] for x in report["checks"]],report.get("passed",False))


if __name__=="__main__":
    target=evidence_arg(sys.argv)
    with work() as root:test(root,target)
