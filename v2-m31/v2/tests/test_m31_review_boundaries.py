"""M3.1 blind-review and publishing regressions; no provider calls."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier2 import graph
from atelier2.common import Fault
from atelier2.experiments import aggregate_vision_ballots


class ReviewBoundaries(unittest.TestCase):
    def test_blind_rejection_returns_index_of_critiqued_candidate(self):
        reject = {"status": "ok", "rejectAll": True,
                  "reasons": {"A": "second original", "B": "first original"}}
        accept = {"status": "ok", "scores": {"A": 90, "B": 80}}
        for seats, policy in (([reject], "majority"),
                              ([reject, accept], "any"),
                              ([reject, reject, accept], "majority")):
            with self.subTest(policy=policy, count=len(seats)):
                result = aggregate_vision_ballots(
                    {"aliases": ["A", "B"], "aliasToIndex": {"A": 1, "B": 0}, "seats": seats},
                    "mean", 75, reject_all_policy=policy)
                self.assertIsNone(result["winner"])
                self.assertEqual(result["bestRejectedIndex"], 1)
                self.assertIn("second original", result["critique"])

    def test_anonymized_batch_retains_count_for_pick(self):
        def build(index):
            nodes = [
                graph.node("Request", "req"),
                graph.node("Paint", "paint", count=2),
                graph.node("BlindAnonymize", "blind"),
                graph.node("Pick", "pick", index=index),
                graph.node("Output", "out"),
            ]
            wires = [
                ("req", "text", "paint", "text"),
                ("paint", "batch", "blind", "batch"),
                ("blind", "batch", "pick", "batch"),
                ("pick", "image", "out", "image"),
            ]
            return {"nodes": nodes, "edges": [graph.edge(f"e{i}", *wire) for i, wire in enumerate(wires)]}
        graph.normalize(build(2), complete=True)
        with self.assertRaises(Fault) as exc:
            graph.normalize(build(3), complete=True)
        self.assertEqual(exc.exception.body["code"], "candidate_missing")
