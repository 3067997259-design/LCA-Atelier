"""No DOM mutation. Drive the installed browser in a new private context and verify independent receipts."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from pathlib import Path
import os
import sys
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from model_fixture import HEX, options, rig, sha  # noqa: E402
from walk_build import add, wire  # noqa: E402

CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")


class Desk:
    def __init__(self, studio):
        self.a = studio
        self.out = studio.out
        self.errors = []
        self.blocked = []

    @contextmanager
    def open(self):
        a = self.a
        a.start()
        entry = a.entry.as_uri()
        self.origin = "http://127.0.0.1:" + str(a.port)
        os.environ["TMP"] = os.environ["TEMP"] = str(a.temp)
        env = {k: v for k, v in a.env.items() if not k.startswith("ATELIER")}
        env.update(PATH=env["SYSTEMROOT"] + r"\System32")
        with sync_playwright() as pw:
            chrome = pw.chromium.launch(
                executable_path=str(CHROME),
                headless=True,
                env=env,
                downloads_path=a.temp / "chrome-files",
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
            )
            ctx = chrome.new_context(
                service_workers="block",
                accept_downloads=True,
                locale="zh-CN",
                viewport={"width": a.args.width, "height": a.args.height},
            )

            def guard(route):
                url = route.request.url
                if url.startswith((self.origin + "/", "data:", "blob:")) or url == entry:
                    route.continue_()
                else:
                    self.blocked.append(urlparse(url).hostname)
                    route.abort()

            ctx.route("**/*", guard)
            page = self.p = ctx.new_page()
            page.set_default_timeout(8500)
            page.on("pageerror", lambda err: self.errors.append(str(err)[:240]))
            try:
                page.goto(entry, wait_until="commit")
                self.loc("#flowName").wait_for(timeout=20000)
                a.record("Chrome ready", version=chrome.version, viewport=page.viewport_size)
                yield self
                self.storage()
                assert not self.blocked and not self.errors, (self.blocked, self.errors)
            except Exception:
                self.screen("failure-" + HEX())
                raise
            finally:
                a.write(
                    "browser.json", dict(errors=self.errors, blocked=self.blocked, version=chrome.version)
                )
                ctx.close()
                chrome.close()
                a.stop()

    def storage(self):
        # Only compare synthetic canaries. Do not export local/session identity data.
        for key in self.a.keys:
            assert self.p.evaluate(
                """key => ![localStorage,sessionStorage].some(s =>
              Object.entries(s).some(([k,v])=>k.includes(key)||v.includes(key))) &&
              !document.body.innerHTML.includes(key) &&
              ![...document.querySelectorAll('input,textarea')].some(el=>el.value.includes(key))""",
                key,
            )
        self.a.record("no key in browser storage or forms")

    def event(self, title, **kw):
        self.a.record(title, **kw)

    def screen(self, title):
        self.p.wait_for_timeout(240)
        self.p.screenshot(
            path=self.out / (title + ".png"), animations="disabled", mask=[self.loc("input[type=password]")]
        )

    def loc(self, selector):
        return self.p.locator(selector)

    def click(self, name):
        self.loc('[data-act="' + name + '"]:visible').first.click()

    def within(self, action, kind=None):
        selector = f'#modal [data-act="{action}"]'
        if kind:
            selector += f'[data-kind="{kind}"]'
        self.loc(selector).first.click()

    def field(self, name):
        return self.loc(f'#modalForm [name="{name}"]')

    def submit(self, *, close=True):
        self.loc("#modalForm button[type=submit]").click()
        if close:
            expect(self.loc("#modal")).to_be_hidden(timeout=15000)
        else:
            self.loc("#modal.provider-manager").wait_for()

    def new(self, template="blank"):
        name = "试作 · " + HEX()
        self.click("flows")
        self.click("new")
        self.field("name").fill(name)
        self.loc(f"#modalForm label:has(input[value={template}]) span").click()
        self.submit()
        expect(self.loc("#flowName")).to_have_text(name)
        return next(d["id"] for d in self.a.api("state")["flows"] if d["name"] == name)

    def edit(self, kind):
        self.loc(f".node.{kind} [data-act=inspect]").click()
        self.loc("#nodeForm").wait_for()

    def present(self):
        self.loc("#models").click()
        self.loc("#modal.provider-manager").wait_for()

    def enter(self, kind, name, key):
        self.within("manage", kind)
        self.within("model-edit", kind)
        self.field("name").fill(name)
        self.field("id").fill(key)

    def connection(self):
        self.enter("connection", "蓝调小样", "lake")
        self.field("base").fill(self.a.lab.base + "/")
        assert self.field("vaultKey").get_attribute("type") == "password"
        self.field("timeout").fill("170")
        self.field("vaultKey").fill(self.a.lab.key)
        self.submit(close=False)
        self.storage()
        expect(self.loc(".cfg-panel")).to_contain_text("凭据已绑定")
        self.screen("02-connection")

    def setup(self, capability="image", profile="poster", key="brush"):
        self.enter("model", "手填 · " + capability, key)
        model_id = "unknown-" + capability + "-" + HEX()
        self.field("modelId").fill(model_id)
        self.field("connection").select_option("lake")
        self.field("capability").select_option(capability)
        if capability != "text":
            self.loc("#model-options summary").click()
            for name, enabled in (
                ("sizes", ["1024x1024", "1536x1024"]),
                ("qualities", ["low", "medium", "high"]),
            ):
                checks = self.field(name)
                assert [c.get_attribute("value") for c in checks.all() if c.is_checked()] == [""]
                for value in enabled:
                    self.loc(f'#model-options [name="{name}"][value="{value}"]').check()
        self.submit(close=False)
        expect(self.loc(".cfg-panel")).to_contain_text("人工声明")
        self.enter("preset", "海报 · " + capability, profile)
        self.field("model").select_option(key)
        if capability != "text":
            self.field("size").select_option("1024x1024")
            self.field("quality").select_option("medium")
        self.field("prefix").fill("薄荷色与木纹")
        self.submit(close=False)
        expect(self.loc(".cfg-panel")).to_contain_text("海报 · " + capability)
        self.within("return-canvas")
        return model_id

    def apply(self, kind, preset):
        self.edit(kind)
        self.loc("#p-preset").select_option(preset)
        if self.loc("#modal").is_visible():
            expect(self.loc("#modal")).to_contain_text("更换模型预设")
            self.submit()
        self.loc("#nodeForm button[type=submit]").click()
        expect(self.loc("#inspector")).to_be_hidden()

    def try_model(self, title, *, step=False, expected="delivered"):
        before = self.a.n
        if step:
            self.click("model-step")
        else:
            self.loc("#try").click()
        self.field("confirmed").wait_for()
        self.screen(title + "-confirm")
        assert self.a.n == before
        self.field("confirmed").check()
        with self.p.expect_response(lambda r: r.url == self.origin + "/api/preview") as res:
            self.submit()
        assert res.value.status == 202
        item = res.value.json()
        run = self.a.wait(item, expected)
        expect(self.loc("#try")).to_be_enabled(timeout=14000)
        if expected == "delivered":
            self.loc(".Output [data-act=download]").wait_for()
        self.a.write(title + ".run.json", run)
        self.screen(title + "-done")
        return run

    def publish(self, run, limit):
        before = self.a.n
        self.loc("#publish").click()
        self.field("cap").fill(str(limit))
        self.field("parallel").fill("1")
        self.field("hours").fill("3")
        self.field("confirmed").check()
        self.screen("07-release")
        self.submit()
        expect(self.loc("#active")).to_contain_text("模型入口")
        assert self.a.n == before
        version = self.a.api("state")["active"]
        assert self.a.api("releases/" + version)["probe"] == run["id"]
        return version

    def history(self, key):
        self.loc("[data-tab=history]").click()
        self.loc(f'.run-item[data-job="{key}"]').click()
        expect(self.loc("#detail")).to_contain_text(key)

    def download(self, name, action, digest):
        with self.p.expect_download() as out:
            self.loc(f'#detail [data-act="{action}"]').first.click()
        dest = self.out / name
        out.value.save_as(dest)
        assert sha(dest.read_bytes()) == digest

    def first(self):
        a = self.a
        self.screen("00-offline")
        flow = self.new()
        width = self.p.viewport_size["width"]
        y = int(self.p.viewport_size["height"] * 0.42)
        add(self, "Request", max(383, round(0.276 * width)), y)
        add(self, "Generate", max(651, round(0.49 * width)), y)
        add(self, "Output", max(966, round(0.742 * width)), y)
        wire(self, "Request", "Generate", 1)
        wire(self, "Generate", "Output", 2)
        self.click("fit")
        self.edit("Generate")
        self.screen("01-blank-connected")
        self.loc("#modelInspector [data-act=manage][data-kind=connection]").click()
        self.connection()
        model = self.setup()
        assert self.loc(".wire").count() == 2
        self.loc("#p-preset").select_option("poster")
        if self.loc("#modal").is_visible():
            expect(self.loc("#modal")).to_contain_text("更换模型预设")
            self.submit()
        self.loc("#nodeForm button[type=submit]").click()
        expect(self.loc("#inspector")).to_be_hidden()
        self.loc("#save").click()
        expect(self.loc("#save")).to_be_disabled()
        self.screen("03-selected")
        assert a.n == 0
        r = a.cmd(
            "atelier.cmd",
            "preset",
            "set",
            "poster",
            "--expect",
            "1",
            "--size",
            "1536x1024",
            "--quality",
            "high",
        )
        assert r["ok"]
        self.present()
        self.within("manage", "preset")
        expect(self.loc(".cfg-panel")).to_contain_text("1536 × 1024")
        self.within("return-canvas")
        self.edit("Generate")
        expect(self.loc("#modelInspector")).to_contain_text("1536 × 1024")
        self.screen("04-cli-edited")
        self.click("clear")
        text = (
            "图书馆的木架与斜照的阳光。蓝色发带的女孩轻轻踮起脚，右手贴近一本高处的书。\n" * 5
            + '观察者位于过道另一端，不入镜。柜台上有“晴”字印章。镜头编号 "'
            + HEX()
            + '"'
        )
        self.click("write")
        self.field("request").fill(text)
        self.submit()
        self.click("plan")
        expect(self.loc("#modal")).to_contain_text("外发预演")
        expect(self.loc("#modal")).to_contain_text(model)
        self.within("dismiss")
        self.loc("#try").click()
        self.field("confirmed").wait_for()
        self.within("dismiss")
        assert a.n == 0
        a.record("GUI from blank, CLI changed size, local preview and cancel", flow=flow, length=len(text))
        trial = self.try_model("05-first")
        assert a.n == 1
        a.record("first private trial", run=trial["id"])
        row = a.lab.rows()[0]
        assert row["model"] == model and row["quality"] == "high" and row["size"] == "1536x1024"
        assert row["prompt"] == "薄荷色与木纹\n" + text
        assert trial["counts"]["draws"] == trial["counts"]["external"] == 1
        assert trial["actions"][0]["original"] == row["image_sha256"]
        assert all(x["type"].split(".")[-1] in ("Request", "Generate", "Output") for x in trial["trace"])
        self.history(trial["id"])
        self.download("06-delivered.png", "download", trial["sha256"])
        self.download("06-original.png", "model-original", row["image_sha256"])
        self.screen("06-history")
        a.record("downloaded delivery and provider original by GUI")
        return flow, trial

    def reopen(self, flow, trial):
        self.history(trial["id"])
        self.download("06-cold.png", "download", trial["sha256"])
        self.loc("#detail [data-act=restore-trial]").click()
        expect(self.loc("#flowName")).to_have_text(self.a.api("flows/" + flow)["name"])
        expect(self.loc("#request")).to_have_value(trial["request"])
        self.loc(".Output [data-act=download]").wait_for()
        self.present()
        self.within("manage", "grant")
        self.screen("07-usage")
        self.within("return-canvas")
        assert self.a.n == 1
        release = self.publish(trial, 3)
        self.a.record("reopen, download, read usage and authorize API", release=release)
        return release


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--width", type=int, default=1440)
    parser.add_argument("--height", type=int, default=900)
    args = options(parser)
    with rig(args) as studio:
        w = Desk(studio)
        with w.open():
            flow, trial = w.first()
        with w.open():
            release = w.reopen(flow, trial)
        studio.start()
        code, public = studio.send("new-order", "来自关闭画布后的新单 " + HEX())
        assert code == 202 and public["release"] == release
        order = studio.wait(public)
        studio.claim(order, "08-order", public=True)
        assert studio.n == 2
        studio.record("new order after closing browser", run=order["id"])


if __name__ == "__main__":
    main()
