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
from atelier2.experiments import ExperimentLab, parse_vision_verdict
from atelier2.semantics import resolve_scene
from atelier2.journal import Journal
from atelier2.external_schema import TABLES_V3
from atelier2.provider_data import store
from lca_sim import MockLCA, SAMPLE_EVENTS, _check_receipt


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

        def preview(params, *, on_accept, gate):
            calls.append(params)
            if len(calls) == 2:
                from atelier2.common import fail
                fail("fixture rejection", "concurrency", 429)
            with self.journal.tx() as tx:
                on_accept(tx, {"id": first_id, "bundle": {"seal": "example", "lock": {}}})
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

    def test_identity_and_projection_boundaries(self):
        def ent(key, world="demo", kind="character"):
            return dict(id=key, kind=kind, enabled=True, name=key, world_id=world, rev=1,
                        externalMappings=[dict(externalId=key, branchId="")])
        scope = dict(kind="release", allowedWorlds=["demo"], allowedBranches=["main"],
                     entities={"qingxi": ent("qingxi"), "outside": ent("outside", "other", "style")})
        scene = dict(SAMPLE_EVENTS["aisle"], schema="lca.scene/1",
                     camera={"perspective": "first_person", "observer": "private_observer_id"})
        scene["characters"] = [dict(id="private_observer_id", visible=False), scene["characters"][1]]
        resolved = resolve_scene(scene, scope, identity_cfg={"styleSlot": "outside"},
                                 retrieve_cfg={"includeCharacters": False})
        self.assertEqual([e["entity_id"] for e in resolved["resolvedEntities"]], ["qingxi"])
        self.assertNotIn("private_observer_id", resolved["shotText"])
        self.assertEqual(resolve_scene(scene, scope, identity_cfg={"strictBranch": True})
                         ["missing"][0]["reason"], "unregistered_branch")
        self.assertEqual(resolve_scene(scene, dict(scope, allowedWorlds=[]))
                         ["blockingFault"]["code"], "asset_unavailable")

    def test_malformed_vision_vote_and_mismatched_receipts(self):
        with self.assertRaises(Fault):
            parse_vision_verdict('{"scores":{"A":99,"B":0},"rejectAll":"false"}', ["A", "B"])
        target = dict(workspace_id=uid(), release="V2", epoch=2, mode="local")
        rid = uid()
        job = dict(id=rid, schema="lca.scene/1", release="V2", target=target, state="running",
                   ready=False, pending=True, can_retry=False, status_url=f"/v1/renders/{rid}",
                   image_url=f"/v1/renders/{rid}/image", created=utc(), updated=utc())
        _check_receipt(job, target, rid)
        for change in [dict(id=uid()), dict(target=dict(target, epoch=3)), dict(ready=True),
                       dict(pending=False), dict(created=""), dict(updated=""),
                       dict(can_retry=True), dict(schema="legacy"), dict(release="V3")]:
            with self.assertRaises(RuntimeError):
                _check_receipt(dict(job, **change), target, rid)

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

    def test_step_stop_includes_non_text_semantic_ancestors(self):
        """M3.1 fix: stopAt='rewrite' on scene-edit must include scene/refs ancestors."""
        import tempfile
        from atelier2 import capabilities, common, graph, identity, studio
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[2] / ".local", prefix="m31-step-") as tmp:
            home = Path(tmp)
            common.mark_edition(home)
            auth = identity.Identity(home)
            app = studio.Studio(home, auth.stamp)
            try:
                conn = app.providers.change(dict(
                    kind="connection", id="c_step_reg", name="StepReg", protocol=capabilities.GOOGLE,
                    base="https://generativelanguage.googleapis.com/v1beta", key="synthetic-step-reg-key-01", enabled=True,
                ))
                m_txt = app.providers.change(dict(
                    kind="model", id="m_step_txt", name="Txt", connection=conn["id"],
                    modelId="gemini-3.6-flash", capability="text", enabled=True,
                ))
                m_img = app.providers.change(dict(
                    kind="model", id="m_step_img", name="Img", connection=conn["id"],
                    modelId="gemini-nano-banana-3", capability="image", enabled=True,
                ))
                g = graph.template("scene-edit")
                for n in g["nodes"]:
                    if n["id"] == "rewrite":
                        n["data"]["model"] = m_txt["id"]
                    elif n["id"] == "paint":
                        n["data"]["model"] = m_img["id"]
                snap = app.providers.snapshot(g, stop="rewrite")
                self.assertTrue({"scene_in", "identity", "retrieve", "compose", "rewrite"}.issubset(set(snap["stage"]["path"])))
                self.assertIn("paint", snap["stage"]["skipped"])
            finally:
                app.close()

    def test_render_check_job_strict_rc1_and_extensibility(self):
        """M3.1 fix: render.check_job rejects illegal delivered receipts while allowing extra fields."""
        import render as rmod
        rid = uid()
        target = dict(workspace_id=uid(), release="V2", epoch=2, mode="local")
        good = dict(
            id=rid, schema="lca.scene/1", release="V2", target=target, state="delivered",
            ready=True, pending=False, can_retry=False, status_url=f"/v1/renders/{rid}",
            image_url=f"/v1/renders/{rid}/image", created=utc(), updated=utc(),
            width=64, height=64, bytes=512, sha256="a" * 64, futureExt={"ok": 1},
        )
        rmod.check_job(good, {"id": rid, "release": "V2", "target": target})
        for bad in (
            {**good, "pending": True},
            {**good, "ready": False},
            {k: v for k, v in good.items() if k != "bytes"},
            {k: v for k, v in good.items() if k != "created"},
            {**good, "recordedState": "delivered"},
        ):
            with self.assertRaises(rmod.Problem):
                rmod.check_job(bad, {"id": rid, "release": "V2", "target": target})

    def test_ref_order_projection_matches_wire_labels_without_id_leak(self):
        """AssetCompose projects ordered ref index matching gemini.reference_labels without leaking IDs/filenames."""
        from atelier2 import gemini

        def ent(eid, name, ext, kind="character", private_notes="SECRET_PRIVATE_NOTE"):
            return dict(
                id=eid, kind=kind, enabled=True, name=name, world_id="demo", rev=1,
                publicDesc="", allowPublicDesc=False, privateNotes=private_notes,
                externalMappings=[dict(externalId=ext, branchId="main")],
            )

        def mat_and_bind(bid, eid, mid, purpose, sha_char, secret_label, variant=""):
            sha_hex = sha_char * 64
            mat = dict(
                id=mid, version=1, label=secret_label, purpose=purpose,
                image=dict(sha256=sha_hex, bytes=1024, width=64, height=64, original="0" * 64, raw_size=512),
            )
            bind = dict(
                id=bid, rev=1, entity_id=eid, entity_rev=1, material_id=mid, material_version=1,
                purpose=purpose, variant=variant, status="default", priority=50, materialSha256=sha_hex,
                notes="SECRET_BINDING_NOTE",
            )
            return f"{mid}@1", mat, bid, bind

        mk1, m1, bk1, b1 = mat_and_bind("bind_internal_taozi", "ent_internal_taozi", "mat_secret_t", "actor", "a", "C:/secret_taozi_sheet.webp")
        mk2, m2, bk2, b2 = mat_and_bind("bind_internal_qingxi", "ent_internal_qingxi", "mat_secret_q", "actor", "b", "qingxi_local_draft.png", "summer")
        mk3, m3, bk3, b3 = mat_and_bind("bind_internal_lib", "ent_internal_lib", "mat_secret_l", "wide", "c", "library_raw_scan.png")
        scope = dict(
            kind="live",
            entities={
                "ent_internal_taozi": ent("ent_internal_taozi", "桃子", "taozi"),
                "ent_internal_qingxi": ent("ent_internal_qingxi", "晴汐", "qingxi"),
                "ent_internal_lib": ent("ent_internal_lib", "图书馆", "library", kind="place"),
            },
            bindings={bk1: b1, bk2: b2, bk3: b3},
            materials={mk1: m1, mk2: m2, mk3: m3},
        )
        duo = dict(SAMPLE_EVENTS["duo"], schema="lca.scene/1")

        res_actor_first = resolve_scene(duo, scope, compose_cfg={"order": "actor-first"})
        wire_labels = gemini.reference_labels([r["purpose"] for r in res_actor_first["selectedRefs"]])
        self.assertEqual(wire_labels, ["参考图 1（人物）", "参考图 2（人物）", "参考图 3（场景全景）"])
        self.assertIn(
            "参考图顺序：参考图 1（人物）= 桃子；参考图 2（人物）= 晴汐；参考图 3（场景全景）= 图书馆",
            res_actor_first["shotText"],
        )
        for forbidden in (
            "ent_internal_", "bind_internal_", "mat_secret_", "secret_taozi_sheet",
            "qingxi_local_draft", "library_raw_scan", "SECRET_PRIVATE_NOTE", "SECRET_BINDING_NOTE", "summer",
        ):
            self.assertNotIn(forbidden, res_actor_first["shotText"])

        res_place_first = resolve_scene(duo, scope, compose_cfg={"order": "place-first"})
        self.assertIn(
            "参考图顺序：参考图 1（场景全景）= 图书馆；参考图 2（人物）= 桃子；参考图 3（人物）= 晴汐",
            res_place_first["shotText"],
        )

        res_disabled = resolve_scene(duo, scope, compose_cfg={"projectRefOrder": False})
        self.assertNotIn("参考图顺序：", res_disabled["shotText"])


if __name__ == "__main__":
    unittest.main()
