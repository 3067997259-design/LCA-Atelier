"""Synthetic regressions for pigment, tilted-eye coordinates and a hand release."""

from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image

from atelier.ab.plates import pixel_sha, save_ora
from atelier.ab.angle_parts import parse, map_eye
from atelier.ab.release_hand import turn, finger_metrics
from atelier.ab.tints import distribution, eye_colour, STOPS, interpolate
from atelier.ab.pigment_map import field
from atelier.ab.colour_book import colour_checks
from atelier.ab.session import source


def field_plate(size, *regions):
    im = Image.new("RGBA", size)
    for box in regions:
        im.paste((56, 116, 83, 255), box)
    return im


def make_pose(folder, name, offset=(0, 0), defect=None):
    dx, dy = offset
    size = (270 + 2 * dx, 230 + 2 * dy)
    sheets = []
    for k in [0, 1, 2, 3, 4, 12, 34, 35, 41, 42, 80, 90]:
        if defect == "layer" and k == 90:
            continue
        boxes = [(1, 1, 3, 3)]
        if k == 4:
            boxes = [(74, 106, 96, 126), (154, 65, 178, 88)]
            if defect == "iris":
                boxes = boxes[:1]
        elif k == 3:
            boxes = [(66, 101, 111, 131), (137, 58, 193, 92)]
        items = field_plate(size, *[(a + dx, b + dy, c + dx, d + dy) for a, b, c, d in boxes])
        sheets.append((str(k).zfill(2) + " pigment", items))
    save_ora(folder, name, sheets)
    return folder / (name + ".ora")


class TiltTests(unittest.TestCase):
    def setUp(self):
        location = tempfile.TemporaryDirectory()
        self.addCleanup(location.cleanup)
        self.path = Path(location.name)

    def test_extra_border_does_not_subtly_move_eyes(self):
        q = parse(make_pose(self.path, "first"))
        moved = parse(make_pose(self.path, "extra", (29, 8)))
        self.assertTrue(np.allclose(q.centers + [29, 8], moved.centers))
        self.assertEqual(q.distance, moved.distance)
        self.assertTrue(np.array_equal(q.a, moved.a[8:-8, 29:-29]))
        self.assertTrue(np.array_equal(q.b, moved.b[8:-8, 29:-29]))

    def test_local_eye_axes_follow_roll(self):
        q = parse(make_pose(self.path, "test"))
        self.assertAlmostEqual(float(q.axis @ q.down), 0)
        self.assertLess(q.axis[1], 0)
        self.assertGreater(q.down[1], 0)
        eye = np.array(q.planes[4].getchannel("A")).astype(np.float32)
        for side in (0, 1):
            p = np.zeros((1, 1))
            self.assertEqual(map_eye(q, eye, side, p, p).item(), 255)

    def test_missing_eye_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "two separated"):
            parse(make_pose(self.path, "one", defect="iris"))

    def test_missing_layer_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "compatible"):
            parse(make_pose(self.path, "missing", defect="layer"))

    def test_reference_colour_is_not_a_generation_input(self):
        with self.assertRaisesRegex(RuntimeError, "Review material"):
            source("painted")
        with self.assertRaisesRegex(RuntimeError, "palette"):
            distribution(make_pose(self.path, "bad-palette"))


class MaterialTests(unittest.TestCase):
    def test_interpolate_colour_no_contours(self):
        stops = np.arange(len(STOPS) * 3).reshape(len(STOPS), 3)
        index = np.array(STOPS)[None, :]
        q = interpolate(stops, index)
        np.testing.assert_array_equal(q[0], stops)

    def test_unknown_is_not_blond(self):
        a = np.full((144, 144, 3), 245, np.uint8)
        r = dict(
            measurements=dict(eyes=[dict(x=62, y=66), dict(x=84, y=66)], iris_sep=22),
            mouth=dict(chin_after=[72, 95]),
        )
        scores = field(a, r)
        self.assertEqual(scores.shape, a.shape)
        self.assertTrue(np.isfinite(scores).all())
        self.assertLess(float(np.max(scores)), 0.01)

    def test_closed_lid_cannot_inherit_iris(self):
        img = Image.new("RGBA", (96, 56), "white")
        for lid in ("happy lids", "quiet lids", "soft lids"):
            paint, rows = eye_colour({}, None, img, [lid], None, None)
            self.assertFalse(rows)
            self.assertIsNone(paint.getbbox())
        with self.assertRaisesRegex(RuntimeError, "Incompatible"):
            eye_colour({}, None, img, ["happy lids", "page left"], None, None)

    def test_numeric_colour_check_is_chroma_only(self):
        chart = {"materials": {"iris": {"stops": [[100, 100, 100]] * len(STOPS)}}, "levels": STOPS}
        scores = colour_checks([dict(before=[255, 22, 76], after=[100, 100, 100], refl=0)], chart)
        self.assertEqual(scores["closer"], 1)
        self.assertAlmostEqual(scores["after"], 0, places=4)
        self.assertEqual(scores["protected"], 0)


class ContactTests(unittest.TestCase):
    def test_projected_gap(self):
        a = np.zeros((60, 40), np.float32)
        b = a.copy()
        a[7:21, 8:31] = 1.0
        b[28:41, 8:32] = 1.0
        self.assertEqual(finger_metrics(a, b, 42)["min"], 7)
        b[19:29, 8:32] = 1.0
        self.assertLess(finger_metrics(a, b, 42)["max"], 0)

    def test_joint_leaves_empty_right_edge(self):
        layer = field_plate((180, 120), (77, 31, 171, 83))
        self.assertEqual(pixel_sha(layer), pixel_sha(turn(layer, (145, 61), 94, 0)))
        result = turn(layer, (145, 61), 94, -14)
        self.assertNotEqual(pixel_sha(layer), pixel_sha(result))
        self.assertEqual(result.getpixel((159, 62)), layer.getpixel((159, 62)))
        self.assertEqual(result.getpixel((0, 0))[3], 0)


if __name__ == "__main__":
    unittest.main()
