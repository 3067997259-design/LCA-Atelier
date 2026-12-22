"""No Atelier runtime, real orders or author directory needed."""
import importlib.util
import json
from pathlib import Path
import sqlite3
import struct
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("audit_round3", Path(__file__).resolve().parents[1] / "tools/audit_round3.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def put(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(obj if isinstance(obj, bytes) else json.dumps(obj).encode())


def journal(folder, name, records):
    put(folder / (name + "-identity.json"), {"id": name})
    items = [dict(version=1, id=name)]
    previous = audit._digest_js(items[0])
    for index, payload in enumerate(records, 1):
        item = dict(seq=index, previous=previous, data=payload)
        previous = audit._digest_js(item)
        items.append(dict(**item, hash=previous))
    put(folder / (name + ".jsonl"), b"".join(json.dumps(x).encode() + b"\n" for x in items))


class TestAudit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.db = self.root / "atelier.sqlite"
        put(self.root / "workspace.json", {"workspace_id": "f" * 32})
        self.folders, self.orders, self.plates, self.blobs = {}, {}, [], {}
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript("""
                CREATE TABLE runs(id,mode,release,state,body,result);
                CREATE TABLE external_actions(run,node,state,fault);
            """)
            for version, name in audit.BOOKS.items():
                book = self.root / name
                put(book / "visual-04b-mode.txt", b"external-once")
                folder = book / "developer/id/world-scenes" / ("a" * 64)
                self.folders[version] = folder
                orders = [dict(kind="control", enabled=version == "V2")]
                self.orders[version] = orders
                # Deliberately reverse V3 so enumeration order cannot supply scene labels.
                for rev in ([3] if version == "V2" else [4, 3]):
                    ok = version == "V3"
                    scene = "aisle" if rev == 3 else "duo"
                    event = f"evt-0{rev - 1}"
                    key = version + scene
                    state = "delivered" if ok else "unknown"
                    perspective = "first_person" if rev == 3 else "third_person"
                    target = dict(workspace_id="f" * 32, epoch=int(version[1]), mode="external", release=version)
                    body = dict(schema="lca.scene/1", workflow="lca-scene", target=target,
                                scene=dict(world_id="demo", branch_id="main", event_id=event, id="library-aisle", revision=rev),
                                camera=dict(perspective=perspective))
                    frozen = json.dumps(body).encode()
                    sha = audit.digest(frozen)
                    put(folder / "rc1-bodies" / (sha + ".json"), frozen)
                    intent = dict(eventId=event, sceneId="library-aisle", worldId="demo", branchId="main",
                                  slotId="library", revision=rev, intentGen=1)
                    job = dict(id=key, release=version, state=state, ready=ok, target=target, schema="lca.scene/1")
                    row = dict(kind="order", orderId=key, taskId=key, orderKey="private", runId=key, target=target,
                               job=job, state="ready" if ok else "unknown", scene=dict(occurrenceId=event),
                               intent=intent, perspective=perspective, bodySha256=sha, bodyFile=sha + ".json",
                               stagedPlateId=key if ok else None, placement="current-candidate" if ok else None)
                    orders.extend([dict(row, state="submitting", runId=None), row])
                    result = dict(state=state)
                    if ok:
                        raw = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + struct.pack(">II", rev, 1)
                        digest = audit.digest(raw)
                        image = dict(width=rev, height=1, bytes=len(raw), sha256=digest)
                        job.update(image)
                        result["image"] = image
                        put(self.root / "objects" / digest[:2] / (digest + ".png"), raw)
                        blob = folder.parents[1] / "managed-artifacts" / folder.name / "blobs" / (digest + ".blob")
                        self.blobs[rev] = blob
                        put(blob, raw)
                        put(self.root / f"r{rev}-{scene}-v3-delivered.png", raw)
                        attr = dict(sceneRevision=rev, perspective=perspective, placement=row["placement"],
                                    intentGen=1, slotId="library", branchId="main", sceneId="library-aisle")
                        plate = dict(id=key, intentHash=sha, source="atelier-external", originalHash=digest,
                                     release=version, attribution=attr, scene=row["scene"], **image)
                        self.plates.append(dict(kind="candidate", plate=plate))
                    db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?)",
                               (key, "api", version, state, frozen, json.dumps(result)))
                    for i, node in enumerate(audit.NODES):
                        status = "confirmed" if i < (2 if not ok else 10 if rev == 3 else 6) else "released"
                        if not ok and i == 2:
                            status = "acknowledged"
                        fault = {"code": "provider_blocked" if status == "acknowledged" else "unsent"}
                        db.execute("INSERT INTO external_actions VALUES (?,?,?,?)", (key, node, status, json.dumps(fault)))
                journal(folder, "atelier-orders", orders)
            db.commit()
        journal(self.folders["V3"], "illustrations", self.plates)
        self.reference = audit.digest(self.db.read_bytes())

    def verify(self):
        return audit.reconcile(self.root, self.root, self.root, self.reference)

    def change_db(self, sql):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute(sql)
            db.commit()
        # Re-pin the synthetic negative fixture to exercise semantic checks as well.
        self.reference = audit.digest(self.db.read_bytes())

    def test_unordered_happy_path_and_export(self):
        result = self.verify()
        self.assertTrue(result["ledgerMatch"])
        old = result["v2ArchivedSafetyBlockRun"]
        self.assertEqual((old["runState"], old["acknowledged"], old["downstreamReleased"]), ("unknown", True, 7))
        self.assertEqual([x["revision"] for x in result["v3Orders"]], [3, 4])
        self.assertNotIn("private", json.dumps(result))
        dest = self.root / "export"
        audit.export_report(result, dest)
        self.assertEqual(result, json.loads((dest / "audit-round3-combined.json").read_text()))
        with self.assertRaises(FileExistsError):
            audit.export_report(result, dest)

    def test_old_book_required(self):
        (self.folders["V2"] / "atelier-orders.jsonl").unlink()
        with self.assertRaisesRegex(audit.AuditError, "ambiguous_scope"):
            self.verify()

    def test_wrong_acknowledgement(self):
        self.change_db("UPDATE external_actions SET state='confirmed' WHERE state='acknowledged'")
        with self.assertRaisesRegex(audit.AuditError, "archived_settlement"):
            self.verify()

    def test_seven_is_measured(self):
        self.change_db("UPDATE external_actions SET state='confirmed' WHERE run='V2aisle' AND node='fallback_draft'")
        with self.assertRaisesRegex(audit.AuditError, "archived_settlement"):
            self.verify()

    def test_unsettled(self):
        self.change_db("UPDATE external_actions SET state='unknown' WHERE state='acknowledged'")
        with self.assertRaisesRegex(audit.AuditError, "unsettled"):
            self.verify()

    def test_control_not_closed(self):
        self.orders["V3"][0]["enabled"] = True
        journal(self.folders["V3"], "atelier-orders", self.orders["V3"])
        with self.assertRaisesRegex(audit.AuditError, "final_control"):
            self.verify()

    def test_wrong_revision_in_valid_chain(self):
        self.plates[0]["plate"]["attribution"]["sceneRevision"] = 42
        journal(self.folders["V3"], "illustrations", self.plates)
        with self.assertRaisesRegex(audit.AuditError, "plate_identity"):
            self.verify()

    def test_wrong_scene_or_event_in_intent(self):
        for rec in self.orders["V3"]:
            if rec.get("kind") == "order" and rec.get("orderId") == "V3aisle":
                rec["intent"]["eventId"] = "evt-99"
        journal(self.folders["V3"], "atelier-orders", self.orders["V3"])
        with self.assertRaisesRegex(audit.AuditError, "scene_identity"):
            self.verify()

    def test_swapped_scene_revision_pairing(self):
        for rec in self.orders["V3"]:
            if rec.get("kind") == "order":
                if rec.get("orderId") == "V3aisle":
                    rec["intent"]["revision"] = 4
                elif rec.get("orderId") == "V3duo":
                    rec["intent"]["revision"] = 3
        journal(self.folders["V3"], "atelier-orders", self.orders["V3"])
        with self.assertRaisesRegex(audit.AuditError, "scene_identity"):
            self.verify()

    def test_hash_chain(self):
        p = self.folders["V2"] / "atelier-orders.jsonl"
        put(p, p.read_bytes().replace(b"private", b"tampered"))
        with self.assertRaisesRegex(audit.AuditError, "broken_chain"):
            self.verify()

    def test_local_blob_mismatch(self):
        put(self.blobs[3], b"bad")
        with self.assertRaisesRegex(audit.AuditError, "byte_mismatch"):
            self.verify()

    def test_active_workspace(self):
        put(self.root / "atelier.sqlite-wal", b"pending")
        with self.assertRaisesRegex(audit.AuditError, "not_cold"):
            self.verify()

    def test_snapshot_changed(self):
        self.reference = "f" * 64
        with self.assertRaisesRegex(audit.AuditError, "snapshot_changed"):
            self.verify()

    def test_cli_refuses_incomplete_without_issuing_success(self):
        with patch.object(audit, "reconcile", side_effect=audit.AuditError("mismatch")), \
                patch("sys.argv", ["audit_round3.py"]), patch("builtins.print") as emit:
            self.assertEqual(audit.main(), 1)
            self.assertFalse(json.loads(emit.call_args.args[0])["ledgerMatch"])


if __name__ == "__main__":
    unittest.main()
