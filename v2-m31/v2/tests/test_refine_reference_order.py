"""Exercise prompt and Gemini part assembly without sending a request."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier2 import capabilities, gemini, outbound, semantics


class RefineReferenceOrderTests(unittest.TestCase):
    def test_reference_table_matches_image_parts(self):
        refs = [
            {"purpose": "face", "entity_name": "Face"},
            {"purpose": "wide", "entity_name": "Library"},
        ]
        table = semantics.format_ref_order_line(refs)
        raw = "Camera 35 mm; use 2 points\n" + table
        spec = dict(
            kind="edit", useDraft=True, refs=refs, protocol=capabilities.GOOGLE,
            contextKeys=[], pattern="{text}", prefix="edit",
        )
        for order, purposes in (
            ("draft-first", ["draft", "face", "wide"]),
            ("draft-last", ["face", "wide", "draft"]),
        ):
            labels = outbound.rich_inline_labels(refs, use_draft=True, draft_order=order)
            images = [f"fixture-{p}" for p in purposes]
            for brief in (raw, "Refine the fresh draft\n" + raw + "\n" + table):
                with self.subTest(order=order, brief=brief):
                    rendered = outbound.assemble(dict(spec, draftOrder=order), brief, {})
                    parts = gemini._fields(
                        "edit", rendered, "", "", "", purposes, images, inline_labels=labels,
                    )["contents"][0]["parts"]
                    self.assertEqual(parts[0]["text"].count("参考图顺序："), 1)
                    self.assertIn("35 mm; use 2 points", parts[0]["text"])
                    for i, image in enumerate(images):
                        self.assertIn(parts[2 * i + 1]["text"][:-1], parts[0]["text"])
                        self.assertEqual(parts[2 * i + 2]["inlineData"]["data"], image)
        self.assertIn(table, outbound.assemble(dict(spec, useDraft=False), raw, {}))


if __name__ == "__main__":
    unittest.main()
