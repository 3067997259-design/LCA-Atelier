"""Additional offline regressions for the analysis tools. No weights or trial data."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from PIL import Image
import numpy as np

from atelier.ab.anchor_camera import native
from atelier.ab.anchor_transfer import interpolate
from atelier.ab.anchor_trial import measure
from atelier.ab.atlas import entries, group
from atelier.ab.display import data_paths
from atelier.ab.inheritance import blend, tally, stats
from atelier.ab.reslot import MOUTH, BASE, stamp, change, apply, roundtrip
from atelier.ab.revisions import Edition, record, rebind, witness
from atelier.ab.stability import check_bounds, contract, diameter, transport, follow
from atelier.ab.whole_strokes import propose
from atelier.canvas import Layer, render


class MaskTest(unittest.TestCase):
    def setUp(self):
        self.mask = np.array([[0, 17, 255], [128, 224, 255]], np.uint8)
        self.keep = self.mask == 0
        self.solve = self.mask == 255

    def test_fully_specified_support(self):
        self.assertTrue(check_bounds(self.mask, self.keep, self.solve)["eligible"])
        self.assertEqual(check_bounds(self.mask, self.keep, self.solve)["requested_replacement"], 2)
        for y, x, v in [(0, 0, 1), (0, 2, 254)]:
            m = self.mask.copy()
            m[y, x] = v
            self.assertFalse(check_bounds(m, self.keep, self.solve)["eligible"])

    def test_invalid_requests_do_not_pass(self):
        with self.assertRaises(RuntimeError):
            check_bounds(self.mask, self.keep, self.keep)
        with self.assertRaises(RuntimeError):
            check_bounds(self.mask, self.keep, self.solve[:1])
        with self.assertRaises(RuntimeError):
            check_bounds(self.mask, self.keep, np.zeros_like(self.keep))
        with self.assertRaises(RuntimeError):
            check_bounds(self.mask.astype(float), self.keep, self.solve)
        with self.assertRaises(RuntimeError):
            check_bounds(self.mask, self.keep.astype(np.uint8), self.solve)

    def test_disk_contract(self):
        with TemporaryDirectory() as t:
            a, b, c = [Path(t) / (x + ".png") for x in ("a", "b", "c")]
            Image.fromarray(self.mask).save(a)
            Image.fromarray(self.keep).save(b)
            Image.fromarray(self.solve).save(c)
            self.assertTrue(contract(a, b, c)["eligible"])
            with self.assertRaises(RuntimeError):
                contract(a, a, c)
            with self.assertRaises(RuntimeError):
                contract(a, b, b)

    def test_soft_weights_are_not_source_pixels(self):
        row = tally(self.mask < 255, self.mask)
        self.assertEqual(row["locked"], 1)
        self.assertEqual(row["pixels"], 4)
        self.assertEqual(row["max_prediction"], 0)
        with self.assertRaises(RuntimeError):
            tally(self.mask < 0, self.mask)

    def test_paste_is_exactly_equivalent_at_all_levels(self):
        z = np.arange(256, dtype=np.uint8).reshape(16, 16)
        under = np.stack((z, 255 - z, np.full_like(z, 243)), axis=2)
        over = np.stack((255 - z, z, np.full_like(z, 197)), axis=2)
        im = Image.composite(Image.fromarray(over), Image.fromarray(under), Image.fromarray(z))
        self.assertTrue(np.array_equal(blend(over, under, z), np.array(im)))

    def test_delta_is_strictly_above(self):
        q = stats(np.array([0, 1, 8, 9, 32, 33], np.uint8))
        self.assertEqual((q["changed"], q["over_8"], q["over_32"]), (5, 3, 1))


class TransportTest(unittest.TestCase):
    def setUp(self):
        self.xy = np.array([[0.0, 0.0], [2.0, 0.0], [0.0, 3.0]])
        self.targets = np.array([self.xy, self.xy + [3, 4], self.xy + [3, -4]])

    def test_shared_coordinate(self):
        q = [[0.5, 1.5], [0.0, 3.0], [2.0, 3.0]]
        p, w = transport(q, self.xy, self.targets)
        self.assertTrue(np.allclose(p[:, 0], q))
        self.assertTrue(np.allclose(w[0], [0.25, 0.25, 0.5]))
        self.assertLess(np.min(w[-1]), 0)
        self.assertTrue(np.allclose(diameter(p), [8.0, 8.0, 8.0]))

    def test_one_existing_anchor_only(self):
        p, _ = transport([[0.5, 1.5], [1.0, 0.0]], self.xy, self.targets)
        ok = np.ones(2, bool)
        fake = dict(points=p, eligible=ok, common=ok, unique=ok, interior=ok, covered=ok)
        q = follow(fake, ok, self.targets[:, 0, :])
        self.assertAlmostEqual(q["max"], 0)
        self.assertEqual(q["counts"]["1"]["conservative"], 2)

    def test_degenerate_triangles_or_nonfinite(self):
        with self.assertRaises(RuntimeError):
            transport([[1, 2]], np.zeros((3, 2)), self.targets)
        with self.assertRaises(RuntimeError):
            transport([[np.nan, 2]], self.xy, self.targets)
        with self.assertRaises(RuntimeError):
            diameter(np.zeros((1, 1, 2)))

    def test_half_pixel_resize_and_subpixel_warp(self):
        for size in (300, 450, 1024):
            corner = [(1024 - size) / 2 + (0.5 + c) * size / 300 - 0.5 for c in (0, 299)]
            self.assertTrue(np.allclose(native(corner, size), [0, 299]))
        self.assertIsNone(native(None, 300))
        self.assertEqual(interpolate(np.array([[1.0, 3.0], [4.0, 6.0]]), 0.25, 0.5), 3.0)

    def test_abstentions_are_never_hits(self):
        rows = [
            dict(head=k, pose=str(j), errors={"m": v})
            for k, vv in [("a", [2.0, 4.0]), ("b", [None, 8.0, 8.1])]
            for j, v in enumerate(vv)
        ]
        q = measure(rows, "m")
        self.assertEqual([q[k] for k in ("within_2", "within_4", "over_8", "missed")], [1, 2, 1, 1])
        self.assertEqual(q["all_within_4"], ["a"])
        self.assertIsNone(measure([rows[2]], "m")["max"])


class ConnectedInkTest(unittest.TestCase):
    def test_cut_from_long_connected_line_never_qualifies(self):
        ink = np.zeros((60, 100), bool)
        ink[40, 0:33] = 1
        ink[33:35, 41:48] = 1
        ink[33, 35:37] = 1
        roi = np.zeros_like(ink)
        roi[29:41, 29:54] = 1
        core, sides, records = propose(ink, roi, 80.0)
        self.assertEqual(int(core.sum()), 14)
        self.assertEqual(int(sides.sum()), 2)
        self.assertFalse((core | sides)[40].any())
        self.assertTrue(any(v["within"] == 4 and v["full_pixels"] == 33 for v in records))

    def test_single_interior_speck_needs_support(self):
        ink = np.zeros((60, 60), bool)
        ink[30, 29:31] = True
        a, b, _ = propose(ink, np.ones_like(ink), 96)
        self.assertFalse((a | b).any())
        with self.assertRaises(RuntimeError):
            propose(ink, np.ones_like(ink, dtype=np.uint8), 96)


class RevisionTest(unittest.TestCase):
    def setUp(self):
        self.a = Edition("head", "X", "1", "aa", "p1", {"see": ("lids",)}, {"see": "r"})
        self.b = Edition(
            "head",
            "X",
            "2",
            "ab",
            "p2",
            {"see": ("base", "lids"), "more": ("lid",)},
            {"see": "s", "more": "t"},
        )
        self.chain = {"1": self.a, "2": self.b}
        self.ticket = record(self.a, "see")

    def test_rebind_uses_target_recipe_and_returns(self):
        b = rebind(self.ticket, self.a, self.b, self.chain)
        self.assertEqual(b.enabled, ("base", "lids"))
        self.assertEqual(rebind(b, self.b, self.a, self.chain), self.ticket)

    def test_old_or_inconsistent_tickets_declined(self):
        for params in [
            {"actor": "wrong"},
            {"label": "Y"},
            {"archive": "bb"},
            {"parent": "p2"},
            {"enabled": ("x",)},
            {"cue": "more"},
        ]:
            with self.subTest(params=params), self.assertRaises(ValueError):
                rebind(replace(self.ticket, **params), self.a, self.b, self.chain)
        with self.assertRaises(ValueError):
            rebind(record(self.b, "more"), self.b, self.a, self.chain)
        with self.assertRaises(ValueError):
            rebind(self.ticket, self.a, replace(self.b, label="Y"), self.chain)

    def test_lower_bound_uses_only_certainly_uncovered_pixels(self):
        a = Image.new("RGBA", (4, 4), "white")
        b = Image.new("RGBA", (4, 4), "black")
        item = Image.new("RGBA", (2, 2), (0, 0, 0, 1))
        r = SimpleNamespace(layers={"parent": Layer("parent", a), "pin": Layer("pin", item, 2, 0)})
        self.assertEqual(witness(r, ["needed"], ["pin"], b), 12)
        self.assertEqual(witness(r, [], ["pin"], b), 0)


class ReassignmentTest(unittest.TestCase):
    def setUp(self):
        self.size = (5, 4)
        self.dark = [12, 24, 31, 255]
        self.empty = [10, 23, 1, 0]
        self.layers = [
            Layer(MOUTH, Image.new("RGBA", (1, 1), tuple(self.dark)), 1, 2),
            Layer(BASE, Image.new("RGBA", self.size, tuple(self.empty))),
        ]
        self.site = dict(
            xy=[1, 2],
            before={MOUTH: self.dark, BASE: self.empty},
            after={MOUTH: [12, 24, 31, 0], BASE: self.dark},
        )
        after = change(self.size, self.layers, [self.site])
        self.patch = {
            "from": stamp(self.size, self.layers),
            "to": stamp(self.size, after),
            "edits": [self.site],
        }

    def test_preserve_invisible_rgb_and_round_trip(self):
        updated = apply(self.size, self.layers, self.patch)
        reopened, flat = roundtrip(self.size, updated)
        self.assertEqual(flat.tobytes(), render(self.size, self.layers).tobytes())
        restored = apply(self.size, reopened, self.patch, True)
        self.assertEqual(stamp(self.size, restored), self.patch["from"])
        self.assertEqual(restored[1].image.getpixel((1, 2)), tuple(self.empty))
        with self.assertRaises(RuntimeError):
            apply(self.size, reopened, self.patch)

    def test_conflicting_overpaint_shadow_and_duplicate_refused(self):
        old = stamp(self.size, self.layers)
        with self.assertRaises(RuntimeError):
            change(self.size, self.layers, [self.site, self.site])
        cover = Layer("fringe", Image.new("RGBA", self.size, (0, 0, 0, 1)))
        with self.assertRaises(RuntimeError):
            change(self.size, [cover, *self.layers], [self.site])
        with self.assertRaises(RuntimeError):
            change(
                self.size,
                self.layers,
                [dict(self.site, after={MOUTH: [12, 24, 31, 0], BASE: [12, 24, 3, 255]})],
            )
        self.assertEqual(stamp(self.size, self.layers), old)


class CatalogueTest(unittest.TestCase):
    def test_originals_and_proofs_are_separate(self):
        with TemporaryDirectory() as root:
            d = Path(root)
            for path in (
                "page-tests/demo.png",
                "review/thumb/abc.png",
                "exploration/grip-01/test.png",
                "x.ora",
                "base.PNG",
                "a.txt",
            ):
                p = d / path
                p.parent.mkdir(parents=True, exist_ok=True)
                p.touch()
            self.assertEqual(
                {p.as_posix() for p in entries(d)}, {"base.PNG", "x.ora", "exploration/grip-01/test.png"}
            )
            self.assertEqual(group(Path("exploration/grip-01/test.png")), "extra-prop")

    def test_all_view_and_comparison_links_collected(self):
        obj = {
            "parts": [
                {"src": "a", "baselines": {"1": "b"}},
                {"views": {"2": "c"}},
                {"files": {"more": "d"}},
            ],
            "log": {"a": "e", "b": "f"},
        }
        self.assertEqual(set(data_paths(obj)), set("abcdef"))


if __name__ == "__main__":
    unittest.main()
