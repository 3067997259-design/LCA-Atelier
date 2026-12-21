"""Offline regression tests for M3.1 issues #10, #11, and #15."""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
M31_V2 = ROOT / "v2-m31" / "v2"
if str(M31_V2) not in sys.path:
    sys.path.insert(0, str(M31_V2))

from atelier2 import capabilities, common, experiments, graph, outbound, semantics  # noqa: E402


class TestM31IssueFixes(unittest.TestCase):
    def test_issue_10_all_reject_and_veto_bind_same_mapped_candidate_and_critique(self):
        # Shuffled mapping: anonymous alias A maps to original candidate index 1 (second image)
        ballots = {
            "aliases": ["A", "B"],
            "aliasToIndex": {"A": 1, "B": 0},
            "seats": [
                {
                    "seat": "seat_1",
                    "status": "ok",
                    "rejectAll": True,
                    "scores": {"A": 55, "B": 40},
                    "reasons": {"A": "图A背景遮挡问题", "B": "图B姿势僵硬"},
                },
                {
                    "seat": "seat_2",
                    "status": "ok",
                    "rejectAll": False,
                    "scores": {"A": 72, "B": 68},
                    "reasons": {"A": "图A服装纹理略糊", "B": "图B光线平"},
                },
            ],
        }
        # Any-veto branch
        veto = experiments.aggregate_vision_ballots(
            ballots, "mean", 75, reject_all_policy="any"
        )
        self.assertIsNone(veto["winner"])
        self.assertEqual(veto["bestRejectedAlias"], "A")
        self.assertEqual(veto["bestRejectedIndex"], 1)
        self.assertIn("图A背景遮挡问题", veto["critique"])
        self.assertNotIn("图B姿势僵硬", veto["critique"])

        # All-reject branch
        all_rej_ballots = {
            **ballots,
            "seats": [{**s, "rejectAll": True} for s in ballots["seats"]],
        }
        all_rej = experiments.aggregate_vision_ballots(
            all_rej_ballots, "mean", 75, reject_all_policy="majority"
        )
        self.assertIsNone(all_rej["winner"])
        self.assertEqual(all_rej["bestRejectedAlias"], "A")
        self.assertEqual(all_rej["bestRejectedIndex"], 1)
        self.assertIn("图A背景遮挡问题", all_rej["critique"])

        # Majority-reject branch
        maj_ballots = {
            **ballots,
            "seats": [
                ballots["seats"][0],
                {**ballots["seats"][0], "seat": "seat_3"},
                ballots["seats"][1],
            ],
        }
        maj_rej = experiments.aggregate_vision_ballots(
            maj_ballots, "mean", 75, reject_all_policy="majority"
        )
        self.assertIsNone(maj_rej["winner"])
        self.assertEqual(maj_rej["bestRejectedAlias"], "A")
        self.assertEqual(maj_rej["bestRejectedIndex"], 1)

        # Tie rejection branch where tied[0] maps to index 1
        tie_ballots = {
            "aliases": ["A", "B"],
            "aliasToIndex": {"A": 1, "B": 0},
            "seats": [
                {
                    "seat": "seat_1",
                    "status": "ok",
                    "rejectAll": False,
                    "scores": {"A": 80, "B": 80},
                    "reasons": {"A": "图A细节佳", "B": "图B构图佳"},
                }
            ],
        }
        tie_res = experiments.aggregate_vision_ballots(
            tie_ballots, "mean", 75, tie_policy="reject"
        )
        self.assertIsNone(tie_res["winner"])
        self.assertEqual(tie_res["bestRejectedAlias"], "A")
        self.assertEqual(tie_res["bestRejectedIndex"], 1)
        self.assertIn("图A细节佳", tie_res["critique"])

    def test_issue_11_pair_blind_anonymize_pick_normalizes_and_checks_bounds(self):
        def _build(pick_index: int) -> dict:
            return {
                "nodes": [
                    graph.node("Request", "req", 0, 0),
                    graph.node("Card", "c1", 120, 0, variant=1),
                    graph.node("Card", "c2", 120, 120, variant=2),
                    graph.node("Pair", "pair", 260, 40, count=2, reverse=False),
                    graph.node("BlindAnonymize", "anon", 400, 40, shuffleSeed=7),
                    graph.node("Pick", "pick", 560, 40, index=pick_index),
                    graph.node("Output", "out", 700, 40),
                ],
                "edges": [
                    graph.edge("e1", "req", "text", "c1", "text"),
                    graph.edge("e2", "req", "text", "c2", "text"),
                    graph.edge("e3", "c1", "image", "pair", "first"),
                    graph.edge("e4", "c2", "image", "pair", "second"),
                    graph.edge("e5", "pair", "batch", "anon", "batch"),
                    graph.edge("e6", "anon", "batch", "pick", "batch"),
                    graph.edge("e7", "pick", "image", "out", "image"),
                ],
            }

        ok_graph = graph.normalize(_build(2), complete=True)
        self.assertEqual(len(ok_graph["nodes"]), 7)

        with self.assertRaises(common.Fault) as ctx:
            graph.normalize(_build(3), complete=True)
        self.assertEqual(ctx.exception.code, "candidate_missing")

    def test_issue_15_refine_prompt_ref_order_matches_draft_first_and_preserves_prose(self):
        selected_refs = [
            {
                "material_id": "mat_face",
                "version": 1,
                "purpose": "face",
                "entity_name": "晴汐",
                "role_label": "正脸定妆",
                "label": "晴汐脸部",
                "image": {"sha256": "a" * 64, "bytes": 1024, "width": 512, "height": 512},
            },
            {
                "material_id": "mat_lib",
                "version": 1,
                "purpose": "wide",
                "entity_name": "旧书店图书馆",
                "role_label": "过道全景",
                "label": "图书馆",
                "image": {"sha256": "b" * 64, "bytes": 2048, "width": 1024, "height": 768},
            },
        ]
        # Prose intentionally contains numbers ("第 1 排书架前有 2 本旧书") that must stay untouched
        director_prose = "第 1 排书架前有 2 本旧书，晴汐站在右侧。"
        unshifted_line = semantics.format_ref_order_line(selected_refs)
        brief_text = f"{director_prose}\n\n【第二阶段参考图对位】\n{unshifted_line}"

        # Stage 1 (useDraft=False): keeps 1..N numbering
        stage1_spec = {
            "kind": "edit",
            "protocol": capabilities.GOOGLE,
            "contextKeys": [],
            "pattern": "{text}",
            "prefix": "第一阶段起稿：",
            "negativePrompt": "",
            "useDraft": False,
            "refs": selected_refs,
        }
        p1 = outbound.assemble(stage1_spec, brief_text, {})
        self.assertIn("参考图 1（面部特写）= 晴汐（正脸定妆）", p1)
        self.assertIn("参考图 2（场景全景）= 旧书店图书馆（过道全景）", p1)
        self.assertIn(director_prose, p1)

        # Stage 2 normal refine AND fallback refine (useDraft=True, draftOrder="draft-first"):
        # image 1 is draft, materials shift to 2 and 3, prose digits stay intact!
        stage2_spec = {
            **stage1_spec,
            "prefix": "第二阶段精修：",
            "useDraft": True,
            "draftOrder": "draft-first",
            "useMask": False,
        }
        p2 = outbound.assemble(stage2_spec, brief_text, {})
        self.assertIn("参考图 1（构图底稿）= 本轮待精修底稿", p2)
        self.assertIn("参考图 2（面部特写）= 晴汐（正脸定妆）", p2)
        self.assertIn("参考图 3（场景全景）= 旧书店图书馆（过道全景）", p2)
        self.assertNotIn("参考图 1（面部特写）", p2)
        self.assertIn(director_prose, p2)

        # Inline Google part headers match the exact same 1=draft, 2=face, 3=library order
        labels = outbound.rich_inline_labels(selected_refs, use_draft=True, draft_order="draft-first")
        self.assertTrue(labels[0].startswith("参考图 1（上游构图底稿"))
        self.assertTrue(labels[1].startswith("参考图 2（晴汐"))
        self.assertTrue(labels[2].startswith("参考图 3（旧书店图书馆"))


if __name__ == "__main__":
    unittest.main()
