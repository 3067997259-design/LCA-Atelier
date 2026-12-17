"""Regression checks for the single-sketch workbench. Offline, never writes a real run."""

import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import json
import numpy as np
from PIL import Image, ImageChops
from atelier.common import digest
from atelier.roles import intake, body, design, portrait, turn, collect, study
from atelier.roles.motion_test import protect, drift, EXPR
from atelier.roles.pen import svg, raster
from atelier.roles.fabric import materials
from atelier.roles.face import EMOTIONS
from atelier.roles.motion import seat
from atelier.roles.hero import figure, STAGE
from atelier.roles.sheet import swatches


def spec():
    return dict(
        source_hash=intake.HASH,
        slot="study-01",
        adopted=False,
        figure=body.rig(5.75),
        details=deepcopy(design.DETAILS),
        order=design.STACK.copy(),
        grip=deepcopy(design.CONTACTS),
        clip_side="R",
        views=deepcopy(design.VIEWS),
        tie_point="crown-back",
        loop_count=2,
        tail_count=2,
    )


def render(box, layers, z=1):
    return raster(svg(box, "".join(b for a, b in layers), materials(), z))


class RoleTests(unittest.TestCase):
    def test_scan(self):
        a = np.full((765, 671, 3), 255, dtype=np.uint8)
        a[:, :4] = 0
        a[12, 41] = [218, 237, 251]
        a[12, 43] = [78, 95, 104]
        a[:, 649:] = 38
        cut, k, b, u = intake.separate(a)
        self.assertEqual(cut, 649)
        self.assertGreater(k[13, 1], b[13, 1])
        self.assertGreater(b[12, 41], k[12, 41])
        self.assertEqual(u[12, 43], 255)
        with self.assertRaises(ValueError):
            intake.separate(a[:, :650])
        with self.assertRaises(ValueError):
            intake.analyze(a)

    def test_shared_upper(self):
        choices = [body.rig(z) for z in body.PROPORTIONS]
        self.assertEqual([d["levels"]["toe"] for d in choices], [1100, 1150, 1200])
        for item in choices:
            self.assertTrue(all(body.verify_rig(item).values()))
            self.assertEqual(item["joints"]["R_wrist"], choices[0]["joints"]["R_wrist"])
            self.assertIsNone(item["confirmed_age"])
        with self.assertRaises(ValueError):
            body.rig(8)

    def test_fixture_guard(self):
        for key, value in [
            ("clip_side", "L"),
            ("loop_count", 3),
            ("tie_point", "side"),
            ("adopted", True),
            ("source_hash", ""),
        ]:
            item = spec()
            self.assertTrue(collect.identity(item))
            item[key] = value
            self.assertFalse(collect.identity(item))

    def test_order(self):
        item = spec()
        item["order"][10], item["order"][11] = item["order"][11], item["order"][10]
        self.assertFalse(design.inspect(item)["layers"])
        item = spec()
        item["grip"][1]["hair"][0] += 40
        self.assertFalse(design.inspect(item)["hold_L"])

    def test_grip(self):
        images = portrait.separate(portrait.FRAME, portrait.portrait(), 1)
        self.assertEqual(len(portrait.audit(images, spec())["eye_dark_green_white"]), 2)
        images["fingers"] = ImageChops.offset(images["fingers"], 170, 160)
        with self.assertRaises(ValueError):
            portrait.audit(images, spec())

    def test_clipping_survives_flattening(self):
        for ink in [True, False]:
            art = render(portrait.FRAME, portrait.treatment(portrait.portrait(), ink))
            for key in ("R_iris", "L_iris"):
                x, y = intake.PINS[key]
                patch = np.array(art.crop((x - 9, y - 9, x + 9, y + 9)))
                self.assertGreater(
                    int(((patch[:, :, :3].max(2) < 89) & (patch[:, :, 3] > 200)).sum()),
                    6,
                )

    def test_visibility(self):
        levels = body.rig(5.75)["levels"]
        for v in design.VIEWS:
            maps = portrait.separate(turn.BOX, turn.turn(v), 1)
            check = turn.measure(maps, v, levels)
            self.assertEqual(check["clip"], v in ("front", "profile"))
            maps["skirt"] = Image.new("RGBA", turn.BOX[2:])
            maps["skirt"].putpixel((160, 120), (0, 0, 0, 255))
            with self.assertRaises(ValueError):
                turn.measure(maps, v, levels)

    def test_held_out(self):
        maps = portrait.separate(study.VIEW, study.draft(), 1)
        self.assertLess(maps["clip"].getbbox()[2], -study.VIEW[0])

    def test_no_leg_cuts(self):
        ims = portrait.separate(STAGE, figure(), 1)
        for key in ["raised", "grounded"]:
            y = ims[key].getbbox()[1]
            a, b = [
                np.array(ims[k].getchannel("A"))[y : y + 20] > 120
                for k in [key, "skirt"]
            ]
            self.assertGreater(int(a.sum()), 220)
            self.assertFalse((a & ~b).any())

    def test_stool(self):
        maps = portrait.separate((-203, -84, 588, 1024), seat(), 1)
        floor = [maps[n].getbbox()[3] for n in ["stool", "leg", "far-leg"]]
        self.assertLessEqual(max(floor) - min(floor), 3)
        y, x = [
            np.where(np.array(maps[k].getchannel("A"))[:, 184] > 120)[0]
            for k in ["stool", "pleats"]
        ]
        self.assertLessEqual(abs(y.min() - x.max()), 2)

    def test_blush_and_tears(self):
        base = render(EXPR, turn.turn("front"), 3)
        for mood in ["shy", "mist", "puff", "smile"]:
            test = render(EXPR, turn.turn("front", mood), 3)
            changed, bad = drift(base, test, protect(base.size, 3))
            self.assertGreater(changed, 2500)
            self.assertEqual(bad, 0)

    def test_sealed_border(self):
        frames = {}
        for i, name in enumerate(EMOTIONS):
            im = Image.new("RGBA", (966, 1056))
            im.paste((i, 4, 8, 255), (466, 501, 566, 601))
            frames[name] = im
        mask = protect(im.size, 3)
        frames["puff"].putpixel((0, 0), (255, 128, 0, 255))
        with self.assertRaises(ValueError):
            collect.rescue(frames, mask, 0)
        self.assertEqual(collect.rescue(frames, mask), [dict(mood="puff", cleared=1)])
        frames["shy"] = frames["smile"]
        with self.assertRaises(ValueError):
            collect.rescue(frames, mask)

    def test_palette(self):
        im = render(turn.BOX, turn.turn("front"), 3)
        self.assertEqual(swatches(im)["iris"]["hex"], "#5ba994")
        im.paste("white", (791, 619, 820, 652))
        with self.assertRaises(ValueError):
            swatches(im)

    def test_archive_guard(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "story.zip"
            p = Path(d) / "one"
            p.write_text("x")
            known = {"one": digest(p)}
            with ZipFile(path, "w") as z:
                z.writestr("one", b"bad")
                z.writestr("manifest.json", json.dumps(known))
            with self.assertRaisesRegex(ValueError, "corruption"):
                collect.check_zip(path, known)
            with ZipFile(path, "a") as z:
                z.writestr("../escaped", b"bad")
            with self.assertRaisesRegex(ValueError, "members"):
                collect.check_zip(path, known)

    def test_scripts_are_not_inputs(self):
        for text in [
            "<script/>",
            '<image href="file:///test"/>',
            "<!ENTITY x>",
            "@import",
        ]:
            with self.assertRaises(ValueError):
                raster(text)


if __name__ == "__main__":
    unittest.main()
