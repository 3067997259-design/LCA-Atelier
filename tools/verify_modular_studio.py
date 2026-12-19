"""Comprehensive end-to-end offline proof for Atelier Modular Zero-Source-Edit Architecture.

Proves all 5 user-approved architectural pillars with 0 real paid supplier calls:
1. Clean 22-asset multi-slot pack + adaptive angle/expression retrieval + stage-specific `RefsSelect`
   + `PromptFormat` + `inlineRoleLabels` + `defaultOutingVariant` (fixing Round 2 Taozi cardigan bleed).
2. Standing `world_permission` + dynamic `scopeMode: "world_adopted"` live wardrobe growth under an
   already-published release `V2` (Qingxi December `winter` coat + Taozi 3rd `shop_autumn` dress
   served immediately with 0 permission clicks, 0 workflow edits, 0 re-publish, 0 source edits;
   `candidate` drafts strictly blocked; explicit revocation overrides standing consent).
3. `BoundedRepair`: immediate `released` quota return when Attempt 1 passes; 1-shot critique-driven
   repair + rejudge when Attempt 1 fails; honest `rejected` hard stop if rejudge still fails.
4. `CustomModule` (`POST /api/module/encapsulate` + `atelier.local.Module`): declarative sub-graph
   encapsulation and reuse without touching `media.code_lock()` or invalidating `V2`.
5. `ImageMask` + `ImageComposite` strict 0-pixel RGBA/RGB drift outside mask, `Generate` 📌 image
   pinning (0 external calls on pinned Stage 1), and `localEndpoint` (`http://127.0.0.1:<port>/v1`
   keyless direct local inference server).
"""
from __future__ import annotations

import base64
from contextlib import closing
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

ATELIER_ROOT = Path(__file__).resolve().parents[1]
INSTALL = ATELIER_ROOT / "v2-m31"
PRODUCT = INSTALL / "v2"
PACK_DIR = ATELIER_ROOT / "runs/round3-dynamic-pack"
FIXTURE_PATH = ATELIER_ROOT / "docs/atelier-v2-lca-contract/fixtures.json"
PEER_SCRIPT = ATELIER_ROOT / "runs/20261217T143514Z-atelier-v2-p06-m31a/tests/p06_peer.py"
sys.path.insert(0, str(PRODUCT))

from PIL import Image, ImageChops
from atelier2 import capabilities, common, graph, identity, media, studio


def _host_python() -> str:
    cand = Path(r"C:\Users\86130\AppData\Local\Microsoft\WindowsApps\python.exe")
    return str(cand) if cand.is_file() else sys.executable


def _make_png(size: tuple[int, int], color: tuple[int, int, int], stripe: tuple[int, int, int] | None = None) -> bytes:
    im = Image.new("RGB", size, color)
    px = im.load()
    for x in range(min(48, size[0])):
        for y in range(min(48, size[1])):
            px[x, y] = ((color[0] + x * 3) % 256, (color[1] + y * 5) % 256, color[2])
    if stripe:
        for x in range(size[0] // 4, (size[0] * 3) // 4):
            for y in range(size[1] // 4, (size[1] * 3) // 4):
                px[x, y] = stripe
    buf = BytesIO()
    im.save(buf, "PNG", compress_level=5)
    return buf.getvalue()


def gemini_image_reply(png_bytes: bytes, req_id: str) -> dict:
    return {
        "status": 200,
        "body": {
            "responseId": req_id,
            "candidates": [{
                "finishReason": "STOP",
                "content": {"role": "model", "parts": [
                    {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(png_bytes).decode("ascii")}}
                ]},
            }],
            "usageMetadata": {"totalTokenCount": 512},
        },
    }


def openai_image_reply(png_bytes: bytes) -> dict:
    return {
        "status": 200,
        "body": {
            "created": 1767580000,
            "data": [{"b64_json": base64.b64encode(png_bytes).decode("ascii")}],
        },
    }


def gemini_text_reply(text_out: str, req_id: str) -> dict:
    return {
        "status": 200,
        "body": {
            "responseId": req_id,
            "candidates": [{
                "finishReason": "STOP",
                "content": {"role": "model", "parts": [{"text": text_out}]},
            }],
            "usageMetadata": {"totalTokenCount": 95},
        },
    }


def openai_chat_reply(text_out: str, req_id: str) -> dict:
    return {
        "status": 200,
        "body": {
            "id": req_id,
            "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": text_out}}],
            "usage": {"total_tokens": 110},
        },
    }


class LoopbackHttpsPeer:
    def __init__(self, work: Path):
        self.work = work
        self.key = "lab-" + "77889900" * 4
        self._proc = None
        self.info = None

    def __enter__(self):
        self.work.mkdir(parents=True, exist_ok=True)
        pki = self.work / "pki"
        info_file = self.work / "info.json"
        self._proc = subprocess.Popen(
            [_host_python(), "-B", "-X", "utf8", str(PEER_SCRIPT), "--pki-dir", str(pki), "--info-file", str(info_file)],
            cwd=self.work, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if info_file.is_file():
                try:
                    self.info = json.loads(info_file.read_text("utf-8"))
                    break
                except Exception:
                    pass
            time.sleep(0.1)
        if not self.info:
            raise RuntimeError("Loopback TLS peer failed to start")
        return self

    def __exit__(self, *exc):
        try:
            if self.info:
                self._ctl("POST", "/stop", {})
        except Exception:
            pass
        if self._proc:
            try:
                self._proc.wait(timeout=5)
            except Exception:
                self._proc.kill()

    @property
    def ca(self) -> Path:
        return Path(self.info["caPem"])

    @property
    def google_base(self) -> str:
        return f"https://127.0.0.1:{self.info['peerPort']}/v1beta"

    @property
    def openai_base(self) -> str:
        return f"https://127.0.0.1:{self.info['peerPort']}/v1"

    def _ctl(self, method: str, path: str, body: dict | None = None) -> dict:
        conn = http.client.HTTPConnection("127.0.0.1", self.info["ctrlPort"], timeout=10)
        try:
            raw = json.dumps(body).encode("utf-8") if body is not None else None
            headers = {"Content-Type": "application/json"} if raw else {}
            conn.request(method, path, body=raw, headers=headers)
            resp = conn.getresponse()
            data = resp.read()
            return json.loads(data.decode("utf-8")) if data else {}
        finally:
            conn.close()

    def rows(self) -> list[dict]:
        return self._ctl("GET", "/")["records"]

    def push_scripts(self, items: list[dict]) -> None:
        self._ctl("POST", "/script", {"responses": items})


class LocalHttpInferenceServer:
    """Plain HTTP `http://127.0.0.1:<port>/v1` mock ComfyUI/NovelAI bridge (no TLS, no API key)."""

    def __init__(self, png_bytes: bytes):
        self.png_bytes = png_bytes
        self.requests: list[dict] = []
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_GET(self):
                if self.path.startswith("/v1/models"):
                    payload = json.dumps({
                        "data": [{"id": "local-comfy-illustrious-xl", "outputModalities": ["image"]}]
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return
                self.send_error(404)

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                auth_hdr = self.headers.get("Authorization", "")
                body_obj = json.loads(raw.decode("utf-8")) if self.path.endswith("/generations") else {}
                parent.requests.append({
                    "path": self.path,
                    "hasAuthHeader": bool(auth_hdr),
                    "seed": body_obj.get("seed"),
                    "response_format": body_obj.get("response_format"),
                })
                b64 = base64.b64encode(parent.png_bytes).decode("ascii")
                payload = json.dumps({"data": [{"b64_json": b64}]}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._httpd.shutdown()
        self._httpd.server_close()


def _wait_run(app: studio.Studio, run_id: str, *, public: bool = False, timeout: float = 30.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        st = app.status(run_id, public=public)
        if not st["pending"]:
            return st
        time.sleep(0.05)
    raise TimeoutError(f"Run {run_id} timed out")


def _build_import_payload_from_manifest(manifest_dir: Path) -> dict:
    manifest = json.loads((manifest_dir / "pack-manifest.json").read_text("utf-8"))
    materials = []
    entities = []
    seen_mats = set()
    for ent in manifest["entities"]:
        e_copy = {k: v for k, v in ent.items() if k != "bindings"}
        binds_out = []
        for b in ent.get("bindings", []):
            mid = b["materialId"]
            if mid not in seen_mats:
                seen_mats.add(mid)
                img_bytes = (manifest_dir / b["file"]).read_bytes()
                materials.append({
                    "id": mid,
                    "label": b["label"],
                    "purpose": b["purpose"],
                    "data": base64.b64encode(img_bytes).decode("ascii"),
                })
            binds_out.append({
                "id": b["id"],
                "material_id": mid,
                "purpose": b["purpose"],
                "variant": b["variant"],
                "roleLabel": b["roleLabel"],
                "status": b["status"],
                "priority": b["priority"],
                "conditions": b["conditions"],
            })
        e_copy["bindings"] = binds_out
        entities.append(e_copy)
    return {"world_id": manifest["worldId"], "materials": materials, "entities": entities}


def main() -> None:
    fixtures = json.loads(FIXTURE_PATH.read_text("utf-8"))
    aisle_body = {k: v for k, v in fixtures["orders"]["aisle"].items() if k != "target"}
    duo_body = {k: v for k, v in fixtures["orders"]["duo"].items() if k != "target"}

    draft_png = _make_png((1536, 1024), (72, 92, 128))
    refined_png = _make_png((2496, 1664), (186, 148, 126))
    repaired_png = _make_png((2496, 1664), (140, 178, 152))
    local_png = _make_png((1024, 1024), (60, 60, 80), stripe=(240, 210, 150))

    with tempfile.TemporaryDirectory(prefix="r3-modular-", dir=INSTALL / ".local", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        with LoopbackHttpsPeer(root / "peer") as peer, LocalHttpInferenceServer(local_png) as local_srv:
            home = root / "ws"
            home.mkdir(parents=True, exist_ok=True)
            common.mark_edition(home)
            os.environ["ATELIER_V2_HOME"] = str(home)
            os.environ["ATELIER_TEST_CA"] = str(peer.ca)
            os.environ.pop("ATELIER_TEST_SLOW_MS", None)

            with identity.Exclusive(home), closing(studio.Studio(home, identity.Identity(home).stamp)) as app:
                # --------------------------------------------------------------
                # 0. Configure Cloud Providers + Standing World Consent (0 per-image checkboxes!)
                # --------------------------------------------------------------
                g_conn = app.providers.change({
                    "kind": "connection", "name": "Lab Google V3",
                    "protocol": capabilities.GOOGLE, "base": peer.google_base,
                    "key": peer.key, "enabled": True,
                })
                o_conn = app.providers.change({
                    "kind": "connection", "name": "Lab OpenAI V1",
                    "protocol": capabilities.OPENAI, "base": peer.openai_base,
                    "key": peer.key, "enabled": True,
                })
                l_conn = app.providers.change({
                    "kind": "connection", "name": "Local Comfy Bridge",
                    "protocol": capabilities.OPENAI, "base": local_srv.base_url,
                    "localEndpoint": True, "enabled": True,
                })

                for cid in (g_conn["id"], o_conn["id"]):
                    app.providers.change({
                        "kind": "judge_permission", "connection": cid,
                        "enabled": True, "allowCandidates": True, "allowReferences": False,
                    })
                    app.providers.change({
                        "kind": "world_permission", "connection": cid,
                        "scopeType": "world", "scopeTarget": "demo",
                        "allowJudge": True, "enabled": True,
                    })

                g_sync = app.providers.sync_models({
                    "connection": g_conn["id"],
                    "models": [
                        {"modelId": "gemini-3.5-pro", "name": "Gemini 3.5 Pro", "capability": "text"},
                        {"modelId": "gemini-3.1-flash-image", "name": "Nano Banana 3", "capability": "image",
                         "aspect_ratios": ["", "1:1", "3:2", "16:9", "3:4"], "image_sizes": ["", "1K", "2K"], "max_refs": 14},
                    ],
                })["models"]
                o_sync = app.providers.sync_models({
                    "connection": o_conn["id"],
                    "models": [
                        {"modelId": "gpt-5.4-vision", "name": "GPT 5.4 Vision", "capability": "text"},
                        {"modelId": "gpt-image-2.6", "name": "GPT Image 2.6", "capability": "image",
                         "sizes": ["", "auto", "1536x1024"], "qualities": ["", "high"], "max_refs": 10},
                    ],
                })["models"]
                discovered_local = app.providers.discover({"id": l_conn["id"]})
                assert discovered_local["models"][0]["modelId"] == "local-comfy-illustrious-xl"
                l_sync = app.providers.sync_models({
                    "connection": l_conn["id"],
                    "models": [
                        {"modelId": "local-comfy-illustrious-xl", "name": "Local Illustrious XL",
                         "capability": "image", "max_refs": 4, "send_b64_format": True},
                    ],
                })["models"]

                m_director = next(m["id"] for m in g_sync if m["modelId"] == "gemini-3.5-pro")
                m_banana = next(m["id"] for m in g_sync if m["modelId"] == "gemini-3.1-flash-image")
                m_gpt_vis = next(m["id"] for m in o_sync if m["modelId"] == "gpt-5.4-vision")
                m_gpt_img = next(m["id"] for m in o_sync if m["modelId"] == "gpt-image-2.6")
                m_local_img = l_sync[0]["id"]

                # --------------------------------------------------------------
                # 1. Import 22-Asset Clean Multi-Slot Pack & Verify Adaptive Retrieval
                # --------------------------------------------------------------
                pack_payload = _build_import_payload_from_manifest(PACK_DIR)
                imp_res = app.author_post("/api/semantic/import-pack", pack_payload)
                assert imp_res["importedMaterials"] == 22
                assert imp_res["savedBindings"] == 22

                flow = app.db.new({"id": "adaptive_v3", "name": "动态换装分阶锁脸返修", "template": "scene-adaptive-studio"})
                g = flow["graph"]
                by_id = {n["id"]: n for n in g["nodes"]}
                by_id["director"]["data"]["model"] = m_director
                by_id["draft_paint"]["data"].update(model=m_gpt_img, size="1536x1024", quality="high")
                by_id["refine_paint"]["data"].update(model=m_banana, aspect_ratio="3:2", image_size="2K")
                by_id["jury"]["data"].update(model=m_gpt_vis, model2=m_director)
                by_id["repair_gate"]["data"].update(
                    model=m_banana, aspect_ratio="3:2", image_size="2K", rejudgeModel=m_gpt_vis
                )
                flow = app.db.save({"flow": flow["id"], "rev": flow["rev"], "name": flow["name"], "graph": g})

                res_aisle = app.resolve_preview({"body": aisle_body, "flow": flow["id"]})
                aisle_mids = [r["material_id"] for r in res_aisle["selectedRefs"]]
                assert "mat_qingxi_summer_body" in aisle_mids
                assert "mat_qingxi_face_up" in aisle_mids, f"Expected Qingxi upward headshot for tiptoe reach, got {aisle_mids}"
                assert not any("taozi" in mid for mid in aisle_mids), "First-person observer Taozi must NOT appear in refs!"

                res_duo = app.resolve_preview({"body": duo_body, "flow": flow["id"]})
                duo_mids = [r["material_id"] for r in res_duo["selectedRefs"]]
                assert "mat_taozi_outing_front" in duo_mids, f"Taozi should pick outing cape in library duo, got {duo_mids}"
                assert not any("home" in mid for mid in duo_mids), f"Zero yellow home cardigan allowed in duo: {duo_mids}"
                assert "mat_taozi_face_3q" in duo_mids, f"Expected Taozi 3/4 face anchor for side handoff, got {duo_mids}"

                # --------------------------------------------------------------
                # 2. Trial Run (Attempt 1 Passes) -> Immediate Repair Quota Release + Stage Filtering Proof
                # --------------------------------------------------------------
                before_rows = len(peer.rows())
                peer.push_scripts([
                    gemini_text_reply("斜向七分身双人中景：桃子在画面左侧穿深色外出斗篷接书，晴汐在右侧微笑递书。", "dir-t1"),
                    openai_image_reply(draft_png),
                    gemini_image_reply(refined_png, "ref-t1"),
                    openai_chat_reply('{"scores":{"A":89},"reasons":{"A":"双人站姿重心稳固，递书遮挡自然"},"rejectAll":false}', "j1-t1"),
                    gemini_text_reply('{"scores":{"A":93},"reasons":{"A":"桃子外出斗篷与左耳黑发夹还原准确，晴汐五官清晰"},"rejectAll":false}', "j2-t1"),
                ])

                est = app.estimate({"flow": flow["id"], "rev": flow["rev"], "sceneBody": duo_body})
                assert est["count"] == 7, f"Expected 5 base + 2 conditional repair/rejudge = 7 reserved, got {est['count']}"
                trial = app.preview({
                    "flow": flow["id"], "rev": flow["rev"], "sceneBody": duo_body,
                    "approval": est["approval"], "acceptCost": "count", "acceptOutput": "variable",
                })
                trial_done = _wait_run(app, trial["id"])
                assert trial_done["state"] == "delivered", f"Trial failed: {trial_done}"
                assert trial_done["sha256"] == sha256(refined_png).hexdigest()

                trial_actions = {a["node"]: a for a in trial_done["actions"]}
                assert trial_actions["repair_gate:repair"]["state"] == "released"
                assert trial_actions["repair_gate:repair"]["fault"]["code"] == "attempt1_passed"
                assert trial_actions["repair_gate:rejudge"]["state"] == "released"

                wire_trial = peer.rows()[before_rows:]
                assert len(wire_trial) == 5, f"Expected exactly 5 wire calls (0 repair calls!), got {len(wire_trial)}"
                assert len(wire_trial[1]["refSha256s"]) == 3, f"Stage 1 should get only 3 body/place refs, got {len(wire_trial[1]['refSha256s'])}"
                assert len(wire_trial[2]["refSha256s"]) >= 6, f"Stage 2 should get draft + face/expr/body/place, got {len(wire_trial[2]['refSha256s'])}"

                # --------------------------------------------------------------
                # 3. Publish V2 with `scopeMode: "world_adopted"` & Test Live Wardrobe Growth!
                # --------------------------------------------------------------
                scope_approval = {"mode": "world_adopted", "worlds": ["demo"], "branches": ["main"]}
                pub_plan = app.plan({
                    "flow": flow["id"], "rev": flow["rev"],
                    "probeRun": trial_done["id"], "scopeApproval": scope_approval,
                })
                assert pub_plan["canPublish"] is True
                pub_res = app.publish({
                    "flow": flow["id"], "rev": flow["rev"], "probeRun": trial_done["id"],
                    "scopeApproval": scope_approval, "epoch": pub_plan["epoch"], "approval": pub_plan["approval"],
                    "grant": {"cap": 40, "parallel": 2, "hours": 24, "acceptCost": "count", "acceptOutput": "variable"},
                })
                assert pub_res["active"] == "V2"
                target_v2 = app.capabilities()["target"]
                assert target_v2["release"] == "V2"

                # Import December `winter` coat (`adopted`), unapproved `winter_draft` (`candidate`),
                # and Taozi's 3rd `shop_autumn` dress (`adopted`) AFTER V2 IS LIVE!
                winter_coat_png = _make_png((860, 1440), (210, 224, 242))
                winter_cand_png = _make_png((860, 1440), (200, 120, 120))
                shop_dress_png = _make_png((860, 1440), (168, 132, 112))
                growth_res = app.author_post("/api/semantic/import-pack", {
                    "world_id": "demo",
                    "materials": [
                        {"id": "mat_qingxi_winter_coat", "label": "晴汐 十二月羊毛冬大衣全身", "purpose": "body",
                         "data": base64.b64encode(winter_coat_png).decode("ascii")},
                        {"id": "mat_qingxi_winter_cand", "label": "晴汐 未审冬装草稿", "purpose": "body",
                         "data": base64.b64encode(winter_cand_png).decode("ascii")},
                        {"id": "mat_taozi_shop_autumn", "label": "桃子 商店新购秋栗色风衣裙", "purpose": "body",
                         "data": base64.b64encode(shop_dress_png).decode("ascii")},
                    ],
                    "entities": [
                        {
                            "id": "ent_qingxi", "kind": "character", "name": "晴汐",
                            "bindings": [
                                {"id": "bind_qingxi_winter", "material_id": "mat_qingxi_winter_coat",
                                 "purpose": "body", "variant": "winter", "status": "adopted", "priority": 96,
                                 "roleLabel": "十二月保暖长款羊毛大衣与围巾全身", "conditions": {"tags": ["winter", "front"]}},
                                {"id": "bind_qingxi_winter_cand", "material_id": "mat_qingxi_winter_cand",
                                 "purpose": "body", "variant": "winter_draft", "status": "candidate", "priority": 99},
                            ],
                        },
                        {
                            "id": "ent_taozi", "kind": "character", "name": "桃子",
                            "bindings": [
                                {"id": "bind_taozi_shop_autumn", "material_id": "mat_taozi_shop_autumn",
                                 "purpose": "body", "variant": "shop_autumn", "status": "adopted", "priority": 96,
                                 "roleLabel": "商店新购秋栗色学院风衣裙全身", "conditions": {"tags": ["front"]}},
                            ],
                        },
                    ],
                })
                assert growth_res["importedMaterials"] == 3

                # 3a. Candidate outfit `winter_draft` MUST still be strictly blocked under V2!
                bad_cand_order = {
                    **duo_body,
                    "target": target_v2,
                    "characters": [
                        {"id": "taozi", "visible": True, "outfit": "shop_autumn", "action": "在左侧接书"},
                        {"id": "qingxi", "visible": True, "outfit": "winter_draft", "action": "从右侧递书"},
                    ],
                }
                blocked_code = None
                try:
                    app.render("idem-cand-blocked-01", bad_cand_order)
                except common.Fault as exc:
                    blocked_code = exc.code
                assert blocked_code == "asset_unavailable", f"Candidate outfit must be blocked, got {blocked_code}"

                # 3b. Adopted `winter` + `shop_autumn` order under V2 + BoundedRepair 1-Shot Critique Repair!
                before_winter = len(peer.rows())
                peer.push_scripts([
                    gemini_text_reply("十二月图书馆冬日双人七分身：桃子穿秋栗色风衣裙，晴汐穿羊毛冬大衣递书。", "dir-w1"),
                    openai_image_reply(draft_png),
                    gemini_image_reply(refined_png, "ref-w1"),
                    openai_chat_reply('{"scores":{"A":44},"reasons":{"A":"左腿重心悬空且与书架透视冲突"},"rejectAll":false}', "j1-w1"),
                    gemini_text_reply('{"scores":{"A":91},"reasons":{"A":"冬装大衣与商店新风衣裙款式完全匹配"},"rejectAll":false}', "j2-w1"),
                    gemini_image_reply(repaired_png, "rep-w1"),
                    openai_chat_reply('{"scores":{"A":88},"reasons":{"A":"双脚实踩地面重心已修正，服装与五官保持一致"},"rejectAll":false}', "rj-w1"),
                ])

                winter_order = {
                    **duo_body,
                    "request": "十二月初冬午后，桃子穿着新风衣站在左边，晴汐穿羊毛大衣从右边微笑把书递给她。",
                    "target": target_v2,
                    "characters": [
                        {"id": "taozi", "visible": True, "outfit": "shop_autumn", "action": "在左侧微笑接书"},
                        {"id": "qingxi", "visible": True, "outfit": "winter", "action": "从右侧微笑递书"},
                    ],
                }
                code_acc, accepted = app.render("idem-winter-shop-01", winter_order)
                assert code_acc == 202
                winter_done = _wait_run(app, accepted["id"], public=True)
                assert winter_done["state"] == "delivered" and winter_done["ready"] is True
                assert winter_done["sha256"] == sha256(repaired_png).hexdigest()

                wire_winter = peer.rows()[before_winter:]
                assert len(wire_winter) == 7, f"Expected 5 attempt-1 + 2 repair/rejudge = 7 calls, got {len(wire_winter)}"
                assert "左腿重心悬空且与书架透视冲突" in wire_winter[5]["prompt"]
                full_winter = app.status(accepted["id"], public=False)
                used_mids = [r["material_id"] for r in full_winter["orderResolution"]["selectedRefs"]]
                assert "mat_qingxi_winter_coat" in used_mids
                assert "mat_taozi_shop_autumn" in used_mids
                assert "mat_taozi_face_3q" in used_mids

                # 3c. BoundedRepair hard stop (honest `rejected`) when Rejudge still fails (<72)
                peer.push_scripts([
                    gemini_text_reply("冬日递书提示词", "dir-w2"),
                    openai_image_reply(draft_png),
                    gemini_image_reply(refined_png, "ref-w2"),
                    openai_chat_reply('{"scores":{"A":38},"reasons":{"A":"严重穿模"},"rejectAll":true}', "j1-w2"),
                    gemini_text_reply('{"scores":{"A":85},"reasons":{"A":"服装正确"},"rejectAll":false}', "j2-w2"),
                    gemini_image_reply(repaired_png, "rep-w2"),
                    openai_chat_reply('{"scores":{"A":52},"reasons":{"A":"返修后左脚仍未落地"},"rejectAll":false}', "rj-w2"),
                ])
                _, rej_acc = app.render("idem-repair-still-bad-01", {**winter_order, "request": winter_order["request"] + "（重测拦截）"})
                rej_done = _wait_run(app, rej_acc["id"], public=True)
                assert rej_done["state"] == "rejected" and rej_done["ready"] is False and rej_done["code"] == "no_delivery"

                # 3d. Explicit per-material revocation (`enabled=False`) immediately overrides `world_permission`!
                app.providers.change({
                    "kind": "permission", "connection": o_conn["id"],
                    "material": "mat_taozi_shop_autumn", "version": 1, "enabled": False,
                })
                revoked_code = None
                try:
                    app.render("idem-revoked-shop-01", {**winter_order, "request": "测试单张显式撤销优先于世界常驻授权"})
                except common.Fault as exc:
                    revoked_code = exc.code
                assert revoked_code in ("asset_unavailable", "material_denied"), f"Got {revoked_code}"
                app.providers.change({
                    "kind": "permission", "connection": o_conn["id"],
                    "material": "mat_taozi_shop_autumn", "version": 1, "enabled": True,
                })

                # --------------------------------------------------------------
                # 4. CustomModule Encapsulation & Reuse (Zero `code_lock()` Change, V2 Healthy!)
                # --------------------------------------------------------------
                before_impl = media.implementation()
                enc_res = app.author_post("/api/module/encapsulate", {
                    "flow": flow["id"],
                    "rev": flow["rev"],
                    "selectedIds": ["stage1_refs", "stage2_refs", "director", "draft_paint", "refine_brief", "refine_paint"],
                    "moduleId": "mod_two_stage_lockface",
                    "name": "两段式分阶选图锁脸精修积木",
                    "description": "封装阶段参考分流 + 导演消歧 + 底稿与锁脸二段接力",
                    "saveFlow": True,
                })
                assert enc_res["ok"] is True
                after_impl = media.implementation()
                assert before_impl == after_impl, "Creating a CustomModule must NEVER alter media.implementation() / code_lock()!"
                assert app.state()["outdated"] is False
                assert app.diagnostics()["ok"] is True, "Existing published V2 must remain 100% valid!"

                mod_flow = enc_res["flow"]
                assert any(n["type"] == "atelier.local.Module" for n in mod_flow["graph"]["nodes"])

                peer.push_scripts([
                    gemini_text_reply("模块展开导演提示词", "dir-m1"),
                    openai_image_reply(draft_png),
                    gemini_image_reply(refined_png, "ref-m1"),
                    openai_chat_reply('{"scores":{"A":90},"reasons":{"A":"姿态稳定"},"rejectAll":false}', "j1-m1"),
                    gemini_text_reply('{"scores":{"A":92},"reasons":{"A":"仰视脸部还原准确"},"rejectAll":false}', "j2-m1"),
                ])
                mod_est = app.estimate({"flow": mod_flow["id"], "rev": mod_flow["rev"], "sceneBody": aisle_body})
                assert mod_est["count"] == 7
                mod_run = app.preview({
                    "flow": mod_flow["id"], "rev": mod_flow["rev"], "sceneBody": aisle_body,
                    "approval": mod_est["approval"], "acceptCost": "count", "acceptOutput": "variable",
                })
                mod_done = _wait_run(app, mod_run["id"])
                assert mod_done["state"] == "delivered"

                # --------------------------------------------------------------
                # 5. LocalEndpoint (`127.0.0.1` HTTP) + ImageMask/ImageComposite 0-Pixel Drift + Generate Pinning!
                # --------------------------------------------------------------
                local_graph = {
                    "nodes": [
                        graph.node("Request", "req", 0, 0),
                        graph.node("Generate", "base_gen", 300, 0, model=m_local_img, seed=42),
                        graph.node("ImageMask", "mask", 600, -100, shape="rect", xPct=30, yPct=30, wPct=40, hPct=40, featherPx=8),
                        graph.node("Tone", "edited_region", 600, 100, effect="sepia", strength=90),
                        graph.node("ImageComposite", "comp", 920, 0, useMask=True),
                        graph.node("Output", "out", 1220, 0),
                    ],
                    "edges": [
                        graph.edge("e1", "req", "text", "base_gen", "text"),
                        graph.edge("e2", "base_gen", "image", "mask", "image"),
                        graph.edge("e3", "base_gen", "image", "edited_region", "image"),
                        graph.edge("e4", "base_gen", "image", "comp", "base"),
                        graph.edge("e5", "edited_region", "image", "comp", "overlay"),
                        graph.edge("e6", "mask", "image", "comp", "mask"),
                        graph.edge("e7", "comp", "image", "out", "image"),
                    ],
                }
                l_flow = app.db.new({"id": "local_inpaint_pin", "name": "本机端点与零漂移遮罩合成", "graph": local_graph})
                l_est = app.estimate({"flow": l_flow["id"], "rev": l_flow["rev"], "request": "本机推理与局部保护合成测试"})
                l_job = app.preview({
                    "flow": l_flow["id"], "rev": l_flow["rev"], "request": "本机推理与局部保护合成测试",
                    "approval": l_est["approval"], "acceptCost": "count",
                })
                l_done = _wait_run(app, l_job["id"])
                assert l_done["state"] == "delivered"
                assert len(local_srv.requests) == 1
                assert local_srv.requests[0]["hasAuthHeader"] is False
                assert local_srv.requests[0]["seed"] == 42
                assert local_srv.requests[0]["response_format"] == "b64_json"

                trace_by_id = {t["id"]: t for t in l_done["trace"]}
                base_im = app.archive.get(trace_by_id["base_gen"]["outputs"]["image"])
                mask_im = app.archive.get(trace_by_id["mask"]["outputs"]["image"]).convert("L")
                comp_im = app.archive.get(l_done["trace"][-1]["outputs"]["png"])
                diff_im = ImageChops.difference(base_im, comp_im)
                m_px, d_px = mask_im.load(), diff_im.load()
                unmasked_pixels = 0
                changed_inside = 0
                for x in range(base_im.width):
                    for y in range(base_im.height):
                        if m_px[x, y] == 0:
                            unmasked_pixels += 1
                            assert d_px[x, y] == (0, 0, 0), f"Non-zero drift {d_px[x, y]} at unmasked pixel ({x},{y})!"
                        elif m_px[x, y] == 255 and d_px[x, y] != (0, 0, 0):
                            changed_inside += 1
                assert unmasked_pixels > 500_000 and changed_inside > 50_000

                # 📌 PIN `base_gen` image output and re-run with edited Tone -> 0 network calls!
                gen_action = l_done["actions"][0]
                pinned_graph = json.loads(json.dumps(l_flow["graph"]))
                for n in pinned_graph["nodes"]:
                    if n["id"] == "base_gen":
                        n["data"]["pinnedAction"] = gen_action["id"]
                        n["data"]["pinnedHash"] = gen_action["image"]["sha256"]
                    elif n["id"] == "edited_region":
                        n["data"]["effect"] = "sea"
                l_flow2 = app.db.save({
                    "flow": l_flow["id"], "rev": l_flow["rev"], "name": l_flow["name"], "graph": pinned_graph
                })
                pin_est = app.estimate({"flow": l_flow2["id"], "rev": l_flow2["rev"], "request": "本机推理与局部保护合成测试"})
                assert pin_est["count"] == 0, f"Pinned Generate must require 0 external actions, got {pin_est['count']}"
                before_local_reqs = len(local_srv.requests)
                pin_job = app.preview({"flow": l_flow2["id"], "rev": l_flow2["rev"], "request": "本机推理与局部保护合成测试"})
                pin_done = _wait_run(app, pin_job["id"])
                assert pin_done["state"] == "delivered"
                assert len(local_srv.requests) == before_local_reqs, "Pinned Generate must make 0 HTTP requests!"

                summary = {
                    "passed": True,
                    "realPaidCalls": 0,
                    "round3CleanPackImported": 22,
                    "aisleSelectedRefs": aisle_mids,
                    "duoSelectedRefs": duo_mids,
                    "attempt1PassReleasedRepairActions": 2,
                    "dynamicWardrobeServedOnLiveV2": ["mat_qingxi_winter_coat", "mat_taozi_shop_autumn", "mat_taozi_face_3q"],
                    "candidateBlockedUnderWorldAdopted": True,
                    "explicitRevocationOverridesWorldConsent": True,
                    "boundedRepairCritiqueVerified": True,
                    "boundedRepairHardStopOnSecondFail": True,
                    "customModuleZeroCodeLockDrift": True,
                    "maskCompositeUnmaskedZeroDriftPixels": unmasked_pixels,
                    "pinnedGenerateZeroNetworkCalls": True,
                    "localEndpointKeylessHttpVerified": True,
                }
                print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
