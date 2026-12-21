"""Probe a static review report with a fresh offline browser. No product server."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time
from urllib.parse import urlsplit, unquote
from urllib.request import url2pathname

V=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(V/"tests")]
from model_fixture import process_record
from p07_review_lab import digest,isolated
from p07_ui import browser_paths


def main(opts):
    opts.port,opts.mode=19322,"gui"
    guard=isolated(opts)
    root=opts.out.parent
    target=root/"index.html"
    assert target.resolve().parent==root and target.is_file()
    shell=browser_paths()
    from playwright.sync_api import sync_playwright
    errors,denied,visits=[],[],[]
    def allowed(url):
        split=urlsplit(url)
        if split.netloc or split.scheme!="file":
            return False
        p=Path(url2pathname(split.path)).resolve()
        return p.is_relative_to(root) and p.is_file()
    def route(r):
        if allowed(r.request.url):
            visits.append(r.request.resource_type)
            r.continue_()
        else:
            denied.append(r.request.resource_type)
            r.abort("blockedbyclient")
    env={k:os.environ[k] for k in ("SystemRoot","WINDIR","ComSpec","TEMP","TMP","SYSTEMDRIVE",
                                   "PROCESSOR_ARCHITECTURE","NUMBER_OF_PROCESSORS") if k in os.environ}
    env.update(USERPROFILE=str(opts.temp),APPDATA=str(opts.temp/"roaming"),LOCALAPPDATA=str(opts.temp/"local"))
    sizes=[]
    with sync_playwright() as pw:
        ctx=pw.chromium.launch_persistent_context(
            user_data_dir=str(opts.temp/"profile"),headless=True,env=env,executable_path=str(shell),
            viewport=dict(width=1366,height=768),offline=True,service_workers="block",locale="zh-CN",
            downloads_path=str(opts.temp/"downloads"),accept_downloads=False,
            args=["--disable-background-networking","--disable-component-update","--disable-sync","--disable-extensions",
                  "--no-first-run","--disable-breakpad","--no-proxy-server","--disable-quic",
                  "--disable-gpu","--host-resolver-rules=MAP * ~NOTFOUND","--disk-cache-size=2000000"])
        try:
            ctx.route("**/*",route)
            browser=ctx.browser.version
            cdp=ctx.browser.new_browser_cdp_session()
            processes=cdp.send("SystemInfo.getProcessInfo")["processInfo"]
            cdp.detach()
            birth=process_record(next(x["id"] for x in processes if x["type"]=="browser"))
            assert birth and birth["alive"]
            page=ctx.pages[0] if ctx.pages else ctx.new_page()
            page.set_default_timeout(6500)
            page.on("pageerror",lambda e:errors.append(type(e).__name__))
            page.on("console",lambda msg:errors.append(msg.type) if msg.type=="error" else None)
            page.goto(target.as_uri(),wait_until="load")
            page.wait_for_function("Array.from(document.images).every(i=>i.complete&&i.naturalWidth>0)")
            count=page.locator("img").count()
            links=page.locator("a").evaluate_all("all=>all.map(a=>a.href)")
            assert count>=23 and len(links)>120 and all(map(allowed,links))
            for width,height in ((1366,768),(390,850)):
                page.set_viewport_size(dict(width=width,height=height))
                sizes.append(dict(width=width,height=height,page=page.evaluate("document.documentElement.scrollWidth")))
                assert sizes[-1]["page"]<=width
                if width==1366:
                    page.screenshot(path=str(opts.out/"desk.png"))
            for nav in ("#compare","#order","#ledger","#inject","#unknown","#history","#scope","#owner","#stages"):
                page.locator(f'nav a[href="{nav}"]').click()
                assert urlsplit(page.url).fragment==nav[1:]
            page.set_viewport_size(dict(width=1500,height=940))
            page.locator("#stages details > summary").first.click()
            assert page.locator("#stages details[open] tbody tr").count()==5
            page.locator("#stages").evaluate("n=>n.scrollIntoView({block:'start'})")
            page.screenshot(path=str(opts.out/"tickets.png"))
            page.locator("#ledger summary").click()
            assert page.locator("#ledger details[open] tbody tr").count()==11
            page.locator("#inject summary").click()
            checks=page.locator("#inject details[open] tbody tr")
            assert checks.count()==25
            assert "不适用" in checks.filter(has_text="legacy-votes").inner_text()
            assert "未建单" in checks.filter(has_text="missing-raw-plan").inner_text()
            assert "review_mismatch" in checks.filter(has_text="swap-final").inner_text()
            page.locator("#inject").evaluate("n=>n.scrollIntoView({block:'start'})")
            page.screenshot(path=str(opts.out/"injection.png"))
            page.locator("#order summary").nth(1).click()
            assert page.locator("#order details[open] tbody tr").count()==11
            assert "2 候选B" in page.locator("#order details[open]").inner_text()
            page.locator("#history summary").click()
            assert page.locator("#history details[open] tbody tr").count()==12
            page.locator("#owner summary").click()
            assert page.locator("#owner details[open] tbody tr").count()==9
            page.locator("#owner").evaluate("n=>n.scrollIntoView({block:'start'})")
            page.screenshot(path=str(opts.out/"owner.png"))
            page.locator("#scope summary").click()
            assert page.locator("#scope details[open] tbody tr").count()==9
            page.locator("#scope").evaluate("n=>n.scrollIntoView({block:'start'})")
            page.screenshot(path=str(opts.out/"scope.png"))
            page.locator("#history .trio a").first.click()
            page.wait_for_url("**/three-1.png")
            assert page.locator("img").evaluate("x=>x.naturalWidth")==1200
            assert not errors and not denied
        finally:
            ctx.close()
    for _ in range(80):
        current=process_record(birth["pid"])
        if not current or current["ticks"]!=birth["ticks"] or not current["alive"]:
            break
        time.sleep(.1)
    else:
        raise RuntimeError("browser still open")
    report=dict(passed=True,indexHash=digest(target.read_bytes()),offline=True,links=len(links),images=count,
                sizes=sizes,browser=browser,process=dict(**birth,exited=True),
                audit=guard,errors=errors,denied=denied,localResources=len(visits))
    (opts.out/"read.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    print("Verified offline report",len(links),count)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--temp",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    main(p.parse_args())
