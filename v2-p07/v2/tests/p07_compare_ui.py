"""Open the human comparison panel, resume it after a restart, reveal and download."""
from pathlib import Path
import sys, json
sys.path.insert(0,str(Path(__file__).resolve().parent))
from p07_ui import browser, snap, close, submit, guide, click, App, work, evidence_arg, write_json, version


def test(root,out):
    app=App(root,19268)
    results=dict(version=version(),checks=[],calls=app.calls)
    cli=app.cli
    try:
        with app:
            def check_blind(p,label):
                ui=p.locator("#modalForm")
                imgs=ui.locator(".route-card img")
                imgs.nth(2).wait_for(timeout=35000)
                for i in range(3):
                    imgs.nth(i).evaluate("img=>img.decode()")
                page=ui.inner_text()
                assert all(s not in page for s in ("审稿","三席","直出","接力","兜底","受审","复核","精修","导演","分数","shot_"))
                assert ui.locator("[data-job],[data-sha],[data-src],a").count()==0
                assert ui.locator("input[type=radio]:checked").count()==0
                assert all(x.get_attribute("src").startswith("data:image/png;base64,") for x in imgs.all())
                results["checks"].append(label)
                snap(p,out,label)
                return [x.get_attribute("src") for x in imgs.all()]
            with browser(app,root/"profile-one",results,out) as p:
                p.locator('[data-tab=scenes]').click()
                click(p,"sample","library")
                guide(p)
                p.locator("#sc-frames button").nth(2).click()
                guide(p)
                click(p,"compare")
                p.locator("#modal select[name=flow]").nth(2).wait_for()
                snap(p,out,"flow")
                submit(p)
                p.locator('dialog[open] :text("0 外发")').first.wait_for()
                snap(p,out,"estimate")
                submit(p)
                before=check_blind(p,"masked")
                close(p)
                p.locator('[data-tab=history]').click()
                p.locator("#runRows .run-item").first.wait_for()
                assert p.locator("#runRows .run-item").count()==1
            app.restart()
            with browser(app,root/"profile-two",results,out,1640,940) as p:
                p.locator('[data-tab=scenes]').click()
                p.locator('[data-sc=open]').first.click()
                guide(p)
                click(p,"compare")
                p.locator('[data-round=open]').first.click()
                assert before==check_blind(p,"masked-again")
                p.locator('[name=pick][value=B]').check()
                p.locator('[name=exercise]').check()
                p.locator('[name=note]').fill("系统合成的交互回归")
                submit(p)
                p.locator('[data-round=download]').wait_for()
                assert "模拟选择" in p.locator("#modalForm").inner_text()
                snap(p,out,"revealed")
                with p.expect_download() as dl:
                    p.locator('[data-round=download]').click()
                data=json.loads(Path(dl.value.path()).read_text(encoding="utf8"))
                report=data["report"]
                assert data["summary"]["rounds"]["author"]["decisions"]==0
                assert report["vote"]["choice"]=="B" and report["vote"]["source"]=="simulated"
                c=next(x for x in report["candidates"] if x["alias"]=="B")
                assert c["selected"] and c["adoption"]["adopted"] is None and c["calls"]==0
                p.locator('#modalForm button[data-sc="history"][data-key="'+c["run"]+'"]').click()
                p.locator(".history-art img").wait_for()
                assert p.locator("#runRows .run-item").count()==4
                results["checks"].append("independent reveal, report and original")
                results["comparison"]=data
                results["passed"]=True
    finally:
        results.update(stopped=app.pid is None)
        if out:write_json(out/"ui.json",results)
        print(results["checks"],results.get("passed",False))


if __name__=="__main__":
    with work() as tmp:test(tmp,evidence_arg(sys.argv))
