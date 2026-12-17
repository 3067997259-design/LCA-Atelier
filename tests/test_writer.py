from pathlib import Path
import json
import tempfile
import unittest

from atelier.common import LOCAL, read
from atelier.stage import sample
from atelier.writer import (
    TERMS,
    TITLES,
    compile_brief,
    create,
    default_brief,
    source_info,
    validate_brief,
)
from atelier.prompting import plan, box_inputs


class PromptTest(unittest.TestCase):
    def test_field_equivalence(self):
        for arm in TITLES:
            rec = compile_brief(default_brief(), sample(), arm)
            self.assertEqual(rec["positive"], plan()["prompts"][arm])
            self.assertEqual(rec["negative"], plan()["negative"])
            self.assertEqual(rec["graph"]["2"]["inputs"]["device"], "cpu")
            self.assertFalse(
                any(n["class_type"] == "TextGenerateV2" for n in rec["graph"].values())
            )
            if arm != "E":
                self.assertNotIn("11", rec["graph"])

    def test_layout_reversible_side(self):
        left = compile_brief(default_brief(), sample("left"), "E")
        self.assertEqual(left["positive"], plan()["prompts"]["R"])
        self.assertEqual(
            left["graph"]["10"]["inputs"]["editor_state"]["__value__"],
            box_inputs(sample("left")),
        )
        self.assertEqual(left["graph"]["11"]["inputs"]["character_boxes"], "")

    def test_lexicon_covers_all(self):
        lexicon = read(TERMS)
        terms = [t for title, rows in lexicon.values() for t, zh in rows]
        self.assertEqual(len(terms), len(set(terms)))
        self.assertLessEqual(set(default_brief()["tags"]), set(terms))
        self.assertTrue(all(zh for title, rows in lexicon.values() for en, zh in rows))

    def test_reject_ambiguous_fields(self):
        for key, val in [
            ("tags", ["One", "one "]),
            ("tags", []),
            ("tags", ["a, b"]),
            ("negative", False),
            ("summary", ""),
            ("book", "abc\x00z"),
            ("bookmark", "b" * 2500),
            ("prompt", 123),
        ]:
            with self.assertRaises(ValueError):
                validate_brief({**default_brief(), key: val})
        with self.assertRaises(ValueError):
            compile_brief(default_brief(), sample(), "R")

    def test_changes_are_local(self):
        a = default_brief()
        b = {**a, "bookmark": "A folded paper bookmark."}
        self.assertEqual(
            compile_brief(a, sample(), "A"), compile_brief(b, sample(), "A")
        )
        self.assertEqual(
            compile_brief(a, sample(), "B"), compile_brief(b, sample(), "B")
        )
        e = compile_brief(b, sample(), "E")
        self.assertEqual(e["positive"]["items"][1]["caption"], b["bookmark"])
        self.assertEqual(
            e["graph"]["10"]["inputs"]["editor_state"]["__value__"][1]["metadata"][
                "desc"
            ],
            b["bookmark"],
        )

    def test_escaping_and_coordinate_roundtrip(self):
        LOCAL.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=LOCAL) as d:
            folder = Path(d)
            brief = {
                **default_brief(),
                "book": "</script><script>window.bad=true</script>",
            }
            create(folder, sample(), brief)
            self.assertNotIn(brief["book"], (folder / "writer.html").read_text("utf8"))
            self.assertEqual(read(folder / "brief.json"), brief)
            self.assertEqual(
                read(folder / "layout-draft.json")["items"][1]["bbox"],
                [750, 397, 855, 698],
            )
            self.assertEqual(
                read(folder / "prompt-E.json")["positive"]["items"][1]["bbox"],
                [-115, 237, 187, 344],
            )
            self.assertIn(
                "preview", json.dumps(read(folder / "prompt-E.api.json")).lower()
            )

    def test_template_character_default_explicit(self):
        for row in source_info().values():
            self.assertTrue(row["has_native_layout"])
            self.assertTrue(row["has_lm_rewrite"])
            self.assertEqual(row["prefilled_character_boxes"], ["2"])
            self.assertFalse(row["enhancer"])
