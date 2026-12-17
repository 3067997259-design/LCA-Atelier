"""Offline review card acceptance in a temporary headless browser."""

import argparse
import shutil
from pathlib import Path

from playwright.sync_api import sync_playwright
from .session import WORK, check, utc, save, read, scoped, digest, seal

BROWSERS = [
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
]
FLAGS = [
    "--disable-gpu",
    "--disable-background-networking",
    "--no-first-run",
    "--disable-sync",
    "--no-default-browser-check",
    "--disable-extensions",
    "--disable-component-update",
    "--metrics-recording-only",
]


def run(view, tag):
    html = scoped(WORK / "revision-test", view) / "inspect.html"
    d = scoped(WORK / "page-tests", tag)
    d.mkdir(exist_ok=False)
    shutil.copyfile(__file__, d / "source.py")
    expected = read(WORK / "revision-test/strokes-01/report.json")["views"]
    failures = []
    counts = []
    layouts = []
    with sync_playwright() as manager:
        exe = next(f for f in BROWSERS if Path(f).exists())
        browser = manager.chromium.launch(executable_path=exe, headless=True, args=FLAGS)
        try:
            ctx = browser.new_context(offline=True, service_workers="block", locale="zh-CN")

            def intercept(route):
                if route.request.url.startswith(("file:///", "data:")):
                    return route.continue_()
                failures.append(route.request.url)
                route.abort()

            ctx.route("**/*", intercept)
            page = ctx.new_page()
            page.on("pageerror", lambda e: failures.append(str(e)))
            page.set_default_timeout(10000)
            page.goto(html.as_uri(), wait_until="load")
            page.wait_for_function("document.querySelector('#counts').innerText.length>0")
            for width, height in [(1440, 970), (860, 840), (390, 844), (320, 680)]:
                page.set_viewport_size(dict(width=width, height=height))
                page.locator('[data-id="desk"]').click()
                page.locator('[data-id="diff"]').click()
                page.evaluate("window.scrollTo(0,0)")
                page.screenshot(path=d / f"{width}.png", full_page=True)
                layouts.append(
                    page.evaluate(
                        "[innerWidth,document.documentElement.scrollWidth,document.documentElement.scrollHeight]"
                    )
                )
                check(layouts[-1][1] <= width + 1, "Page too wide")
                for key in ["desk", "front"]:
                    page.locator(f'[data-id="{key}"]').click()
                    for mode in ["plain", "old", "diff", "new"]:
                        page.locator(f'[data-id="{mode}"]').click()
                        q = expected[key]
                        record = page.evaluate(
                            """([a,b,w,h])=>{
                        let t=document.querySelector('#zoom').getContext('2d');
                        let z=t.getImageData(0,0,1408,528).data;
                        let cells=[];
                        for(let j=0;j<24;j++)for(let i=0;i<64;i++){
                            let k=((j*22+3)*1408+(i*22+3))*4;
                            let r=z[k],g=z[k+1],b0=z[k+2];
                            const colour=(b0-r>65?'recover':(g-r>42?'unchanged':(r-g>88?'reject':'')));
                            if(colour)cells.push([colour,Math.floor(a+(w-64)/2)+i,Math.floor(b+(h-24)/2)+j]);
                        }
                        return cells;
                        }""",
                            q["extent"],
                        )
                        target = []
                        for group in ("unchanged", "recover", "reject"):
                            if (
                                mode == "plain"
                                or mode == "old"
                                and group == "recover"
                                or mode == "new"
                                and group == "reject"
                            ):
                                continue
                            target.extend(
                                [[group if mode == "diff" else "unchanged", *xy] for xy in q[group]]
                            )
                        check(
                            sorted(record) == sorted(target),
                            f"Unexpected markers {key} {mode} {len(record)}/{len(target)}",
                        )
                        counts.append([width, key, mode, len(record)])
                page.locator('[data-id="desk"]').click()
                page.locator('[data-id="diff"]').click()
                region = page.locator("#zoom")
                rect = region.bounding_box()
                # Desk zoom starts at 101,155, with one CSS pixel border.
                region.click(
                    position=dict(
                        x=(117.5 - 101) * (rect["width"] - 2) / 64,
                        y=(168.5 - 155) * (rect["height"] - 2) / 24,
                    )
                )
                check("移出" in page.locator("#locator").inner_text(), "Hover feedback failed")
            ctx.close()
        finally:
            browser.close()
    check(not failures, "Nonlocal request or page error")
    save(
        d / "verified.json",
        dict(at=utc(), html=digest(html), layouts=layouts, markers=counts, failures=failures),
    )
    seal(d)
    print(layouts, len(counts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("view")
    parser.add_argument("tag")
    args = parser.parse_args()
    run(args.view, args.tag)
