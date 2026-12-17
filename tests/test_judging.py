import unittest
from atelier.judging import (
    IDS,
    ORDER,
    CORE,
    CRITERIA,
    iou,
    targets,
    summarize,
    validate_rating,
)
from atelier.comparison import condensed, validate_notes


def review(arm="E", side="right", codes="Y" * 13):
    return {"codes": codes, "side": side, "boxes": targets(arm), "note": "fixture"}


class Grades(unittest.TestCase):
    def test_iou(self):
        self.assertEqual(iou([0, 0, 100, 100], [0, 0, 100, 100]), 1)
        self.assertEqual(iou([0, 0, 100, 100], [10, 0, 110, 100]), 0.8182)
        self.assertEqual(iou([0, 0, 100, 100], [100, 0, 110, 100]), 0)
        self.assertIsNone(iou(None, [0, 0, 10, 10]))

    def test_stable_mapping(self):
        self.assertEqual(len(ORDER), 18)
        self.assertEqual(len(set(IDS.values())), 18)
        self.assertEqual(len(CORE), 6)
        self.assertEqual(len(CRITERIA), 13)

    def test_layout_score_is_not_a_shape_pass(self):
        rates = {
            IDS["E_1729"]: review(codes="YYYN" + "Y" * 9),
            IDS["R_1729"]: review("R", "left"),
        }
        scores = summarize(rates)
        self.assertTrue(scores["pairs"]["1729"])
        self.assertEqual(scores["group"]["E"]["mean_paper_iou"], 1)
        self.assertEqual(scores["group"]["E"]["passed"], 0)
        self.assertEqual(scores["group"]["R"]["passed"], 1)

    def test_unknown_counts_in_denominator(self):
        r = review(codes="??????" + "N" * 7)
        r.update(side="unknown", boxes=[None, None])
        stats = summarize({IDS["C_3141"]: r})["group"]["C"]
        self.assertEqual(stats["n"], 1)
        self.assertFalse(stats["passed"])
        self.assertEqual(stats["counts"]["paper"], {"?": 1})

    def test_wrong_side_and_incomplete_pair(self):
        score = summarize(
            {IDS["R_1729"]: review(), IDS["E_1729"]: review(), IDS["E_3141"]: review()}
        )
        self.assertEqual(score["pairs"], {"1729": False})
        self.assertEqual(score["group"]["R"]["matched"], 0)
        self.assertEqual(score["group"]["R"]["mean_paper_iou"], 0)

    def test_bad_grades(self):
        for entry in [
            {"side": "left"},
            {"side": "x"},
            {"codes": "YY"},
            {"boxes": [[1, 2, 3, 4], None]},
            {"codes": "-" * 13},
            {"extra": False},
            {"boxes": [[0, 0, 1025, 2], None]},
        ]:
            with self.assertRaises(ValueError):
                validate_rating({**review(), **entry})

    def test_bound_ratings(self):
        k = IDS["E_1729"]
        items = [dict(code=k, sha256="abc")]
        self.assertIn(
            "E", validate_notes(items, {k: dict(review(), sha256="abc")})["group"]
        )
        for r in (
            {},
            {k: dict(review(), sha256="def")},
            {"OTHER": dict(review(), sha256="abc")},
        ):
            with self.assertRaises(ValueError):
                validate_notes(items, r)

    def test_spikes_survive_decimation(self):
        points = [
            dict(
                elapsed_s=i,
                nvml_used_mib=148 + i,
                rss_mib=3 if i == 2 else 0,
                private_mib=6,
                available_mib=10 - i,
            )
            for i in range(10)
        ]
        points = condensed(points, 2)
        self.assertEqual(points[0], [0, 4, 3, 6, 6])
        self.assertEqual(points[1], [5, 9, 0, 6, 1])
