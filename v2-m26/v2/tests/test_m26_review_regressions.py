"""Offline regressions for Atelier #1–#4; no provider or live workspace access."""
from __future__ import annotations

from pathlib import Path
import sqlite3
import sys
import threading
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from atelier2.common import Fault, encode, uid, utc
from atelier2.experiments import ExperimentLab
from atelier2.journal import Journal
from atelier2.external_schema import TABLES_V3
from atelier2.provider_data import store
from lca_sim import MockLCA


class MemoryJournal:
    tx = Journal.tx

    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.guard = threading.RLock()
        for ddl in TABLES_V3:
            self.db.execute(ddl)

    def writable(self):
        pass

    def sign(self, kind, data):
        return Journal.sign(self, kind, data)

    signing = b"regression-fixture"

    def _verify(self, kind, data, proof):
        return Journal._verify(self, kind, data, proof)

    def current(self, flow, rev):
        return {"id": flow, "rev": rev}

    def item(self, rid, trace=False):
        return {"flow": "demo", "rev": 1, "state": "delivered", "trace": []}


class Regressions(unittest.TestCase):
    def setUp(self):
        self.journal = MemoryJournal()
        self.addCleanup(self.journal.db.close)
        self.studio = SimpleNamespace(providers=SimpleNamespace(actions=lambda rid: []))
        self.lab = ExperimentLab(self.journal, None, self.studio)

    def test_partial_batch_keeps_accepted_child(self):
        first_id = uid()
        calls = []

        def preview(params, *, on_accept):
            calls.append(params)
            if len(calls) == 2:
                from atelier2.common import fail
                fail("fixture rejection", "concurrency", 429)
            with self.journal.tx() as tx:
                on_accept(tx, {"id": first_id})
            return {"id": first_id}

        self.studio.preview = preview
        self.studio.status = lambda _: {"state": "queued", "ready": False}
        result = self.lab.create_batch(
            {"name": "fixture", "flow": "demo", "rev": 1, "body": {"request": "fixture"}, "count": 2}
        )
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["childRuns"], [first_id])
        self.assertEqual(result["submissionError"]["slot"], 2)
        self.assertEqual(self.lab.get_experiment(result["id"])["childRuns"], [first_id])

    def test_world_advance_clears_stale_image_without_deleting_history(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.row_factory = sqlite3.Row
        mock = MockLCA.__new__(MockLCA)
        mock._conn = lambda: conn
        mock.atelier_home = "unused"
        mock._init_db()
        with conn:
            conn.execute("UPDATE world_state SET current_image=?, current_order=? WHERE id=1", ("old.png", "old"))
        self.assertEqual(mock.snapshot()["world"]["current_order"], "old")
        state = mock.advance_world()
        self.assertEqual(state["revision"], 4)
        self.assertIsNone(state["current_order"])
        self.assertIsNone(state["current_image"])

    def test_ab_does_not_score_unreviewed_routes(self):
        routes = [{"label": str(i), "routeKind": "demo", "run": uid(), **score}
                  for i, score in enumerate(({}, {"scores": []}, {"scores": [60]}))]
        result = self.lab.create_ab({"name": "fixture", "problem": "fixture", "routes": routes})
        metrics = result["metrics"]
        self.assertEqual(metrics["counts"]["reviewed"], 1)
        self.assertEqual(metrics["winnerSlot"], "C")
        self.assertEqual([row["aggregateScore"] for row in metrics["anonymousTable"]], [None, None, 60])

    def test_unblind_waits_for_both_and_is_idempotent(self):
        rid = uid()
        start = utc()
        seats = ["seat_a", "seat_b"]
        with self.journal.tx() as tx:
            store(self.journal, tx, "blind_reviews", dict(
                id=rid, status="open", created=start, updated=start,
                payload=encode({"items": [], "seats": seats, "question": "fixture", "rubric": [],
                                "seatOrders": {}, "unblindedAt": None}),
            ))

        def vote(seat):
            with self.journal.tx() as tx:
                store(self.journal, tx, "blind_ballots", dict(
                    review_id=rid, seat=seat, created=start, payload=encode({"scores": {}}),
                ))

        vote(seats[0])
        with self.assertRaises(Fault) as blocked:
            self.lab.unblind({"id": rid})
        self.assertEqual(blocked.exception.code, "vote_required")
        vote(seats[1])
        first = self.lab.unblind({"id": rid})
        self.assertTrue(first["unblinded"])
        self.assertEqual(first, self.lab.unblind({"id": rid}))


if __name__ == "__main__":
    unittest.main()
