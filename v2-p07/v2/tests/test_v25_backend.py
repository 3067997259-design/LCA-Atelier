"""Comprehensive backend unit & integration tests for Atelier v2.5 (zero external network)."""
from __future__ import annotations

import base64
import io
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from atelier2 import capabilities, common, gemini, graph, identity, media, net_proxy, server, studio, transport, wire_formats
from atelier2.common import Fault, uid


def make_png_bytes(w=128, h=128, color=(40, 110, 180)):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, format="PNG")
    return buf.getvalue()


class NetProxyAndTransportTests(unittest.TestCase):
    def test_proxy_parsing_and_modes(self):
        self.assertEqual(net_proxy.parse_proxy("http://127.0.0.1:7897")["port"], 7897)
        self.assertEqual(net_proxy.parse_proxy("127.0.0.1:10809")["port"], 10809)
        self.assertEqual(
            net_proxy.parse_proxy("http=127.0.0.1:7890;https=127.0.0.1:7891")["port"],
            7891,
        )
        # Reject invalid / malformed / socks-only strings safely
        self.assertIsNone(net_proxy.parse_proxy("socks5://127.0.0.1:1080"))
        self.assertIsNone(net_proxy.parse_proxy("not-a-port"))

        with patch.dict(os.environ, {"HTTPS_PROXY": "http://127.0.0.1:17897"}, clear=False):
            info = net_proxy.detect_system_proxy()
            self.assertTrue(info["detected"])
            self.assertEqual((info["host"], info["port"]), ("127.0.0.1", 17897))
            self.assertEqual(net_proxy.resolve_proxy("auto"), ("127.0.0.1", 17897))
            self.assertIsNone(net_proxy.resolve_proxy("direct"))
            self.assertEqual(net_proxy.resolve_proxy("manual", 10808, "127.0.0.1"), ("127.0.0.1", 10808))
            # Lab CA mode always bypasses local system proxy
            self.assertIsNone(net_proxy.resolve_proxy("auto", ca=Path("C:/dummy-ca.pem")))

    def test_all_protocol_proxy_allowed_and_dns_guard_direct(self):
        # Both Gemini and OpenAI custom bases accept manual/auto proxy in v2.5
        transport.check_proxy("auto")
        transport.check_proxy("direct")
        transport.check_proxy("manual", 10809, "127.0.0.1")
        with self.assertRaises(transport.TransportError):
            transport.check_proxy("manual", 0, "127.0.0.1")
        with self.assertRaises(transport.TransportError):
            transport.check_proxy("invalid_mode")

        # Direct mode still blocks non-public DNS answers (SSRF protection intact)
        obj = transport.prepare("https://api.openai.com/v1", "text", "gpt-5", "hello", protocol=transport.OPENAI)
        with patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("127.0.0.1", 443))]):
            with self.assertRaises(transport.TransportError) as err:
                transport.submit(obj, "sk-fakekey12345678", proxy_mode="direct")
            self.assertEqual(err.exception.code, "provider_dns_policy")

    def test_openai_model_directory_decoder(self):
        raw = b"""{
            "object": "list",
            "data": [
                {"id": "gpt-image-1.5", "owned_by": "openai"},
                {"id": "google/gemini-3-pro-image", "name": "Nano Banana 3", "context_length": 131072,
                 "architecture": {"output_modalities": ["image", "text"]}},
                {"id": "gpt-5.2", "context_length": 256000}
            ]
        }"""
        rows = wire_formats.decode_openai_models(raw, "sk-fakekey12345678")
        self.assertEqual([r["modelId"] for r in rows], ["gpt-image-1.5", "google/gemini-3-pro-image", "gpt-5.2"])
        self.assertEqual(rows[1]["outputModalities"], ["image", "text"])
        self.assertEqual(rows[1]["inputTokenLimit"], 131072)

    def test_gemini_4k_custom_ratio_and_8_refs_and_dimension_note(self):
        ref = make_png_bytes(64, 64)
        obj = gemini.prepare(
            "https://generativelanguage.googleapis.com/v1beta",
            "edit",
            "nano-banana-3",
            "cinematic panoramic studio",
            "",
            [ref] * 8,
            aspect_ratio="4:1",
            image_size="4K",
            purposes=["actor"] * 8,
        )
        self.assertEqual(obj["aspect_ratio"], "4:1")
        self.assertEqual(obj["image_size"], "4K")
        self.assertEqual(len(obj["refs"]), 8)

        # Valid PNG whose dimensions don't match legacy aspect table should NOT be discarded
        png = make_png_bytes(512, 256)
        body = (
            '{"candidates":[{"finishReason":"STOP","content":{"role":"model","parts":['
            '{"inlineData":{"mimeType":"image/png","data":"' + base64.b64encode(png).decode() + '"}}'
            ']}}]}'
        ).encode()
        decoded = gemini.decode_body(body, "image", "fake-key-12345678", aspect_ratio="1:1", image_size="4K")
        self.assertEqual(decoded["image"].size, (512, 256))
        self.assertIn("dimensionNote", decoded)


class CapabilityRegistryTests(unittest.TestCase):
    def test_external_catalog_and_workspace_override(self):
        nb3 = capabilities.infer_model(capabilities.GOOGLE, "nano-banana-3")
        self.assertEqual(nb3["capability"], "image")
        self.assertIn("4K", nb3["image_sizes"])
        self.assertIn("4:1", nb3["aspect_ratios"])
        self.assertGreaterEqual(nb3["max_refs"], 6)

        nb2 = capabilities.infer_model(capabilities.GOOGLE, "gemini-3.1-flash-image")
        self.assertEqual(nb2["capability"], "image")
        self.assertIn("2K", nb2["image_sizes"])

        txt = capabilities.infer_model(capabilities.GOOGLE, "gemini-3.5-flash")
        self.assertEqual(txt["capability"], "text")

        with tempfile.TemporaryDirectory(prefix="atelier-v25-cap-") as td:
            home = Path(td)
            capabilities.save_override(home, capabilities.GOOGLE, "custom-future-nb4", {
                "aspect_ratios": ["", "1:1", "32:9"],
                "image_sizes": ["", "2K", "4K", "8K"],
                "max_refs": 8,
            }, verified=True)
            learned = capabilities.infer_model(capabilities.GOOGLE, "custom-future-nb4", home=home)
            self.assertIn("32:9", learned["aspect_ratios"])
            self.assertIn("8K", learned["image_sizes"])
            self.assertEqual(learned["max_refs"], 8)


class StudioV25IntegrationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="atelier-v25-studio-")
        self.home = Path(self._tmp.name)
        self.auth = identity.Identity(self.home)
        self.app = studio.Studio(self.home, self.auth.stamp)

    def tearDown(self):
        self.app.close()
        self._tmp.cleanup()

    def test_edition_port_and_legacy_guards(self):
        self.assertEqual(common.PORT, 19240)
        self.assertEqual(common.EDITION_MARK, b"atelier-p07-v1\n")
        for old_port in (18740, 18840, 18940, 18950, 19040, 19140, 19149):
            with self.assertRaises(Fault) as err:
                server.serve(self.home, old_port)
            self.assertEqual(err.exception.code, "legacy_port")

    def test_unified_provider_sync_capability_propagation_layout_decouple_and_publish_guard(self):
        # 1. Create provider without manual ID (auto-ID + auto-proxy)
        conn = self.app.author_post("/api/provider/change", {
            "kind": "connection",
            "name": "Google Gemini",
            "protocol": capabilities.GOOGLE,
            "base": "https://generativelanguage.googleapis.com/v1beta",
            "key": "AIzaFakeTestKeyForUnitTestsOnly12345",
            "proxyMode": "auto",
            "enabled": True,
        })
        self.assertTrue(conn["id"].startswith("connection_"))
        self.assertTrue(conn["configured"])

        # 2. Batch sync text + image models (no presets needed!)
        synced = self.app.author_post("/api/provider/sync-models", {
            "connection": conn["id"],
            "models": [
                {"modelId": "gemini-3.5-flash"},
                {"modelId": "nano-banana-3"},
            ],
        })
        self.assertEqual(synced["count"], 2)
        text_model = next(m for m in synced["models"] if m["modelId"] == "gemini-3.5-flash")
        img_model = next(m for m in synced["models"] if m["modelId"] == "nano-banana-3")
        self.assertEqual(text_model["capability"], "text")
        self.assertEqual(img_model["capability"], "image")
        self.assertIn("4K", img_model["image_sizes"])

        # 3. Customize image model capability (add 10:3 ratio) and check upstream LLM receives it
        self.app.author_post("/api/provider/capability", {
            "model": img_model["id"],
            "aspect_ratios": ["", "1:1", "16:9", "10:3"],
            "image_sizes": ["", "2K", "4K"],
            "max_refs": 8,
        })

        # 4. Import reference material (no id/version/permission required!)
        mat = self.app.author_post("/api/material/import", {
            "label": "晴汐设定",
            "data": base64.b64encode(make_png_bytes(96, 96)).decode(),
        })
        self.assertEqual(mat["version"], 1)
        mat_tok = f"{mat['id']}@{mat['version']}:{mat['purpose']}"

        # 5. Build LLM -> Generate (with refs + upstream ratio) directly bound to model IDs (ZERO presets!)
        flow = self.app.author_post("/api/new", {"name": "NB3 联调", "template": "layout"})
        g = flow["graph"]
        llm = next(n for n in g["nodes"] if n["type"].endswith(".LLM"))
        gen = next(n for n in g["nodes"] if n["type"].endswith(".Generate"))
        llm["data"]["model"] = text_model["id"]
        llm["data"]["readDownstream"] = True
        gen["data"]["model"] = img_model["id"]
        gen["data"]["aspect_ratio"] = "upstream"
        gen["data"]["image_size"] = "4K"
        # Insert Materials node inline before Generate.text (same image model switches to edit automatically!)
        text_wire = next(e for e in g["edges"] if e["target"] == gen["id"] and e["targetHandle"] == "text")
        g = self.app.author_post("/api/edit", {
            "graph": g,
            "op": {"op": "insert", "wire": text_wire["id"], "type": "Materials", "data": {"selection": mat_tok}},
        })["graph"]
        saved = self.app.author_post("/api/save", {"flow": flow["id"], "rev": flow["rev"], "name": flow["name"], "graph": g})

        # P07: import is local only. Explicitly approve this exact version and recipient before use.
        with self.assertRaises(Fault) as refused:
            self.app.author_post("/api/estimate", {"flow":saved["id"],"rev":saved["rev"],"request":"待授权"})
        self.assertEqual(refused.exception.code, "material_denied")
        self.app.author_post("/api/provider/change", {
            "kind": "permission", "connection": conn["id"], "connectionRev": conn["rev"],
            "material": mat["id"], "version": mat["version"], "enabled": True, "rev": 0,
        })
        # 6. Estimate: verify LLM prompt carries 10:3 & 4K from downstream model AND Generate resolves as edit with 1 ref
        est = self.app.author_post("/api/estimate", {
            "flow": saved["id"], "rev": saved["rev"], "request": "清晨海边灯塔",
        })
        self.assertEqual(est["count"], 2)
        self.assertEqual(est["images"], 1)
        llm_act, gen_act = est["actions"]
        self.assertIn("10:3", llm_act["downstream"]["fields"]["aspect_ratio"]["allowed"])
        self.assertEqual(llm_act["downstream"]["fields"]["image_size"]["value"], "4K")
        self.assertEqual(gen_act["kind"], "edit")
        self.assertEqual(len(gen_act["refs"]), 1)

        # 7. Layout-decoupled executionHash: dragging node position does NOT change executionHash
        b1 = self.app._prepare(saved)
        g_moved = graph.normalize(saved["graph"])
        g_moved["nodes"][0]["ui_properties"]["position"]["x"] += 250
        saved2 = self.app.author_post("/api/save", {"flow": saved["id"], "rev": saved["rev"], "name": saved["name"], "graph": g_moved})
        b2 = self.app._prepare(saved2)
        self.assertEqual(b1["lock"]["executionHash"], b2["lock"]["executionHash"])
        self.assertNotEqual(b1["lock"]["hash"], b2["lock"]["hash"])

        # M26 requires a matching successful preview before changing the live route.
        p = self.app.author_post("/api/plan", {"flow": saved2["id"], "rev": saved2["rev"]})
        self.assertTrue(p["external"])
        self.assertFalse(p["canPublish"])
        with self.assertRaises(Fault) as err:
            self.app.author_post("/api/publish", {
                "flow": saved2["id"], "rev": saved2["rev"], "epoch": p["epoch"], "approval": p["approval"],
            })
        self.assertEqual(err.exception.code, "probe")

        # V1 was never switched. Paused external runs + rollback are tested in test_m26_integration.
        self.assertEqual(self.app.capabilities()["target"]["release"], "V1")
        code, job = self.app.render("idem-local-v1-01", {"request": "图书馆蓝色书签 2501"})
        self.assertEqual(code, 202)
        deadline = time.monotonic() + 20
        while job["pending"] and time.monotonic() < deadline:
            time.sleep(0.15)
            job = self.app.status(job["id"], public=True)
        self.assertEqual(job["state"], "delivered")
        png = self.app.image(job["id"], public=True)
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))


if __name__ == "__main__":
    unittest.main()
