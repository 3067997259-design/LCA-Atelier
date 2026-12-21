"""C3/E3. Open a new isolated author profile, grant and withdraw a single D-variant job."""
from __future__ import annotations

import argparse
import base64
import hashlib
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_review_scope import Lab, Scope, packed  # noqa: E402
from p07_ui import browser, click, close, guide, submit  # noqa: E402
from model_fixture import process_record  # noqa: E402


def test(lab):
    scope = Scope(lab)
    scope.setup()
    scope.case("guideGUI")
    lab.url = f"http://127.0.0.1:{lab.port}"
    entry = lab.home/"launch"/lab.api("launch", {})["entry"]
    assert entry.parent.resolve() == lab.home/"launch" and entry.is_file()
    lab.info = {"entry":str(entry)}
    result = dict(method="预先用作者接口配置合成模型与图。新建无头 Chromium 经测试端口打开并操作真实工作台。",
                  browserExited=False, realModels=0, beforeApproval=None, afterApproval=None)
    def save():
        lab.save("browser.json", result)

    def guard_snap(p, name):
        visible = p.locator("body").inner_text()
        assert lab.secret not in visible and lab.key not in visible
        # Keep authoring controls visible, but do not ship text / full prompts in screenshots.
        p.wait_for_timeout(250)
        p.screenshot(path=str(lab.out/(name+".png")), animations="disabled",
                     mask=[p.locator("#modal pre:visible, textarea:visible, .action-log pre:visible")],
                     mask_color="#313944")

    def permit_info(p):
        modal = p.locator("dialog[open]")
        modal.locator(".out-request").wait_for()
        modal_text = modal.inner_text()
        assert all(v not in modal_text for v in [lab.secret, lab.key, "HIDDEN-OBS", "PRIVATE-COSTUME"])
        assert all(v in modal_text for v in ["本人确认并外发", "最多 1 次外发", "D · 引导图", "gemini-3.1-flash-image"])
        img = modal.locator('img[alt="将要发送的无字引导图"]')
        img.evaluate("i=>i.decode()")
        src = img.get_attribute("src")
        assert src.startswith("data:image/png;base64,")
        raw = base64.b64decode(src.split(",", 1)[1], validate=True)
        sha = hashlib.sha256(raw).hexdigest()
        assert sha == result["guide"] and sha in modal_text and str(len(raw)) in modal_text
        assert img.evaluate("i=>[i.naturalWidth,i.naturalHeight]") == [1200,800]
        assert f"127.0.0.1:{lab.port+1}/" in modal_text
        info = dict(hasVariableNote=any(k in modal_text for k in ("不确定", "可能变化", "不保证", "可能不同", "可变", "不固定")),
                    hasCostNote=any(k in modal_text for k in ("费用", "金额", "计费")),
                    hasGuidePreview=modal.locator("img:visible").count()>0,
                    showsRequest="镜头约束" in modal_text, showsD=True, showsBudget=True, showsModel=True,
                    showsLocalEcho="127.0.0.1" in modal_text, showsActualSize="1200" in modal_text and "800" in modal_text)
        assert all(info.values()), info
        prompt = modal.locator(".out-request pre").last.text_content()
        assert "镜头约束" in prompt
        return dict(info, decodedPreviewHash=sha, previewBytes=len(raw), displayedHashMatches=True,
                    shownPromptHash=hashlib.sha256(prompt.encode("utf-8")).hexdigest())

    def set_scope(p, allow):
        f = p.locator("#sc-fields summary", has_text="材料使用范围")
        if not p.locator("#sc-fields [data-sc=scope]").is_visible():
            f.click()
        click(p, "scope")
        if allow:
            checkbox = p.locator("dialog[open] input[type=checkbox]")
            checkbox.wait_for()
            assert not checkbox.is_checked()
            submit(p)
            assert p.locator("dialog[open]").count() == 1 and not lab.rows()
            checkbox.check()
            guard_snap(p, "01-review")
            submit(p)
            p.locator("dialog[open]").wait_for(state="hidden")
        assert not p.locator("[data-sc=save]").is_disabled()
        click(p, "save")
        p.locator("#sc-saved", has_text="已保存").wait_for()
        p.locator("#sc-saved", has_text="须确认外发" if allow else "仅本机").wait_for()
        guide(p)

    opened = None
    try:
        with browser(lab, lab.temp/"profile", result, lab.out, 1366, 768) as p:
            p.set_default_timeout(12000)
            cdp = p.context.browser.new_browser_cdp_session()
            processes = cdp.send("SystemInfo.getProcessInfo")["processInfo"]
            cdp.detach()
            pid = next(r["id"] for r in processes if r["type"] == "browser")
            opened = process_record(pid)
            assert opened["alive"]
            result["browserProcess"] = opened
            save()
            p.locator("[data-tab=scenes]").click()
            click(p, "open", "ledger")
            guide(p)
            p.locator("#sc-flow").select_option("wireD")
            p.locator("#sc-variant").select_option("D")
            guide(p)
            assert p.locator("#sc-flow").input_value() == "wireD"
            assert p.locator("#sc-variant").input_value() == "D"
            assert "仅本机" in p.locator("#sc-saved").inner_text()
            set_scope(p, True)
            doc = lab.api("scene/get", {"id":"ledger"})
            assert doc["doc"]["distribution"] == "reviewed" and not lab.rows()
            reference = lab.api("scene/compile", dict(doc=doc["doc"], image="guide", shot="reach", variant="D"))
            result.update(scopeRevision=doc["rev"], scene=doc["digest"], guide=reference["image"]["sha256"])
            lab.event("gui_scope_accepted", revision=doc["rev"], receipts=0)
            click(p, "estimate")
            result["disclosure"] = permit_info(p)
            guard_snap(p, "02-estimate")
            p.locator("dialog[open] .out-request").evaluate("el=>el.scrollIntoView({block:'end'})")
            guard_snap(p, "03-recipient")
            close(p)
            assert not lab.rows() and not lab.api("scene/runs", {"id":"ledger"})["runs"]
            result["cancelledWithoutSend"] = True
            save()
            click(p, "run")
            assert permit_info(p) == result["disclosure"]
            result["beforeApproval"] = len(lab.rows())
            assert not result["beforeApproval"]
            submit(p)
            p.locator("dialog[open]").wait_for(state="hidden")
            p.locator("#runRows .selected").wait_for(timeout=40000)
            runid = p.locator("#runRows .selected").get_attribute("data-job")
            run = lab.wait(runid, "delivered")
            assert run["sceneBinding"]["snapshot"]["digest"] == doc["digest"]
            assert lab.secret.encode() not in packed(run)
            rows = lab.rows()
            assert len(rows) == 1 and len(rows[0]["images"]) == 1
            got = rows[0]
            assert got["kind"] == "edit" and got["authOk"] and got["hasRequest"]
            assert got["images"][0]["sha256"] == result["guide"]
            lab.save("receipt.json", got)
            assert got["promptHash"] == result["disclosure"]["shownPromptHash"]
            result.update(afterApproval=len(rows), state=run["state"], run=runid,
                          output=run["sha256"], matchesGuide=True, matchesPrompt=True, graph=run["hash"])
            p.locator("#detail .action-log").first.wait_for()
            guard_snap(p, "04-history")
            lab.event("gui_confirmed", run=runid, receipts=1)
            p.locator("[data-tab=scenes]").click()
            guide(p)
            set_scope(p, False)
            doc = lab.api("scene/get", {"id":"ledger"})
            assert doc["doc"]["distribution"] == "local_only" and len(lab.rows()) == 1
            result.update(withdrawRevision=doc["rev"], totalReceipts=1)
            guard_snap(p, "05-withdrawn")
            lab.event("gui_scope_withdrawn", revision=doc["rev"], receipts=1)
            assert not result["sessions"][-1]["http"]
            save()
    finally:
        if opened:
            row = process_record(pid)
            result["browserExited"] = not row or not row["alive"] or row["ticks"] != opened["ticks"]
        save()
    assert result["browserExited"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--temp", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.set_defaults(mode="gui")
    with Lab(parser.parse_args()) as client:
        test(client)
