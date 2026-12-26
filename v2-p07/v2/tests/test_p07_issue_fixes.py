"""Offline regression tests for v2-p07 issue fixes (#10, #11)."""
from __future__ import annotations

from pathlib import Path
import os
import sys
import unittest
from unittest import mock

V2 = Path(__file__).resolve().parents[1]
if str(V2) not in sys.path:
    sys.path.insert(0, str(V2))

from atelier2 import common, control, experiments, graph  # noqa: E402


class TestP07IssueFixes(unittest.TestCase):
    def test_stop_rechecks_the_managed_instance_before_any_connection(self):
        with (
            mock.patch.dict(os.environ, {"ATELIER_V2_STOP_INSTANCE": "a" * 32}),
            mock.patch.object(control, "descriptor", return_value={"instance": "b" * 32, "pid": 12345}),
            mock.patch.object(control, "owner_token", side_effect=AssertionError("offline only")) as before_connection,
            self.assertRaises(common.Fault) as error,
        ):
            control.visit(Path("offline"), "/api/stop", {})
        self.assertEqual(error.exception.code, "instance_changed")
        before_connection.assert_not_called()

    def test_issue_10_p07_tie_and_all_reject_bind_matching_candidate_and_critique(self):
        ballots = {
            "aliases": ["A", "B"],
            "aliasToIndex": {"A": 1, "B": 0},
            "seats": [
                {
                    "seat": "seat_1",
                    "status": "ok",
                    "rejectAll": False,
                    "scores": {"A": 82, "B": 82},
                    "reasons": {"A": "A构图精准", "B": "B色彩偏暗"},
                }
            ],
        }
        tie = experiments.aggregate_vision_ballots(ballots, "mean", 75, tie_policy="reject")
        self.assertIsNone(tie["winner"])
        self.assertEqual(tie["bestRejectedAlias"], "A")
        self.assertEqual(tie["bestRejectedIndex"], 1)
        self.assertIn("A构图精准", tie["critique"])

        veto_ballots = {
            "aliases": ["A", "B"],
            "aliasToIndex": {"A": 1, "B": 0},
            "seats": [
                {
                    "seat": "seat_1",
                    "status": "ok",
                    "rejectAll": True,
                    "scores": {"A": 40, "B": 35},
                    "reasons": {"A": "A人物视线偏离", "B": "B背景错乱"},
                }
            ],
        }
        veto = experiments.aggregate_vision_ballots(veto_ballots, "mean", 75, reject_all_policy="any")
        self.assertIsNone(veto["winner"])
        self.assertEqual(veto["bestRejectedAlias"], "A")
        self.assertEqual(veto["bestRejectedIndex"], 1)
        self.assertIn("A人物视线偏离", veto["critique"])

    def test_issue_11_p07_pair_blind_anonymize_pick_validates_bounds(self):
        def _build(idx: int) -> dict:
            return {
                "nodes": [
                    graph.node("Request", "req", 0, 0),
                    graph.node("Card", "c1", 120, 0, variant=1),
                    graph.node("Card", "c2", 120, 120, variant=2),
                    graph.node("Pair", "pair", 260, 40, count=2, reverse=False),
                    graph.node("BlindAnonymize", "anon", 400, 40, shuffleSeed=3),
                    graph.node("Pick", "pick", 560, 40, index=idx),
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

        ok = graph.normalize(_build(2), complete=True)
        self.assertEqual(len(ok["nodes"]), 7)
        with self.assertRaises(common.Fault) as ctx:
            graph.normalize(_build(3), complete=True)
        self.assertEqual(ctx.exception.code, "candidate_missing")


if __name__ == "__main__":
    unittest.main()
