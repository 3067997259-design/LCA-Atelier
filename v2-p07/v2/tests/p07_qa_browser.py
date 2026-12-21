"""P07 UI black-box checks. Workbench entry via Start-Atelier on an empty synthetic home."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from p07_qa_lab import HOST, Lab, options, owned_paths, require, sha, wire, write

import json
import os
import re
import time
from collections import Counter
from contextlib import contextmanager

SHAPES = {"laptop": (1366, 768), "wide": (1680, 960)}
SHELL = Path.home() / "AppData/Local/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-win64/chrome-headless-shell.exe"
TAG = re.compile(r"[a-zA-Z0-9_-]{1,48}\Z")


def module():
    # The installed Playwright distribution is available read-only on this Windows host.
    os.environ.update(TEMP=str(os.environ["TEMP"]), TMP=str(os.environ["TMP"]), NO_PROXY="*")
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NODE_OPTIONS", "NODE_EXTRA_CA_CERTS",
                 "PLAYWRIGHT_NODEJS_PATH", "PWDEBUG", "DEBUG"):
        os.environ.pop(name, None)
    local = Path.home() / "AppData" / "Local"
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(local / "ms-playwright")
    site = (local / "Packages" / "PythonSoftwareFoundation.Python.3.13_qbz5n2kfra8p0" / "LocalCache" /
            "local-packages" / "Python313" / "site-packages")
    if site.is_dir():
        sys.path.append(str(site))
    from playwright.sync_api import sync_playwright
    from importlib.metadata import version
    return sync_playwright, version("playwright")


def clean(value):
    value = str(value)
    value = re.sub(r"(?i)(?:file:///|[a-z]:\\)[^\n]+", "[本地路径]", value)
    value = re.sub(r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{42,44}(?![A-Za-z0-9_-])", "[临时标记]", value)
    value = re.sub(r"(?i)(?:authorization|bearer|ticket|session)\s*[=: ]?[^\n]+", "[省略]", value)
    return value


class Workbench:
    def __init__(self, lab, size, *, allow_download=False):
        self.lab = lab
        self.origin = f"http://{HOST}:{lab.port}"
        self.size = size
        self.allow_download = allow_download
        self.count = 0
        self.errors = []
        self.denied = []
        self.responses = Counter()
        self.prompts = []
        self.actions = []
        self.hits = []
        self.prompt = None
        self.pid = None
        self.p = None
        os.environ.update(TEMP=lab.env["TEMP"], TMP=lab.env["TMP"])
        self.playwright, self.version = module()

    def dialog(self, d):
        message = clean(d.message)[:160]
        self.prompts.append({"type": d.type, "text": message})
        self.lab.log("dialog", type=d.type, text=message, confirmed=self.prompt is not None)
        if self.prompt is None:
            d.dismiss()
        else:
            value, self.prompt = self.prompt, None
            d.accept(value)

    def observe(self, response):
        allowed = response.url.startswith(self.origin + "/")
        if allowed:
            self.responses[response.status] += 1
        elif not response.url.startswith(("data:", "blob:", "file:")):
            self.denied.append("unexpected response")

    def screen(self, name):
        require(TAG.fullmatch(name) and self.p.url.startswith(self.origin + "/"), "Only app may be captured")
        target = self.lab.proof / (name + ".png")
        require(not target.exists(), "Image already recorded")
        raw = self.p.screenshot(timeout=10000, animations="disabled", caret="hide", type="png")
        with target.open("xb") as fp:
            fp.write(raw)
        self.lab.log("screenshot", file=target.name, bytes=len(raw), sha256=sha(raw), shape=self.size)

    def size_to(self, name):
        self.size = name
        width, height = SHAPES[name]
        self.p.set_viewport_size({"width": width, "height": height})
        self.p.wait_for_timeout(350)
        self.lab.log("viewport", width=width, height=height)

    @contextmanager
    def session(self, start=None):
        lab = self.lab
        origin = self.origin
        self.count += 1
        start = start or lab.start_service()
        port = lab.port
        require(start["pid"] == lab.desc["pid"] and lab.home.parent == lab.root, "Unverified product")
        if self.pid is not None:
            require(start["pid"] != self.pid, "Service has not restarted")
        self.pid = start["pid"]
        entry = Path(start["entry"])
        owned_paths(entry)
        require(entry.parent == lab.home / "launch" and entry.is_file(), "No isolated launch file")
        profile = lab.root / f"profile-{self.count}"
        downloads = lab.root / f"downloads-{self.count}"
        for path in (profile, downloads):
            owned_paths(path)
            path.mkdir()
        width, height = SHAPES[self.size]
        browser_env = dict(lab.env)
        staging = lab.root / f"test-user-{self.count}"
        for path in (staging, staging / "local", staging / "roaming"):
            owned_paths(path)
            path.mkdir()
        browser_env.update({k: os.environ[k] for k in
                            ("ProgramFiles", "ProgramFiles(x86)", "PROGRAMDATA", "PATHEXT") if k in os.environ})
        browser_env.update(USERPROFILE=str(staging), LOCALAPPDATA=str(staging / "local"),
                           APPDATA=str(staging / "roaming"), PATH=os.environ["SystemRoot"] + r"\System32")
        guard_stats = Counter()

        def guard(route):
            url = route.request.url
            if url.startswith((origin + "/", "blob:", "data:")) or url == entry.as_uri():
                guard_stats["entry" if url == entry.as_uri() else "allowed"] += 1
                route.continue_()
            else:
                guard_stats["rejected"] += 1
                self.denied.append("blocked")
                route.abort("blockedbyclient")

        with self.playwright() as play:
            require(SHELL.is_file(), "Need the existing Playwright headless shell build 1234")
            context = play.chromium.launch_persistent_context(
                user_data_dir=str(profile), executable_path=str(SHELL), headless=True,
                downloads_path=str(downloads), env=browser_env, timeout=25000,
                service_workers="block", accept_downloads=self.allow_download, locale="zh-CN",
                viewport={"width": width, "height": height},
                args=["--disable-background-networking", "--disable-sync", "--disable-component-update",
                      "--disable-default-apps", "--disable-extensions", "--disable-breakpad", "--no-first-run",
                      "--disable-features=MediaRouter,OptimizationHints,AutofillServerCommunication",
                      "--disable-gpu", "--disable-quic", "--no-proxy-server", "--disk-cache-size=4000000",
                      "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
            try:
                context.route("**/*", guard)
                self.p = context.pages[0] if context.pages else context.new_page()
                self.p.set_default_timeout(8000)
                self.p.on("dialog", self.dialog)
                self.p.on("pageerror", lambda err: self.errors.append(clean(err)[:160]))
                self.p.on("response", self.observe)
                self.p.on("websocket", lambda _: self.denied.append("unexpected websocket"))
                self.lab.log("browser", mode="headless Playwright independent agent",
                             profile=profile.name, width=width, height=height, port=port,
                             browser="Playwright Chromium " + context.browser.version, playwright=self.version)
                try:
                    self.p.goto(entry.as_uri(), wait_until="commit")
                except Exception:
                    require(not entry.exists(), "Launch entry failed")
                self.p.wait_for_url(origin + "/**", timeout=16000, wait_until="domcontentloaded")
                self.p.get_by_role("button").first.wait_for(state="visible", timeout=18000)
                self.p.wait_for_timeout(700)
                require(not entry.exists() and self.p.url.startswith(origin + "/"), "Entry not consumed")
                yield self
            except Exception:
                if self.p is not None and not self.p.is_closed() and self.p.url.startswith(origin + "/"):
                    try:
                        self.screen(f"failure-{self.count}")
                    except Exception:
                        pass
                raise
            finally:
                context.close()
                self.p = None
                self.lab.log("browser_closed", profile=profile.name, requests=dict(guard_stats),
                             cumulative_status=dict(self.responses), cumulative_errors=self.errors,
                             denied=len(self.denied))
        require(not self.denied and not self.errors, "Browser encountered errors or blocked destinations")

    def by(self, lookup):
        if isinstance(lookup, str):
            return self.p.get_by_text(lookup, exact=True)
        mode, value, *tail = lookup
        if mode == "role":
            return self.p.get_by_role(value, name=tail[0], exact=not tail[1:])
        if mode == "text":
            return self.p.get_by_text(value, exact=not bool(tail))
        if mode == "label":
            return self.p.get_by_label(value, exact=not bool(tail))
        if mode == "placeholder":
            return self.p.get_by_placeholder(value, exact=not bool(tail))
        if mode == "css":
            return self.p.locator(value)
        if mode == "nth":
            return self.by(value).nth(tail[0])
        raise ValueError("Unrecognized user-visible locator")

    def ui(self, *args):
        name, *pieces = args
        p = self.p
        require(p.url.startswith(self.origin + "/"), "Unexpected app address")
        before = time.monotonic()
        box = None
        if name == "size":
            self.size_to(*pieces)
        elif name == "screen":
            self.screen(*pieces)
        elif name == "key":
            p.keyboard.press(*pieces)
        elif name == "text":
            p.keyboard.insert_text(*pieces)
        elif name == "clickat":
            p.mouse.click(*pieces)
        elif name == "drag":
            x1, y1, x2, y2 = pieces
            p.mouse.move(x1, y1)
            p.mouse.down()
            p.mouse.move(x2, y2, steps=12)
            p.mouse.up()
        elif name == "scroll":
            x, y, dy = pieces
            p.mouse.move(x, y)
            p.mouse.wheel(0, dy)
        elif name == "prompt":
            self.prompt = pieces[0]
        elif name == "wait":
            require(0 <= pieces[0] <= 18000, "Wait range")
            p.wait_for_timeout(*pieces)
        elif name in ("must", "never"):
            # Browser rendering may split a metric's flex children with a line
            # break (e.g. 栏顶 and 未知). Treat it as ordinary visible spacing.
            body = " ".join(p.locator("body").inner_text().split())
            for snippet in pieces:
                require((" ".join(snippet.split()) in body) == (name == "must"), ("Visible text mismatch", name, snippet))
        else:
            loc = self.by(pieces[0])
            if name == "hidden":
                loc.wait_for(state="hidden")
            else:
                loc.wait_for(state="visible", timeout=12000)
                box = loc.bounding_box(timeout=2000)
                if name == "click":
                    loc.click()
                elif name == "fill":
                    loc.fill(pieces[1])
                elif name == "type":
                    loc.click()
                    p.keyboard.press("Control+a")
                    p.keyboard.insert_text(pieces[1])
                    p.keyboard.press("Tab")
                elif name == "choose":
                    loc.select_option(label=pieces[1])
                elif name == "option":
                    loc.select_option(value=pieces[1])
                elif name == "hover":
                    loc.hover()
                elif name == "visible":
                    pass
                elif name == "inside":
                    w, h = SHAPES[self.size]
                    require(box and box["x"] >= 0 and box["y"] >= 0 and box["x"] + box["width"] <= w + 1 and
                            box["y"] + box["height"] <= h + 1, ("Outside viewport", pieces[0], box))
                elif name == "value":
                    require(loc.input_value() == pieces[1], "Visible field mismatch")
                elif name == "ready":
                    require(loc.is_enabled(), ("Inactive field", pieces[0]))
                elif name == "disabled":
                    require(loc.is_disabled(), ("Unexpected active action", pieces[0]))
                else:
                    raise ValueError("Unrecognized UI operation")
        p.wait_for_timeout(90)
        self.actions.append(args)
        self.lab.log("ui", op=args, before=box, cost_ms=round(1000 * (time.monotonic() - before), 1))

    def sequence(self, steps):
        for step in steps:
            self.ui(*step)

    def view(self, name):
        # Keep transient accessibility captures in the test scratch directory only.
        require(TAG.fullmatch(name), "Bad view label")
        self.p.wait_for_timeout(450)
        doc = self.p.locator("body").aria_snapshot(timeout=8000)
        (self.lab.root / (name + ".txt")).write_text(clean(doc), encoding="utf8")


def baseline(app):
    with app.session():
        app.view("canvas-first")
        app.screen("canvas-laptop")
        app.size_to("wide")
        app.view("canvas-wide")
        app.screen("canvas-wide")


def main():
    parser = options()
    parser.add_argument("--case", required=True, choices=["baseline"])
    parser.add_argument("--size", choices=SHAPES, default="laptop")
    args = parser.parse_args()
    lab = Lab(args)
    try:
        lab.preflight()
        app = Workbench(lab, args.size)
        if args.case == "baseline":
            baseline(app)
        result = {"agent": "independent Playwright operator", "case": args.case, "profiles": app.count,
                  "steps": len(app.actions), "errors": app.errors, "blocked": len(app.denied),
                  "dialogs": app.prompts, "clicks": sum(x[0].startswith("click") for x in app.actions)}
        write(lab.proof / "browser.json", result)
    except Exception as err:
        lab.log("browser_failure", type=type(err).__name__, detail=clean(err)[:600])
        raise RuntimeError(clean(err)[:600]) from None
    finally:
        lab.finish()
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()

