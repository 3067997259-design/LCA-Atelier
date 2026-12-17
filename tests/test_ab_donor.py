"""Synthetic geometric faults only, with no withheld characters or model answers."""

import unittest
import json
import numpy as np
import cv2
from PIL import Image
from atelier.ab.frontcheck import inspect
from atelier.ab.rescue import decision


def swatch(sides, tilt=0):
    a = np.full((1024, 1024, 3), 254, np.uint8)
    cv2.rectangle(a, (199, 160), (820, 798), (234, 215, 191), -1)
    cv2.rectangle(a, (430, 582), (588, 800), (232, 193, 178), -1)
    cv2.ellipse(a, (511, 418), (207, 225), 0, 0, 360, (93, 61, 70), -1)
    cv2.ellipse(a, (511, 418), (204, 221), 0, 0, 360, (254, 227, 214), -1)
    for cx, cy in [(419, 477), (605, 477 + tilt)]:
        cv2.ellipse(a, (cx, cy), (56, 43), 0, 0, 360, (255, 253, 249), -1)
        cv2.ellipse(a, (cx, cy), (27, 35), 0, 0, 360, (119, 154, 129), -1)
        cv2.line(a, (cx - 54, cy - 27), (cx + 54, cy - 27), (66, 57, 66), 9)
    for side in sides:
        X = 511 + side * 136
        cv2.line(a, (X - 34, 262), (X + 30, 299), (133, 102, 89), 23)
        cv2.line(a, (X - 34, 262), (X + 30, 299), (246, 193, 72), 16)
    return Image.fromarray(a)


class DonorTests(unittest.TestCase):
    def test_saved_metadata(self):
        for sides in ([1], [], [-1], [1, -1]):
            f = inspect(swatch(sides))
            self.assertEqual(f, json.loads(json.dumps(f, allow_nan=False)))

    def test_reliable_pair(self):
        f = inspect(swatch([1]))
        self.assertTrue(f["body"]["usable"])
        self.assertEqual([p["side"] for p in f["detected"]], ["right"])

    def test_blank(self):
        self.assertFalse(inspect(Image.new("RGB", (1024, 1024), "white"))["body"]["usable"])

    def test_rolled(self):
        self.assertFalse(inspect(swatch([1], 27))["body"]["usable"])

    def test_both(self):
        im = swatch([-1, 1])
        f = inspect(im)
        self.assertCountEqual([p["side"] for p in f["detected"]], ["left", "right"])
        result, why = decision(im, f)
        self.assertFalse(why)
        self.assertEqual(result[1]["repair"], "clip")
        cap = np.asarray(result[0]["cap"])
        self.assertGreater(cap[:, :500].sum(), 0)
        self.assertFalse(cap[:, 530:].any())

    def test_wrong(self):
        f = inspect(swatch([-1]))
        self.assertEqual([p["side"] for p in f["detected"]], ["left"])

    def test_unchanged(self):
        im = swatch([1])
        self.assertIsNone(decision(im, inspect(im))[0])

    def test_transfer_geometry_and_distinct_permissions(self):
        from atelier.ab.acting import limits
        from atelier.ab.facemap import register, face_parts, provisional
        from atelier.ab.transfer import parts_layers
        from atelier.ab.pigment import overlay

        a = np.array(swatch([1]))
        cv2.line(a, (494, 581), (528, 581), (66, 44, 33), 3)
        im = Image.fromarray(a)
        geo = register(im, False)
        _, m = face_parts(provisional(im, geo), geo)
        self.assertLess(geo["max_roundtrip"], 1.0e-3)
        self.assertGreater(geo["determinant"], 0)
        g = limits(m, "eyes")
        r = limits(m, "relief")
        self.assertTrue(m["gold"].any())
        self.assertFalse(np.any((g | r) & m["gold"]))
        self.assertFalse(np.any(g & m["mouth"]))
        self.assertTrue(np.any(r & m["mouth"]))
        parent = overlay(*(im for _, im in parts_layers(im, geo, m)))
        self.assertEqual(parent.convert("RGB").tobytes(), a.tobytes())


if __name__ == "__main__":
    unittest.main()
