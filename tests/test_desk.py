import json
import math
import random
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from atelier.canvas import read_ora, render
from atelier.common import LOCAL, read
from atelier.desk import load_scene, layout_workflow, export_project, mattes, layers
from atelier.geometry import (
    audit,
    check_fixtures,
    fixtures,
    propose_move,
    unproject,
    projected,
)
from atelier.stage import project, sample, rect, local_xy
from atelier.prompting import (
    plan,
    expected_layout,
    SEEDS,
    MARK,
    FULL,
    BOOK,
    SUMMARY,
    image_graph,
    text_graph,
    check_preview,
    ARMS,
)


class Rules(unittest.TestCase):
    def test_registered_fixtures(self):
        report = check_fixtures()
        self.assertEqual(report["correct"], report["total"])
        self.assertEqual(19, len(report["items"]))
        self.assertEqual(sum(i["expected"] is None for i in report["items"]), 5)

    def test_no_mutation(self):
        left = sample("left")
        left["bookmark"]["hole"]["x"] = 1
        self.assertEqual(sample()["bookmark"]["hole"]["x"], 22)
        self.assertEqual(sample("left")["bookmark"]["cx"], 88)

    def test_projection_inverse(self):
        rng = random.Random(322)
        scene = sample()
        for tilt in [0, 5, 22, 50, 65]:
            scene["camera"]["tilt"] = tilt
            for i in range(50):
                pt = (rng.uniform(0, 480), rng.uniform(0, 390))
                self.assertLess(
                    math.dist(pt, unproject(scene, *project(scene, *pt))), 1e-9
                )
        with self.assertRaises(ValueError):
            unproject(scene, 512, -3000)

    def test_scale_and_side(self):
        report = audit(sample())
        self.assertTrue(report["ok"])
        self.assertEqual(report["metrics"]["gap_mm"], 46)
        self.assertEqual(report["metrics"]["bookmark_support"], 1.0)
        self.assertEqual(report["canvas_boxes"]["book"], [96, 353, 680, 755])

    def test_tolerances(self):
        s = sample()
        s["bookmark"]["cx"] = 354
        self.assertTrue(audit(s)["ok"])
        s["bookmark"]["cx"] = 353.999
        self.assertIn("gap", audit(s)["violations"])
        s["bookmark"]["cx"] = 346
        self.assertNotIn("overlap", audit(s)["violations"])
        s["bookmark"]["cx"] = 345
        self.assertIn("overlap", audit(s)["violations"])

    def test_adjust_only_translation(self):
        s = sample()
        s["bookmark"]["cx"] = 290
        proposal = propose_move(s)
        self.assertTrue(audit(proposal)["ok"])
        self.assertEqual(s["bookmark"]["cx"], 290)
        proposal["bookmark"].update(cx=290, cy=196)
        self.assertEqual(s, proposal)
        s["bookmark"]["hole"]["x"] = 0
        self.assertIsNone(propose_move(s))

    def test_view_observation(self):
        s = sample()
        observed = {k: v for k, v in projected(s).items() if k in ("book", "bookmark")}
        a, b = observed["book"][0]
        observed["book"][0] = (a + 1, b)
        self.assertTrue(audit(s, observed)["ok"])
        observed["book"][0] = (a + 4, b)
        self.assertEqual(audit(s, observed)["violations"], ["perspective"])
        with self.assertRaises(ValueError):
            audit(s, {"book": []})

    def test_strict_shape(self):
        for value in (True, "100", 0, -2, None, [], math.nan, math.inf, 10**300):
            s = sample()
            s["bookmark"]["w"] = value
            with self.assertRaises(ValueError):
                audit(s)
        for over in (
            {"extra": 123},
            {"canvas": [1025, 1024]},
            {"canvas": [512, 9999]},
            {"side": "up"},
            {"schema": "no"},
            {"book": {}},
        ):
            with self.assertRaises(ValueError):
                audit({**sample(), **over})

    def test_randomized_geometry(self):
        rng = random.Random(2941)
        for _ in range(120):
            s = sample()
            s["bookmark"].update(
                cx=rng.uniform(-50, 550),
                cy=rng.uniform(-50, 440),
                angle=rng.uniform(-120, 120),
            )
            result = audit(s)
            corners = rect(s["bookmark"])
            self.assertEqual(
                result["checks"]["support"],
                all(0 <= x <= 480 and 0 <= y <= 390 for x, y in corners),
            )
            self.assertLessEqual(result["metrics"]["bookmark_support"], 1)
            self.assertGreaterEqual(result["metrics"]["gap_mm"], 0)
            self.assertEqual(result["ok"], not result["violations"])


class Graph(unittest.TestCase):
    def test_arms(self):
        entry = plan()
        self.assertEqual(set(entry["prompts"]), set(ARMS) | {"N"})
        self.assertEqual(FULL, " ".join([SUMMARY, BOOK, MARK]))
        self.assertNotIn("right", FULL)
        self.assertNotIn("left", FULL)
        self.assertNotIn("TextGenerate", json.dumps(text_graph("C")))
        self.assertEqual(text_graph("C")["6"]["inputs"]["text"], FULL)

    def test_exact_mirror(self):
        normal, mirror = expected_layout(sample()), expected_layout(sample("left"))
        self.assertEqual(normal["items"][1]["bbox"], [-115, 237, 187, 344])
        for i, a in enumerate(normal["items"]):
            y, x, b, r = a["bbox"]
            self.assertEqual(mirror["items"][i], dict(a, bbox=[y, -r, b, -x]))
        self.assertEqual(normal["summary"], mirror["summary"])

    def test_dimensions_and_order(self):
        s = sample()
        s["canvas"] = [1280, 832]
        s["camera"]["focal_px"] = 1500
        g = layout_workflow(s)
        self.assertEqual(g["11"]["inputs"]["character_boxes"], "")
        self.assertEqual(g["10"]["inputs"]["width"], 1280)
        self.assertEqual(g["4"]["inputs"]["height"], 832)
        self.assertEqual(g["11"]["inputs"]["element"], ["10", 2])
        self.assertEqual(g["6"]["inputs"]["text"], ["11", 0])
        self.assertEqual(len(g["10"]["inputs"]["editor_state"]["__value__"]), 2)
        for item in expected_layout(s)["items"]:
            self.assertEqual(item["label"], "object")
            y, x, b, r = item["bbox"]
            self.assertTrue(-416 <= y < b <= 416 and -640 <= x < r <= 640)

    def test_native_receipt(self):
        text = json.dumps(expected_layout(sample()))
        check_preview("E", {"12": {"text": [text]}})
        with self.assertRaises(ValueError):
            check_preview("R", {"12": {"text": [text]}})
        with self.assertRaises(KeyError):
            check_preview("R", {})

    def test_cache_only_paint(self):
        files = {k: "cond_" + k + "_00001_.safetensors" for k in (*ARMS, "N")}
        for code in ARMS:
            for seed in SEEDS:
                graph = image_graph(code, seed, files)
                self.assertNotIn("2", graph)
                self.assertEqual(graph["6"]["class_type"], "ConditioningLoader")
                self.assertEqual(graph["7"]["inputs"]["conditioning_name"], files["N"])
                self.assertEqual(graph["8"]["inputs"]["seed"], seed)
                self.assertEqual(graph["8"]["inputs"]["steps"], 25)
                self.assertEqual(graph["4"]["inputs"]["batch_size"], 1)
                self.assertEqual(graph["9"]["class_type"], "VAEDecodeTiled")
        with self.assertRaises(ValueError):
            image_graph("A", 1729, {**files, "A": "../x"})
        with self.assertRaises(ValueError):
            image_graph("unknown", 1729, files)
        with self.assertRaises(ValueError):
            image_graph("A", 1, files)

    def test_bad_drawing(self):
        for name, s, observed, flag in fixtures():
            if flag and not observed:
                with self.assertRaises(ValueError, msg=name):
                    layout_workflow(s)


class Raster(unittest.TestCase):
    def setUp(self):
        LOCAL.mkdir(exist_ok=True)
        directory = tempfile.TemporaryDirectory(dir=LOCAL)
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)

    def test_duplicate_and_size(self):
        p = self.path / "scene.json"
        p.write_text('{"book":1,"book":2}')
        with self.assertRaises(ValueError):
            load_scene(p)
        p.write_text(" " * 33000)
        with self.assertRaises(ValueError):
            load_scene(p)

    def test_invalid_draft_no_export(self):
        s = sample()
        s["bookmark"]["cx"] = 289
        report = export_project(s, self.path)
        self.assertFalse(report["ok"])
        self.assertFalse((self.path / "workflow.api.json").exists())
        self.assertTrue(audit(read(self.path / "suggestion.json"))["ok"])

    def test_masks_and_aperture(self):
        s = sample()
        ms = mattes(s)
        hole = np.asarray(ms["hole"]) > 0
        paper = np.asarray(ms["bookmark"]) > 0
        wood = np.asarray(ms["desk_visible"]) > 0
        self.assertGreater(hole.sum(), 150)
        self.assertFalse(np.any(hole & paper))
        self.assertTrue(np.all(wood[hole]))
        self.assertFalse(np.any(paper & wood))
        stack = layers(s)
        pt = project(s, *local_xy(s["bookmark"], 22, 14))
        pt = tuple(round(u) for u in pt)
        base = render(tuple(s["canvas"]), stack)
        self.assertEqual(stack[2].image.getpixel(pt)[3], 0)
        self.assertEqual(base.getpixel(pt), stack[-2].image.getpixel(pt))

    def test_layer_round_trip(self):
        s = sample("left")
        self.assertTrue(export_project(s, self.path)["ok"])
        size, stack = read_ora(self.path / "project.ora")
        self.assertEqual(len(stack), 8)
        self.assertEqual(
            [layer.visible for layer in stack], [False, False] + [True] * 6
        )
        with Image.open(self.path / "flat.png") as im:
            self.assertEqual(render(size, stack).tobytes(), im.tobytes())
        self.assertEqual(read(self.path / "layout.json"), expected_layout(s))
        self.assertEqual(read(self.path / "workflow.api.json"), layout_workflow(s))
