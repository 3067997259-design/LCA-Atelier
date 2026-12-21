"""Private Python on Windows. Synthetic workspace, no real provider calls.

Run this file directly. Set ATELIER_M26_LOOPBACK=1 for the HTTP + render.py test.
"""
import base64
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from atelier2 import capabilities, common, graph, identity, server, studio, transport
from atelier2.providers import today_api_count
from atelier2.semantics import get_binding
from lca_sim import MockLCA, SAMPLE_EVENTS, _public_request


def png(color):
    buf = BytesIO()
    Image.new("RGB", (128, 128), color).save(buf, "PNG")
    return buf.getvalue()


class Workbench(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix="p07-review-")
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.home = cls.root / "studio"
        cls.home.mkdir()
        common.mark_edition(cls.home)
        env = patch.dict(os.environ, {"ATELIER_V2_HOME": str(cls.home)})
        env.start()
        cls.addClassCleanup(env.stop)
        cls.auth = identity.Identity(cls.home)
        cls.app = studio.Studio(cls.home, cls.auth.stamp)
        cls.addClassCleanup(cls.app.close)
        blocked = patch.object(transport, "submit", side_effect=AssertionError("Unexpected external attempt"))
        blocked.start()
        cls.addClassCleanup(blocked.stop)

    def wait_for(self, job, *, expected="delivered", app=None):
        app = app or self.app
        deadline = time.monotonic() + 30
        while job["pending"] and time.monotonic() < deadline:
            time.sleep(.05)
            job = app.status(job["id"])
        self.assertEqual(job["state"], expected, job.get("error"))
        return app.status(job["id"])

    def test_authorization_and_dynamic_refs(self):
        app = self.app
        conn = app.providers.change(dict(kind="connection", name="offline", protocol=capabilities.GOOGLE,
            base="https://generativelanguage.googleapis.com/v1beta", key="fake-isolated-provider-test-key", enabled=True))
        models = app.providers.sync_models(dict(connection=conn["id"],
            models=[{"modelId": "gemini-3.5-flash"}, {"modelId": "nano-banana-3"}]))["models"]
        flow = app.db.new(dict(name="scene", template="scene-edit"))
        for node in flow["graph"]["nodes"]:
            if node["id"] in {"rewrite", "paint"}:
                cap = "image" if node["id"] == "paint" else "text"
                node["data"]["model"] = next(m["id"] for m in models if m["capability"] == cap)
        doc = app.db.save(dict(flow=flow["id"], rev=flow["rev"], graph=flow["graph"], name=flow["name"]))
        entity = app.semantic.save_entity(dict(kind="character", world_id="demo", name="subject",
            externalMappings=[dict(externalId="qingxi")], privateNotes="never-share",
            publicDesc="blue dress", allowPublicDesc=True))
        scene = dict(schema="lca.scene/1", **deepcopy(SAMPLE_EVENTS["aisle"]))
        args = dict(flow=doc["id"], rev=doc["rev"], sceneBody=scene)

        def bind(color, owner=entity):
            mat = app.providers.import_material(dict(label=color, purpose="actor",
                data=base64.b64encode(png(color)).decode()))
            app.providers.change(dict(kind="permission", connection=conn["id"], material=mat["id"],
                                      version=mat["version"], enabled=True))
            return app.semantic.save_binding(dict(entity_id=owner["id"], material_id=mat["id"],
                material_version=mat["version"], status="default", variant="summer"))

        bind("red")
        first = app.estimate(args)
        blue = bind("blue")
        actor = app.semantic.save_entity(dict(kind="character", world_id="demo", name="other",
            externalMappings=[dict(externalId="other")]))
        orange = bind("orange", actor)
        with self.assertRaises(common.Fault) as pin:
            app.resolve_preview(dict(body=scene, config=dict(manualPins={"character:qingxi": blue["id"] + "@42"})))
        self.assertEqual(pin.exception.code, "pin_invalid")
        image_consent = dict(acceptCost="count", acceptOutput="variable")
        with self.assertRaises(common.Fault) as stale:
            app.preview(dict(args, approval=first["approval"], **image_consent))
        self.assertEqual(stale.exception.code, "approval")
        with self.assertRaises(common.Fault) as bypass:
            app.preview(dict(args, quickRun=True))
        self.assertEqual(bypass.exception.code, "approval")
        seen = []

        def submit(request, key, *, before_send, final_gate, **kw):
            before_send()
            with final_gate():
                seen.append(request)
            if request["kind"] == "text":
                return {"text": "scene rewrite"}
            raw = png("green")
            return {"image": Image.open(BytesIO(raw)), "format": "PNG", "raw": raw}

        with patch.object(transport, "submit", submit):
            second = app.estimate(args)
            self.assertEqual(second["count"], 2)
            self.assertNotEqual(first["resolution"]["resolutionHash"], second["resolution"]["resolutionHash"])
            # Exercise each consent gate separately using a current preview.
            for missing, reason in (({}, "cost_unknown"), (dict(acceptCost="count"), "output_unknown")):
                with self.assertRaises(common.Fault) as absent:
                    app.preview(dict(args, approval=second["approval"], **missing))
                self.assertEqual(absent.exception.code, reason)
                self.assertEqual(seen, [])
            job = self.wait_for(app.preview(dict(args, approval=second["approval"], **image_consent)))
            self.assertEqual([s["kind"] for s in seen], ["text", "edit"])
            self.assertNotIn("never-share", str(seen))
            self.assertIn("blue dress", str(seen[0]))
            self.assertFalse(seen[0].get("refs"))
            self.assertEqual([common.sha(b) for b in seen[1]["refs"]],
                             [second["resolution"]["selectedRefs"][0]["sha256"]])
            self.assertEqual(job["sceneBody"], scene)
            plan_args = dict(flow=doc["id"], rev=doc["rev"], probeRun=job["id"],
                             scopeApproval=dict(entityIds=[entity["id"], actor["id"]],
                                                bindingIds=[blue["id"], orange["id"]]))
            plan = app.plan(plan_args)
            self.assertTrue(plan["canPublish"])
            publish_args = dict(plan_args, approval=plan["approval"], epoch=plan["epoch"])
            for grant, reason in [(None, "not_authorized"), (dict(cap=6, parallel=1, hours=1), "cost_unknown"),
                                  (dict(cap=6, parallel=1, hours=1, acceptCost="count"), "output_unknown")]:
                with self.assertRaises(common.Fault) as unauthorized:
                    app.publish(dict(publish_args, grant=grant))
                self.assertEqual(unauthorized.exception.code, reason)
                self.assertEqual(app.capabilities()["target"]["epoch"], plan["epoch"])
            app.publish(dict(publish_args, grant=dict(cap=6, parallel=1, hours=1,
                                                     acceptCost="count", acceptOutput="variable")))
            public = dict(scene, workflow="lca-scene", target=app.capabilities()["target"])
            self.assertEqual(public["target"]["mode"], "external")
            other = deepcopy(public)
            other["characters"][1]["id"] = "other"
            bind("purple", actor)  # New default cannot expand an existing release.
            for k, payload, chosen in (("other", other, orange), ("original", public, blue)):
                code, row = app.render(k, payload)
                self.assertEqual(code, 202)
                self.wait_for(row)
                self.assertEqual([common.sha(b) for b in seen[-1]["refs"]], [chosen["materialSha256"]])
                self.assertEqual(app.lookup(k, payload)["id"], row["id"])
            outsider = app.semantic.save_entity(dict(kind="character", world_id="demo", name="newcomer",
                externalMappings=[dict(externalId="newcomer")]))
            bind("yellow", outsider)
            unapproved = deepcopy(public)
            unapproved["characters"][1]["id"] = "newcomer"
            with self.assertRaises(common.Fault) as unlisted:
                app.render("unlisted", unapproved)
            self.assertEqual(unlisted.exception.code, "asset_unavailable")
            moved = deepcopy(doc["graph"])
            moved["nodes"][0]["ui_properties"]["position"]["x"] += 40
            updated = app.db.save(dict(flow=doc["id"], rev=doc["rev"], graph=moved, name=doc["name"]))
            with self.assertRaises(common.Fault) as stale_probe:
                app.plan(dict(plan_args, rev=updated["rev"]))
            self.assertEqual(stale_probe.exception.code, "probe")
            revoked = app.semantic.save_entity(dict(id=entity["id"], rev=entity["rev"], allowPublicDesc=False))
            with self.assertRaises(common.Fault) as denied:
                app.render("denied", public)
            self.assertEqual(denied.exception.code, "material_denied")
            app.semantic.save_entity(dict(id=entity["id"], rev=revoked["rev"], allowPublicDesc=True))
            with self.assertRaises(common.Fault) as old_grant:
                app.render("re-enabled", public)
            self.assertEqual(old_grant.exception.code, "material_denied")
            self.assertEqual(app.lookup("original", public)["id"], row["id"])
            with app.db.tx(False) as tx:
                current = get_binding(app.db, tx, orange["id"])
            revoked_binding = app.semantic.save_binding(dict(id=orange["id"], rev=current["rev"], status="disabled"))
            app.semantic.save_binding(dict(id=orange["id"], rev=revoked_binding["rev"], status="adopted"))
            with self.assertRaises(common.Fault) as old_binding:
                app.render("re-enabled-asset", other)
            self.assertEqual(old_binding.exception.code, "asset_unavailable")
            self.assertEqual(len(seen), 6)
            app.activate(dict(release="V1", epoch=public["target"]["epoch"]))

    def test_vision_seat_accounting_and_batch_budget(self):
        app = self.app
        conn = app.providers.change(dict(kind="connection", name="offline jury", protocol=capabilities.GOOGLE,
            base="https://generativelanguage.googleapis.com/v1beta", key="fake-jury-test-key-offline", enabled=True))
        model = app.providers.sync_models(dict(connection=conn["id"],
            models=[{"modelId": "gemini-3.5-flash"}]))["models"][0]["id"]
        flow = app.db.new(dict(name="offline jury", template="jury"))
        g = flow["graph"]
        g["nodes"] = [n for n in g["nodes"] if n["id"] not in ("judge", "select")] + [
            graph.node("BlindAnonymize", "hide"),
            graph.node("VisionJudge", "judge", judgeMode="model", model=model, model2=model),
            graph.node("VisionAggregate", "select")]
        next(e for e in g["edges"] if e["target"] == "judge")["target"] = "hide"
        g["edges"].append(graph.edge("anonymous", "hide", "batch", "judge", "batch"))
        saved = app.db.save(dict(flow=flow["id"], rev=flow["rev"], name=flow["name"], graph=g))
        info = dict(flow=saved["id"], rev=saved["rev"])
        args = dict(info, request="fixture")
        with self.assertRaises(common.Fault) as denied:
            app.estimate(args)
        self.assertEqual(denied.exception.code, "judge_denied")
        app.providers.change(dict(kind="judge_permission", connection=conn["id"], enabled=True, allowCandidates=True))
        estimates = [app.estimate(args) for _ in range(2)]
        self.assertEqual(estimates[0]["count"], 2)
        approvals = [p["approval"] for p in estimates]
        batch_args = dict(info, body=dict(request="fixture"), name="bounded", count=2, approvals=approvals)
        # Provide sufficient parent budget to isolate missing author consent.
        denied_batch = app.experiments.create_batch(dict(batch_args, parentBudgetCap=4))
        self.assertEqual(denied_batch["childRuns"], [])
        self.assertEqual(denied_batch["submissionError"]["code"], "cost_unknown")
        batch = app.experiments.create_batch(dict(batch_args, parentBudgetCap=3, acceptCost="count"))
        self.assertEqual(batch["childRuns"], [])
        self.assertEqual(batch["submissionError"]["code"], "budget")
        seen = []

        def submit(req, key, *, before_send, final_gate, **kw):
            before_send()
            with final_gate():
                seen.append(req["refs"])
            return dict(text=json.dumps(dict(scores={"A": 99, "B": 65, "C": 47}, rejectAll=False)))

        with patch.object(transport, "submit", submit):
            job = self.wait_for(app.preview(dict(args, approval=approvals[0], acceptCost="count")))
            actions = app.providers.actions(job["id"])
            self.assertEqual([a["state"] for a in actions], ["confirmed", "confirmed"])
            self.assertEqual(len(set(a["node"] for a in actions)), 2)
            self.assertEqual([len(refs) for refs in seen], [3, 3])
            plan_args = dict(info, probeRun=job["id"])
            plan = app.plan(plan_args)
            with app.db.tx(False) as tx:
                before = today_api_count(tx)
            app.publish(dict(plan_args, approval=plan["approval"], epoch=plan["epoch"],
                             grant=dict(cap=3, parallel=1, hours=1, acceptCost="count")))
            valve = dict(dailyLimit=25, maxParallel=2, paused=True)
            app.author_post("/api/preferences", dict(confirmMode="smart", safetyValve=valve))
            with self.assertRaises(common.Fault) as paused:
                app.render("paused-01", dict(request="fixture"))
            self.assertEqual(paused.exception.code, "budget")
            app.author_post("/api/preferences", dict(confirmMode="smart", safetyValve=dict(valve, paused=False)))
            start = threading.Barrier(12)
            def compete(index):
                start.wait(timeout=10)
                try:
                    return app.render(f"jury-{index}", dict(request="fixture"))
                except common.Fault as exc:
                    return exc.code, None
            with ThreadPoolExecutor(max_workers=12) as pool:
                results = list(pool.map(compete, range(12)))
            self.assertCountEqual([code for code, _ in results], [202] + ["budget"] * 11)
            self.wait_for(next(row for code, row in results if code == 202))
            with self.assertRaises(common.Fault) as full:
                app.render("jury-two", dict(request="fixture"))
            self.assertEqual(full.exception.code, "budget")
            with app.db.tx(False) as tx:
                self.assertEqual(today_api_count(tx), before + 2)
            self.assertEqual(len(seen), 4)
            app.activate(dict(release="V1", epoch=app.capabilities()["target"]["epoch"]))

        def timeout(req, key, *, before_send, final_gate, **kw):
            before_send()
            with final_gate():
                seen.append(req["refs"])
            raise transport.TransportError("provider_timeout", "fixture timeout", "unknown")

        with patch.object(transport, "submit", timeout):
            approval = app.estimate(args)["approval"]
            job = self.wait_for(app.preview(dict(args, approval=approval, acceptCost="count")), expected="unknown")
            self.assertCountEqual([a["state"] for a in app.providers.actions(job["id"])],
                                  ["unknown", "released"])
            self.assertEqual(len(seen), 5)

    def test_google_batch_explicit_consent(self):
        """Two model calls, one preview per child. The provider is replaced in process."""
        app = self.app
        conn = app.providers.change(dict(kind="connection", name="batch image", protocol=capabilities.GOOGLE,
            base="https://generativelanguage.googleapis.com/v1beta", key="fake-batch-image-test-key", enabled=True))
        model = app.providers.sync_models(dict(connection=conn["id"],
            models=[{"modelId": "nano-banana-3"}]))["models"][0]
        flow = app.db.new(dict(name="consent test", template="model"))
        next(n for n in flow["graph"]["nodes"] if n["id"] == "paint")["data"]["model"] = model["id"]
        saved = app.db.save(dict(flow=flow["id"], rev=flow["rev"], name=flow["name"], graph=flow["graph"]))
        info = dict(flow=saved["id"], rev=saved["rev"])
        body = dict(request="synthetic fixture")
        tickets = [app.estimate(dict(info, **body))["approval"] for _ in range(2)]
        self.assertNotEqual(*tickets)
        batch_args = dict(info, body=body, name="two images", count=2, parentBudgetCap=2, approvals=tickets)
        seen = []

        def submit(req, key, *, before_send, final_gate, **kw):
            before_send()
            with final_gate():
                seen.append(req["kind"])
            raw = png("green")
            return {"image": Image.open(BytesIO(raw)), "format": "PNG", "raw": raw}

        with patch.object(transport, "submit", submit):
            for missing, reason in (({}, "cost_unknown"), (dict(acceptCost="count"), "output_unknown")):
                denied = app.experiments.create_batch(dict(batch_args, **missing))
                self.assertEqual(denied["childRuns"], [])
                self.assertEqual(denied["submissionError"]["code"], reason)
                self.assertEqual(seen, [])
            approved = dict(batch_args, acceptCost="count", acceptOutput="variable")
            batch = app.experiments.create_batch(approved)
            self.assertEqual(len(set(batch["childRuns"])), 2)
            for run in batch["childRuns"]:
                self.wait_for(app.status(run))
                self.assertEqual([a["state"] for a in app.providers.actions(run)], ["confirmed"])
            self.assertEqual(seen, ["image", "image"])
            stale = app.experiments.create_batch(approved)
            self.assertEqual(stale["childRuns"], [])
            self.assertEqual(seen, ["image", "image"])

    def test_batch_recovery_after_interrupted_intake(self):
        home = self.root / "restart"
        home.mkdir()
        common.mark_edition(home)
        auth = identity.Identity(home)
        app = studio.Studio(home, auth.stamp)
        accepted = []
        original = app.preview

        def interrupt(params, **kwargs):
            if accepted:
                raise InterruptedError("fixture: stopped before second intake")
            child = original(params, **kwargs)
            accepted.append(child["id"])
            self.wait_for(child, app=app)
            return child

        try:
            # Fresh workspaces already include the V1 publish check.
            with app.db.tx(False) as tx:
                baseline = {r[0] for r in tx.execute("SELECT id FROM runs")}
            with patch.object(app, "preview", interrupt), self.assertRaises(InterruptedError):
                app.experiments.create_batch(dict(name="restart", flow="sample", rev=1,
                    body={"request": "fixture"}, count=2))
            with app.db.tx(False) as tx:
                eid, state = tx.execute("SELECT id, status FROM experiments WHERE kind='batch'").fetchone()
                self.assertEqual(state, "submitting")
        finally:
            app.close()

        for _ in range(2):
            app = studio.Studio(home, auth.stamp)
            try:
                batch = app.experiments.get_experiment(eid)
                self.assertEqual(batch["status"], "partial")
                self.assertEqual(batch["submissionError"]["code"], "interrupted")
                self.assertEqual(batch["submissionError"]["slot"], 2)
                self.assertEqual(batch["childRuns"], accepted)
                self.assertEqual(batch["deliveredCount"], 1)
                with app.db.tx(False) as tx:
                    self.assertEqual({r[0] for r in tx.execute("SELECT id FROM runs")}, baseline | set(accepted))
            finally:
                app.close()

    def test_batch_limit_and_cancel(self):
        app = self.app
        lab = app.experiments
        go = threading.Event()
        entered = threading.Event()
        called = []
        perform = app._perform

        def delay(rid):
            called.append(rid)
            entered.set()
            go.wait(15)
            return perform(rid)

        with patch.object(app, "_perform", delay):
            try:
                batch = lab.create_batch(dict(name="pair", flow="sample", rev=1,
                    body={"request": "fixture"}, count=2, maxParallel=1))
                self.assertTrue(entered.wait(3))
                self.assertEqual(len(batch["childRuns"]), 2)
                self.assertEqual(len(called), 1)
                with self.assertRaises(common.Fault):
                    lab.decide_batch(dict(id=batch["id"], decision=batch["childRuns"][0]))
                cancelled = lab.cancel_batch(dict(id=batch["id"]))
                self.assertEqual(len(cancelled["cancelledChildren"]), 2)
                self.assertEqual(cancelled["failedCount"], 2)
                with self.assertRaises(common.Fault):
                    lab.decide_batch(dict(id=batch["id"], decision=batch["childRuns"][0]))
            finally:
                go.set()

    def test_local_vision_and_anonymous_ballots(self):
        app = self.app
        flow = app.db.new(dict(name="offline", template="jury"))
        g = flow["graph"]
        g["nodes"] = [n for n in g["nodes"] if n["id"] not in ("judge", "select")] + [
            graph.node("BlindAnonymize", "hide"), graph.node("VisionJudge", "judge"),
            graph.node("VisionAggregate", "select", threshold=0, tiePolicy="first")]
        next(e for e in g["edges"] if e["target"] == "judge")["target"] = "hide"
        g["edges"].append(graph.edge("anonymous", "hide", "batch", "judge", "batch"))
        saved = app.db.save(dict(flow=flow["id"], rev=flow["rev"], name=flow["name"], graph=g))
        job = self.wait_for(app.preview(dict(flow=saved["id"], rev=saved["rev"], request="local")))
        base = self.wait_for(app.preview(dict(flow="sample", rev=1, request="compare")))
        runs = [job["id"], base["id"]]
        lab = app.experiments
        rev = lab.create_blind(dict(question="fixture", runs=runs))
        self.assertFalse(any(r in str(rev) for r in runs))
        rid = rev["id"]
        scores = {al: {dim: 33 for dim in rev["rubric"]} for al in "AB"}
        with self.assertRaises(common.Fault):
            lab.vote_blind(dict(review_id=rid, seat=rev["seats"][0], decision="reject_all",
                                scores=scores, reasons={"A": "mismatch", "B": " "}))
        for seat in rev["seats"]:
            self.assertFalse(lab.get_blind(rid, seat=seat)["ballots"])
            lab.vote_blind(dict(review_id=rid, seat=seat, decision="reject_all",
                scores=scores, reasons={"A": "mismatch", "B": "color"}))
            self.assertFalse(lab.get_blind(rid, seat=seat)["ballots"])
        revealed = lab.unblind(dict(id=rid))
        self.assertTrue(revealed["summary"]["allRejected"])
        self.assertEqual(len(revealed["ballots"]), 2)
        self.assertEqual(set(runs), {x["run"] for x in revealed["items"]})

    @unittest.skipUnless(os.environ.get("ATELIER_M26_LOOPBACK") == "1", "requires localhost")
    def test_rc1_public(self):
        app = self.app
        args = dict(flow="scene_local", rev=1)
        p = app.plan(args)
        app.publish(dict(args, epoch=p["epoch"], approval=p["approval"]))
        port = int(os.environ.get("ATELIER_QA_SERVER_PORT", 0))
        self.assertTrue(port == 0 or 19360 <= port <= 19399)
        with server.Server(("127.0.0.1", port), server.Handler) as srv:
            srv.auth, srv.app = self.auth, app
            srv.descriptor_file = self.home / "instance.json"
            srv.discovery = json.dumps(dict(instance=self.auth.instance, pid=os.getpid(), port=srv.server_port,
                                             preferred=port, started=common.utc())).encode()
            srv.descriptor_file.write_bytes(srv.discovery)
            thread = threading.Thread(target=srv.serve_forever, daemon=True)
            thread.start()
            try:
                sim = MockLCA(self.root / "consumer", self.home)
                target = sim.capabilities()["target"]
                body = dict(SAMPLE_EVENTS["empty"], target=target, schema="lca.scene/1", workflow="lca-scene")
                def post(index, *, lookup=False, key="same", data=body):
                    path = "/v1/renders" + ("/lookup" if lookup else "")
                    code, _, raw = _public_request(self.home, "POST", path, idem_key=key, body=json.dumps(data).encode())
                    return code, json.loads(raw)
                self.assertEqual(post(0, lookup=True)[0], 404)
                with ThreadPoolExecutor(max_workers=20) as pool:
                    rows = list(pool.map(post, range(20)))
                self.assertEqual(sorted(c for c, _ in rows), [200] * 19 + [202])
                self.assertEqual(len({r["id"] for _, r in rows}), 1)
                original = rows[0][1]["id"]
                self.wait_for(rows[0][1])
                proc = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(ROOT / "atelier.py"),
                                       "run", "estimate", "scene_local", "--from", original, "--json"],
                                      capture_output=True, timeout=25)
                self.assertEqual(proc.returncode, 0, proc.stdout[:180])
                meta = json.loads(proc.stdout)["resolution"]["sceneMeta"]
                self.assertTrue(meta["structured"])
                self.assertEqual(meta["world_id"], body["scene"]["world_id"])
                batch = app.experiments.create_batch(dict(args, name="cli", count=2, body=body))
                self.assertEqual(len(batch["childRuns"]), 2)
                for rid in batch["childRuns"]:
                    self.assertEqual(self.wait_for(app.status(rid))["sceneBody"], body)
                choice = batch["childRuns"][1]
                proc = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(ROOT / "atelier.py"),
                                       "exp", "decide", batch["id"], choice, "--reason", "fixture", "--json"],
                                      capture_output=True, timeout=25)
                self.assertEqual(proc.returncode, 0, proc.stdout[:180])
                self.assertEqual(json.loads(proc.stdout)["decision"], choice)
                self.assertEqual(app.experiments.get_experiment(batch["id"])["status"], "decided")
                self.assertEqual(post(0, data=dict(body, request="changed"))[0], 409)
                with patch("lca_sim._public_request", side_effect=[(200, "application/json",
                           json.dumps(sim.capabilities()).encode()), TimeoutError("timeout")]):
                    missing = sim.submit_scene(SAMPLE_EVENTS["empty"])
                self.assertEqual(missing["code"], "lookup_required")
                self.assertEqual(sim.lookup_lost(missing["key"])["http"], 404)
                lost = sim.submit_scene(SAMPLE_EVENTS["empty"], simulate_lost_receipt=True)
                key = lost["key"]
                sim.advance_world()
                sim = MockLCA(self.root / "consumer", self.home, use_cli=True)
                recovered = sim.lookup_lost(key)
                self.assertTrue(recovered["ok"], recovered)
                self.wait_for(app.status(recovered["id"]))
                late = sim.poll_and_claim(key)
                self.assertEqual(late["disposition"], "archived_late")
                self.assertIsNone(sim.snapshot()["world"]["current_image"])
                sent = sim.submit_scene(SAMPLE_EVENTS["empty"])
                self.assertEqual(sent["http"], 202)
                self.wait_for(app.status(sent["id"]))
                ready = sim.poll_and_claim(sent["key"])
                self.assertEqual(ready["disposition"], "current_candidate")
                Path(ready["path"]).write_bytes(b"damaged")
                sim.set_adoption(sent["key"], "rejected")
                again = sim.poll_and_claim(sent["key"])
                self.assertEqual(again["adoption"], "rejected")
                self.assertEqual(common.sha(Path(ready["path"]).read_bytes()), ready["sha256"])
                app.activate(dict(release="V1", epoch=target["epoch"]))
                self.assertEqual(post(0, lookup=True)[1]["id"], rows[0][1]["id"])
                self.assertEqual(post(0)[0], 200)
                self.assertEqual(post(0, key="stale")[0], 409)
            finally:
                srv.shutdown()
                thread.join()


if __name__ == "__main__":
    unittest.main()
