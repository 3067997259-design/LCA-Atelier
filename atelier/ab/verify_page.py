"""Exercise the actual file:// deliverable offline with an ephemeral browser.

No local server and no existing browser profile. This is for our own report,
not for browsing third-party data. Screenshots go into a separate proof dir.
"""

import argparse
from pathlib import Path
import shutil
import time

from playwright.sync_api import sync_playwright
from .session import WORK, check, digest, save, seal, utc, scoped


def ready(page, top=False):
    page.evaluate(
        """async (top) => {
           const visible=Array.from(document.querySelectorAll("main img"))
             .filter(e=>e.getClientRects().length && (!top || e.getBoundingClientRect().top < innerHeight+200));
           for(let i=0;i<visible.length;i+=6){
             const items=visible.slice(i,i+6);
             items.forEach(e=>e.loading="eager");
             await Promise.all(items.map(e=>e.decode()));
           }
           await document.fonts.ready;
           await new Promise(ok=>requestAnimationFrame(()=>requestAnimationFrame(ok)));
        }""",
        top,
    )


def layout(page):
    overflow = page.evaluate("document.documentElement.scrollWidth-innerWidth")
    headers = page.locator("h1").count()
    check(headers == 1 and overflow < 3, "Page horizontal overflow " + str(overflow))
    return page.evaluate("""()=>({
           width:innerWidth,height:document.documentElement.scrollHeight,
           sections:document.querySelectorAll('section').length,
           controls:document.querySelectorAll('button').length,
           links:document.querySelectorAll('a[href]').length,
           images:document.querySelectorAll('main img').length
        })""")


def scale_test(page, label, out):
    tool = page.locator(".distance")
    count = tool.locator("option").count()
    check(count == 179, "Truncated comparison list")
    tool.locator('button:text-is("96 px")').click()
    paper = tool.locator(".distance-paper")

    def visible():
        return paper.evaluate("""el => [...el.children].filter(i=>i.getClientRects().length).map(i=>
          [i.getAttribute('src'), i.getBoundingClientRect().height])""")

    was = visible()
    check(len(was) == 1 and was[0][1] == 96 and "small_smile" in was[0][0], "Incorrect first selection")
    paper.click()
    check(len(visible()) == 1 and "listen" in visible()[0][0], "Swap failed")
    tool.locator('button:text-is("并排")').click()
    check(len(visible()) == 2, "Missing parallel frame")
    tool.locator('button:text-is("下一对")').click()
    check("warm" in visible()[1][0], "Did not reach second pair")
    tool.locator('button:text-is("256 px")').click()
    check(all(q[1] == 256 for q in visible()), "Mismatched height")
    page.locator("#review-transfer-10").evaluate("e=>e.scrollIntoView()")
    ready(page, True)
    page.screenshot(path=out / (label + "-small.png"))
    extents = paper.evaluate(
        """e=>[e.parentNode.scrollWidth,e.parentNode.clientWidth,...[...e.children].map(i=>i.offsetTop)]"""
    )
    check(extents[0] <= extents[1] + 1, "Pair wider than viewport at 256")
    check((extents[2] == extents[3]) == (label == "desktop"), "Two frames not stacked correctly")
    tool.locator('button:text-is("512 px")').click()
    check(all(q[1] == 512 for q in visible()), "Large sample clipped")
    layout(page)
    tool.locator('button:text-is("原位")').click()
    tool.locator("select").select_option(value="6")
    check(len(visible()) == 1 and "tilt-12" in visible()[0][0], "Switch angle")
    tool.locator("select").select_option(value="0")
    tool.locator('button:text-is("上一对")').click()
    check(tool.locator("select").input_value() == str(count - 1), "Previous wrap")
    tool.locator('button:text-is("下一对")').click()
    check(tool.locator("select").input_value() == "0", "Next wrap")
    return count


def test(width, height, label, ctx, out, quick):
    page = ctx.new_page()
    page.set_viewport_size(dict(width=width, height=height))
    page.set_default_timeout(15000)
    faults = []
    refused = []
    page.on("pageerror", lambda e: faults.append(str(e)))
    page.on("requestfailed", lambda r: refused.append(str(r.failure) + " · " + r.url))
    page.on("console", lambda e: faults.append(e.text) if e.type == "error" else None)
    page.goto((WORK / "index.html").as_uri(), wait_until="load")
    ready(page, True)
    status = {"before": layout(page)}
    check(page.locator("#reveal").get_attribute("aria-pressed") == "false", "Titles on startup")
    check(not page.locator(".plate .tag").count(), "Revealed method labels")
    check(page.locator("#opening .plate").count() >= 3, "No comparison on landing")
    page.screenshot(path=out / (label + "-start.png"))
    # Both the button and keyboard can switch originals without disclosing
    # labels even on the six anonymous control sheets.
    first = page.locator("#angle .frame:has(img[data-base])").first
    first.click()
    dialog = page.locator("#light")
    check(dialog.is_visible(), "Failed lightbox")
    before = page.locator("#zoomed").get_attribute("src")
    page.keyboard.down("p")
    parent = page.locator("#zoomed").get_attribute("src")
    check(before != parent, "No original comparison")
    page.keyboard.up("p")
    check(page.locator("#zoomed").get_attribute("src") == before, "Stuck original")
    compare = page.locator('[data-act="original"]')
    compare.click()
    check(compare.get_attribute("aria-pressed") == "true", "Original button")
    page.locator('[data-act="scale"]').click()
    check(page.locator(".zoom-area.actual").count() == 1, "Original dimension")
    page.keyboard.press("ArrowRight")
    check(page.locator("#zoomed").get_attribute("src") != before, "Next failed")
    page.keyboard.press("ArrowLeft")
    check(page.locator("#zoomed").get_attribute("src") == before, "Previous failed")
    page.keyboard.press("Escape")
    check(not dialog.is_visible(), "Dialog stuck open")
    page.locator("#reveal").click()
    check(page.locator("#reveal").get_attribute("aria-pressed") == "true", "Reveal")
    check(page.locator(".plate .tag").count() > 0, "Missing labels")
    page.locator('nav a[href="#start"]').click()
    ready(page, True)
    status["after"] = layout(page)
    page.screenshot(path=out / (label + "-review.png"))
    controls = page.locator("#angle .boardbar").first
    controls.get_by_role("button", name="去明暗", exact=True).click()
    check(controls.locator("button[aria-pressed=true]").count() == 2, "Mode and scale")
    controls.get_by_role("button", name="原尺寸", exact=True).click()
    check(page.locator('#angle .imagegrid[data-size="actual"]').count() > 0, "Scale")
    controls.get_by_role("button", name="适应", exact=True).click()
    controls.get_by_role("button", name="成稿", exact=True).click()
    slider = page.locator("#angle input[type=range]").first
    slider.focus()
    page.keyboard.press("ArrowRight")
    check(slider.input_value() == "51", "Compare slider")
    page.locator("#angle details summary").first.click()
    check(page.locator("#angle details[open]").count() >= 1, "Exhibit drawer")
    if not quick:
        anchors = page.locator("nav a")
        for i in range(anchors.count()):
            item = anchors.nth(i)
            section = item.get_attribute("href")
            item.click()
            place = page.locator(section)
            check(place.count() == 1 and place.is_visible(), "Missing section: " + section)
            page.evaluate("s=>document.querySelector(s).scrollIntoView()", section)
            ready(page, True)
            if section in ("#portrait", "#performance", "#transfer", "#prop"):
                page.screenshot(path=out / (label + section[1:] + ".png"))
        page.evaluate("document.querySelectorAll('details').forEach(d=>d.open=true)")
        ready(page)
        status["expanded"] = layout(page)
        page.locator("#reveal").click()
        check(not page.locator(".plate .tag").count(), "Concealment")
        page.goto((WORK / "index.html").as_uri() + "#review")
        check(page.locator("#reveal").get_attribute("aria-pressed") == "true", "Direct review link")
        for dest, word in [
            ("#review-transfer-4", "眼距"),
            ("#review-transfer-5", "闭眼"),
            ("#review-prop-2", "纸签"),
            ("#review-transfer-10", "对话"),
            ("#review-transfer-11", "第四张"),
        ]:
            page.locator(".quickstart a[href='" + dest + "']").click()
            page.wait_for_function("s=>location.hash===s", arg=dest)
            check(word in page.locator(dest + " h3").inner_text(), "Stale shortcut " + dest)
            ready(page, True)
            y = page.locator(dest).bounding_box()["y"]
            check(65 <= y < 180, "Bad deep link position " + str(y))
            if word == "对话":
                status["scales"] = scale_test(page, label, out)
            if word == "第四张":
                block = page.locator("#transfer .boardbar").last
                block.get_by_role("button", name="改脸前", exact=True).click()
                ready(page, True)
                check(
                    page.locator(
                        '#transfer img[src*="second-take"][src*="A2-Q1-2718/reading_smile.png"]'
                    ).count()
                    >= 1,
                    "Earlier face unavailable",
                )
                block.get_by_role("button", name="成稿", exact=True).click()
                ready(page, True)
                page.screenshot(path=out / (label + "-flat.png"))
            if word == "眼距":
                page.screenshot(path=out / (label + "-faces.png"))
        if label == "phone":
            page.set_viewport_size(dict(width=320, height=740))
            status["narrow"] = layout(page)
            page.set_viewport_size(dict(width=width, height=height))
        page.goto((WORK / "catalog.html").as_uri(), wait_until="load")
        ready(page, True)
        status["catalog"] = layout(page)
        check(status["catalog"]["images"] >= 100, "Truncated contact sheet")
        page.screenshot(path=out / (label + "-catalog.png"))
        attached = page.locator('figure[data-layer="1"]').count()
        check(attached > 10 and attached == len(list(WORK.rglob("*.ora"))), "Missing ORA links")
        page.locator("#q").fill("ah09   warm")
        page.wait_for_function("""() => {
            const matches = Array.from(document.querySelectorAll("figure:not([hidden])"));
            return matches.length > 0 && matches.length < 30 &&
              matches.every(f => f.dataset.key.includes("AH09") &&
                f.querySelector("img").alt.includes("warm"));
        }""")
        ready(page, True)
        page.screenshot(path=out / (label + "-lookup.png"))
        if label == "phone":
            page.set_viewport_size(dict(width=320, height=740))
            status["narrow_catalog"] = layout(page)
            page.set_viewport_size(dict(width=width, height=height))
        page.locator("#q").fill("nothing-in-this-archive")
        page.locator("#empty").wait_for(state="visible")
        page.locator("#clear").click()
        page.wait_for_function("() => !document.querySelector('figure[hidden]')")
        page.locator("#layered").check()
        page.wait_for_function(
            "n => document.querySelectorAll('figure:not([hidden])').length===n", arg=attached
        )
        status["catalog"]["ora"] = attached
        page.locator("#q").fill("书签 grip-04")
        page.wait_for_function("() => document.querySelectorAll('figure:not([hidden])').length === 1")
        key = page.locator('figure:not([hidden]) a[href$=".ora"]').get_attribute("href")
        check(key.endswith("grip-04/unpinch.ora"), "Wrong layer match")
        page.locator("#clear").click()
        page.wait_for_function("() => !document.querySelector('figure[hidden]')")
        check(not page.locator("#layered").is_checked(), "Filter did not reset")
    status["errors"] = faults
    status["requests_failed"] = refused
    page.close()
    save(out / (label + ".json"), status)
    check(not faults and not refused, "Browser errors: " + str(faults[:2]) + str(refused[:2]))
    return status


def verify_page(name, quick=False):
    started = time.monotonic()
    output = scoped(WORK / "page-tests", name)
    output.mkdir(parents=True)
    shutil.copyfile(__file__, output / "procedure.py")
    unknown = []
    result = {}
    with sync_playwright() as driver:
        exe = next(
            Path(n)
            for n in (
                "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
                "C:/Program Files/Google/Chrome/Application/chrome.exe",
            )
            if Path(n).is_file()
        )
        browser = driver.chromium.launch(
            executable_path=str(exe),
            headless=True,
            args=[
                "--disable-gpu",
                "--disable-background-networking",
                "--no-first-run",
                "--disable-sync",
                "--no-default-browser-check",
                "--disable-extensions",
                "--disable-component-update",
                "--metrics-recording-only",
            ],
        )
        try:
            ctx = browser.new_context(offline=True, locale="zh-CN", service_workers="block")

            def intercept(route):
                if route.request.url.startswith(("file:///", "data:")):
                    return route.continue_()
                unknown.append(route.request.url)
                route.abort()

            ctx.route("**/*", intercept)
            for width, height, label in [(1440, 960, "desktop"), (390, 844, "phone")]:
                result[label] = test(width, height, label, ctx, output, quick)
                print(label, result[label]["before"], result[label]["after"])
            ctx.close()
        finally:
            browser.close()
    check(not unknown, "Nonlocal request")
    save(
        output / "verified.json",
        dict(
            at=utc(),
            status=result,
            nonlocal_requests=unknown,
            source=digest(WORK / "index.html"),
            js=digest(WORK / "review/atelier.js"),
            css=digest(WORK / "review/paper.css"),
            catalog=digest(WORK / "catalog.html") if not quick else None,
            catalog_js=digest(WORK / "review/catalog.js") if not quick else None,
            seconds=time.monotonic() - started,
            quick=quick,
        ),
    )
    seal(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()
    verify_page(args.name, args.quick)
