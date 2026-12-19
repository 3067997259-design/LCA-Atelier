"""Regression coverage for the offline postcard operator, independent of the scheduler."""

from io import BytesIO
from pathlib import Path
import random
import sys
import unittest
from unittest.mock import patch

from PIL import Image, ImageChops

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier2.drawing import font_paths, render_card, _scene  # noqa: E402
from atelier2.illustrations.caption import _layout, _WIDTH  # noqa: E402


REFERENCES = ("qingxi-q2", "library-wide")
SWATCHES = ("#429E9D", "#A95B44")
CARD = "以桃子的视角，看到晴汐踮着脚尖够书架上的书。"


class PostcardTests(unittest.TestCase):
    def test_deterministic_png_round_trip(self):
        state = random.getstate()
        first = render_card(CARD)
        self.assertEqual((first.mode, first.size), ("RGB", (1200, 768)))
        png = BytesIO()
        first.save(png, "PNG")
        first.paste("red", (0, 0, 1200, 768))
        with Image.open(png) as original:
            self.assertEqual(original.format, "PNG")
            self.assertEqual(original.tobytes(), render_card(CARD).tobytes())
        self.assertEqual(random.getstate(), state)

    def test_short_code_has_visible_pixels_even_at_the_end(self):
        title = "标题" + "中" * 110 + " A-7340"
        self.assertEqual(len(title + "X"), 120)
        first = render_card(title + "X")
        second = render_card(title + "Y")
        changed = ImageChops.difference(first, second).getbbox()
        self.assertIsNotNone(changed)
        self.assertGreaterEqual(changed[0], 160)
        self.assertGreaterEqual(changed[1], 608)
        self.assertLess(changed[2], first.width-15)
        self.assertLess(changed[3], first.height-8)

    def test_layout_keeps_every_character(self):
        path, = font_paths()
        for text in ("晴汐\n图书馆 07-31", "终" * 113 + "A-2Q9_1", "路" * 120,
                     "A" * 120, "🌠" * 120, "【原稿第 0007 版】" * 9,
                     "长句中的换行\n" * 15, "月亮\r\n井号#\t测试"):
            with self.subTest(text=text):
                _, _, advance, _, rows = _layout(text, path)
                normal = text.replace("\r\n", "\n").replace("\t", " ")
                self.assertIn("".join(rows), [normal.replace("\n", ""), normal.replace("\n", " ")])
                self.assertLessEqual(len(rows), 4)
                self.assertTrue(all(sum(advance[ch] for ch in row) <= _WIDTH for row in rows))
                if "A-2Q9_1" in text:
                    self.assertIn("A-2Q9_1", rows[-1])
        _, _, _, _, rows = _layout("天文台\n晴夜 0731", path)
        self.assertEqual(rows, ["天文台", "晴夜 0731"])

    def test_missing_glyphs_do_not_become_identical_boxes(self):
        a = render_card("月夜 \U0010fffd")
        b = render_card("月夜 \U0010fffc")
        self.assertIsNotNone(ImageChops.difference(a, b).getbbox())

    def test_scene_keywords_and_override(self):
        cases = {"书架边": "library", "海边灯塔": "coast", "山中星空": "sky",
                 "a red lighthouse": "coast", "Moon": "sky", "上海星期一 research": "library",
                 "图书馆里的灯塔": "library"}
        for text, scene in cases.items():
            self.assertEqual(_scene(text), scene)
        original = render_card("海边")
        explicit = render_card("海边", scene="library")
        self.assertIsNotNone(ImageChops.difference(original, explicit).crop((0, 0, 1200, 608)).getbbox())

    def test_variants_alter_art_with_fixed_palette(self):
        seen = set()
        for i in range(3):
            im = render_card(CARD, scene="sky", palette="twilight", variant=i)
            seen.add(im.crop((0, 0, 1200, 608)).resize((64, 32)).tobytes())
        self.assertEqual(len(seen), 3)

    def test_reference_colors_are_applied_by_id_not_position(self):
        base = render_card(CARD, references=REFERENCES, swatches=SWATCHES)
        reverse = render_card(CARD, references=REFERENCES[::-1], swatches=SWATCHES[::-1])
        self.assertIsNone(ImageChops.difference(base, reverse).getbbox())
        shirt = render_card(CARD, references=REFERENCES, swatches=("#A04042", SWATCHES[1]))
        trim = render_card(CARD, references=REFERENCES, swatches=(SWATCHES[0], "#285D74"))
        for changed, included, excluded in (
            (shirt, (650, 247, 684, 277), (395, 56, 406, 111)),
            (trim, (395, 56, 406, 111), (650, 247, 684, 277)),
        ):
            delta = ImageChops.difference(base, changed)
            self.assertIsNotNone(delta.crop(included).getbbox())
            self.assertIsNone(delta.crop(excluded).getbbox())
            self.assertIsNone(delta.crop((0, 608, 1200, 768)).getbbox())

    def test_untrusted_or_malformed_values_stop(self):
        for kwargs in ({"variant": True}, {"variant": 3}, {"scene": "bookshop"},
                       {"scene": {}}, {"palette": "unknown"}, {"swatches": SWATCHES},
                       {"references": ["qingxi-q2", "qingxi-q2"]},
                       {"references": ["qingxi-q1"]}, {"references": ["observer"]},
                       {"references": ["../outside.png"]},
                       {"references": REFERENCES, "swatches": ["#123ABC"]},
                       {"references": REFERENCES, "swatches": ["#123ABC", "black"]}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                render_card(CARD, **kwargs)
        for text in ("", "  \n", 1, None, "字" * 121, "\ud800"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                render_card(text)

    def test_font_failure_is_identifiable(self):
        with patch.dict("os.environ", {"SystemRoot": "relative"}):
            with self.assertRaisesRegex(FileNotFoundError, "msyh.ttc"):
                font_paths()
        with patch("PIL.ImageFont.FreeTypeFont", side_effect=OSError("broken file")):
            with self.assertRaisesRegex(OSError, "损坏"):
                font_paths()


if __name__ == "__main__":
    unittest.main()
