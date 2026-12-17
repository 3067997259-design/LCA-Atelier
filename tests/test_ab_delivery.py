"""Small synthetic checks for replay evidence and hand-off. No trial files."""

import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from atelier.ab import closeout as close
from atelier.ab import move_probe as motion
from atelier.ab.move_trial import compute, points, summary
from atelier.ab import pair_probe as combo
from atelier.ab.pair_trial import grade, group
from atelier.ab.rectangle import measure
from atelier.ab.scale_proof import delta, palette
from atelier.ab.inspection import Tags, local
from atelier.ab.face_check import compare
from atelier.ab.portable import replay_records


class FlatFrames(unittest.TestCase):
    def setUp(self):
        a = np.full((24, 26, 4), 120, np.uint8)
        a[..., 3] = 255
        e = a.copy()
        e[2, 5, 1] = 14
        m = a.copy()
        m[19, 4, 0] = 222
        both = e.copy()
        both[19, 4, 0] = 222
        self.cues = a, e, m, both
        self.flat = {(0, 0): a, (1, 0): e, (0, 1): m}

    def test_three_known_frames(self):
        data = combo.evaluate(self.flat, (2, 2))
        self.assertEqual(data["supports"]["overlap"], 0)
        self.assertEqual(len(data["held"]), 1)
        answer = data["held"][0]
        self.assertEqual(answer["links"], 3)
        for key in ("room", "tight", "path"):
            self.assertEqual(answer[key], combo.pixels(self.cues[3]))

    def test_independent_delta_identity(self):
        witness = measure(self.cues, self.cues, self.cues)
        self.assertEqual(witness["wrong"], 0)
        self.assertEqual(witness["overlap"], 0)
        self.cues[3][4, 7, 2] = 10
        self.assertEqual(measure(self.cues, self.cues, self.cues)["wrong"], 1)

    def test_mouth_delta_from_other_edition(self):
        swapped = [t.copy() for t in self.cues]
        swapped[2][19, 6] = swapped[2][19, 4]
        swapped[2][19, 4] = swapped[0][19, 4]
        result = measure(self.cues, swapped, self.cues)
        self.assertEqual((result["wrong"], result["over8"]), (2, 2))

    def test_addition_does_not_wrap(self):
        self.flat[0, 1][2, 5, 1] = 12
        data = combo.evaluate(self.flat, (2, 2))
        self.assertEqual(data["supports"]["overlap"], 1)
        self.assertIsNone(data["held"][0]["path"])

    def test_unknown_is_not_match(self):
        result = combo.estimate(self.flat, (2, 2), combo.coverage(self.flat)[1])
        item = grade(combo.pixels(self.cues[3]), dict(pair=[2, 2], **result), set())
        self.assertFalse(item["present"])
        self.assertEqual(group([item])["results"]["fallback"], {"unknown": 1})

    def test_disconnected_graph_distinct_from_missing(self):
        table = dict(self.flat)
        table[2, 2] = self.cues[3]
        step = combo.estimate(table, (2, 1), combo.coverage(table)[1])
        self.assertTrue(all(step["present"]))
        self.assertIsNone(step["path"])
        self.assertIsNotNone(step["room"])

    def test_reject_exposed_answer(self):
        with self.assertRaises(ValueError):
            combo.estimate(self.flat, (0, 1), np.ones((24, 26), bool))
        with self.assertRaises(ValueError):
            combo.evaluate(self.flat, (1, 1))

    def test_boundary_padding(self):
        support = np.zeros((8, 7), bool)
        self.assertIsNone(combo.bounds(support))
        support[0:4, 6] = True
        self.assertEqual(combo.bounds(support, 0.25), (5, 0, 7, 5))

    def test_too_tight_misses_edge(self):
        original = self.cues[0]
        new = self.cues[1].copy()
        new[19, 5, 0] = 64
        new[19, 4, 0] = 180
        data = dict(self.flat)
        data[2, 2] = new
        report = combo.estimate(data, (0, 2), combo.coverage(data)[1])
        answer = original.copy()
        answer[19, 4:6] = new[19, 4:6]
        self.assertEqual(report["room"], combo.pixels(answer))
        self.assertNotEqual(report["tight"], report["room"])

    def test_classify_fallback_without_reading_truth(self):
        e = dict(pair=(0, 1), present=[True, True], links=3, path="wrong", room="ok", tight=None)
        self.assertEqual(grade("ok", e, set())["results"]["fallback"], "mismatch")
        e["path"] = None
        self.assertEqual(grade("ok", e, {"ok"})["results"]["fallback"], "exact")
        self.assertTrue(grade("ok", e, {"ok"})["known_pixels"])


class ShiftMeasurement(unittest.TestCase):
    def setUp(self):
        r = np.random.default_rng(119)
        self.a = np.zeros((134, 134, 4), np.uint8)
        self.a[60:80, 20:56] = r.integers(5, 245, size=(20, 36, 4), dtype=np.uint8)
        self.a[..., 3] = 255
        self.gesture = self.a.copy()
        self.gesture[64:70, 23:40, :3] += 6
        self.b = np.roll(self.a, 7, axis=1)
        self.truth = np.roll(self.gesture, 7, axis=1)
        self.query = motion.propose(self.a, self.b, self.gesture)
        self.coords = points(self.a, self.b, self.gesture, self.query)
        self.keep = np.zeros(self.a.shape[:2], bool)

    def test_registered_improves_translation(self):
        self.assertEqual(self.query["parts"][0]["offset"], [7, 0])
        info = compute(self.a, self.b, self.gesture, self.coords, self.truth, self.keep)
        self.assertGreater(info["copy"]["wrong"], 0)
        self.assertEqual(info["move_copy"]["wrong"], 0)
        self.assertEqual(info["move_add"]["ratio"], 0)

    def test_registered_protection(self):
        self.keep[66, 23] = True
        data = compute(self.a, self.b, self.gesture, self.coords, self.truth, self.keep)
        self.assertEqual(data["move_copy"]["protected"], 0)
        self.assertEqual(data["copy"]["protected"], 1)

    def test_bad_transfer_refused(self):
        self.b[2, 2, 1] = 7
        with self.assertRaises(RuntimeError):
            points(self.a, self.b, self.gesture, self.query)
        with self.assertRaises(ValueError):
            motion.difference(self.a, self.b[..., 0])

    def test_cannot_score_idle_target(self):
        with self.assertRaises(RuntimeError):
            compute(self.a, self.b, self.gesture, self.coords, self.b, self.keep)

    def test_duplicate_movement_sites_abstain(self):
        y, x, yy, xx = self.coords
        yy[2], xx[2] = yy[0], xx[0]
        row = compute(self.a, self.b, self.gesture, (y, x, yy, xx), self.truth, self.keep)
        self.assertIsNone(row["move_copy"])
        self.assertEqual(summary([row])["move_copy"]["valid"], 0)
        self.assertIsNone(summary([row])["move_copy"]["median_ratio"])


class RasterMeasurements(unittest.TestCase):
    def test_inclusive_difference(self):
        img = np.zeros((1, 5, 3), np.uint8)
        other = img.copy()
        img[0, :, 1] = [0, 8, 16, 32, 255]
        self.assertEqual(
            delta(img, other),
            dict(width=5, height=1, maximum=255, touched=4, g8=4, g16=3, g32=2, total=311),
        )
        self.assertEqual(delta(img, other), delta(other, img))
        with self.assertRaises(RuntimeError):
            delta(img.astype(float), other)

    def test_render_hidden_pixels_on_white(self):
        plane = Image.new("RGBA", (3, 1), (1, 2, 3, 0))
        plane.putpixel((2, 0), (7, 8, 9, 255))
        case = palette(plane)
        self.assertEqual(case.getpixel((0, 0)), (255, 255, 255))
        self.assertEqual(case.getpixel((2, 0)), (7, 8, 9))

    def test_strict_difference_at_eye_coordinates(self):
        sample = np.zeros((6, 8, 3), np.uint8)
        moved = sample.copy()
        moved[0, 2:5, 1] = [8, 9, 33]
        x, y = np.arange(4), np.zeros(4, int)
        proof = compare(sample, moved, x, y, 2)
        self.assertEqual(proof, dict(samples=4, exact=1, above_8=2, above_32=1, peak=33))
        with self.assertRaises(RuntimeError):
            compare(sample, moved, x, y, -1)


class IndependentCheck(unittest.TestCase):
    def setUp(self):
        self.log = [
            dict(phase="worker", folder="trial", pid=88),
            dict(phase="debit", attempt="one"),
            dict(phase="accepted", attempt="one"),
            dict(phase="success", attempt="one"),
            dict(phase="closed", folder="trial", status="complete", guard=False, sha256="abc"),
        ]
        self.stage = dict(oras=[dict(path="art.ora", diff_pixels=0)], closed=1)
        self.end = dict(
            workers=[dict(folder="trial", backend=dict(pid=88))],
            receipts=1,
            events="e",
            machine="m",
            observer=dict(last=dict(closed=True)),
        )
        self.hashes = {
            "attempts/trial/SHA256.json": "abc",
            "events.jsonl": "e",
            "machine.jsonl": "m",
            "art.ora": "one",
            "verification/release-01/inspection.json": "a",
            "review/contents.json": "b",
            "report.md": "c",
        }

    def verify(self):
        replay_records(self.log, self.stage, self.end, self.hashes)

    def test_cross_links(self):
        self.verify()
        self.hashes["another.ora"] = "two"
        with self.assertRaises(ValueError):
            self.verify()

    def test_incomplete_receipt(self):
        self.log.pop(2)
        with self.assertRaises(ValueError):
            self.verify()

    def test_incomplete_stop(self):
        self.end["observer"]["last"]["closed"] = False
        with self.assertRaises(ValueError):
            self.verify()

    def test_interrupted_backend(self):
        self.log[-1]["guard"] = True
        with self.assertRaises(ValueError):
            self.verify()


class ShutdownAndLinks(unittest.TestCase):
    def test_pid_reuse(self):
        self.assertEqual(close.classify(None, 101), "absent")
        self.assertEqual(close.classify(103, 101), "pid_reused")
        for when in [22, 101, 101.2, 102]:
            with patch.object(close, "birth", return_value=when), self.assertRaises(RuntimeError):
                close.disposition(88, 101)

    def test_preflight_is_not_a_technical_retry(self):
        before = dict(phase="preflight", stamp=10, machine=dict(ready=False))
        hold = dict(phase="series_return", stamp=11, key="shot", exitcode=1)
        gate = dict(phase="preflight", stamp=12, machine=dict(ready=True))
        paid = dict(phase="debit", ordinal=1, key="shot", stamp=14, at="later")
        self.assertEqual(len(close.held_before_debit([before, hold, gate, paid])), 1)
        for bad in (
            [hold, gate, paid],
            [before, hold, paid],
            [gate, hold, gate, paid],
            [before, hold, gate, paid, paid],
        ):
            with self.assertRaises(RuntimeError):
                close.held_before_debit(bad)

    def test_report_links_stay_local(self):
        self.assertEqual(local("four%20frames/a.png#p4"), "four frames/a.png")
        self.assertEqual(local("#chapter"), "")
        for link in (
            "//no",
            "../other",
            "file:///folder",
            "https://host/photo",
            "%2e%2e/out",
            "%5Cserver",
            "C%3A/path",
            "a.png?q=1",
            "%2Ftmp/x",
        ):
            with self.assertRaises(RuntimeError):
                local(link)

    def test_link_inventory(self):
        page = Tags()
        page.feed('<figure id="sample"><a href="a%20b"><img alt="a b" src="c.png"></a></figure>')
        page.feed('<script id="record" type="application/json">{"n":3}</script>')
        self.assertEqual(page.body, ['{"n":3}'])
        self.assertEqual(page.figures, [[("a", "a b", ""), ("img", "c.png", "a b")]])
        with self.assertRaises(RuntimeError):
            page.feed('<div id="sample"></div>')


if __name__ == "__main__":
    unittest.main()
