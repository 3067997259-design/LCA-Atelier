"""Regression tests for the optional remeasurements and same-source edits."""

import argparse
import contextlib
import io
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2 as cv
import numpy as np
from PIL import Image

from atelier.c_surface import options
from atelier.c_route import master, position, track, goal, export
from atelier.c_punch import circle, flatten, mm, compare
from atelier.c_pairs import regroup, add_pair
from atelier.c_verify import replay
from atelier.canvas import render
from atelier.desk import layers
from atelier.experiments_c import paper_scene
from atelier.paper_fix import paper_reference
from atelier.sight import rgb


class MasterEdits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = render((1024, 1024), layers(paper_scene("U"))).convert("RGB")
        cls.item = master(cls.base, "U")

    def test_stale_master(self):
        self.assertRaises(ValueError, master, self.base, "V")
        self.assertRaises(ValueError, master, self.base, "L")
        self.assertRaises(
            ValueError, master, Image.new("RGB", self.base.size, "white"), "U"
        )

    def test_repeatability_and_return(self):
        s = self.item
        before = self.base.tobytes()
        a, mask, stack, log = position(s, 386, 215, -10)
        self.assertEqual(log["decision"], "candidate")
        self.assertTrue(log["measured"]["pass"])
        self.assertEqual(len(stack), 4)
        self.assertFalse(np.any(np.asarray(mask)[:, :676]))
        self.assertFalse(np.any((rgb(self.base) != rgb(a))[np.asarray(mask) == 0]))
        for k, params in track("U"):
            b, region, _, meta = position(s, *params)
            if k == "middle":
                self.assertEqual(b.tobytes(), a.tobytes())
            if k == "return":
                self.assertEqual(b.tobytes(), before)
                self.assertIsNone(region.getbbox())
                self.assertEqual(meta["decision"], "original")
        self.assertEqual(s["image"].tobytes(), before)

    def test_fixed_identity(self):
        goal0 = paper_scene("U")
        for _, params in track("U"):
            other = goal("U", *params)
            for field in ("desk", "book", "canvas", "camera"):
                self.assertEqual(other[field], goal0[field])
            for field in ("w", "h", "hole"):
                self.assertEqual(other["bookmark"][field], goal0["bookmark"][field])

    def test_scope(self):
        guard = Image.new("L", (1024, 1024))
        guard.putpixel((790, 382), 1)
        for x, y, t, kw in [
            (420, 120, 0, dict(protect=guard)),
            (388, 210, 0, dict(budget=0)),
            (180, 190, 0, {}),
            (481, 201, 0, {}),
            (414, 212, 15, {}),
            (414, 391, 0, {}),
        ]:
            out, area, _, log = position(self.item, x, y, t, **kw)
            self.assertEqual(log["decision"], "review")
            self.assertIsNone(area.getbbox())
            self.assertEqual(out.tobytes(), self.base.tobytes())
            self.assertEqual(log["attempts"], [])

    def test_reject_nonfinite(self):
        for x in (float("nan"), float("inf"), True, "129"):
            self.assertRaises(ValueError, position, self.item, x, 119, 0)
        for v in (False, 3, -1):
            self.assertRaises(ValueError, position, self.item, 420, 120, 0, budget=v)
        self.assertRaises(
            ValueError, position, self.item, 420, 120, 0, protect=Image.new("L", (1, 1))
        )

    def test_independent_replay_and_detect_overrun(self):
        item = position(self.item, 430, 119, 0)
        with TemporaryDirectory() as root:
            path = Path(root) / "edit"
            self.base.save(Path(root) / "input.png")
            rec = export(path, item)
            args = (
                path,
                Path(root) / "input.png",
                "result.png",
                "area.png",
                "project.ora",
            )
            self.assertEqual(replay(*args)["changed"], rec["changed"])
            self.assertRaises(ValueError, replay, *args, review=True)
            Image.new("L", self.base.size).save(path / "area.png")
            self.assertRaises(ValueError, replay, *args)


class OpticalChecks(unittest.TestCase):
    def test_known_camera(self):
        for side in ("P", "M"):
            params = paper_scene(side)
            ref = paper_reference(params)
            T = flatten(ref["corners"])
            self.assertTrue(
                np.allclose(
                    mm(T, ref["hole"]), [params["bookmark"]["hole"]["x"], 14], atol=0.02
                )
            )

    def test_second_detector(self):
        a = np.full((304, 352, 3), 220, np.uint8)
        self.assertIsNone(circle(a, np.eye(3)))
        for x in (10, 22, 34):
            b = a.copy()
            cv.circle(b, (x * 8, 112), 32, (93, 93, 93), -1)
            hit = circle(b, np.eye(3))
            self.assertIsNotNone(hit)
            self.assertLess(abs(hit[0] - x), 1)
        cv.circle(b, (80, 112), 32, (93, 93, 93), -1)
        self.assertIsNone(circle(b, np.eye(3)))

    def test_unobserved_in_denominator(self):
        raw = [
            dict(
                family="region",
                pose="P",
                original=dict(design_hough=[10, 14, 4], distance_px=1),
            ),
            dict(
                family="region",
                pose="M",
                original=dict(design_hough=None, distance_px=None),
            ),
        ]
        s = compare(raw, "original")["region"]
        self.assertEqual((s["count"], s["measured"], s["within4"]), (2, 1, 1))
        self.assertIsNone(s["difference_mm"])

    def test_pair_calculation(self):
        def item(x):
            d = dict(mae=x, over16=x / 100)
            return dict(
                family="flat", codec_vs_input=d, model_vs_input=d, model_vs_codec=d
            )

        res = regroup({"first": item(4), "second": item(6)})
        self.assertEqual(res["flat"]["count"], 2)
        self.assertEqual(res["flat"]["model_vs_codec"], dict(mae=5, over16=0.05))

    def test_mismatched_input_refused_before_open(self):
        card = dict(
            key="flatP_1729",
            arm="flatP",
            seed=1729,
            dn=0.45,
            raw="../bad/output/c_flatP_1729_00001_.png",
        )
        for ref in ["M_flat.png", "P_flat.png"]:
            self.assertRaises(
                ValueError,
                add_pair,
                card,
                dict(seed=1729, denoise=0.45),
                None,
                ref,
                "flatP",
                None,
                {},
                None,
            )

    def test_explicit_opaque_required(self):
        parser = argparse.ArgumentParser()
        options(parser.add_subparsers(required=True))
        base = [
            "fix-surface",
            "--guides",
            "example",
            "--pose",
            "H",
            "--base",
            "cup.png",
        ]
        for extra in [[], ["--op"]]:
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertRaises(SystemExit, parser.parse_args, base + extra)
        self.assertTrue(parser.parse_args(base + ["--opaque"]).opaque)
