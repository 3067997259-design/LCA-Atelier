"""Pilot-specific regressions. Local archives are optional outside the studio."""

import os
import io
import sqlite3
import unittest
from zipfile import ZipFile
from unittest.mock import patch
from atelier.common import RUNS, ROOT, digest, read, verify
from atelier.lessons import (
    source,
    posture,
    layout,
    knowledge,
    cases,
    catalog,
    action,
    trial,
)
from atelier.lessons.chain import trace
from atelier.roles.pen import raster

PILOT = os.getenv("ATELIER_R7", "20261214T173954Z-02dr7-c057b983e1")


class Safeguards(unittest.TestCase):
    def test_page_whitelist(self):
        with patch("subprocess.run") as proc:
            for key, num in [("C", 2), ("P", 500), ("D", 4)]:
                with self.assertRaises(ValueError):
                    source.render(key, "bad", num)
            proc.assert_not_called()

    def test_zip(self):
        f = io.BytesIO()
        with ZipFile(f, "w") as z:
            z.writestr("main", b'<!ENTITY bad "X">')
            z.writestr("a", b"abcdef")
            z.writestr("../unsafe", b"x")
        with ZipFile(f) as z:
            self.assertEqual(source.member(z, "dir/../a"), b"abcdef")
            with self.assertRaises(ValueError):
                source.xml(z, "main")
            with self.assertRaises(ValueError):
                source.member(z, "../unsafe")
            with self.assertRaises(ValueError):
                source.member(z, "a", 3)

    def test_nonpositive_regions(self):
        for bad in [[5, 0, 3, 10], [1, -1, 25, 35], [1, 5, 101, 10], [0, 0, 0, 0]]:
            with self.assertRaises(ValueError):
                layout.box(bad)

    def test_landmarks(self):
        self.assertTrue(posture.within([3, 8], [1, 3, 5, 9]))
        self.assertFalse(posture.within([3, 12], [1, 3, 5, 9]))

    def test_bare_rig(self):
        rig = action.solve("hair", [])
        self.assertFalse(rig["grip"])
        self.assertEqual(rig["turn"], 0)
        self.assertNotIn("image", action.render(rig))

    def test_study_task_cannot_load_media(self):
        with self.assertRaises(ValueError):
            raster('<svg><image href="x"/></svg>')


@unittest.skipUnless(
    (RUNS / PILOT / "SHA256.json").is_file(), "Requires the private local pilot"
)
class Pilot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.steps = trace(PILOT, 7)
        cls.one = cls.steps[1][1]
        cls.two = cls.steps[2][1]
        cls.lib = cls.steps[6][0]
        cls.art = cls.steps[7][0]
        cls.rows = catalog.get_cards(cls.lib / "pilot.sqlite")
        cls.lookup = {r["id"]: r for r in cls.rows}

    def test_input_hash_and_scope(self):
        for k, v in self.one["sources"].items():
            self.assertEqual(v["hash"], digest(source.locate(k)))
            self.assertLess(v["selected"], v["size"] if k != "K" else 30)
        for k, nums in source.PAGES.items():
            self.assertEqual(
                sorted(v["page"] for v in self.one["items"].values() if v["key"] == k),
                sorted(nums),
            )
        self.assertEqual(self.one["quality"], digest(self.steps[1][0] / "quality.png"))
        self.assertEqual(self.one["protocol"], digest(ROOT / "docs/02d-r-protocol.md"))

    def test_integrity(self):
        for i, (folder, meta) in self.steps.items():
            self.assertGreater(verify(folder), 0)
            if i == 1:
                self.assertEqual(meta["code"], digest(source.__file__))
            else:
                for name, h in meta["code"].items():
                    self.assertEqual(h, digest(ROOT / "atelier/lessons" / name))

    def test_split(self):
        self.assertEqual(len(self.two["flow"]), 16)
        self.assertEqual(len(self.two["regions"]), sum(self.two["counts"].values()))
        for row in self.two["regions"].values():
            layout.box(row["box"])
            self.assertTrue((self.steps[1][0] / "preview" / row["file"]).exists())
        self.assertIn(["C103-1", "同案后续", "C104-1"], self.two["links"])
        self.assertIn(["C104-2", "放大", "C104-1"], self.two["links"])
        self.assertEqual(self.two["regions"]["D081-1"]["unit"], "D081")
        self.assertTrue(self.one["items"]["D081"]["section"].endswith("p-080.xhtml"))

    def test_distinct(self):
        samples = posture.annotate(self.two["regions"])
        self.assertEqual(len(samples), 58)
        self.assertEqual(len({p["id"] for p in samples}), 58)
        self.assertEqual(
            [x["id"] for x in posture.match(samples, touch="脚踝")], ["P032-3"]
        )
        self.assertEqual(len(knowledge.make(self.two["regions"])), 32)
        self.assertEqual(len(cases.make(self.two)), 44)

    def test_negatives(self):
        damaged = dict(self.two["regions"])
        damaged["I037"] = dict(damaged["I037"], role="插图")
        with self.assertRaises(ValueError):
            knowledge.make(damaged)
        self.assertTrue(self.lookup["K04"]["negative"])
        self.assertEqual(
            self.lookup["C16"]["refs"],
            ["C102-1", "C103-1", "C103-2", "C104-1", "C104-2"],
        )

    def test_sql(self):
        self.assertEqual(len(self.rows), 134)
        with sqlite3.connect(
            (self.lib / "pilot.sqlite").as_uri() + "?mode=ro", uri=True
        ) as db:
            self.assertEqual(list(db.execute("pragma foreign_key_check")), [])
            self.assertEqual(
                db.execute("select count(*) from evidence").fetchone()[0],
                sum(len(r["refs"]) for r in self.rows),
            )
            self.assertEqual(
                db.execute("select count(*) from card where diagnostic=1").fetchone()[
                    0
                ],
                3,
            )
        db.close()

    def test_requests(self):
        data = catalog.query(
            self.rows, catalog.TASKS + catalog.CHALLENGE, self.lib / "lookup.js"
        )
        catalog.assert_results(data, self.rows)
        self.assertEqual(data, read(self.lib / "queries.json"))

    def test_extra_language(self):
        qs = [
            "双膝跪地，一只手叉腰",
            "左手拨开鬓发，暖色侧光，握住杯柄",
            "侧脸五官不对，画得像贴片",
            "人向前倾侧坐在木凳上托腮",
            "单脚站立握住脚踝",
            "盘腿，双手托腮",
            "撑着下巴坐着",
            "把左手放在膝头",
            "穿宽松上衣读书",
            "猫在窗边打哈欠",
        ]
        data = catalog.query(self.rows, qs, self.lib / "lookup.js")

        def ids(n):
            return [v["id"] for g in data[n]["groups"] for v in g["hits"]]

        for n, e in enumerate(
            [
                "P046-4",
                "K29",
                "K04",
                "P065-3",
                "P032-3",
                "P074-2",
                "P063-3",
                "P060-1",
                "C05",
            ]
        ):
            self.assertIn(e, ids(n))
        self.assertIn("非人物主体结构", data[9]["missing"])
        self.assertEqual(len(data[1]["missing"]), 3)
        self.assertIn("C19", ids(8))
        self.assertNotIn("K08", ids(6))

    def test_links_to_actual_render(self):
        for x, res in zip(
            self.steps[7][1]["tasks"], read(self.lib / "queries.json")[:3], strict=True
        ):
            chosen = trial.choose(res, self.lookup)
            for mode, entries in [("base", []), ("study", chosen)]:
                src = action.render(action.solve(x["task"], entries))
                self.assertNotIn("<image", src)
                self.assertEqual(
                    src,
                    (self.art / (x["task"] + "-" + mode + ".svg")).read_text(
                        encoding="utf8"
                    ),
                )
            for drop in x["ablations"].values():
                self.assertTrue(set(drop["removed"]).issubset(x["evidence"]))
                self.assertGreater(drop["changed_px"], 0)

    def test_pixels(self):
        from PIL import Image

        for x, res in zip(
            self.steps[7][1]["tasks"], read(self.lib / "queries.json")[:3], strict=True
        ):
            state = action.solve(x["task"], trial.choose(res, self.lookup))
            im = x["paired"]["study"]
            with Image.open(self.art / im["file"]) as pic:
                self.assertEqual(im["observations"], trial.observations(state, pic))
