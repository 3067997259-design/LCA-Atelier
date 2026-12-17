"""Two fresh profiles. Real-mode local previews never POST /api/preview.

All permitted trial submissions run in the second profile, with its own test
CA, loopback receiver and ephemeral, synthetic credentials.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from playwright.sync_api import expect

sys.path.insert(0, str(Path(__file__).resolve().parent))
from model_fixture import HEX, options, rig  # noqa: E402
from probe_model_canvas import Desk  # noqa: E402


def real_mode_checks(w):
    a = w.a
    # Never a real credential or a routable endpoint. Do not authorize this
    # operation. Abort even a local trial POST if a UI implementation regresses.
    calls = []

    def intercept(route):
        calls.append("trial")
        route.abort()

    w.p.route(w.origin + "/api/preview", intercept)
    w.screen("00-normal")
    w.loc("#request").fill("海岸，远处飘过一只纸风筝。")
    w.click("plan")
    expect(w.loc(".current-trial")).to_contain_text("远处飘过")
    expect(w.loc("#modal")).to_contain_text("内置书架请求")
    w.screen("01-no-cost")
    w.within("dismiss")
    w.present()
    expect(w.loc("#modal")).to_contain_text("生产配置")
    w.enter("connection", "本地预演样例", "lake")
    expect(w.field("base")).to_have_value("https://api.openai.com/v1")
    w.screen("02-empty-key")
    w.field("base").fill("https://preview.invalid/project/v1")
    marker = "offline-demo-" + HEX() + HEX()
    a.keys.append(marker)
    w.field("vaultKey").fill(marker)
    if w.field("customConfirmed").is_visible():
        w.field("customConfirmed").check()
    w.submit(close=False)
    w.storage()
    model = w.setup()
    flow = w.new("model")
    w.apply("Generate", "poster")
    prompt = ("清晨，风吹起薄薄的帘子。\n" * 36) + "画一枚蓝色纸风筝。"
    w.loc("#request").fill(prompt)
    w.click("plan")
    expect(w.loc("#modal")).to_contain_text("生产外发")
    expect(w.loc("#modal")).to_contain_text("https://preview.invalid/project/v1/images/generations")
    expect(w.loc("#modal")).to_contain_text(model)
    expect(w.loc("#modal")).to_contain_text("蓝色纸风筝")
    w.screen("03-preview-only")
    w.within("dismiss")
    w.loc("#try").click()
    expect(w.field("confirmed")).not_to_be_checked()
    expect(w.loc("#modal")).to_contain_text("我接受费用金额未知")
    w.loc("#modalForm button[type=submit]").click()
    expect(w.loc("#modal")).to_be_visible()
    w.screen("04-not-approved")
    w.within("dismiss")
    assert a.api("providers")["grants"] == [] and not a.api("actions")["actions"]
    assert a.n == 0 and not calls
    a.record("normal profile, no HTTP approval, no submission, no grant", id=flow, previewCalls=len(calls))
    return flow


def receipt_checks(w):
    a = w.a
    w.present()
    w.connection()
    w.setup()
    flow = w.new("model")
    w.apply("Generate", "poster")
    first_request = "过道尽头是玻璃天窗。" + HEX()
    w.loc("#request").fill(first_request)
    found = w.try_model("10-first")
    w.loc("#request").fill("换一把蓝色折伞。" + HEX())
    a.lab.set(mode="drop")
    dropped = w.try_model("11-drop", expected="unknown")
    assert dropped["actions"][0]["state"] == "unknown" and a.n == 2
    expect(w.loc(".Output [data-act=download]")).to_have_count(0)
    w.history(dropped["id"])
    expect(w.loc("#detail")).to_contain_text("待核对")
    w.screen("12-unknown")
    w.loc("#detail [data-act=model-ack]").click()
    w.field("note").fill("隔离接收器已收，留作人工核对。")
    w.submit()
    expect(w.loc("#detail")).to_contain_text("已人工核销")
    assert a.api("runs/" + dropped["id"])["state"] == "unknown"
    assert a.n == 2
    a.record("reconciled without resending or inventing a delivery", run=dropped["id"])
    return flow, found, dropped


def recover(w, flow, first, last):
    a = w.a
    w.click("flows")
    w.loc(f'.flow-option[data-id="{flow}"]').click()
    expect(w.loc("#request")).to_have_value(last["request"])
    expect(w.loc(".Output [data-act=download]")).to_have_count(0)
    w.history(first["id"])
    w.loc("#detail [data-act=restore-trial]").click()
    expect(w.loc("#request")).to_have_value(first["request"])
    w.loc(".Output [data-act=download]").wait_for()
    w.screen("13-back-to-trial")
    a.lab.set(mode="ok")
    release = w.publish(first, 1)
    assert a.n == 2 and release == "V2"
    a.record("older good trial can still publish with zero extra draws", release=release, run=first["id"])
    a.change("preset", "poster", 1, quality="low")
    w.present()
    w.within("return-canvas")
    expect(w.loc(".Output.stale")).to_have_count(1)
    w.screen("14-stale")
    w.loc("#publish").click()
    expect(w.loc("#toast")).to_contain_text("完整成功试跑")
    w.present()
    w.within("manage", "grant")
    expect(w.loc("#modal")).to_contain_text("剩余 1 / 1")
    w.within("model-revoke")
    w.submit(close=False)
    expect(w.loc("#modal")).to_contain_text("已撤销")
    w.screen("15-revoked")
    w.within("return-canvas")
    assert a.send(HEX(), "撤掉授权后")[0] == 409
    assert a.n == 2
    a.record("shared preset edit marked previous image stale, explicit revocation stopped public orders")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--width", type=int, default=1366)
    parser.add_argument("--height", type=int, default=768)
    args = options(parser)
    for purpose in ("offline", "recovery"):
        folder = argparse.Namespace(**vars(args))
        folder.temp = args.temp / purpose
        folder.out = args.out / purpose
        folder.temp.mkdir()
        folder.out.mkdir()
        with rig(folder) as a:
            w = Desk(a)
            if purpose == "offline":
                del a.env["ATELIER_TEST_CA"]
                with w.open():
                    flow = real_mode_checks(w)
                with w.open():
                    w.present()
                    expect(w.loc("#modal")).to_contain_text("凭据已绑定")
                    w.within("manage", "model")
                    expect(w.loc("#modal")).to_contain_text("人工声明")
                    w.within("return-canvas")
                    assert not a.api("providers")["test"]
                    assert a.api("runs")["total"] == 1 and a.n == 0
                    a.record("normal profile reopened, still not verified", id=flow)
            else:
                with w.open():
                    trial = receipt_checks(w)
                with w.open():
                    recover(w, *trial)
            a.record("PASS " + purpose)


if __name__ == "__main__":
    main()
