"""One-step canvas consent. Guarded Chromium + two in-process configuration changes on an isolated lab."""
from pathlib import Path
import argparse
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from p07_review_lab import Lab
from p07_ui import browser, version, close, submit


def test(lab):
    report=dict(version=version(),steps=[],realCalls=0)
    api=lab.api
    lab.setup()
    lab.case("onestep","main")
    def point(name,expected):
        rows=lab.rows()
        actual=len(rows)
        lab.save("receipts.json",rows)
        assert actual==expected,(name,actual,expected)
        report["steps"].append(dict(case=name,expected=expected,actual=actual))
        lab.save("confirm.json",report)
        print(name,actual,flush=True)
    for name,template in (("one","model"),("two","rewrite")):
        doc=api("new",dict(id=name,template=template,name="试跑"+name))
        for n in doc["graph"]["nodes"]:
            if n["id"]=="paint":n["data"].update(model="greenEdit",promptPrefix="[main]")
            if n["id"]=="rewrite":n["data"].update(model="greenText")
        api("save",dict(flow=name,rev=1,name=doc["name"],graph=doc["graph"]))
    first=dict(flow="one",rev=2,request="镜头约束")
    assert api("providers")["preferences"]["confirmMode"]=="always"
    lab.deny("preview",dict(first,quickRun=True),"approval")
    point("fresh library, shortcut closed",0)
    lab.url=f"http://127.0.0.1:{lab.port}"
    lab.info={"entry":str(lab.home/"launch"/api("launch",{})["entry"])}
    with browser(lab,lab.temp/"first-use",report,lab.out) as p:
        p.locator('[data-tab=canvas]').click()
        p.locator("#flowsBtn").click()
        p.locator('#popover [data-act=switch][data-id=one]').click()
        p.locator('#flowName').filter(has_text='试跑one').wait_for()
        p.locator("#request").fill(first["request"])
        def dialog():
            p.locator("#modal.outbound .out-request").first.wait_for()
            text=p.locator("#modal").inner_text()
            assert all(k in text for k in ("最多 1 次模型调用","实际金额未知","实际数量不定",
                                          "gemini-3.1-flash-image",f"127.0.0.1:{lab.port+1}/"))
        def wait_image():
            p.locator("#modal").wait_for(state="hidden")
            p.locator("#try:not([disabled])").wait_for(timeout=30000)
            p.locator('.node.Output .thumbnail img[src^="blob:"]').first.wait_for(timeout=30000)
        def change(current,new):
            p.locator("#models").click()
            p.locator('#modal .cfg-tab[data-kind=valve]').click()
            p.locator('#prefsForm').wait_for()
            radio=p.locator('#prefsForm input[name=confirmMode]')
            assert radio.count()==2
            assert p.locator('#prefsForm input[name=confirmMode]:checked').input_value()==current
            p.locator('#prefsForm input[value='+new+']').check()
            with p.expect_response(lambda resp:resp.url==lab.url+"/api/preferences") as resp:
                p.locator("#savePrefsBtn").click()
            assert resp.value.status==200
            p.locator("#toast").filter(has_text="设置已保存").wait_for()
            p.wait_for_timeout(200)
            assert api("providers")["preferences"]["confirmMode"]==new
            close(p)
        p.locator("#try").click()
        dialog()
        point("run opens consent, no send",0)
        p.screenshot(path=str(lab.out/"confirm.png"),mask=[p.locator("textarea,#modal pre")],
                     mask_color="#353641",animations="disabled")
        p.locator('#modal [data-act=cancel-modal]').click()
        point("cancel",0)
        p.locator("#try").click()
        dialog()
        submit(p)
        wait_image()
        point("explicit approval, one image",1)
        change("always","smart")
        lab.deny("preview",dict(first,quickRun=True,approval="invalid",acceptCost="count",acceptOutput="variable"),"approval")
        lab.deny("preview",dict(first,flow="two",quickRun=True),"approval")
        point("smart still rejects invalid approval and multiple calls",1)
        p.locator("#request").fill("镜头约束再试")
        p.locator("#try").click()
        wait_image()
        point("simple smart action after opt in",2)
        p.locator("#models").click()
        p.locator('#modal .cfg-tab[data-kind=valve]').click()
        p.locator('#prefsForm').wait_for()
        p.locator('#prefsForm input[value=always]').check()
        approved=api("estimate",first)
        api("preferences",dict(safetyValve=dict(paused=True)))
        with p.expect_response(lambda resp:resp.url==lab.url+"/api/preferences") as resp:
            p.locator("#savePrefsBtn").click()
        protected=api("preferences")["safetyValve"]["paused"]
        report["concurrentPause"]={"save":resp.value.status,"retained":protected}
        if not protected:
            api("preferences",dict(safetyValve=dict(paused=True),confirmMode="smart"))
        blocked=[]
        for opt in [dict(quickRun=True),dict(approval=approved["approval"],acceptCost="count",acceptOutput="variable")]:
            from atelier2.common import Fault
            try:
                item=api("preview",dict(first,**opt))
                blocked.append(lab.wait(item)["state"])
            except Fault as ex:
                blocked.append(ex.code)
        report["pausedPreviews"]=blocked
        lab.save("confirm.json",report)
        lab.save("receipts.json",lab.rows())
        assert protected and resp.value.status==409 and blocked==["paused","paused"], (protected,resp.value.status,blocked)
        p.locator("#modal .modal-error").filter(has_text="安全阀设置已更新").wait_for()
        point("old panel cannot unpause, both kinds of preview stopped",2)
        close(p)
        api("preferences",dict(safetyValve=dict(paused=False)))
        change("smart","always")
        p.locator("#try").click()
        dialog()
        close(p)
        point("normal confirmation restored",2)
        assert report["sessions"][-1]["http"]==[["/api/preferences",409]]
    lab.stop()
    lab.start()
    assert api("providers")["preferences"]["confirmMode"]=="always"
    point("restart, no replay",2)
    lab.save("confirm.json",dict(report,passed=True))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--temp",required=True,type=Path)
    parser.add_argument("--out",required=True,type=Path)
    parser.add_argument("--port",required=True,type=int)
    parser.set_defaults(mode="gui")
    with Lab(parser.parse_args()) as lab:test(lab)
