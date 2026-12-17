import unittest
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image, ImageDraw

from atelier.c_opaque import check, footprints, signal
from atelier.c_relocate import locate, relocate, iou, bounds, write_one
from atelier.vessel import pair
from atelier.tracer import field
from atelier.draw3 import paint, mask_image
from atelier.sight import rgb, book_bounds
from atelier.paper_fix import reconstruct_wood
from atelier.canvas import render, read_ora
from atelier.desk import layers
from atelier.experiments_c import paper_scene


class SinglePlate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.u = render((1024, 1024), layers(paper_scene("U"))).convert("RGB")
        cls.v = render((1024, 1024), layers(paper_scene("V"))).convert("RGB")

    def test_same_scene_move(self):
        for source, key, goal, sgn in [(self.u, "U", "V", 1), (self.v, "V", "U", -1)]:
            result, mask, log = relocate(source, key)
            self.assertEqual(log["decision"], "moved")
            self.assertLess(abs(log["displacement"] - 279 * sgn), 4)
            self.assertTrue(locate(result, goal)[2]["pass"])
            self.assertFalse(
                np.any((rgb(result) != rgb(source))[np.asarray(mask) == 0])
            )
            self.assertFalse(np.any(rgb(source)[:, :676] != rgb(result)[:, :676]))
            self.assertLess(log["area"], 0.095 * 1024**2)

    def test_requires_start_match(self):
        self.assertRaises(ValueError, relocate, self.u, "M")
        result, mask, log = relocate(self.u, "V")
        self.assertEqual(log["decision"], "review")
        self.assertEqual(result.tobytes(), self.u.tobytes())
        self.assertIsNone(mask.getbbox())

    def test_reserved_user_item(self):
        guard = Image.new("L", self.u.size)
        ImageDraw.Draw(guard).rectangle((756, 620, 840, 639), fill=1)
        r, mask, log = relocate(self.u, "U", guard)
        self.assertEqual(log["reason"], "protected")
        self.assertIsNone(mask.getbbox())
        self.assertEqual(r.tobytes(), self.u.tobytes())
        self.assertRaises(
            ValueError, relocate, self.u, "U", Image.new("RGB", self.u.size)
        )

    def test_move_roll_back(self):
        with patch("atelier.c_relocate.propose", return_value=self.u):
            output, area, report = relocate(self.u, "U")
        self.assertEqual(report["reason"], "postcheck-failed")
        self.assertIsNone(area.getbbox())
        self.assertEqual(output.tobytes(), self.u.tobytes())
        self.assertEqual(len(report["attempts"]), 2)

    def test_ora_and_box(self):
        with TemporaryDirectory() as t:
            d = Path(t) / "example"
            row = write_one(d, self.u, "U")
            self.assertEqual(row["decision"], "moved")
            size, stack = read_ora(d / "project.ora")
            with Image.open(d / "result.png") as im:
                self.assertEqual(
                    render(size, stack).convert("RGB").tobytes(), im.tobytes()
                )
        b = bounds([[0, 0], [20, 20], [3, 4]])
        self.assertEqual(iou(b, b), 1)
        self.assertEqual(iou(b, b + 20), 0)
        self.assertAlmostEqual(iou(b, b + np.array([10, 0, 10, 0])), 1 / 3, places=5)

    def test_blank_and_disjoint_measurements(self):
        im = Image.new("RGB", (1024, 1024), "#e5c596")
        d = ImageDraw.Draw(im)
        for i in (150, 260, 420, 725, 854):
            d.line((20, i, 675, i), fill="#164323", width=4)
        self.assertIsNone(book_bounds(im, "right"))
        self.assertEqual(locate(im, "U")[2]["status"], "no-contour")

    def test_distinct_nearby_punches(self):
        _, obs, _ = locate(self.u, "U")
        x, y = obs["holes"][0]["xy"]
        im = self.u.copy()
        ImageDraw.Draw(im).ellipse(
            (x - 7, y + 19, x + 7, y + 33), fill="#d99851", outline="#623221", width=2
        )
        res, mask, row = relocate(im, "U")
        self.assertEqual(row["decision"], "review")
        self.assertIsNone(mask.getbbox())
        self.assertEqual(res.tobytes(), im.tobytes())

    def test_background_estimate_is_local(self):
        a = rgb(self.u)
        region = np.zeros(a.shape[:2], np.uint8)
        self.assertTrue(np.array_equal(reconstruct_wood(a, region), a))
        region[261:490, 740:845] = 255
        restored = reconstruct_wood(a, region)
        self.assertFalse(np.any((restored != a)[region == 0]))
        region[:8, :9] = 255
        self.assertRaises(ValueError, reconstruct_wood, a, region)


class OpaqueSurface(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s = pair()
        cls.m = field(s)
        cls.original = paint(s, cls.m)
        cls.tea, cls.points, cls.buried = footprints(cls.m)
        a = rgb(cls.original).copy()
        a[cls.buried] = [151, 159, 173]
        cls.err = Image.fromarray(a)

    def test_honour_opacity_and_budget(self):
        for options, reason in [
            ({}, "opacity-not-declared"),
            ({"opaque": True, "budget": 0}, "no-budget"),
            ({"opaque": True, "protect": mask_image(self.points)}, "protected"),
        ]:
            img, mask, row = check(self.err, self.m, **options)
            self.assertEqual(row["reason"], reason)
            self.assertIsNone(mask.getbbox())
            self.assertEqual(img.tobytes(), self.err.tobytes())
        self.assertRaises(ValueError, check, self.err, self.m, budget=3)
        self.assertRaises(
            ValueError, check, self.err, self.m, protect=Image.new("RGB", self.err.size)
        )

    def test_local_evidence(self):
        self.assertGreater(int(self.points.sum()), 50)
        self.assertFalse(np.any(self.points & ~self.tea))
        self.assertGreater(signal(self.err, self.points)["aligned"], 0.75)
        self.assertIsNone(signal(self.err, np.zeros_like(self.points))["aligned"])
        self.assertEqual(
            check(self.original, self.m, opaque=True)[2]["decision"], "keep"
        )

    def test_conserve_opaque_boundary(self):
        result, mask, log = check(self.err, self.m, opaque=True)
        self.assertEqual(log["decision"], "candidate")
        self.assertFalse(np.any((np.asarray(mask) > 0) & ~self.tea))
        self.assertFalse(np.any((rgb(result) != rgb(self.err))[np.asarray(mask) == 0]))
        self.assertLess(log["final"]["aligned"], 0.25)
        self.assertEqual(check(result, self.m, opaque=True)[2]["decision"], "keep")

    def test_correct_pose_required(self):
        wrong = self.err.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        edited, mask, row = check(wrong, self.m, opaque=True)
        self.assertEqual(row["decision"], "review")
        self.assertEqual(edited.tobytes(), wrong.tobytes())
        self.assertIsNone(mask.getbbox())

    def test_foreign_edges_do_not_enter_tea_layer(self):
        from atelier.teaware import structural_texture

        material = structural_texture(self.err, self.original, self.m)
        self.assertFalse(np.any((material != rgb(self.original))[self.tea]))


class CodecSeparation(unittest.TestCase):
    def test_only_codec(self):
        from atelier.c_codec import graph_for, ARMS
        from atelier.experiments_c import paint_graph

        for arm in ARMS:
            g = graph_for(arm)
            raw = paint_graph(arm, 1729)
            self.assertEqual(g["9"]["inputs"]["samples"], ["4", 0])
            self.assertEqual(g["5"]["inputs"]["images"], ["9", 0])
            self.assertEqual(g["15"], raw["15"])
            self.assertEqual(g["4"], raw["4"])
            self.assertSetEqual({"3", "4", "5", "9", "15"}, set(g))
            self.assertNotIn("KSampler", [node["class_type"] for node in g.values()])
        self.assertRaises(ValueError, graph_for, "regionM")
        self.assertRaises(ValueError, graph_for, "../test")

    def test_intensities_and_threshold(self):
        from atelier.c_codec import delta

        x = np.zeros((1, 2, 3), np.uint8)
        y = np.array([[[16, 0, 0], [0, 255, 0]]], np.uint8)
        self.assertEqual(delta(x, y), delta(y, x))
        self.assertEqual(delta(x, x)["unchanged"], 2)
        self.assertEqual(delta(x, y)["over16"], 0.5)
        self.assertAlmostEqual(delta(x, y)["mae"], 271 / 6, places=4)
        self.assertRaises(ValueError, delta, x, y[0])
        self.assertRaises(ValueError, delta, x[:, :, 0], x[:, :, 1])
