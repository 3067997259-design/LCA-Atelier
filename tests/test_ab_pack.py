"""Tests for the portable viewer. No original drawings or job folder needed."""

import copy
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

import numpy as np
from PIL import Image

from atelier.ab.mixer import actions, join, mask_plate, EYES, MOUTHS
from atelier.ab.parts_player import Project, pixels, load
from atelier.ab.plates import save_ora
from atelier.ab.portrait_player import check_selection, STATES
from atelier.ab.colour_book import swatch
from atelier.ab.selection import embed


class PortableTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        folder = self.root / "plates"
        folder.mkdir()
        self.base = Image.new("RGBA", (45, 38), (248, 232, 218, 255))
        self.glaze = Image.new("RGBA", self.base.size)
        self.glaze.paste((68, 113, 79, 103), (12, 9, 16, 13))
        self.lid = Image.new("RGBA", self.base.size)
        self.lid.paste((77, 62, 69, 255), (10, 11, 18, 13))
        self.lips = Image.new("RGBA", self.base.size)
        self.lips.putpixel((21, 31), (128, 26, 52, 200))
        shown = save_ora(
            folder,
            "P",
            [
                ("paper", self.base),
                ("lids", self.lid, False),
                ("mouth", self.lips, False),
                ("green", self.glaze),
            ],
        )
        self.packet = (folder / "P.ora").read_bytes()
        self.spec = dict(
            size=[45, 38],
            sha256=hashlib.sha256(self.packet).hexdigest(),
            default_rgba=pixels(shown),
            layers=["paper", "lids", "mouth", "green"],
            open=["paper", "green"],
            base=["paper"],
            start="look",
            cues={"look": ["front", "none"], "smile": ["shut", "up"]},
            eyes={"front": [], "shut": ["lids"]},
            mouths={"none": [], "up": ["mouth"]},
            wash=["iris"],
            pigments={"iris": {"front": ["green"], "shut": []}},
        )
        (self.root / "sheet.json").write_text(
            json.dumps(dict(format="QX-parts/1", plates={"P": self.spec})), encoding="utf8"
        )
        self.reader = load(self.root, "P")

    def test_archived_cues_and_combinations(self):
        self.assertEqual(pixels(self.reader.pose()), self.spec["default_rgba"])
        changed = Image.alpha_composite(self.base, self.lid)
        changed.alpha_composite(self.lips)
        self.assertEqual(pixels(changed), pixels(self.reader.pose("smile")))
        self.assertEqual(pixels(changed), pixels(self.reader.pose(eyes="shut", mouth="up")))
        self.assertEqual(pixels(self.reader.pose(wash="none")), pixels(self.base))

    def test_eyes_closed_let_no_green_through(self):
        self.assertNotIn("green", self.reader.selection("smile"))
        self.assertEqual(pixels(self.reader.pose("smile")), pixels(self.reader.pose("smile", wash="none")))
        self.assertNotEqual(pixels(self.reader.pose("look")), pixels(self.reader.pose("look", wash="none")))

    def test_render_does_not_mutate_source(self):
        img = self.reader.pose()
        img.putpixel((0, 0), (1, 2, 3, 5))
        self.reader.pose(eyes="shut", mouth="up")
        self.assertNotEqual(pixels(self.reader.pose()), pixels(img))
        self.assertEqual(pixels(self.reader.pose()), self.spec["default_rgba"])

    def test_original_without_flattened_preview(self):
        buf = io.BytesIO()
        with ZipFile(io.BytesIO(self.packet)) as old, ZipFile(buf, "w") as new:
            for entry in old.namelist():
                if entry.startswith(("Thumbnails/", "mergedimage.")):
                    continue
                new.writestr(entry, old.read(entry))
        data = buf.getvalue()
        spec = dict(self.spec, sha256=hashlib.sha256(data).hexdigest())
        subject = Project(data, spec)
        self.assertEqual(pixels(subject.pose()), self.spec["default_rgba"])

    def test_bad_size_order_or_activation_refused(self):
        for name, value in [("size", [40, 38]), ("layers", self.spec["layers"][::-1]), ("open", ["lids"])]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                Project(self.packet, dict(self.spec, **{name: value}))

    def test_changed_archive_refused_before_loading(self):
        with self.assertRaisesRegex(ValueError, "hash"):
            Project(b"x" + self.packet[1:], self.spec)
        with self.assertRaisesRegex(ValueError, "Unknown view"):
            load(self.root, "missing")

    def test_invalid_combinations_never_blend(self):
        for opts in [
            dict(wash="iris,iris"),
            dict(eyes="never"),
            dict(cue="smile", mouth="none"),
            dict(mouth="up,none"),
            dict(wash="blue"),
        ]:
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                self.reader.pose(**opts)
        broken = copy.deepcopy(self.spec)
        broken["eyes"]["front"] = ["green"]
        with self.assertRaises(ValueError):
            Project(self.packet, broken).pose()

    def test_player_rejects_unknown_pngs(self):
        with self.assertRaises(ValueError):
            self.reader.compose(["lids", "missing"])
        with self.assertRaises(ValueError):
            self.reader.compose(["lids", "lids"])

    def test_browser_binary_cutout_reproduces_semialpha(self):
        after = self.reader.pose("smile")
        patch, mask = mask_plate(self.base, after)
        self.assertEqual(pixels(after), pixels(join(self.base, [patch])))
        self.assertEqual(mask.sum(), 17)
        self.assertIsNone(mask_plate(self.base, self.base)[0])

    def test_contact_sheet_strips_metadata(self):
        import base64

        image = self.reader.pose()
        image.info["private"] = "hidden"
        url, signature = embed(image)
        packet = base64.b64decode(url)
        self.assertEqual(signature, hashlib.sha256(packet).hexdigest())
        with Image.open(io.BytesIO(packet)) as opened:
            self.assertFalse(opened.info)
            self.assertTrue(np.array_equal(opened.convert("RGBA"), image))


class CompatibilityTests(unittest.TestCase):
    def test_all_named_combinations_match_ora_player(self):
        self.assertEqual(len(actions()), len(STATES))
        for label, (i, j, _) in actions().items():
            parts = EYES[i] + MOUTHS[j]
            check_selection(parts)
            self.assertEqual(set(parts), set(STATES[label]))

    def test_gaze_selects_a_single_pigment(self):
        for index, names in enumerate(EYES):
            tag = swatch(names)
            if index >= 4:
                self.assertIsNone(tag)
            elif index == 0:
                self.assertEqual(tag, "iris listen")
            else:
                self.assertEqual(tag, "iris " + names[1])

    def test_duplicate_or_inconsistent_gaze_refused(self):
        for sequence in [
            ["under lids"],
            ["quiet lids"],
            ["page left", "quiet lids", "under lids"],
            ["under lids", "page centre", "page left"],
            ["lip air", "lip sigh"],
            ["soft cheek"],
        ]:
            with self.subTest(steps=sequence), self.assertRaises(ValueError):
                check_selection(sequence)


if __name__ == "__main__":
    unittest.main()
