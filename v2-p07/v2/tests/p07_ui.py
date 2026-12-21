"""Browser acceptance for authoring. Real Chromium, a fresh profile, only the test port."""
from __future__ import annotations
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from contextlib import contextmanager
import json
import os
import re
import time
from p07_support import App, version, hash_value, work, evidence_arg, write_json


def browser_paths():
    local=Path.home()/"AppData/Local"
    site=local/"Packages/PythonSoftwareFoundation.Python.3.13_qbz5n2kfra8p0/LocalCache/local-packages/Python313/site-packages"
    if site.is_dir():
        sys.path.append(str(site))
    shell=local/"ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-win64/chrome-headless-shell.exe"
    for key in list(os.environ):
        if key.upper().endswith("_PROXY") or key in ("DEBUG","NODE_OPTIONS","PLAYWRIGHT_NODEJS_PATH","PWDEBUG"):
            os.environ.pop(key,None)
    os.environ.update(PLAYWRIGHT_BROWSERS_PATH=str(local/"ms-playwright"),NO_PROXY="*")
    return shell


@contextmanager
def browser(app, directory, report, out, width=1366, height=768):
    exe=browser_paths()
    from playwright.sync_api import sync_playwright
    from importlib.metadata import version as package
    directory.mkdir()
    env = {**app.env,"USERPROFILE":str(directory),"LOCALAPPDATA":str(directory/"local"),
           "APPDATA":str(directory/"roaming"),"TEMP":str(directory),"TMP":str(directory)}
    entry=Path(app.info["entry"])
    assert entry.is_file() and entry.parent == app.home/"launch"
    report.update(playwright=package("playwright"))
    session=dict(errors=[], denied=[], http=[], size=[width,height])
    report.setdefault("sessions",[]).append(session)
    with sync_playwright() as pw:
        opt={"executable_path":str(exe)} if exe.exists() else {}
        context=pw.chromium.launch_persistent_context(user_data_dir=str(directory/"profile"),env=env,
                headless=True, downloads_path=str(directory/"downloads"),accept_downloads=True,
                viewport={"width":width,"height":height}, locale="zh-CN",service_workers="block",timeout=35000,
                args=["--disable-background-networking","--disable-component-update","--no-first-run",
                      "--disable-extensions","--disable-default-apps","--disable-sync","--disable-breakpad",
                      "--disable-gpu","--no-proxy-server","--disable-quic","--disk-cache-size=4000000",
                      "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"],**opt)
        p=context.pages[0] if context.pages else context.new_page()
        report.update(browser=context.browser.version)
        def guard(route):
            url=route.request.url
            if url==entry.as_uri() or url.startswith((app.url+"/","data:","blob:")):
                route.continue_()
            else:
                session["denied"].append("other-origin")
                route.abort("blockedbyclient")
        context.route("**/*",guard)
        p.set_default_timeout(8500)
        p.on("pageerror",lambda ex:session["errors"].append(str(ex)[:240]))
        p.on("response",lambda res: session["http"].append([res.url.split("?")[0].replace(app.url,"")[:90],res.status])
             if res.status>=400 else None)
        try:
            p.goto(entry.as_uri(),wait_until="commit")
            p.wait_for_url(app.url+"/**",timeout=18000,wait_until="domcontentloaded")
            p.locator("#studio").wait_for(state="visible",timeout=16000)
            assert not entry.exists()
            yield p
            assert not session["errors"] and not session["denied"],session
        except Exception:
            print("browser",session,flush=True)
            print("message",p.locator("#toast").text_content()[:170],flush=True)
            if out:p.screenshot(path=str(out/"last.png"))
            raise
        finally:
            context.close()


def snap(p,out,name):
    if out:
        p.wait_for_timeout(250)
        p.screenshot(path=str(out/(name+".png")), animations="disabled")


def click(p,cmd,key=None):
    s='[data-sc="'+cmd+'"]'+('' if key is None else '[data-key="'+str(key)+'"]')
    p.locator(s).click()


def close(p):
    p.locator("#modal [data-act=dismiss]").click()
    p.locator("dialog[open]").wait_for(state="hidden")


def submit(p):
    p.locator("#modal button[type=submit]").click()


def guide(p):
    p.locator("#sc-paper:not(.pending) img").wait_for()
    p.locator("#sc-paper img").evaluate("img => img.decode()")


def test(folder,out):
    app=App(folder,19262)
    report=dict(version=version(),calls=app.calls,checks=[],roundtrips=[])
    try:
        with app, browser(app,folder/"chromium",report,out) as p:
            p.locator('[data-tab=scenes]').click()
            p.locator('[data-poster=roof] img').wait_for()
            p.wait_for_selector('[data-poster=bookmark] img')
            snap(p,out,"home")
            click(p,"sample","roof")
            guide(p)
            snap(p,out,"roof")
            click(p,"group","people")
            h=p.locator('[data-path="people.1.height"]')
            assert h.input_value()=="155"
            h.fill("165")
            guide(p)
            snap(p,out,"height")
            click(p,"group","place")
            p.locator('[data-path="place.railBase"]').select_option("curb")
            p.locator('[data-path="place.rail"]').fill("70")
            guide(p)
            click(p,"diff")
            p.locator('dialog[open] .sc-table').wait_for()
            assert "165" in p.locator("dialog").inner_text()
            snap(p,out,"diff")
            close(p)
            click(p,"save")
            p.wait_for_selector('#sc-saved :text("r2")')
            guide(p)
            assert "90 cm" in p.locator("#sc-metrics").inner_text()
            snap(p,out,"place")
            report["checks"].append("GUI roof 165, 20+70")
            key=app.cli("scene","list")["scenes"][0]["id"]
            for n in range(5):
                old=app.cli("scene","show",key)
                source=old["doc"]
                name="相近的名字 · 第"+str(n+1)+"幕"
                cli=app.cli("scene","edit",key,"--expect",old["rev"],"--set","title="+name,
                            "--set","people.1.height="+str(154.5+n))
                click(p,"refresh")
                p.locator('#sc-saved [data-sc=reload]').wait_for()
                click(p,"reload")
                p.locator(".sc-title").filter(has_text=name).wait_for()
                guide(p)
                click(p,"group","shot")
                expected=cli["doc"]
                assert name in p.locator(".sc-title").inner_text()
                request=p.locator('[data-path="shots.0.request"]')
                new=request.input_value()+" "+str(n)
                request.fill(new)
                p.keyboard.press("Control+s")
                p.wait_for_selector('#sc-saved :text("r'+str(cli["rev"]+1)+'")')
                expected["shots"][0]["request"]=new
                actual=app.cli("scene","show",key)["doc"]
                assert actual==expected
                report["roundtrips"].append(dict(round=n+1,expected=hash_value(expected),actual=hash_value(actual)))
            p.locator("#sc-flow").select_option("shot_audit")
            p.locator("#sc-outcome:enabled").wait_for()
            p.locator("#sc-outcome").select_option("fallback")
            click(p,"estimate")
            p.locator("dialog[open] .sc-sheet").first.wait_for()
            snap(p,out,"plan")
            submit(p)
            p.locator('#history:not([hidden]) .history-art img').wait_for(timeout=40000)
            p.locator("#history .history-art img").evaluate("img => img.decode()")
            snap(p,out,"history")
            report["checks"].append("history")
            r=app.cli("scene","runs",key)["runs"][0]
            assert r["outcome"]=="fallback" and r["state"]=="delivered"
            report["run"]=r
            p.locator('[data-tab=scenes]').click()
            click(p,"canvas")
            p.locator("#canvas:not([hidden]) .node").first.wait_for()
            snap(p,out,"canvas")
            report["checks"].append("canvas")
            assert not report["sessions"][-1]["http"]
        report.update(passed=True)
    finally:
        report["stopped"]=app.pid is None
        print(report["checks"],report.get("passed",False))
        if out:write_json(out/"ui.json",report)


if __name__=="__main__":
    out=evidence_arg(sys.argv)
    with work() as t:test(t,out)
