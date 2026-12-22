"""Offline regression test for Issue #13 (tools/run_round3_stage3a.py wire_fallback_redraw)."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
M31_V2 = ROOT / "v2-m31" / "v2"
if str(M31_V2) not in sys.path:
    sys.path.insert(0, str(M31_V2))

from atelier2 import graph as g_mod  # noqa: E402

spec = importlib.util.spec_from_file_location("run_round3_stage3a", ROOT / "tools" / "run_round3_stage3a.py")
stage3a = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stage3a)


def _sample_r3_graph() -> dict:
    return {
        "nodes": [
            g_mod.node("SceneInput", "in_scene", 0, 0),
            g_mod.node("IdentityResolve", "id_res", 100, 0),
            g_mod.node("AssetRetrieve", "asset_ret", 200, 0),
            g_mod.node("AssetCompose", "asset_cmp", 300, 0),
            g_mod.node("RefsSelect", "stage1_refs", 400, 0),
            g_mod.node("RefsSelect", "stage2_refs", 400, 120),
            g_mod.node("LLM", "director", 500, 0, model="m_dir", field="text"),
            g_mod.node("PromptFormat", "refine_brief", 600, 0, slotCount=2, template="{in1}\n{in2}"),
            g_mod.node("Generate", "draft_gen", 700, 0, model="m_gpt"),
            g_mod.node("Generate", "refine_gen", 800, 0, model="m_ban", useDraft=True, draftOrder="draft-first"),
            g_mod.node("Pair", "cand_pair", 900, 0, count=2, reverse=False),
            g_mod.node("VisionJudge", "judge", 1000, 0, judgeMode="local_sim"),
            g_mod.node("BoundedRepair", "repair_gate", 1100, 0, enableRepair=False, emitFallbackText=False),
            g_mod.node("Output", "out", 1200, 0),
        ],
        "edges": [
            g_mod.edge("e0", "in_scene", "scene", "id_res", "scene"),
            g_mod.edge("e1", "id_res", "scene", "asset_ret", "scene"),
            g_mod.edge("e2", "asset_ret", "scene", "asset_cmp", "scene"),
            g_mod.edge("e2b", "asset_ret", "refs", "asset_cmp", "refs"),
            g_mod.edge("e3", "asset_cmp", "refs", "stage1_refs", "refs"),
            g_mod.edge("e4", "asset_cmp", "text", "stage1_refs", "text"),
            g_mod.edge("e5", "asset_cmp", "refs", "stage2_refs", "refs"),
            g_mod.edge("e6", "asset_cmp", "text", "stage2_refs", "text"),
            g_mod.edge("e7", "asset_cmp", "text", "director", "text"),
            g_mod.edge("e8", "director", "text", "refine_brief", "in1"),
            g_mod.edge("e9", "stage2_refs", "text", "refine_brief", "in2"),
            g_mod.edge("e10", "director", "text", "draft_gen", "text"),
            g_mod.edge("e11", "refine_brief", "text", "refine_gen", "text"),
            g_mod.edge("e12", "draft_gen", "image", "refine_gen", "draft"),
            g_mod.edge("e13", "draft_gen", "image", "cand_pair", "first"),
            g_mod.edge("e14", "refine_gen", "image", "cand_pair", "second"),
            g_mod.edge("e15", "cand_pair", "batch", "judge", "batch"),
            g_mod.edge("e16", "judge", "ballots", "repair_gate", "ballots"),
            g_mod.edge("e17", "stage2_refs", "text", "repair_gate", "text"),
            g_mod.edge("e17b", "stage2_refs", "refs", "repair_gate", "refs"),
            g_mod.edge("e18", "repair_gate", "image", "out", "image"),
        ],
    }


class TestRound3Stage3AFallbackWiring(unittest.TestCase):
    def test_issue_13_fallback_refine_uses_clean_director_text_not_old_rejection_warning(self):
        saved_graphs: dict[str, dict] = {}

        def fake_visit(home, path, body=None):
            if path == "/api/providers":
                return {
                    "connections": [],
                    "models": [
                        {"id": "m_ban", "modelId": "gemini-nano-banana-3", "enabled": True, "name": "banana"},
                        {"id": "m_gpt", "modelId": "gpt-image-2.6-sunburst", "enabled": True, "name": "sunburst"},
                    ],
                    "skills": [{"id": "sk_paint", "name": "清透水彩"}],
                }
            if path.startswith("/api/flows/"):
                fid = path.rsplit("/", 1)[-1]
                return {"id": fid, "rev": 1, "name": fid, "graph": _sample_r3_graph()}
            if path == "/api/save":
                saved_graphs[body["flow"]] = body["graph"]
                return {"rev": 2}
            if path == "/api/estimate":
                return {"count": 4, "images": 2, "actions": [{"node": "fallback_draft"}, {"node": "fallback_refine"}]}
            if path == "/api/semantic/resolve":
                return {"selectedRefs": []}
            raise AssertionError(f"unexpected path: {path}")

        scene_body = {"request": "Synthetic rooftop railing for fallback wiring"}
        with tempfile.TemporaryDirectory() as tmp:
            scenes_file = Path(tmp) / "round3-scenes.json"
            scenes_file.write_text(json.dumps({"scenes": {"C3_rooftop_railing": scene_body}}), encoding="utf-8")
            with patch.object(stage3a, "SCENES_FILE", scenes_file), \
                 patch.object(stage3a.control, "visit", side_effect=fake_visit) as visit:
                res = stage3a.wire_fallback_redraw("test-run")
            for endpoint, field in (("/api/estimate", "sceneBody"), ("/api/semantic/resolve", "body")):
                matching = [call.args[2][field] for call in visit.call_args_list if call.args[1] == endpoint]
                self.assertEqual(matching, [scene_body])

        self.assertTrue(res["ok"])
        for fid in ("r3_alpha_relay", "r3_beta_google"):
            g = saved_graphs[fid]
            # Must validate cleanly as a complete M3.1 graph!
            g_mod.normalize(g, complete=True)
            edges = {(e["target"], e["targetHandle"]): (e["source"], e["sourceHandle"]) for e in g["edges"]}
            # Stage 1 fallback_draft still receives rejection warning from repair_gate.fallbackText
            self.assertEqual(edges[("fb_draft_brief", "in1")], ("repair_gate", "fallbackText"))
            # Stage 2 fallback_refine receives clean director.text (NOT repair_gate.fallbackText!)
            self.assertEqual(edges[("fb_refine_brief", "in1")], ("director", "text"))
            # Stage 2 fallback_refine still gates on fallback_draft.image as draft (image 1)
            self.assertEqual(edges[("fallback_refine", "draft")], ("fallback_draft", "image"))
            fb_ref_node = next(n for n in g["nodes"] if n["id"] == "fallback_refine")
            prefix = fb_ref_node["data"]["promptPrefix"]
            self.assertIn("参考图 1", prefix)
            self.assertNotIn("警告中的上一版拒稿原因", prefix)
            self.assertNotIn("从零重新构图", prefix)


if __name__ == "__main__":
    unittest.main()
