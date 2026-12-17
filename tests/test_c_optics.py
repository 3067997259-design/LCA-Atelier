import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from atelier.stage import sample
from atelier.canvas import render
from atelier.desk import layers
from atelier.experiments_c import (
    paper_scene,
    register,
    encode_graph,
    prompt,
    paint_graph,
    files_for,
    check_caption,
    RECIPE,
)
from atelier.c_tools import load_png
from atelier.c_measure import transitions, evidence
from atelier.sight import observe
from atelier.paper_fix import solve, compare_paper, paper_reference, polygon
from atelier.teaware import fix, optical, structural_texture
from atelier.tracer import field, SHAFT
from atelier.vessel import pair
from atelier.draw3 import paint, mask_image


def picture(scene):
    return render((1024, 1024), layers(scene)).convert("RGB")


class Inputs(unittest.TestCase):
    def test_isolate_translation(self):
        u, v = prompt("U"), prompt("V")
        a = u["items"][1]
        b = v["items"][1]
        self.assertEqual(a["bbox"][1::2], b["bbox"][1::2])
        self.assertGreater(b["bbox"][0] - a["bbox"][0], 250)
        a["bbox"] = b["bbox"]
        self.assertEqual(u, v)
        self.assertNotEqual(prompt("U"), prompt("V"))
        self.assertEqual(register()["scenes"]["E"], sample())

    def test_alias(self):
        self.assertEqual(prompt("P"), prompt("M"))
        self.assertEqual(prompt("M"), prompt("T"))
        self.assertNotEqual(
            paper_reference(paper_scene("M"))["hole"],
            paper_reference(paper_scene("P"))["hole"],
        )
        self.assertEqual(encode_graph("T")["11"]["inputs"]["character_boxes"], "")
        self.assertNotIn("11", encode_graph("W"))
        self.assertRaises(ValueError, encode_graph, "request")
        self.assertRaises(ValueError, check_caption, "T", {"12": {"text": ["{}"]}})

    def test_no_unapproved_sampling(self):
        for arm, (_, c, mode, d, end) in RECIPE.items():
            g = paint_graph(arm, 1729)
            info = g["8"]["inputs"]
            self.assertEqual(info["steps"], 25)
            self.assertEqual(info["denoise"], d)
            self.assertEqual(
                g["6"]["inputs"]["conditioning_name"],
                "cond_" + c + "_00001_.safetensors",
            )
            self.assertEqual(
                g["7"]["inputs"]["conditioning_name"], "cond_N_00001_.safetensors"
            )
            self.assertEqual(
                [
                    node["inputs"]["image"]
                    for node in g.values()
                    if node["class_type"] == "LoadImage"
                ],
                files_for(arm),
            )
            if mode in ("region", "depth", "both"):
                self.assertEqual(g["18"]["inputs"]["end_percent"], end)
                self.assertEqual(info["positive"], ["18", 0])
                self.assertEqual(info["negative"], ["18", 1])
                self.assertEqual(info["model"], ["17", 0])
                self.assertEqual("depth_map" in g["18"]["inputs"], mode != "region")
                self.assertEqual("color_map" in g["18"]["inputs"], mode != "depth")
            elif mode == "txt":
                self.assertNotIn("15", g)
            else:
                self.assertEqual(g["4"]["class_type"], "VAEEncodeTiled")
        self.assertRaises(ValueError, paint_graph, "up", 9999)
        self.assertRaises(KeyError, paint_graph, "..", 1729)
        self.assertRaises(ValueError, evidence, "../x", "02c-paint")

    def test_vertical_fail_if_book_moves(self):
        def grade(q, book):
            return dict(
                grade=dict(
                    requested_center=(0, q),
                    before=dict(center=(0, q)),
                    visible_book=book,
                )
            )

        example = {
            "up_1729": grade(200, [35, 100, 650, 500]),
            "down_1729": grade(400, [35, 151, 650, 552]),
        }
        self.assertFalse(transitions(example)[0]["passed"])
        example["down_1729"] = grade(400, [35, 106, 653, 508])
        self.assertTrue(transitions(example)[0]["passed"])
        example["up_1729"]["grade"]["before"] = {}
        self.assertFalse(transitions(example)[0]["passed"])

    def test_png_restrictions(self):
        with TemporaryDirectory() as folder:
            p = Path(folder) / "in.png"
            for im in (Image.new("RGB", (32, 12)), Image.new("RGBA", (1024, 1024))):
                im.save(p)
                self.assertRaises(ValueError, load_png, p, "RGB")
            Image.new("RGB", (1024, 1024)).save(p)
            self.assertRaises(ValueError, load_png, p, "L")
            self.assertEqual(load_png(p, "RGB").size, (1024, 1024))


class CameraReadback(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = paper_scene("P")
        cls.m = paper_scene("M")
        cls.a = picture(cls.p)

    def test_observer_sees_no_target(self):
        r = observe(self.a, "right")
        self.assertTrue(compare_paper(r, paper_reference(self.p))["pass"])
        self.assertFalse(compare_paper(r, paper_reference(self.m))["pass"])
        self.assertRaises(ValueError, observe, self.a, "wrong")
        self.assertRaises(ValueError, observe, self.a.resize((80, 80)), "left")

    def test_no_op(self):
        kept, area, log = solve(self.a, self.p)
        self.assertEqual(log["decision"], "keep")
        self.assertIsNone(area.getbbox())
        self.assertEqual(kept.tobytes(), self.a.tobytes())

    def test_moving_hole(self):
        goal = paper_scene("P")
        goal["bookmark"]["hole"]["x"] = 31
        fixed, area, d = solve(self.a, goal)
        self.assertEqual(d["decision"], "corrected")
        self.assertEqual(d["mechanism"], "hole-only")
        self.assertLess(d["changed"], 1900)
        self.assertTrue(
            np.all(
                np.asarray(fixed)[np.asarray(area) == 0]
                == np.asarray(self.a)[np.asarray(area) == 0]
            )
        )
        self.assertEqual(solve(fixed, goal)[2]["decision"], "keep")

    def test_corner_repair(self):
        fixed, area, d = solve(self.a, self.m)
        self.assertEqual(d["decision"], "corrected")
        self.assertLessEqual(d["last"]["corner"], 6)
        self.assertEqual(d["outside"], 0)
        self.assertLess(np.count_nonzero(np.asarray(area)), 0.095 * 1024**2)
        self.assertGreater(
            np.count_nonzero(np.asarray(fixed) != np.asarray(self.a)), 100
        )

    def test_guard_and_budget(self):
        user = Image.fromarray(polygon(paper_reference(self.m)["corners"]))
        self.assertEqual(solve(self.a, self.m, user)[2]["reason"], "user-protected")
        self.assertEqual(solve(self.a, self.m, attempts=0)[2]["reason"], "no-budget")
        with self.assertRaises(ValueError):
            solve(self.a, self.m, attempts=3)

    def test_missing_and_multiple(self):
        other = self.a.copy()
        q = paper_reference(self.p)["corners"]
        x, y = np.mean(q, axis=0)
        ImageDraw.Draw(other).ellipse(
            (x - 9, y - 9, x + 9, y + 9), "#c8a572", "#4e3419", width=2
        )
        for image in (other, Image.new("RGB", self.a.size, "white")):
            final, mask, r = solve(image, self.m)
            self.assertEqual(r["decision"], "review")
            self.assertIsNone(mask.getbbox())
            self.assertEqual(final.tobytes(), image.tobytes())

    def test_failed_recheck_reverts(self):
        with patch("atelier.paper_fix.propose", return_value=self.a):
            final, _, r = solve(self.a, self.m)
            self.assertEqual(r["reason"], "verification-failed")
            self.assertEqual(len(r["attempts"]), 2)
            self.assertEqual(final.tobytes(), self.a.tobytes())


class CupCorrection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scene = pair()
        cls.m = field(scene)
        cls.a = paint(scene, cls.m)
        cls.guard = mask_image(cls.m["id"] == SHAFT)
        cls.err = cls.a.copy()
        cls.err.paste((197, 198, 179), mask=cls.guard.filter(ImageFilter.MaxFilter(11)))

    def test_edge_contract(self):
        self.assertTrue(optical(self.a, self.m)["pass_edges"])
        self.assertFalse(optical(self.err, self.m)["pass_edges"])
        reflected = self.a.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        self.assertFalse(optical(reflected, self.m)["pass_edges"])
        self.assertEqual(fix(reflected, self.m, self.a)[2]["decision"], "review")

    def test_hidden_coverage(self):
        result, mask, r = fix(self.err, self.m, self.a)
        self.assertEqual(r["decision"], "corrected")
        self.assertEqual(r["outside"], 0)
        self.assertTrue(r["after"]["pass_edges"])
        self.assertEqual(fix(result, self.m, self.a)[2]["decision"], "keep")
        self.assertFalse(
            np.any((np.asarray(self.err) != np.asarray(result))[np.asarray(mask) == 0])
        )

    def test_no_permission(self):
        result, mask, r = fix(self.err, self.m, self.a, self.guard)
        self.assertEqual(r["reason"], "protected")
        self.assertEqual(result.tobytes(), self.err.tobytes())
        self.assertIsNone(mask.getbbox())
        self.assertEqual(
            fix(self.err, self.m, self.a, max_passes=0)[2]["reason"], "no-budget"
        )
        self.assertRaises(ValueError, fix, self.a, self.m, self.a, max_passes=3)

    def test_texture_clip(self):
        t = structural_texture(Image.new("RGB", self.a.size, "red"), self.a, self.m)
        self.assertFalse(np.any((t != np.asarray(self.a))[self.m["id"] < 2]))
        self.assertLess(abs(t.astype(float) - np.asarray(self.a)).max(), 16)
