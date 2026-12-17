"""Interactive rewrite, partial + reopen + freeze, reference versions and permission boundaries."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from playwright.sync_api import expect

sys.path.insert(0, str(Path(__file__).resolve().parent))
from model_fixture import HEX, draw, options, rig  # noqa: E402
from probe_model_canvas import Desk  # noqa: E402


class Steps(Desk):
    def close_inspector(self):
        if self.loc("#inspector").is_visible():
            self.loc("#inspector [data-act=clear]").click()

    def configure(self):
        self.present()
        self.connection()
        self.setup()
        self.present()
        self.setup("image", "island", "island_model")
        self.present()
        self.setup("text", "pen", "writer")
        self.present()
        self.setup("edit", "edits", "artist")
        assert self.a.n == 0
        self.a.record("created 4 presets without provider discovery")

    def rewrite(self):
        flow = self.new("rewrite")
        self.apply("Generate", "poster")
        self.edit("LLM")
        self.loc("#p-preset").select_option("pen")
        self.loc("#p-field").select_option("prompt")
        self.loc("#p-instruction").fill("请只输出 prompt、camera、notes 三个文字字段的 JSON 对象。")
        self.loc("#p-pattern").fill("从这里开始：{text}")
        self.loc("#nodeForm button[type=submit]").click()
        expect(self.loc("#inspector")).to_be_hidden()
        self.a.lab.set(mode="text_json")
        self.loc("#request").fill("小书架上有一枝紫藤 " + HEX())
        self.click("plan")
        expect(self.loc("#modal")).to_contain_text("待生成")
        expect(self.loc("#modal")).to_contain_text("→ prompt")
        self.screen("10-assembled")
        self.within("dismiss")
        trial = self.try_model("11-full")
        text = trial["actions"][0]["output"]["text"]
        assert self.a.n == 2 and self.a.lab.rows()[-1]["prompt"] == "薄荷色与木纹\n" + text
        self.a.record("full text + image", id=trial["id"])
        request = "纸船的倒影，深蓝水面 " + HEX()
        self.loc("#request").fill(request)
        self.edit("LLM")
        part = self.try_model("12-step", step=True, expected="partial")
        assert self.a.n == 3 and len(part["actions"]) == 1
        only = part["actions"][0]["output"]["text"]
        assert request in only and only != text
        self.a.record("stopped after changing the input and authorizing one LLM", id=part["id"])
        return flow, request, only

    def lock_output(self, flow, request, only):
        self.click("flows")
        self.loc(f'.flow-option[data-id="{flow}"]').click()
        expect(self.loc("#request")).to_have_value(request)
        self.edit("LLM")
        self.loc("#modelInspector [data-act=model-freeze]").click()
        expect(self.loc("#modal")).to_contain_text(only)
        self.screen("13-fixed")
        self.submit()
        self.loc(".node.FixedText").wait_for()
        self.close_inspector()
        assert self.a.n == 3
        a = self.try_model("14-held")
        self.apply("Generate", "island")
        b = self.try_model("15-alternate")
        x, y = self.a.lab.rows()[-2:]
        assert x["model"] != y["model"] and x["prompt"] == y["prompt"] == "薄荷色与木纹\n" + only
        assert self.a.n == 5 and len(a["actions"]) == len(b["actions"]) == 1
        self.a.record("fresh profile reopened partial, drew twice from one text", runs=[a["id"], b["id"]])
        self.loc("#publish").click()
        expect(self.loc("#modal")).to_contain_text("只接受原请求")
        self.within("dismiss")
        self.loc("#request").fill(request + " changed")
        self.click("plan")
        expect(self.loc("#toast")).to_contain_text("固定文字")
        self.screen("16-fixed-mismatch")
        assert self.a.n == 5

    def upload(self, name, version, role, color):
        if version == 1:
            self.within("model-edit", "material")
            self.field("id").fill(name)
        else:
            self.loc(f'#modal .cfg-item [data-act=model-edit][data-id="{name}"]').first.click()
            expect(self.field("id")).to_have_value(name)
        self.field("label").fill(("纸鸢" if name == "q" else "湖边") + f" · 版本{version}")
        self.field("purpose").select_option(role)
        blob = draw(f"{name} / {version}", color)
        self.field("image").set_input_files(dict(name=name + ".png", mimeType="image/png", buffer=blob))
        self.submit(close=False)
        result = self.a.api("providers")["materials"][0]
        assert (result["id"], result["version"], result["purpose"]) == (name, version, role)
        return result["image"]["sha256"]

    def permission(self, name, version, allow=True):
        self.loc(f'#modal [data-act=material-permit][data-id="{name}"][data-version="{version}"]').click()
        self.loc("#modal [data-act=permit-one]").click()
        expect(self.loc("#modal")).to_contain_text("允许此版本" if allow else "确认撤销")
        self.submit(close=False)

    def material(self):
        self.present()
        self.within("manage", "material")
        q1 = self.upload("q", 1, "actor", "#004477")
        q2 = self.upload("q", 2, "actor", "#562f44")
        lake = self.upload("lake", 1, "wide", "#52A585")
        assert q1 != q2
        self.permission("q", 2)
        self.screen("20-local")
        self.within("return-canvas")
        self.new("reference")
        self.apply("Generate", "edits")
        self.edit("Materials")
        for token in ("q@2:actor", "lake@1:wide"):
            self.loc("#pickArt").select_option(token)
            self.loc("#modelInspector [data-act=art-add]").click()
            expect(self.loc("#p-selection")).to_have_value(
                "q@2:actor" if token.startswith("q") else "q@2:actor,lake@1:wide"
            )
        self.screen("21-two-versions")
        self.close_inspector()
        self.loc("#request").fill("把纸鸢画在湖面上方 " + HEX())
        self.click("plan")
        expect(self.loc("#toast")).to_contain_text("仅限本机")
        self.screen("22-denied")
        self.present()
        self.within("manage", "material")
        self.permission("lake", 1)
        self.within("return-canvas")
        assert self.a.n == 5
        first = self.try_model("23-edit")
        assert self.a.lab.rows()[-1]["refs"] == [q2, lake]
        self.edit("Materials")
        self.loc("#modelInspector [data-act=art-up]").click()
        expect(self.loc("#p-selection")).to_have_value("lake@1:wide,q@2:actor")
        self.close_inspector()
        other = self.try_model("24-reorder")
        assert self.a.lab.rows()[-1]["refs"] == [lake, q2]
        self.present()
        self.within("manage", "material")
        self.permission("q", 2, allow=False)
        self.within("return-canvas")
        self.click("plan")
        expect(self.loc("#toast")).to_contain_text("仅限本机")
        assert self.a.n == 7
        self.a.record(
            "two edits and reverse, permission blocks before and after",
            versions=[q1, q2, lake],
            runs=[first["id"], other["id"]],
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=800)
    with rig(options(parser)) as studio:
        w = Steps(studio)
        with w.open():
            w.configure()
            checkpoint = w.rewrite()
        with w.open():
            w.lock_output(*checkpoint)
            w.material()
        studio.record("PASS interactive partial, freeze, restart and references")


if __name__ == "__main__":
    main()
