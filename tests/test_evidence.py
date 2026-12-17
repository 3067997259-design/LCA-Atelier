import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from copy import deepcopy
import numpy as np

from atelier.common import LOCAL, read, save
from atelier.evidence import (
    template_audit,
    load_condition,
    study_graphs,
    check_original,
)
from atelier.prompting import text_graph, image_graph
from atelier.stress import stress_cases, summary, separate_axis
from atelier.stage import sample
from atelier.statistics02 import perturbations, outcomes
from atelier.judging import targets, IDS, summarize
from atelier.comparison import extract_timing


def tensors(x=None, mask=None, extra=b""):
    a = np.ones((1, 2, 4096), dtype="<f4") if x is None else x
    b = np.ones((1, 2), dtype="<i8") if mask is None else mask
    payload = a.tobytes() + b.tobytes() + extra
    header = {
        "__metadata__": {"conditioning_options": "{}"},
        "conditioning": dict(
            dtype="F32", shape=list(a.shape), data_offsets=[0, a.nbytes]
        ),
        "attention_mask": dict(
            dtype="I64",
            shape=list(b.shape),
            data_offsets=[a.nbytes, a.nbytes + b.nbytes],
        ),
    }
    blob = json.dumps(header).encode("utf8")
    return len(blob).to_bytes(8, "little") + blob + payload


class Evidence(unittest.TestCase):
    def test_capture_wiring(self):
        data = template_audit()
        self.assertEqual(len(data), 2)
        for item in data.values():
            ctl = item["connected"]
            self.assertEqual(ctl["enhancer"]["on"], "TextGenerateV2")
            self.assertEqual(ctl["enhancer"]["off"], "PrimitiveStringMultiline")
            self.assertEqual(ctl["slg"]["off"], "UNETLoader")
            self.assertEqual(ctl["slg"]["on"], "SkipLayerGuidanceDiTSimple")
            self.assertGreater(ctl["instruction_length"], 5000)
            self.assertFalse(ctl["enhancer"]["enabled"])
            self.assertTrue(ctl["slg"]["enabled"])
            self.assertTrue(ctl["shared_loader"])

    def test_mirror(self):
        d = study_graphs()
        self.assertTrue(d["mirror_only"])
        self.assertFalse(d["slg"])
        self.assertFalse(d["automatic_enhancer"])
        self.assertEqual(d["tag_count"], 22)
        self.assertIn("ConditioningLoader", d["paint_nodes"])

    def test_archive_guard(self):
        g = image_graph(
            "A",
            1729,
            {"A": "cond_A_00001_.safetensors", "N": "cond_N_00001_.safetensors"},
        )
        g["2"] = text_graph("A")["2"]
        g["6"] = text_graph("A")["6"]
        g["7"] = text_graph("N")["6"]
        g["5"]["inputs"]["filename_prefix"] = "atelier_moss_1729"
        check_original(g, 1729)
        for k, field, v in [
            ("9", "tile_size", 512),
            ("8", "cfg", 3.0),
            ("7", "text", "test"),
        ]:
            other = deepcopy(g)
            other[k]["inputs"][field] = v
            with self.assertRaises(ValueError):
                check_original(other, 1729)

    def test_cache_numeric_contents(self):
        with TemporaryDirectory(dir=LOCAL) as work:
            p = Path(work) / "test.safetensors"
            p.write_bytes(tensors())
            x, m = load_condition(p)
            self.assertEqual(x.shape, (2, 4096))
            self.assertEqual(int(m.sum()), 2)
            nan = np.ones((1, 2, 4096), dtype="<f4")
            nan[0, 1, 120] = np.nan
            for bad in (
                b"x",
                tensors(nan),
                tensors(mask=np.zeros((1, 2), dtype="<i8")),
                tensors(mask=np.array([[0, 2]])),
                tensors(extra=b"x"),
                tensors(np.zeros((1, 2, 4096), dtype="<f4")),
                tensors()[:-1],
            ):
                p.write_bytes(bad)
                with self.assertRaises(ValueError):
                    load_condition(p)

    def test_time_guard(self):
        tag = "C_1729"
        base = [
            dict(node=n, event="executing", s=s)
            for n, s in [("8", 1), ("9", 26), ("5", 29)]
        ]
        steps = [
            dict(node="8", event="progress", value=i, s=i + 1) for i in range(1, 26)
        ]
        trace = [dict(job=tag, elapsed_s=i, gpu_pct=80) for i in range(31)]
        with TemporaryDirectory(dir=LOCAL) as work:
            p = Path(work)
            f = p / (tag + ".events.json")
            save(f, base + steps)
            info = dict(tag=tag, pre_s=1, sample_s=25, vae_s=3)
            row = extract_timing(p, info, trace)
            self.assertEqual(row["median_gpu"], 80)
            self.assertEqual(row["steps_s"], [1] * 25)
            with self.assertRaises(ValueError):
                extract_timing(p, dict(info, sample_s=26), trace)
            with self.assertRaises(ValueError):
                extract_timing(p, info, [])
            swapped = base + list(reversed(steps))
            f.write_text(json.dumps(swapped), encoding="utf8")
            with self.assertRaises(ValueError):
                extract_timing(p, info, trace)
            self.assertEqual(read(f), swapped)


class MatchedAnalysis(unittest.TestCase):
    @staticmethod
    def note(arm, code="Y" * 13):
        return dict(
            codes=code,
            side="right" if arm == "E" else "left",
            boxes=targets(arm),
            note="synthetic",
        )

    def test_expected_motion(self):
        data = {IDS[a + "_1729"]: self.note(a) for a in ("E", "R")}
        result = outcomes(summarize(data))
        self.assertEqual(result["mirror"]["1729"]["normalized"], [1, 1])
        self.assertEqual(result["layout"]["E_1729"]["width_scale"], [1, 1])
        self.assertEqual(
            result["layout"]["R_1729"]["center_delta_xy"], [[0, 0], [0, 0]]
        )

    def test_missing_motion(self):
        missing = dict(
            codes="YY?????" + "?" * 6,
            side="unknown",
            boxes=[targets("R")[0], None],
            note="",
        )
        reports = summarize({IDS["E_1729"]: self.note("E"), IDS["R_1729"]: missing})
        out = outcomes(reports)
        self.assertEqual(out["mirror"]["1729"]["normalized"], [1, None])
        self.assertFalse(out["mirror"]["1729"]["both_correct"])
        self.assertIsNone(out["layout"]["R_1729"]["height_scale"][1])
        self.assertEqual(out["contrasts"]["E_R"]["1729"]["gains"], [])
        self.assertIn("paper", out["contrasts"]["E_R"]["1729"]["uncertain"])

    def test_uncertainty_is_not_a_new_ground_truth(self):
        box = [200, 250, 320, 550]
        x = perturbations(box, box)
        self.assertLess(x[0], 1)
        self.assertEqual(x[1], 1)
        self.assertIsNone(perturbations(None, box))

    def test_separate_axis(self):
        s = sample()
        self.assertTrue(separate_axis(s["book"], s["bookmark"]))
        s["bookmark"].update(cx=150, angle=-62)
        self.assertFalse(separate_axis(s["book"], s["bookmark"]))

    def test_small_control_generation(self):
        stats = summary(list(stress_cases(4)))
        self.assertEqual(stats["correct"], 40)
        self.assertEqual(stats["positive"], 4)
        self.assertEqual(stats["valid_moves"], 4)
