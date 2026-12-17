import tempfile
from pathlib import Path
import unittest
from dataclasses import replace
from PIL import Image

from atelier.ab.replay import Action, Conflict, compose, reopen, retry_pair, pixel_sha
from atelier.ab.plates import save_ora
from atelier.canvas import read_ora


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.base = Image.new("RGBA", (250, 250), (232, 216, 198, 255))
        bits = []
        for key, a, slots in (
            ("lift", (11, 12, 80, 22), ("eye",)),
            ("blink", (18, 10, 82, 37), ("eye",)),
            ("line", (33, 98, 41, 122), ("mouth",)),
            ("smile", (15, 113, 140, 141), ("mouth",)),
        ):
            layer = Image.new("RGBA", self.base.size)
            layer.paste((115, 101, 104, 118), a)
            bits.append(Action(key, pixel_sha(self.base), layer, slots))
        self.lift, self.blink, self.line, self.smile = bits

    def test_wrong_base(self):
        other = self.base.copy()
        other.putpixel((15, 160), (0, 0, 0, 0))
        with self.assertRaisesRegex(Conflict, "wrong parent"):
            compose(other, [self.lift])

    def test_transparent_source_rgb(self):
        with tempfile.TemporaryDirectory() as t:
            plane = Image.new("RGBA", self.base.size, (51, 20, 91, 0))
            plane.putpixel((20, 11), (33, 42, 57, 225))
            save_ora(Path(t), "original", [("parent", self.base), ("ink", plane)], full_extent=("ink",))
            _, opened = read_ora(Path(t) / "original.ora")
            self.assertEqual(pixel_sha(plane), pixel_sha(opened[0].image))

    def test_semantic_overlap(self):
        with self.assertRaisesRegex(Conflict, "exclusive eye"):
            compose(self.base, [self.blink, self.lift])
        with self.assertRaisesRegex(Conflict, "exclusive mouth"):
            compose(self.base, [self.smile, self.line])

    def test_unrelated_overlap(self):
        with self.assertRaisesRegex(Conflict, "overlap"):
            compose(self.base, [self.blink, replace(self.lift, occupies=("bangs",))])

    def test_order(self):
        self.assertEqual(
            pixel_sha(compose(self.base, [self.blink, self.smile])),
            pixel_sha(compose(self.base, [self.smile, self.blink])),
        )

    def test_prior_layer_is_authority(self):
        with tempfile.TemporaryDirectory() as t:
            x = Path(t)
            for a in [self.lift, self.blink]:
                p = save_ora(
                    x,
                    a.label,
                    [
                        ("parent", self.base),
                        ("proposal", self.smile.paint, False),
                        ("requested edit", a.paint),
                    ],
                )
                (x / (a.label + ".png")).unlink()
                base, motion, redone = reopen(x / (a.label + ".ora"))
                self.assertEqual(pixel_sha(base), pixel_sha(self.base))
                self.assertEqual(pixel_sha(motion.paint), pixel_sha(a.paint))
                self.assertEqual(pixel_sha(p), pixel_sha(redone))
            r = retry_pair(x / "lift.ora", x / "blink.ora")
            self.assertEqual(r["initial"], r["restored"])
            self.assertGreater(r["between"], 0)
