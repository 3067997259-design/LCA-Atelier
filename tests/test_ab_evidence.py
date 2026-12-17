import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from atelier.ab import display
from atelier.ab.glaze import pupils, softmax
from atelier.ab.flat import IRIS, FACE
from atelier.ab.hairfield import path_cost
from atelier.ab.resources import payback, peak


class SupplementalTests(unittest.TestCase):
    def test_no_gaze_movement_without_blue_cue(self):
        lab = np.full((100, 130), FACE, np.uint8)
        y, x = np.mgrid[:100, :130]
        p = {"R_iris": np.array([30, 45], np.float32), "L_iris": np.array([80, 45], np.float32)}
        for key in p:
            u, v = p[key]
            lab[np.hypot(x - u, y - v) < 10] = IRIS
        blue = np.zeros_like(lab, dtype=np.float32)
        blue[5, 8] = 255
        blue[42, 78] = 220
        left, right = pupils(lab.shape, lab, blue, p)
        self.assertEqual(left["owner"], "archived")
        self.assertEqual(left["blue"], [30.0, 45.0])
        self.assertEqual(right["owner"], "construction")
        self.assertAlmostEqual(right["blue"][0], 78.0, places=4)
        self.assertAlmostEqual(right["blue"][1], 42.0, places=4)

    def test_material_mixtures(self):
        p = np.random.default_rng(195).uniform(0.1, 0.9, (20, 30, 13))
        f = softmax(p, 0.61)
        self.assertTrue(np.allclose(f.sum(axis=2), 1.0))
        self.assertTrue(np.all(f.argmax(axis=2) == p.argmax(axis=2)))

    def test_seam_crossing(self):
        z = np.zeros((83, 48), np.float32)
        y = np.arange(len(z))
        path = (25 + np.sin(y * 0.18) * 4).astype(int)
        z[y, path] = 1.0
        z[44:47, :] = 1.0
        z[:, 11] = 1.0
        answer = path_cost(z, np.full(len(y), 25.0, np.float32), 7)
        self.assertLess(np.max(abs(answer - path)), 3)
        self.assertTrue(np.all(abs(np.diff(answer)) < 4))


class AccountingTests(unittest.TestCase):
    def test_only_matching_successes(self):
        rows = [
            dict(flat=False, layers=True, gain=1000, seed=12),
            dict(flat=True, layers=False, gain=1000, seed=34),
        ]
        self.assertIsNone(payback(7, rows)["net_s"])
        self.assertIsNone(payback(7, rows)["break_even"])
        rows.append(dict(flat=True, layers=True, gain=1.2, seed=56))
        self.assertEqual(payback(7, rows)["break_even"], 6)
        rows.append(dict(flat=True, layers=True, gain=-1.3, seed=78))
        self.assertIsNone(payback(7, rows)["break_even"])

    def test_shared_worker_charge_once(self):
        rows = [dict(folder=a, wall=10, kind="encode") for a in ["s1", "s1", "s1", "s2"]]
        rows.append(dict(folder="third", wall=120, kind="sample"))
        self.assertEqual(peak(rows, "encode")["sessions"], 2)
        self.assertEqual(peak(rows, "encode")["total"], 20)
        self.assertEqual(peak(rows, "sample")["wall"], 120)

    def test_report_paths_and_size(self):
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td) / "output"
            folder.mkdir()
            a = folder / "first our.png"
            b = folder / "test.png"
            Image.new("RGB", (224, 224)).save(a)
            Image.new("RGB", (302, 302)).save(b)
            with patch.object(display, "WORK", folder):
                self.assertEqual(display.href(a), "first%20our.png")
                with self.assertRaises(RuntimeError):
                    display.slider("a", "b", a, b)
                data = display.card(a, "A", views={"other": b}, links={"a": a})
                self.assertEqual(set(display.data_paths(data)), {"first%20our.png", "test.png"})
                with self.assertRaises((ValueError, RuntimeError)):
                    display.href("../unrelated.png")


if __name__ == "__main__":
    unittest.main()
