import tempfile
from pathlib import Path
import struct
import json
import unittest

import numpy as np
from PIL import Image

from atelier.ab.plates import save_ora, pixel_sha, changes, combine, soften_inner
from atelier.ab.probe import locate, face_side
from atelier.ab.recovery import reconstruct, clip_test
from atelier.ab.motion import determinant, inverse
from atelier.ab.tensors import array, report


class EvidenceTest(unittest.TestCase):
    def test_no_duplicate_recovery(self):
        a = np.ones((12, 12, 4), np.uint8) * 255
        b = a.copy()
        b[6, 6] = [1, 2, 3, 255]
        b[0] = 0
        a[0] = 0
        x, holes, conflicts = reconstruct(a, b)
        self.assertEqual(holes.sum(), 12)
        self.assertEqual(conflicts.sum(), 1)
        self.assertEqual(x[6, 6, 3], 0)
        self.assertEqual(x[1, 1, 3], 255)

    def test_polarity(self):
        a = Image.new("RGB", (32, 32), "white")
        b = Image.new("RGB", a.size, "red")
        mask = np.zeros(a.size, dtype=np.uint8)
        mask[3:16, 4:9] = 1
        result = combine(a, b, mask * 255)
        self.assertTrue(np.array_equal(mask, changes(result, a)))
        self.assertFalse(soften_inner(mask, 2)[mask == 0].any())

    def test_arc(self):
        for angle in (0, 20, 30, 40):
            self.assertTrue(face_side(angle, -35)["correct"])
        m = np.zeros((28, 38), bool)
        m[2:17, 21:33] = 1
        z = np.zeros_like(m)
        self.assertEqual(clip_test(m, m, z), "present")
        self.assertEqual(clip_test(m[:, ::-1], m, z), "wrong")
        self.assertEqual(clip_test(m | m[:, ::-1], m, z), "duplicate")
        self.assertEqual(clip_test(z, m, z), "unknown")
        self.assertEqual(clip_test(z, m, m), "occluded")

    def test_hidden_barrier(self):
        with tempfile.TemporaryDirectory() as d:
            base = Image.new("RGB", (40, 35), "#ffddcc")
            red = Image.new("RGB", base.size, "red")
            out = save_ora(Path(d), "test", [("base", base), ("hidden", red, False)])
            self.assertEqual(pixel_sha(out), pixel_sha(base))

    def test_orientation(self):
        zero = np.zeros((32, 32), np.float32)
        a, b = inverse(zero, zero)
        self.assertTrue(np.allclose(determinant(a, b), 1))
        self.assertTrue((determinant(a[::-1], b[::-1]) < 0).all())

    def test_detector(self):
        bar = np.full((1024, 1024, 3), [222, 185, 146], np.uint8)
        self.assertFalse(locate(Image.fromarray(bar))["found"])
        bar[300:720, 168:304] = [219, 217, 222]
        x = locate(Image.fromarray(bar))
        self.assertTrue(x["found"])
        self.assertAlmostEqual(x["x"], 235.5, places=1)
        bar[300:720, 632:768] = [219, 217, 222]
        self.assertFalse(locate(Image.fromarray(bar))["found"])

    def test_bf16_reader(self):
        m = {"x": {"dtype": "BF16", "shape": [1, 1, 2], "data_offsets": [0, 4]}}
        b = json.dumps(m).encode()
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "small.safetensors"
            base = struct.pack("<Q", len(b)) + b
            p.write_bytes(base + struct.pack("<HH", 0x3F80, 0xC000))
            self.assertTrue(np.allclose(array(p, "x"), [[[1, -2]]]))
            p.write_bytes(base + struct.pack("<HH", 0x3F80, 0x7F80))
            with self.assertRaises(RuntimeError):
                report(p)
