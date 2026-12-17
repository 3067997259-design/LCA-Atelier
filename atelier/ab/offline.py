"""Test only the local viewer, on an offline temporary profile."""

from contextlib import contextmanager
from pathlib import Path
import argparse
import time

from playwright.sync_api import sync_playwright
from .session import WORK, check, digest, seal, save, utc
from .verify_page import ready, layout


@contextmanager
def local_page(target):
    failures = []
    urls = []
    exe = next(
        Path(n)
        for n in (
            "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
            "C:/Program Files/Google/Chrome/Application/chrome.exe",
        )
        if Path(n).is_file()
    )
    with sync_playwright() as driver:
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
                url = route.request.url
                if url.startswith(("data:", "blob:")) or url == target.as_uri():
                    return route.continue_()
                urls.append(url[:300])
                route.abort()

            ctx.route("**/*", intercept)
            page = ctx.new_page()
            page.set_default_timeout(30000)
            page.on("pageerror", lambda e: failures.append(str(e)[:300]))
            page.on("console", lambda e: failures.append(e.text[:300]) if e.type == "error" else None)
            page.on("requestfailed", lambda r: failures.append((str(r.failure) + " " + r.url)[:300]))
            page.goto(target.as_uri(), wait_until="load")
            yield page
            ctx.close()
        finally:
            browser.close()
    check(not failures and not urls, str((failures, urls))[:1200])


def inspect_five(tag, final=False):
    root = WORK / ("showcase" if final else "intermission")
    src = root / "five/five.html"
    target = root / tag
    target.mkdir(exist_ok=False)
    t0 = time.perf_counter()
    tests = {}
    with local_page(src) as p:
        ready(p)
        for w, h in [(1366, 850), (390, 844), (320, 600)]:
            p.set_viewport_size(dict(width=w, height=h))
            state = layout(p)
            check(state["images"] == 5 and state["sections"] == 5, "Incomplete page")
            check(p.locator("details[open]").count() == 0, "Revealed before opening")
            p.evaluate("window.scrollTo(0,0)")
            if w >= 390:
                p.screenshot(path=target / f"at-{w}.png")
            for i in range(1, 6):
                p.locator(f'nav a[href="#p{i}"]').click()
                loc = p.locator(f"#p{i}")
                loc.locator("summary").click()
                check(loc.locator("details[open]").count() == 1, "Notes did not open")
                loc.locator("summary").click()
                loc.locator("label").click()
                check(loc.locator("img").evaluate("(im)=>im.naturalWidth===im.clientWidth"), "Bad size")
                layout(p)
                loc.locator("label").click()
                check(loc.locator("input:checked").count() == 0, "Zoom failed")
            tests[str(w)] = state
    save(
        target / "check.json",
        dict(at=utc(), sha=digest(src), tests=tests, elapsed=time.perf_counter() - t0),
    )
    seal(target)
    print(tests)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("tag")
    parser.add_argument("--final", action="store_true")
    args = parser.parse_args()
    inspect_five(args.tag, args.final)
