"""Real browser/user acceptance. Creates a new detached product copy, never opens an existing home.

Run from Windows host Python with Playwright and Pillow, NOT the embedded interpreter.
No page.evaluate, API stubs, database writes, default profiles, or internet access.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import time
from urllib.parse import urlparse

from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright, expect

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / "tests"))
PRIVATE = SOURCE.parent / ".local" / "atelier-v2" / "runtime"
CHROME = Path(os.environ["ProgramFiles"]) / "Google/Chrome/Application/chrome.exe"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def json_sha(obj):
    return hashlib.sha256(
        json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def ensure_new(raw):
    p = Path(raw)
    assert p.drive.upper() == "D:" and p.is_absolute() and ".." not in p.parts and not p.exists()
    assert all(not a.is_symlink() and not a.is_junction() for a in p.parents)
    assert len(p.parts) >= 4 and not (p.is_relative_to(SOURCE) or p.is_relative_to(PRIVATE))
    p.mkdir(parents=True, exist_ok=False)
    return p


def visible_diff(a, b):
    with Image.open(a) as x, Image.open(b) as y:
        assert x.size == y.size and x.mode == y.mode == "RGB"
        delta = ImageChops.difference(x, y)
        return {
            "pixels": sum(delta.convert("L", (1.0, 1.0, 1.0, 0.0)).histogram()[1:]),
            "bounds": delta.getbbox(),
        }


class Walk:
    def __init__(self, settings):
        self.t = ensure_new(settings.temp)
        self.out = ensure_new(settings.out)
        self.root = self.t / "独立 画室"
        self.product = self.root / "v2"
        self.cwd = self.t / "无关工作目录"
        self.cwd.mkdir()
        self.tmp = self.t / "tmp"
        self.tmp.mkdir()
        assert 1024 < settings.port < 65536 and sys.flags.optimize == 0
        assert shutil.disk_usage(self.t).free > 4.33 * (1024**3)
        for src in (SOURCE, PRIVATE):
            assert src.is_dir() and not any(f.is_junction() or f.is_symlink() for f in src.rglob("*"))
        # No development scripts, evidence, prior workspaces or historical runs.
        shutil.copytree(SOURCE, self.product, ignore=shutil.ignore_patterns("tests", "__pycache__"))
        shutil.copytree(PRIVATE, self.root / ".local" / "atelier-v2" / "runtime")
        assert not (self.root / "data").exists()
        self.tag = secrets.token_hex(3).upper()
        self.port = settings.port
        self.settings = settings
        self.env = {
            k: os.environ[k]
            for k in (
                "SystemRoot",
                "WINDIR",
                "SystemDrive",
                "ProgramFiles",
                "ProgramFiles(x86)",
                "COMSPEC",
                "PROGRAMDATA",
                "PATHEXT",
            )
            if k in os.environ
        }
        self.env.update(
            PATH=self.env["SystemRoot"] + r"\System32",
            TMP=str(self.tmp),
            TEMP=str(self.tmp),
            ATELIER_V2_PORT=str(self.port),
        )
        os.environ["TMP"] = os.environ["TEMP"] = str(self.tmp)
        self.origin = f"http://127.0.0.1:{self.port}"
        self.started = False
        self.browser = None
        self.frames = []
        self.errors = []
        self.receipts = []
        self.blocked = []
        self.history = {}
        self.write(
            "snapshot",
            {
                f.relative_to(self.product).as_posix(): sha(f)
                for f in sorted(self.product.rglob("*"))
                if f.is_file()
            },
        )
        self.event(
            "copy",
            cases=settings.cases,
            cwd=self.cwd.name,
            root=self.root.name,
            origin=self.origin,
            tests=(self.product / "tests").exists(),
            tag=self.tag,
        )

    def event(self, event, **fields):
        item = dict(event=event, utc=timestamp(), **fields)
        self.receipts.append(item)
        with (self.out / "events.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
        if event not in ("cmd", "screen", "download"):
            print(event, fields.get("name", ""), flush=True)

    def write(self, label, obj):
        (self.out / (label + ".json")).write_text(
            json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def cmd(self, command, *args, ok=True):
        assert command in ("Start-Atelier", "Stop-Atelier", "Diagnose", "Render", "atelier")
        options = [str(v) for v in args]
        begin = time.monotonic()
        result = subprocess.run(
            [str(self.product / (command + ".cmd")), *options, "--json"],
            cwd=self.cwd,
            env=self.env,
            capture_output=True,
            timeout=155,
            encoding="utf-8",
        )
        try:
            raw = json.loads(result.stdout)
        except Exception as exc:
            raise AssertionError(f"{command} did not return JSON, exit {result.returncode}") from exc
        public = {
            k: v
            for k, v in raw.items()
            if k
            in {
                "ok",
                "http",
                "status",
                "code",
                "state",
                "active",
                "epoch",
                "rev",
                "id",
                "job",
                "release",
                "sha256",
                "pid",
                "stopped",
                "reused",
                "running",
                "width",
                "height",
                "instance",
                "ready",
                "error",
                "url",
            }
        }
        self.event(
            "cmd",
            name=command,
            args=["[plan]" if i and options[i - 1] == "--approval" else v for i, v in enumerate(options)],
            status=result.returncode,
            duration_ms=round((time.monotonic() - begin) * 1000),
            output=public,
        )
        assert (result.returncode == 0) == ok and raw.get("ok") == ok, (command, options, public)
        return raw

    def cli(self, *args, **opts):
        return self.cmd("atelier", *args, **opts)

    def start(self):
        a = self.cmd("Start-Atelier", "--no-browser")
        self.started = True
        assert a["url"] == self.origin
        if not a["reused"]:
            b = self.cmd("Start-Atelier", "--no-browser")
            assert b["reused"] and b["pid"] == a["pid"] and b["url"] == a["url"]
            self.event("reuse", pid=a["pid"])
        return Path(a["entry"])

    def stop(self):
        if self.started:
            assert self.cmd("Stop-Atelier")["stopped"]
            self.started = False
            with socket.socket() as sock:
                sock.settimeout(0.3)
                assert sock.connect_ex(("127.0.0.1", self.port)) != 0
            self.event("stopped", port=self.port)

    @contextmanager
    def browser_page(self):
        entry = self.start()
        assert entry.is_relative_to(self.root / "data/atelier-v2/launch")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                headless=True,
                executable_path=str(CHROME),
                env=self.env,
                timeout=18000,
                args=[
                    "--disable-background-networking",
                    "--disable-sync",
                    "--disable-component-update",
                    "--disable-default-apps",
                    "--disable-extensions",
                    "--disable-breakpad",
                    "--no-first-run",
                    "--disable-features=MediaRouter",
                    "--disable-gpu",
                    "--disable-quic",
                    "--disk-cache-size=8000000",
                    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
                ],
                downloads_path=self.t / "downloads",
            )
            context = browser.new_context(
                service_workers="block",
                accept_downloads=True,
                locale="zh-CN",
                viewport={"width": self.settings.width, "height": self.settings.height},
            )

            def guard(route):
                url = route.request.url
                if url.startswith((self.origin + "/", "blob:", "data:")) or url == entry.as_uri():
                    route.continue_()
                else:
                    self.blocked.append(urlparse(url).hostname)
                    route.abort()

            context.route("**/*", guard)
            self.p = context.new_page()
            self.p.set_default_timeout(12000)
            self.p.on("pageerror", lambda e: self.errors.append(str(e)[:100]))
            self.p.on("response", self.response)
            self.event("browser", version=browser.version)
            try:
                try:
                    self.p.goto(entry.as_uri(), wait_until="commit")
                except Exception:
                    if entry.exists():
                        raise
                self.loc("#canvas .node").first.wait_for()
                expect(self.loc("#splash")).to_be_hidden()
                assert not entry.exists()
                yield self.p
            except Exception:
                self.screen("blocked")
                raise
            finally:
                context.close()
                browser.close()
                self.event("browser_closed")

    def response(self, response):
        # Response metadata only, never record Authorization, launch HTML or browser-session values.
        if response.url.startswith(self.origin + "/api/"):
            name = response.url[len(self.origin) :]
            if response.request.method == "POST" or response.status >= 400:
                self.event("response", path=name, status=response.status)

    def loc(self, selector):
        return self.p.locator(selector)

    def act(self, name):
        return self.loc(f'[data-act="{name}"]:visible').first

    def click(self, name):
        self.act(name).click()

    def tab(self, name):
        self.loc(f'#tabs [data-tab="{name}"]').click()
        self.loc("#" + name).wait_for()

    def screen(self, name):
        self.p.wait_for_timeout(230)
        self.p.screenshot(path=self.out / (name + ".png"), animations="disabled")
        self.frames.append(name)
        self.event("screen", name=name)

    def accept(self):
        self.loc("#modalForm button[type=submit]").click()
        expect(self.loc("#modal")).to_be_hidden(timeout=29000)

    def wait_saved(self, old=0):
        if old:
            expect(self.loc("#draft")).not_to_have_text("草稿 r" + str(old))
        expect(self.loc("#save")).to_be_disabled()
        expect(self.loc("#changes")).to_contain_text("已保存")

    def new(self, name, kind="duplicate"):
        self.click("flows")
        self.loc(".flow-picker [data-act=" + ("duplicate" if kind == "duplicate" else "new") + "]").click()
        self.loc("#modalForm input[name=name]").fill(name)
        if kind != "duplicate":
            self.loc(f"#modalForm label:has(input[value={kind}]) span").click()
        self.accept()
        expect(self.loc("#flowName")).to_have_text(name)
        found = [x for x in self.cli("flow", "list")["flows"] if x["name"] == name]
        assert len(found) == 1
        return found[0]["id"]

    def load(self, flow, name):
        self.click("flows")
        self.loc(f'.flow-option[data-id="{flow}"]').click()
        expect(self.loc("#flowName")).to_have_text(name)

    def graph(self, flow, label=""):
        doc = self.cli("flow", "show", flow)
        if label:
            self.write(label, doc)
        return doc

    def detail(self, id, label):
        r = self.cli("run", "show", id)
        self.write(label + ".run", r)
        if r["state"] in ("delivered", "rejected"):
            assert r["hash"] == json_sha(r["graph"]) == r["receipt"]["graph"]
            assert r["receipt"]["traceHash"] == json_sha(r["trace"])
            assert r["receipt"]["exit"] == r["exit"] and r["job"] == r["receipt"]["job"]
            assert (
                len([s for s in r["trace"] if s["id"] == r["exit"] and s["type"] == "atelier.local.Output"])
                == 1
            )
        self.history[label] = r
        return r

    def check_png(self, r, path, label):
        assert path.is_file() and sha(path) == r["sha256"]
        with Image.open(path) as im:
            assert im.mode == "RGB" and im.size == (r["width"], r["height"])
            im.verify()
        self.event(
            "download", name=label, run=r["id"], sha256=sha(path), dimensions=[r["width"], r["height"]]
        )

    def preview(self, text, label, screen=False):
        self.loc("#request").fill(text)
        with self.p.expect_response(lambda r: r.url == self.origin + "/api/preview", timeout=16000) as sent:
            self.click("try")
        assert sent.value.status == 202
        id = sent.value.json()["id"]
        self.loc(f'#last button[data-job="{id}"]').wait_for(timeout=29000)
        r = self.detail(id, label)
        assert r["state"] == "delivered" and r["request"] == text
        assert r["trace"][0]["outputs"]["text"]["text"] == text
        self.loc(".Output img[src]").wait_for()
        if screen:
            self.screen(label + "-canvas")
        self.loc(".Output .thumbnail").click()
        self.loc("#modal.viewer img").wait_for()
        path = self.out / (label + ".png")
        with self.p.expect_download() as info:
            self.loc("#modal [data-act=download]").click()
        info.value.save_as(path)
        self.click("dismiss")
        self.check_png(r, path, label)
        return path

    def external(self, text, label, version, old_id=None):
        args = ["--id", old_id] if old_id else [text]
        result = self.cmd("Render", *args)
        path = Path(result["path"])
        assert path.is_relative_to(self.root / "data" / "atelier-v2" / "exports")
        assert result["release"] == version and result["state"] == "delivered"
        if old_id:
            assert result["id"] == old_id
        else:
            assert result["http"] == 202
        r = self.detail(result["id"], label)
        assert r["request"] == text and r["release"] == version and result["sha256"] == r["sha256"]
        self.check_png(r, path, label)
        stored = self.out / (label + ".png")
        shutil.copyfile(path, stored)
        return stored

    def publish(self, label):
        old = self.cli("release", "list")
        self.click("publish")
        self.loc("#modalForm button[type=submit]").wait_for()
        self.screen(label + "-plan")
        self.accept()
        result = self.cli("release", "list")
        self.write(label + ".releases", result)
        assert result["epoch"] == old["epoch"] + 1 and old["active"] != result["active"]
        expect(self.loc("#active")).to_contain_text(result["active"] + " 在用")
        return result["active"]

    def activate(self, id):
        self.tab("versions")
        self.loc(f'.versions-table [data-id="{id}"]').click()
        expect(self.loc("#modal")).to_contain_text(f"请等右上角显示「{id} 在用」")
        self.accept()
        expect(self.loc("#active")).to_contain_text(id + " 在用")
        assert self.cli("release", "list")["active"] == id
        self.tab("canvas")

    def basic(self):
        title = "次日重开 · " + self.tag
        text = "今天的图书馆，蓝色书签 " + self.tag
        change = text[:-1] + ("X" if text[-1] != "X" else "Y")
        other = "远处的海风吹过灯塔 " + secrets.token_hex(3).upper()
        third = "山顶天文台追踪一颗流星 " + secrets.token_hex(3).upper()
        with self.browser_page():
            self.loc(".Output img[src]").wait_for()
            self.screen("opening")
            flow = self.new(title)
            self.graph(flow, "r1")
            original = self.preview(text, "first", True)
            last = self.preview(change, "last-digit")
            delta = visible_diff(original, last)
            assert delta["pixels"] > 0 and delta["bounds"][1] >= 24 + 608
            self.event("last_digit", delta=delta)
            sea = self.preview(other, "sea", True)
            assert visible_diff(original, sea)["pixels"] > 200000
            self.external(third, "third-standalone", "V1")
            a = self.external(text, "A", "V1")
            assert sha(a) == sha(original)
            self.loc(".node.Frame .swatch[data-color=ink]").click()
            expect(self.loc("#save")).to_be_enabled()
            self.click("save")
            self.wait_saved(1)
            changed = self.graph(flow, "r2")
            self.p.reload(wait_until="domcontentloaded")
            self.loc(".node.Frame .swatch.chosen[data-color=ink]").wait_for()
            self.loc(".node.Frame .node-head strong").click()
            self.screen("properties")
            self.click("clear")
            ink = self.preview(text, "draft-ink", True)
            assert sha(ink) != sha(a)
            with Image.open(ink) as x, Image.open(a) as y:
                assert x.getpixel((0, 0)) == (25, 35, 55) and y.getpixel((0, 0)) == (246, 235, 214)
                assert (
                    ImageChops.difference(x.crop((24, 24, 1224, 792)), y.crop((24, 24, 1224, 792))).getbbox()
                    is None
                )
            self.event("frame", delta=visible_diff(ink, a))
            assert sha(self.external(text, "still-A", "V1")) == sha(a)
            self.loc(".node.Frame .node-head strong").click()
            self.click("bypass")
            expect(self.loc(".node.Frame")).to_have_count(0)
            raw = self.preview(text, "bypass", True)
            with Image.open(raw) as x, Image.open(a) as y:
                assert (
                    x.size == (1200, 768)
                    and ImageChops.difference(x, y.crop((24, 24, 1224, 792))).getbbox() is None
                )
            assert self.history["first"]["trace"][1]["outputs"]["image"]["sha256"] == sha(raw)
            self.click("undo")
            self.loc(".node.Frame").wait_for()
            self.click("save")
            self.wait_saved(3)
            assert self.graph(flow, "restored-frame")["graph"] == changed["graph"]
            self.preview(text, "before-publish")
            assert self.publish("V2") == "V2"
            b = self.external(text, "B", "V2")
            assert sha(b) == sha(ink)
            old_id = self.history["A"]["id"]
            assert sha(self.external(text, "old-A", "V1", old_id)) == sha(a)
            self.tab("versions")
            self.loc(".versions-table").wait_for()
            self.screen("versions")
            self.activate("V1")
            assert sha(self.external(text, "A-again", "V1")) == sha(a)
            self.tab("history")
            self.loc(f'.run-item[data-job="{old_id}"]').click()
            self.loc(f'#detail [data-job="{old_id}"][data-act=download]').wait_for()
            self.loc(".history-art img[src]").wait_for()
            self.screen("old-receipt")
            with self.p.expect_download() as info:
                self.loc("#detail [data-act=download]").click()
            info.value.save_as(self.out / "ui-old-A.png")
            assert sha(self.out / "ui-old-A.png") == sha(a)
            self.tab("canvas")
        assert sha(self.external(text, "closed-browser", "V1")) == sha(a)
        before = self.cli("release", "list")
        self.stop()
        assert self.cmd("Diagnose")["running"] is False
        with self.browser_page():
            self.load(flow, title)
            self.loc(".node.Frame .swatch.chosen[data-color=ink]").wait_for()
            expect(self.loc("#request")).to_have_value(text)
            recent = self.history["before-publish"]
            self.loc(f'#last button[data-job="{recent["id"]}"]').wait_for()
            self.loc(".Output:not(.stale) img[src]").wait_for()
            self.event("recall", name="last preview survived new browser profile", run=recent["id"])
            assert self.graph(flow)["graph"] == changed["graph"]
            assert self.cli("release", "list") == before
            assert sha(self.external(text, "reopened-old", "V1", old_id)) == sha(a)
            assert sha(self.external(text, "reopened-new", "V1")) == sha(a)
            self.screen("next-day")
            assert self.cmd("Diagnose")["active"] == "V1"
        self.event("M0-ui", name=title, flow=flow, release="V1", version_unchanged=True)

    def edit(self):
        from walk_edit import run_edit

        run_edit(self)

    def build(self):
        from walk_build import run_build

        run_build(self)

    def compose(self):
        from walk_compose import run_compose

        run_compose(self)

    def interact(self):
        from walk_interact import run_interact

        run_interact(self)

    def finish(self, success):
        try:
            self.stop()
        finally:
            self.write(
                "results",
                dict(
                    ok=success and not self.errors and not self.blocked,
                    checks=[r for r in self.receipts if r["event"] not in ("cmd", "screen", "response")],
                    page_errors=self.errors,
                    blocked_hosts=self.blocked,
                    frames=self.frames,
                    tag=self.tag,
                    viewport=[self.settings.width, self.settings.height],
                ),
            )
        assert not self.errors and not self.blocked, (self.errors, self.blocked)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--temp", required=True, help="fresh dedicated D: test directory")
    p.add_argument("--out", required=True, help="fresh D: evidence directory")
    p.add_argument(
        "--cases", default="basic", choices=["basic", "edit", "build", "compose", "interact", "all"]
    )
    p.add_argument("--port", type=int, default=18757)
    p.add_argument("--width", type=int, default=1440)
    p.add_argument("--height", type=int, default=900)
    s = p.parse_args()
    assert sys.flags.optimize == 0 and sys.platform == "win32" and CHROME.is_file()
    walk = Walk(s)
    success = False
    try:
        for name in ["basic", "edit", "build", "compose", "interact"]:
            if s.cases in (name, "all"):
                getattr(walk, name)()
                walk.stop()
        success = True
    finally:
        walk.finish(success)
    print("PASS", s.cases)


if __name__ == "__main__":
    main()
