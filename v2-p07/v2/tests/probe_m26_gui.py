"""Run with host Python + Playwright. Private runtime, temporary workspace, headless Chrome only."""

# P07 keeps this historical source for comparison only.
if __name__ == "__main__":
    raise SystemExit("此历史界面测试使用旧版启动约定。P07 已停用此入口，请按 TESTING.md 在新测试目录复核。")

from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def fixture():
    sys.path.insert(0, str(ROOT))
    from atelier2 import capabilities, common, identity, server, studio, transport
    from io import BytesIO
    from PIL import Image
    with tempfile.TemporaryDirectory(dir=ROOT.parent / ".local", prefix="gui-review-") as tmp:
        home = Path(tmp)
        os.environ["ATELIER_V2_HOME"] = str(home)
        common.mark_edition(home)
        auth = identity.Identity(home)
        # Replace the network boundary in this private test process, including
        # the "confirm" path. Neither request may reach a real provider.
        calls = []
        def synthetic(req, key, *, before_send, final_gate, **kwargs):
            before_send()
            with final_gate():
                calls.append(req["kind"])
            if req["kind"] == "text":
                return {"text": "synthetic scene"}
            picture = Image.new("RGB", (128, 128), "tan")
            buf = BytesIO()
            picture.save(buf, "PNG")
            return {"image": picture, "format": "PNG", "raw": buf.getvalue()}
        transport.submit = synthetic
        with server.Server(("127.0.0.1", 0), server.Handler) as srv:
            srv.auth = auth
            app = srv.app = studio.Studio(home, auth.stamp)
            try:
                flow = app.db.new(dict(name="Second scene", template="scene-local"))
                conn = app.providers.change(dict(kind="connection", name="GUI test", protocol=capabilities.GOOGLE,
                    base="https://model.invalid/v1beta", key="synthetic-m26-connection-key", enabled=True))
                models = app.providers.sync_models(dict(connection=conn["id"],
                    models=[{"modelId": "gemini-3.5-flash"}, {"modelId": "nano-banana-3"}]))["models"]
                remote = app.db.new(dict(name="Estimate only", template="scene-edit"))
                for n in remote["graph"]["nodes"]:
                    if n["id"] in ("rewrite", "paint"):
                        cap = "image" if n["id"] == "paint" else "text"
                        n["data"]["model"] = next(m["id"] for m in models if m["capability"] == cap)
                    if n["id"] == "paint":
                        n["data"]["requireRefs"] = False
                app.db.save(dict(flow=remote["id"], rev=remote["rev"], graph=remote["graph"], name=remote["name"]))
                srv.descriptor_file = home / "instance.json"
                srv.discovery = b"{}"
                import threading
                thread = threading.Thread(target=srv.serve_forever, daemon=True)
                thread.start()
                try:
                    launch = home / "launch" / auth.launch(srv.origin)
                    print(json.dumps([launch.as_uri(), srv.origin, flow["id"], remote["id"]]), flush=True)
                    sys.stdin.readline()
                finally:
                    srv.shutdown()
                    thread.join()
            finally:
                app.close()
                assert calls == ["text", "image"], calls


def browser(entry, origin, second, remote):
    from playwright.sync_api import sync_playwright, expect
    with sync_playwright() as driver:
        chrome = Path(os.environ["ProgramFiles"]) / "Google/Chrome/Application/chrome.exe"
        session = driver.chromium.launch(executable_path=str(chrome), headless=True,
                                         args=["--disable-background-networking", "--no-proxy-server"])
        try:
            tab = session.new_page(viewport={"width": 1500, "height": 1000})
            tab.set_default_timeout(8000)
            tab.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin + "/")
                      or route.request.url == entry else route.abort())
            errors = []
            tab.on("pageerror", lambda error: errors.append(str(error)))
            tab.goto(entry)
            def switch(key):
                tab.locator("#flowsBtn").click()
                tab.locator(f'[data-act="switch"][data-id="{key}"]').click()
                expect(tab.locator("#contextBtn")).to_contain_text("场景")

            switch("scene_local")
            tab.locator("#contextBtn").click()
            tab.locator('[data-sample="empty"]').click()
            scene = json.loads(tab.locator("#sceneJsonInput").input_value())
            tab.locator("#modalForm button[type=submit]").click()
            expect(tab.locator("#modal")).to_be_hidden()
            expect(tab.locator("#contextBtn")).to_contain_text("已载入")
            with tab.expect_request(origin + "/api/preview") as sent:
                tab.locator("#try").click()
            assert sent.value.post_data_json["sceneBody"] == scene
            expect(tab.locator("#try")).to_be_enabled(timeout=20000)
            switch(second)
            expect(tab.locator("#contextBtn")).to_have_text("编辑场景")
            switch("scene_local")
            expect(tab.locator("#contextBtn")).to_contain_text("已载入")
            tab.locator("#contextBtn").click()
            assert json.loads(tab.locator("#sceneJsonInput").input_value()) == scene
            tab.locator('#modal [data-act="dismiss"]').click()
            tab.locator("#blindLab").click()
            tab.locator("#blindCreateBtn").click()
            expect(tab.locator(".blind-img[src]")).to_have_count(2)
            expect(tab.locator('input[name="blindRunPick"]')).to_have_count(0)
            for seat in ("seat_a", "seat_b"):
                if seat == "seat_b":
                    tab.locator('[data-blind-seat="seat_b"]').click()
                expect(tab.locator("#blindVoteBtn")).to_contain_text(seat)
                for score in tab.locator("[data-score-alias]").all():
                    score.fill("70")
                for reason in tab.locator("[data-reason]").all():
                    reason.fill("synthetic")
                tab.locator("#blindDecision").select_option("reject_all")
                tab.locator("#blindVoteBtn").click()
                expect(tab.locator("#blindVoteBtn")).to_have_count(0)
                expect(tab.locator('[data-act="blind-unblind"]')).to_have_count(int(seat == "seat_b"))
            tab.locator('[data-act="blind-unblind"]').click()
            expect(tab.locator("#modal pre")).to_contain_text('"allRejected": true')
            tab.locator('#modal [data-act="dismiss"]').click()
            switch(remote)
            tab.locator("#contextBtn").click()
            tab.locator('[data-sample="empty"]').click()
            tab.locator("#modalForm button[type=submit]").click()
            expect(tab.locator("#contextBtn")).to_contain_text("已载入")
            tab.locator("#publish").click()
            expect(tab.locator("#modal")).to_contain_text("请先完成当前修订")
            expect(tab.locator("#modalForm button[type=submit]")).to_have_count(0)
            tab.locator('#modal [data-act="dismiss"]').click()
            for action in ["plan", "try"]:
                with tab.expect_request(origin + "/api/estimate") as sent:
                    tab.locator(f'[data-act="{action}"]:visible').first.click()
                assert sent.value.post_data_json["sceneBody"] == scene
                expect(tab.locator("#modal .out-request")).to_have_count(2)
                if action == "plan":
                    tab.locator('#modal [data-act="dismiss"]').click()
            with tab.expect_request(origin + "/api/preview") as trial:
                tab.locator("#modalForm button[type=submit]").click()
            assert trial.value.post_data_json["sceneBody"] == scene
            expect(tab.locator("#modal")).to_be_hidden()
            expect(tab.locator("#try")).to_be_enabled(timeout=20000)
            tab.locator("#publish").click()
            expect(tab.locator('[name="grantCap"]')).to_have_value("2")
            expect(tab.locator('[name="grantParallel"]')).to_have_value("1")
            expect(tab.locator('[name="grantHours"]')).to_have_value("1")
            tab.locator('[name="grantCap"]').fill("4")
            with tab.expect_response(origin + "/api/publish") as published:
                tab.locator("#modalForm button[type=submit]").click()
            assert published.value.request.post_data_json["grant"] == dict(
                cap=4, parallel=1, hours=1, acceptCost="count", acceptOutput="variable")
            assert published.value.ok, published.value.status
            expect(tab.locator("#modal")).to_be_hidden()
            assert not errors, errors
            print("PASS scene input, flow isolation, history restore, anonymous images, two ballots, reveal, synthetic trial and publish grant")
        finally:
            session.close()


if __name__ == "__main__":
    if sys.argv[1:] == ["--fixture"]:
        fixture()
    else:
        py = ROOT.parent / ".local/atelier-v2/runtime/python/python.exe"
        with subprocess.Popen([str(py), "-I", "-B", "-X", "utf8", __file__, "--fixture"],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8") as child:
            try:
                browser(*json.loads(child.stdout.readline()))
            finally:
                child.stdin.close()
        assert child.returncode == 0
