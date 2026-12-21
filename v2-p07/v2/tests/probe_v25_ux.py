"""Playwright E2E, forbidden-copy audit, and visual screenshot verification for Atelier v2.5.

Runs strictly against an isolated temporary workspace and loopback HTTPS lab peer (0 external traffic).
"""
from __future__ import annotations

# P07 keeps this historical source for comparison only.
if __name__ == "__main__":
    raise SystemExit("此历史界面测试使用旧版启动约定。P07 已停用此入口，请按 TESTING.md 在新测试目录复核。")


import argparse
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright, expect

V2_DIR = Path(__file__).resolve().parents[1]
RUNTIME_PY = V2_DIR.parent / ".local" / "atelier-v2" / "runtime" / "python" / "python.exe"
CHROME = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe"

sys.path.insert(0, str(V2_DIR / "tests"))
import gemini_lab  # noqa: E402

FORBIDDEN_COPY = [
    "7897",
    "不会开放公共入口",
    "请核对原单与用量",
    "应用参数",
    "保存时不会探活",
    "可保留自动值",
    "不提供明文读回",
    "实际出图数和金额未知",
    "不会自动补充额度",
    "请先勾选",
]


def make_test_png(path: Path):
    img = Image.new("RGB", (256, 256), "#1f2b3e")
    d = ImageDraw.Draw(img)
    d.ellipse((44, 44, 212, 212), fill="#f4b35a", outline="#eef1f8", width=4)
    d.rectangle((80, 148, 176, 224), fill="#58c7f3")
    img.save(path, format="PNG")


def audit_copy(page, stage: str):
    # Exclude dynamic live-detected OS system proxy port (e.g., user's active Clash port)
    body = page.evaluate("""() => {
        const clone = document.body.cloneNode(true);
        clone.querySelectorAll('.proxy-banner, select[name="proxyMode"]').forEach(el => el.remove());
        return clone.innerText.replace(/系统代理\\s+127\\.0\\.0\\.1:\\d+/g, '系统代理 <LIVE>');
    }""")
    hits = [phrase for phrase in FORBIDDEN_COPY if phrase in body]
    assert not hits, f"[{stage}] Forbidden AI-boilerplate copy found: {hits}"


def run_atelier_cmd(env: dict, *args: str) -> dict:
    proc = subprocess.run(
        [str(RUNTIME_PY), "-I", "-B", "-X", "utf8", str(V2_DIR / "atelier.py"), *args],
        cwd=V2_DIR,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"atelier.py {args} failed ({proc.returncode}): {proc.stdout}\n{proc.stderr}")
    return json.loads(proc.stdout)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, help="Output directory for screenshots & JSON report")
    parser.add_argument("--port", type=int, default=19055)
    args = parser.parse_args()

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_root = Path(tempfile.mkdtemp(prefix="atelier-v25-ux-"))
    home_dir = tmp_root / "home"
    lab_tmp = tmp_root / "lab-tmp"
    lab_out = tmp_root / "lab-out"
    ref_png = tmp_root / "character-ref.png"
    make_test_png(ref_png)

    env = dict(os.environ)
    env["ATELIER_V2_HOME"] = str(home_dir)
    env["ATELIER_V2_PORT"] = str(args.port)
    # Clear proxy env vars for loopback test process
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env.pop(k, None)

    page_errors = []
    console_errors = []
    checks = {}

    try:
        with gemini_lab.Lab(lab_tmp, lab_out) as lab:
            env["ATELIER_TEST_CA"] = str(lab.ca)
            started = run_atelier_cmd(env, "start", "--no-browser", "--json")
            assert started["ok"], started
            entry_path = Path(started["entry"])
            entry_url = entry_path.as_uri()
            server_url = started["url"]

            try:
                with sync_playwright() as p:
                    launch_opts = {"headless": True}
                    if CHROME.is_file():
                        launch_opts["executable_path"] = str(CHROME)
                    browser = p.chromium.launch(**launch_opts)
                    context = browser.new_context(viewport={"width": 1440, "height": 900})
                    page = context.new_page()
                    page.on("pageerror", lambda err: page_errors.append(str(err)))
                    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

                    page.goto(entry_url, wait_until="domcontentloaded")
                    page.wait_for_selector("#studio:not([hidden])", timeout=20000)
                    page.wait_for_selector("#nodes .node", timeout=15000)
                    page.wait_for_timeout(350)
                    audit_copy(page, "initial-canvas")

                    # ---- Flow 1: Provider Hub + Dual-Protocol Model Discovery + Direct Inline Run ----
                    page.click("#models")
                    page.wait_for_selector("#modal[open]")
                    audit_copy(page, "provider-hub-empty")

                    # 1a. Google Gemini Native live discovery
                    page.locator("#modal button[data-act='model-new-conn']").first.click()
                    page.wait_for_selector("#probeModelsBtn")
                    page.fill('#modalForm input[name="name"]', "Google Gemini 测试")
                    page.fill('#modalForm input[name="base"]', lab.base)
                    page.fill('#modalForm input[name="vaultKey"]', lab.key)
                    page.click("#probeModelsBtn")
                    page.wait_for_selector('.model-pick-row input[value="gemini-3.1-flash-image"]', timeout=15000)
                    # Check discovered Gemini models
                    for mid in ("gemini-3.1-flash-image", "gemini-2.5-flash-image"):
                        cb = page.locator(f'.model-pick-row input[value="{mid}"]')
                        if not cb.is_checked():
                            cb.check()
                    page.screenshot(path=str(out_dir / "02-provider-discovery.png"))
                    audit_copy(page, "provider-discovery-gemini")
                    page.click('#modalForm button[type="submit"]')
                    page.wait_for_selector(".model-chip", timeout=10000)

                    # Also add Gemini text model via manual add button
                    page.locator('button[data-act="model-add-manual"]').first.click()
                    page.wait_for_selector('#modalForm input[name="modelId"]')
                    page.fill('#modalForm input[name="modelId"]', "gemini-3.5-flash")
                    page.select_option('#modalForm select[name="capability"]', "text")
                    page.click('#modalForm button[type="submit"]')
                    page.wait_for_selector('.model-chip:has-text("gemini-3.5-flash")', timeout=10000)

                    # 1b. OpenAI Compatible live discovery
                    page.locator("#modal button[data-act='model-new-conn']").first.click()
                    page.wait_for_selector("#probeModelsBtn")
                    page.select_option('#modalForm select[name="protocol"]', "openai-v1-inline/1")
                    page.fill('#modalForm input[name="name"]', "OpenAI 兼容测试")
                    page.fill('#modalForm input[name="base"]', lab.openai_base)
                    page.fill('#modalForm input[name="vaultKey"]', lab.key)
                    page.click("#probeModelsBtn")
                    page.wait_for_selector('.model-pick-row input[value="gpt-image-1.5"]', timeout=15000)
                    page.locator('.model-pick-row input[value="gpt-image-1.5"]').check()
                    page.click('#modalForm button[type="submit"]')
                    page.wait_for_timeout(300)
                    page.screenshot(path=str(out_dir / "03-provider-hub.png"))
                    audit_copy(page, "provider-hub-filled")
                    checks["dual_protocol_discovery"] = True

                    # Upload a reference image in Library tab while here
                    page.click('.cfg-tab[data-kind="library"]')
                    page.wait_for_selector('button[data-act="material-add"]')
                    page.click('button[data-act="material-add"]')
                    page.fill('#modalForm input[name="label"]', "晴汐设定图")
                    page.set_input_files('#modalForm input[name="image"]', str(ref_png))
                    page.click('#modalForm button[type="submit"]')
                    page.wait_for_selector(".material-ref img", timeout=10000)
                    audit_copy(page, "provider-library")

                    # Check Safety Valve tab copy & save
                    page.click('.cfg-tab[data-kind="valve"]')
                    page.wait_for_selector("#prefsForm")
                    audit_copy(page, "provider-valve")
                    page.fill('#prefsForm input[name="dailyLimit"]', "60")
                    page.click("#savePrefsBtn")
                    page.wait_for_timeout(300)
                    page.click('#modal button[data-act="dismiss"]')
                    page.wait_for_selector("#modal", state="hidden")

                    # Create "文生图工作流" (model template)
                    page.click("#flowsBtn")
                    page.wait_for_selector('#popover button[data-act="new"]')
                    page.click('#popover button[data-act="new"]')
                    page.fill('#modalForm input[name="name"]', "Nano Banana 直出")
                    page.click('#modalForm button[type="submit"]')
                    page.wait_for_selector('.node.Generate select[data-node-field="model"]', timeout=10000)

                    # Inline pick model + 3:4 + 1K directly on canvas Generate card
                    gen_sel = page.locator('.node.Generate select[data-node-field="model"]')
                    opt_val = gen_sel.locator("option", has_text="gemini-3.1-flash-image").get_attribute("value")
                    gen_sel.select_option(opt_val)
                    page.wait_for_selector('.node.Generate select[data-node-field="aspect_ratio"]')
                    page.locator('.node.Generate select[data-node-field="aspect_ratio"]').select_option("3:4")
                    page.locator('.node.Generate select[data-node-field="image_size"]').select_option("1K")

                    # Type prompt directly inside canvas Request node card
                    req_ta = page.locator(".node.Request textarea[data-inline-request]")
                    req_ta.fill("清晨图书馆窗边，玻璃杯旁放着一只橘子与蓝色书签")
                    expect(page.locator("#savePill")).to_contain_text("已自动保存", timeout=6000)

                    # Click Run directly (smart mode = 1 click, zero modal gate!)
                    before_imgs = sum(1 for r in lab.rows() if r.get("action") == "generations")
                    page.click("#try")
                    page.wait_for_selector('.node.Output .thumbnail img[src^="blob:"]', timeout=25000)
                    after_imgs = sum(1 for r in lab.rows() if r.get("action") == "generations")
                    assert after_imgs - before_imgs == 1, f"Expected 1 image request, got {after_imgs - before_imgs}"
                    page.wait_for_timeout(300)
                    page.screenshot(path=str(out_dir / "01-canvas-generated.png"))
                    audit_copy(page, "canvas-after-run")
                    checks["flow1_direct_run"] = True

                    # ---- Flow 2: Insert Materials inline via wire bubble + unified edit mode ----
                    wire = page.locator('#lines g.wire path.hit').first
                    wire.click(force=True)
                    page.wait_for_selector('#wireBubble button[data-act="insert"]', timeout=5000)
                    page.click('#wireBubble button[data-act="insert"]')
                    page.wait_for_selector('#modal[open]')
                    page.locator('#modalForm input[name="kind"][value="Materials"]').check(force=True)
                    page.click('#modalForm button[type="submit"]')
                    page.wait_for_selector("#pickArt", timeout=8000)
                    # Auto-add reference image with 1 select change
                    mat_opt = page.locator("#pickArt option").nth(1).get_attribute("value")
                    page.select_option("#pickArt", mat_opt)
                    page.wait_for_selector('.node.Materials .mat-grid img[src^="blob:"]', timeout=10000)
                    expect(page.locator("#savePill")).to_contain_text("已自动保存", timeout=6000)
                    # Close inspector and run edit with same model!
                    page.click('#inspector button[data-act="clear"]')
                    before_edits = sum(1 for r in lab.rows() if r.get("action") == "edits")
                    page.click("#try")
                    page.wait_for_timeout(600)
                    page.wait_for_selector('.node.Output .thumbnail img[src^="blob:"]', timeout=25000)
                    after_edits = sum(1 for r in lab.rows() if r.get("action") == "edits")
                    assert after_edits - before_edits == 1, f"Expected 1 edit request, got {after_edits - before_edits}"
                    checks["flow2_unified_edit_and_mat_thumb"] = True

                    # ---- Flow 3: Upstream LLM -> Generate ratio sync + Pin (0 LLM calls on rerun) ----
                    lab.set("ratio_landscape")
                    page.click("#flowsBtn")
                    page.click('#popover button[data-act="new"]')
                    page.fill('#modalForm input[name="name"]', "智能构图与固定测试")
                    page.locator('#modalForm input[name="template"][value="layout"]').check(force=True)
                    page.click('#modalForm button[type="submit"]')
                    page.wait_for_selector('.node.LLM select[data-node-field="model"]', timeout=10000)

                    llm_sel = page.locator('.node.LLM select[data-node-field="model"]')
                    llm_opt = llm_sel.locator("option", has_text="gemini-3.5-flash").get_attribute("value")
                    llm_sel.select_option(llm_opt)
                    gen_sel2 = page.locator('.node.Generate select[data-node-field="model"]')
                    gen_opt2 = gen_sel2.locator("option", has_text="gemini-3.1-flash-image").get_attribute("value")
                    gen_sel2.select_option(gen_opt2)
                    # Verify permanent port-tag labels exist on multi-port LLM node
                    port_tags = page.locator(".node.LLM .port-tag").all_inner_texts()
                    assert len(port_tags) >= 2, f"Expected permanent port tags on LLM node, got {port_tags}"
                    expect(page.locator("#savePill")).to_contain_text("已自动保存", timeout=6000)

                    # Step run to LLM node via ▶ quick button on card header
                    page.click('.node.LLM button[data-act="model-step"]')
                    page.wait_for_selector('.node.LLM button[data-act="node-pin"]', timeout=25000)

                    # Pin LLM output with 1 click on 📌
                    page.click('.node.LLM button[data-act="node-pin"]')
                    page.wait_for_selector(".node.LLM.pinned", timeout=6000)
                    expect(page.locator("#savePill")).to_contain_text("已自动保存", timeout=6000)

                    # Re-run full chain: LLM chat delta MUST be 0, image delta MUST be 1!
                    chat_before = sum(1 for r in lab.rows() if r.get("action") == "chat")
                    img_before = sum(1 for r in lab.rows() if r.get("action") == "generations")
                    page.click("#try")
                    page.wait_for_selector('.node.Output .thumbnail img[src^="blob:"]', timeout=25000)
                    chat_after = sum(1 for r in lab.rows() if r.get("action") == "chat")
                    img_after = sum(1 for r in lab.rows() if r.get("action") == "generations")
                    assert chat_after - chat_before == 0, f"Pinned LLM called upstream {chat_after - chat_before} times!"
                    assert img_after - img_before == 1, f"Expected 1 image call after pin, got {img_after - img_before}"
                    page.wait_for_timeout(300)
                    page.screenshot(path=str(out_dir / "04-llm-pinned-flow.png"))
                    checks["flow3_pinned_llm_zero_calls"] = True

                    # ---- Flow 4: Drag node -> NOT stale + One-Click Publish + History & Versions ----
                    out_card = page.locator(".node.Output")
                    box = out_card.bounding_box()
                    assert box is not None
                    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 20)
                    page.mouse.down()
                    page.mouse.move(box["x"] + box["width"] / 2 + 55, box["y"] + 45, steps=8)
                    page.mouse.up()
                    expect(page.locator("#savePill")).to_contain_text("已自动保存", timeout=6000)
                    assert "stale" not in (out_card.get_attribute("class") or ""), "Dragging node marked artwork stale!"
                    checks["flow4_layout_decoupled_not_stale"] = True

                    # One-click publish
                    page.click("#publish")
                    page.wait_for_selector("#modal[open]")
                    audit_copy(page, "publish-modal")
                    page.click('#modalForm button[type="submit"]')
                    expect(page.locator("#active")).to_contain_text("V2", timeout=10000)
                    checks["flow4_one_click_publish"] = True

                    # Unpin LLM cleanly to verify restore
                    page.click('.node.LLM button[data-act="node-unpin"]')
                    page.wait_for_timeout(200)
                    assert "pinned" not in (page.locator(".node.LLM").get_attribute("class") or "")

                    # ---- Flow 5: Gallery History, Versions, and 1160x800 Responsive Audit ----
                    page.click('#tabs button[data-tab="history"]')
                    page.wait_for_selector('.history-art img[src^="blob:"]', timeout=15000)
                    page.wait_for_selector('.run-thumb img[src^="blob:"]', timeout=10000)
                    audit_copy(page, "history-gallery")
                    page.screenshot(path=str(out_dir / "05-history-gallery.png"))

                    page.click('#tabs button[data-tab="versions"]')
                    page.wait_for_selector(".live-card", timeout=10000)
                    audit_copy(page, "versions-page")
                    page.screenshot(path=str(out_dir / "06-versions.png"))

                    # Responsive 1160x800 check
                    page.set_viewport_size({"width": 1160, "height": 800})
                    page.click('#tabs button[data-tab="canvas"]')
                    page.wait_for_timeout(300)
                    overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
                    assert not overflow, "Horizontal overflow detected at 1160x800!"
                    checks["flow5_history_versions_responsive"] = True

                    browser.close()

                # Verify public CLI render against V2 (using isolated lab peer)
                render_out = tmp_root / "public-v2.png"
                rproc = subprocess.run(
                    [str(RUNTIME_PY), "-I", "-B", "-X", "utf8", str(V2_DIR / "render.py"),
                     "公共接口验收测试", "--out", str(render_out), "--json"],
                    cwd=V2_DIR,
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=60,
                )
                assert rproc.returncode == 0, f"render.py failed: {rproc.stdout}\n{rproc.stderr}"
                assert render_out.is_file() and render_out.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
                checks["public_v1_renders_cli_compat"] = True

            finally:
                try:
                    run_atelier_cmd(env, "stop", "--json")
                except Exception:
                    pass

        assert not page_errors, f"Page errors: {page_errors}"
        assert not console_errors, f"Console errors: {console_errors}"

        report = {
            "ok": True,
            "checks": checks,
            "page_errors": page_errors,
            "console_errors": console_errors,
            "screenshots": sorted(p.name for p in out_dir.glob("*.png")),
        }
        (out_dir / "results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


if __name__ == "__main__":
    main()
