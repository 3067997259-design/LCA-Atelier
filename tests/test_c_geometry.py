"""No data files, renderer installations, network or GPU needed."""

import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

from atelier.c_tools import write_bench
from atelier.c_stress import witness
from atelier.draw3 import buffers, export_scene
from atelier.tracer import field, measurements, TEA, SHAFT, LOOP, BOWL
from atelier.vessel import (
    Table,
    camera,
    project3,
    unproject3,
    audit3,
    pair,
    parts,
    propose3,
)


class Laboratory(unittest.TestCase):
    def test_parameter_rejections(self):
        for k, x in [
            ("side", True),
            ("elevation", -3),
            ("distance", float("inf")),
            ("spoon_lift", float("nan")),
            ("handle", "long"),
        ]:
            with self.subTest(field=k), self.assertRaises(ValueError):
                Table.load({**pair().json(), k: x})
        with self.assertRaises(ValueError):
            Table.load({"handle": 12})
        with self.assertRaises(ValueError):
            Table.load({**pair().json(), "unexpected": 42})
        self.assertEqual(Table.load(pair(-1).json()), pair(-1))
        with self.assertRaises(ValueError):
            pair(0)

    def test_projection(self):
        rng = np.random.default_rng(714)
        for yaw in (-42, 0, 45):
            s = replace(pair(), azimuth=yaw)
            org, basis = camera(s)
            np.testing.assert_allclose(basis @ basis.T, np.eye(3), atol=1e-13)
            pts = rng.uniform((-80, -80, 0), (80, 80, 140), (40, 3))
            uv, z = project3(s, pts)
            np.testing.assert_allclose(unproject3(s, uv, z), pts, atol=1e-9)
            np.testing.assert_allclose(
                project3(s, [[0, 0, s.focus]])[0], [[512, 512]], atol=1e-9
            )
            with self.assertRaises(ValueError):
                project3(s, [org - basis[2] * 2])

    def test_bottom_and_rim(self):
        for orientation in [-1, 1]:
            s = pair(orientation)
            p = parts(s)
            v = audit3(s)
            self.assertTrue(v["ok"])
            self.assertAlmostEqual(v["aperture_gap_mm"], 0, places=9)
            self.assertAlmostEqual(v["bowl_gap_mm"], 0, places=9)
            self.assertGreater(v["bowl_radial_clearance_mm"], 10)
            lo, hi = p["shaft_lo"], p["shaft_hi"]
            point = np.array(v["contact"])
            t = np.dot(point - lo, hi - lo) / np.dot(hi - lo, hi - lo)
            self.assertTrue(0 < t < 1)
            self.assertAlmostEqual(
                np.linalg.norm(lo + t * (hi - lo) - point), s.shaft, places=8
            )

    def test_scene_repair(self):
        s = replace(pair(-1), foot=4, level=104, spoon_lift=-4, handle=8)
        v = audit3(s)
        self.assertFalse(v["ok"])
        for k in ("table", "fill", "bottom", "rim_clear", "loop"):
            self.assertFalse(v["checks"][k])
        proposal = propose3(s)
        self.assertTrue(audit3(proposal)["ok"])
        self.assertEqual(s.foot, 4)
        self.assertEqual(proposal.side, -1)
        self.assertIsNone(propose3(replace(s, board=40)))
        self.assertIs(pair0 := pair(), propose3(pair0))

    def test_reject_before_render(self):
        for s in (
            replace(pair(), foot=8),
            replace(pair(), level=90),
            replace(pair(), shift=128),
        ):
            with self.assertRaises(ValueError):
                field(s, 64)
        for n in (False, 63, 3000):
            with self.assertRaises(ValueError):
                field(pair(), n)

    def test_mirrored_buffers(self):
        a, b = field(pair(), 174), field(pair(-1), 174)
        for k in ["id", "depth", "spoon_z", "back_id", "back_z"]:
            np.testing.assert_array_equal(a[k], b[k][:, ::-1])
        np.testing.assert_allclose(
            a["normal"], b["normal"][:, ::-1] * [-1, 1, 1], atol=1e-6
        )

    def test_hidden_geometry(self):
        s = pair()
        m = field(s, 213)
        v = measurements(s, m)
        for key in ["tea", "handle", "shaft", "body", "rim", "inside"]:
            self.assertGreater(v["pixels"][key], 0)
        self.assertEqual(v["pixels"]["bowl"], 0)
        self.assertGreater(v["occluders"]["tea"], 0)
        self.assertGreater(v["occluders"]["body"], 0)
        self.assertEqual(v["ordering_errors"], 0)
        self.assertEqual(v["visible_spoon"] + v["hidden_spoon"], v["isolated_spoon"])
        self.assertLess(v["normal_length_error"], 1e-5)
        z = witness(s, m)
        self.assertEqual(z["illegal_visible_metal"], 0)
        self.assertLess(max(z["surfaces"].values()), 0.001)
        self.assertLess(z["max_projection_px"], 1e-6)

    def test_no_tea(self):
        s = replace(pair(), elevation=63, level=0)
        m = field(s, 192)
        self.assertFalse(np.any(m["id"] == TEA))
        self.assertTrue(np.any(m["id"] == BOWL))
        self.assertTrue(np.any(m["id"] == SHAFT))
        self.assertTrue(np.any(m["id"] == LOOP))

    def test_depth_encoding(self):
        s = pair()
        m = field(s, 160)
        v = buffers(s, m)
        z = np.asarray(v["depth"])
        self.assertEqual(z.min(), 0)
        self.assertEqual(z.max(), 255)
        self.assertFalse(np.any(np.asarray(v["spoon"]) & np.asarray(v["hidden"])))
        order = np.argsort(m["depth"].ravel())
        self.assertTrue((np.diff(z.ravel()[order].astype(int)) <= 0).all())

    def test_roundtrip(self):
        with TemporaryDirectory() as d:
            p = Path(d)
            m = export_scene(pair(), p, "sample", 128)
            with np.load(p / "sample_geometry.npz", allow_pickle=False) as raw:
                np.testing.assert_array_equal(m["id"], raw["id"])
            with Image.open(p / "sample_flat.png") as im:
                self.assertEqual(im.size, (128, 128))
            self.assertTrue((p / "sample.ora").is_file())

    def test_bench_does_not_connect(self):
        with TemporaryDirectory() as d:
            write_bench(Path(d))
            html = (Path(d) / "index.html").read_text(encoding="utf8")
            for x in (
                "__SCENE__",
                "__LABELS__",
                "__PALETTE__",
                "fetch(",
                "http://",
                "https://",
            ):
                self.assertNotIn(x, html)
            self.assertIn("connect-src 'none'", html)
            self.assertIn("tea.obj", html)
            self.assertIn("tea.json", html)
