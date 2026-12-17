"""Pure geometry regressions plus local, read-only archive checks when available."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import numpy as np
from atelier.common import digest, read, RUNS, verify
from atelier.reference import fk, perspective, transfer, strand, catalog, gaze, desk
from atelier.reference.fetch import RAW

LIB = RUNS / "20261214T162431Z-02d1-library-fe54d951af"
PROXY = RUNS / "20261214T164833Z-02d1-proxy-37c43fd4e5"
OLD = RUNS / "20261214T162904Z-02d1-proxy-945f57b70a"
GAZE = RUNS / "20261214T163048Z-02d1-gaze-0306400c7d"
DRAPE = RUNS / "20261214T162128Z-02d1-drape-e34ad8ad8e"
TRANSFER = RUNS / "20261214T162621Z-02d1-transfer-27c2ec1d7e"


class Geometry(unittest.TestCase):
    def test_euler(self):
        matrix = fk.euler(np.array([[90, 0, 0], [0, 90, 0], [0, 0, 90]]))
        np.testing.assert_allclose(
            matrix @ np.array([1, 0, 0]), [[0, 1, 0], [0, 0, -1], [1, 0, 0]], atol=1e-7
        )
        np.testing.assert_allclose(np.linalg.det(matrix), 1, atol=1e-9)

    def test_fk_error(self):
        with TemporaryDirectory() as root:
            f = Path(root) / "bad.bvh"
            f.write_text(
                "HIERARCHY\nROOT Hips\n{\nOFFSET 1 1 1\nCHANNELS 3 Xrotation Yrotation Zrotation\n}\nMOTION\n",
                encoding="ascii",
            )
            with self.assertRaisesRegex(ValueError, "axes"):
                fk.load_bvh(f)

    def test_retarget(self):
        x = np.random.default_rng(949).normal(size=(11, len(fk.PARENT), 3))
        out = fk.resize(fk.upright(x))
        for i, parent in enumerate(fk.PARENT[1:], 1):
            np.testing.assert_allclose(
                np.linalg.norm(out[:, i] - out[:, parent], axis=1),
                fk.LENGTH[i],
                atol=1e-8,
            )
        self.assertEqual(len(fk.distinct(np.repeat(out[:1], 90, 0))), 1)

    def test_ik(self):
        start = np.zeros(3)
        end = np.array([6.0, 0, 0])
        pole = np.array([2.0, 2, 0])
        np.testing.assert_allclose(transfer.limb(start, end, pole, 5, 5), [3, 4, 0])
        for goal, hint in [(end, end), (end * 2, pole), (start, pole)]:
            with self.assertRaises(ValueError):
                transfer.limb(start, goal, hint, 5, 5)
        with self.assertRaises(ValueError):
            transfer.align([1, 0, 0], [1, 0, 0])

    def test_projection_is_ambiguous(self):
        test = perspective.study()
        r = test["rows"]
        self.assertLess(max(x["error"] for x in r), 1e-8)
        self.assertGreater(r[-1]["spacing"] / r[0]["spacing"], 1.20)
        for args in [dict(angles=(0,)), dict(marks=[[1, 2]] * 4), dict(marks=[[0, 1]])]:
            with self.assertRaises(ValueError):
                perspective.study(**args)

    def test_closest_segments(self):
        a = np.array([0.0, 0.0, 0.0])
        b = np.array([2.0, 0.0, 0.0])
        for x, y, expect in [
            ([1, -1, 0], [1, 1, 0], 0),
            ([1, -1, 4], [1, 1, 4], 4),
            ([2, 2, 0], [0, 2, 0], 2),
            ([5, 0, 0], [5, 0, 0], 3),
        ]:
            self.assertAlmostEqual(
                strand.segment_dist(a, b, np.array(x), np.array(y)), expect
            )
        with self.assertRaises(ValueError):
            strand.unit(a)

    def test_syntax(self):
        self.assertIn("hair", catalog.tags("adjust hair walk forward"))
        self.assertNotIn("seat", catalog.tags("walk"))
        with self.assertRaises(ValueError):
            gaze.pen([(2, 3)], (1, 1, 1, 1))


@unittest.skipUnless(
    (LIB / "SHA256.json").exists() and (RAW / "color.jpg").exists(),
    "Local private archives not installed",
)
class Archive(unittest.TestCase):
    def setUp(self):
        self.db = catalog.connect(LIB / "references.sqlite")
        self.addCleanup(self.db.close)

    def test_hash_scope(self):
        for which in (LIB, PROXY, OLD, GAZE, DRAPE, TRANSFER):
            self.assertGreater(verify(which), 0)
        self.assertEqual(digest(RAW / "color.jpg"), catalog.SOURCE)
        for row in read(LIB / "inventory.json"):
            self.assertEqual(digest(RAW / row["file"]), row["sha256"])
            self.assertNotIn("hj-gihousho.com", row["url"])
        self.assertEqual(self.db.execute("pragma integrity_check").fetchone()[0], "ok")
        self.assertEqual(self.db.execute("pragma foreign_key_check").fetchall(), [])
        with self.assertRaises(sqlite3.OperationalError):
            self.db.execute("UPDATE source SET kind=kind WHERE 0")

    def test_rows_and_projection(self):
        data = desk.library(self.db)
        self.assertEqual(
            [
                len(data[k])
                for k in ("poses", "hands", "gestures", "cloth", "lights", "groups")
            ],
            [2109, 11, 4787, 16, 16, 14],
        )
        self.assertEqual(sum(r[3] for r in data["groups"]), 135)
        self.assertEqual(len({p[0] for p in data["poses"]}), 2109)
        self.assertTrue(all(len(p[3]) == 23 for p in data["poses"]))
        self.assertTrue(all(len(p[2]) == 21 for p in data["gestures"]))
        self.assertTrue(all(len(p[2]) == 26 for p in data["hands"]))

    def test_trial_independence(self):
        d = read(TRANSFER / "trial.json")
        for k, kw in [
            ("baseline", {}),
            ("warm", dict(direction="warm")),
            ("shorter", dict(length=159)),
        ]:
            r = transfer.select(self.db, **kw)
            for name in ("identity", "after", "hand", "light", "curve", "cloth"):
                self.assertEqual(r[name], d[k][name])
            self.assertLess(r["checks"]["pinch_residual"], 0.001)
            self.assertLess(r["checks"]["bone_error"], 0.01)
        for bad in [
            dict(direction="blue"),
            dict(grip="Grab"),
            dict(grip="bad"),
            dict(pose="seat"),
            dict(pose="unknown"),
            dict(length=120),
            dict(fall=5),
        ]:
            with self.assertRaises(ValueError):
                transfer.select(self.db, **bad)

    def test_reject_hidden_collision(self):
        b = read(TRANSFER / "trial.json")["baseline"]
        route = strand.plan(b)
        for key in ("points", "angle", "attempts", "feasible", "tail"):
            self.assertEqual(route[key], read(PROXY / "contact.json")[key])
        self.assertEqual(route["initial"]["pad"], "RingMiddleJoint")
        self.assertLess(route["initial"]["tangent_error"], 0.001)
        for key in ("shaft_margin", "other_pad_margin", "body_margin"):
            self.assertLess(route["initial"][key], 0)
            self.assertGreater(route["final"][key], 0)
        self.assertLess(route["final"]["tangent_error"], 0.001)
        path = np.array(route["points"])
        body = np.array(b["after"])
        for a, z, r in [
            (body[0] + [0, 57, 0], body[3], 77),
            (body[8], body[9], 37),
            (body[9], body[10], 31),
        ]:
            self.assertGreater(
                strand.segment_dist(a, z, path[:-1], path[1:]).min(),
                r + route["radius"],
            )
        b["goal"][0] += 1
        with self.assertRaises(ValueError):
            strand.plan(b)

    def test_views(self):
        views = read(PROXY / "cameras.json")["views"]
        self.assertEqual(views, read(OLD / "cameras.json")["views"])
        self.assertEqual(views["warm"]["pixels"], views["three"]["pixels"])
        self.assertNotEqual(digest(PROXY / "pinch.png"), digest(OLD / "pinch.png"))
        self.assertNotEqual(digest(PROXY / "warm.png"), digest(PROXY / "three.png"))
        self.assertNotIn("<image", (GAZE / "pencil.svg").read_text(encoding="utf-8"))

    def test_drape(self):
        rows = read(DRAPE / "drape.json")["rows"]
        self.assertEqual(len(rows), 16)
        for x in rows:
            self.assertLess(abs(x["arc_mm"] - 500), 1)
            self.assertLess(x["max_strain"], 0.01)
            self.assertLess(x["last_change_mm"], 0.1)
            self.assertLess(x["pin_error_mm"], 0.2)
            self.assertEqual(np.array(x["positions"]).shape, (11, 21, 3))
