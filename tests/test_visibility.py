import unittest
from copy import deepcopy
from atelier.visibility import compare_drafts
from atelier.transfer import examples
from atelier.writer import default_brief
from atelier.stage import sample
from atelier.geometry import audit
from atelier.common import read, LOCAL
from atelier.native_layout import preview
from atelier.prompting import expected_layout
from pathlib import Path
from tempfile import TemporaryDirectory
import json


class Handoff(unittest.TestCase):
    def test_controls(self):
        for row in examples():
            with self.subTest(key=row["key"]):
                before, after = row["scenes"]
                self.assertTrue(audit(before)["ok"] and audit(after)["ok"])
                info = compare_drafts(before, after)
                self.assertTrue(info["edits"])
                self.assertEqual(
                    info["full_graph_identical"], row["key"] not in ("mirror", "round")
                )
                self.assertEqual(info["model_input_changed"], row["key"] == "mirror")

    def test_prose_only_ignores_moves(self):
        for mode in "ABCD":
            info = compare_drafts(sample(), sample("left"), mode=mode)
            self.assertFalse(info["model_input_changed"])
            self.assertEqual(info["change_class"], "not_in_selected_prompt")

    def test_custom_word(self):
        brief = default_brief()
        changed = deepcopy(brief)
        changed["bookmark"] += " The hole is nearer the left edge."
        self.assertTrue(
            compare_drafts(sample(), sample(), brief, changed, "E")[
                "model_input_changed"
            ]
        )
        self.assertFalse(
            compare_drafts(sample(), sample(), brief, changed, "A")[
                "model_input_changed"
            ]
        )
        self.assertEqual(
            compare_drafts(sample(), sample())["change_class"], "unchanged"
        )
        changed = deepcopy(brief)
        changed["negative"] += " ,flowers"
        self.assertTrue(
            compare_drafts(sample(), sample(), brief, changed, "A")[
                "model_input_changed"
            ]
        )

    def test_invalid_and_external_corners(self):
        s = sample()
        s["bookmark"]["hole"]["x"] = 1
        with self.assertRaises(ValueError):
            compare_drafts(sample(), s)
        for invalid in [
            {"book": None, "bookmark": []},
            {"book": [None] * 4, "bookmark": []},
        ]:
            with self.assertRaises(ValueError):
                audit(sample(), invalid)

    def test_preview_contains_only_ui_nodes(self):
        seen = []

        def request(url, body=None):
            if url == "prompt":
                seen.append(body)
                return {"prompt_id": "id"}
            return {
                "id": {
                    "status": {"completed": True},
                    "outputs": {
                        "12": {"text": [json.dumps(expected_layout(sample()))]}
                    },
                }
            }

        with TemporaryDirectory(dir=LOCAL) as work:
            folder = Path(work)
            self.assertTrue(preview(request, folder, 0, sample())["matched"])
            self.assertEqual(len(seen), 1)
            nodes = [n["class_type"] for n in seen[0]["prompt"].values()]
            self.assertEqual(
                nodes, ["CreateBoundingBoxes", "MOSSImageLayoutPrompt", "PreviewAny"]
            )
            self.assertEqual(read(folder / "layout_000.accepted.json")["job"], "id")
