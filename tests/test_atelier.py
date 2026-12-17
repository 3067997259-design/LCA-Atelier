import tempfile
import unittest
import zipfile
from pathlib import Path

from defusedxml.common import DTDForbidden
from PIL import Image

from atelier.baseline import difference, execute, graph
from atelier.canvas import Layer, bounds, protected_edit, read_ora, render, write_ora
from atelier.catalog import family, partition
from atelier.common import LOCAL, scoped, seal, verify
from atelier.recipes import PROFILES, SEEDS, TEMPLATES, compile_profile


class Workspace(unittest.TestCase):
    def setUp(self):
        LOCAL.mkdir(exist_ok=True)
        d = tempfile.TemporaryDirectory(dir=LOCAL)
        self.addCleanup(d.cleanup)
        self.folder = Path(d.name)
        self.ora = self.folder / "sample.ora"


class Editing(Workspace):
    def setUp(self):
        super().setUp()
        self.base = Image.new("RGBA", (10, 10), "#aaccef")
        self.changed = Image.new("RGBA", (10, 10), "red")
        self.mask = Image.new("L", (10, 10))
        self.mask.paste(255, (3, 4, 8, 7))

    def test_contain_drift(self):
        stack, merged, metrics = protected_edit(self.base, self.changed, self.mask)
        self.assertEqual(metrics["outside_raw"]["changed"], 85)
        self.assertEqual(metrics["outside_final"]["changed"], 0)
        self.assertEqual(metrics["inside_final"]["changed"], 15)
        self.assertEqual(merged.getpixel((0, 0)), self.base.getpixel((0, 0)))
        self.assertEqual(stack[0].image.size, (5, 3))

    def test_half_alpha(self):
        self.mask.putpixel((0, 0), 128)
        result = protected_edit(self.base, self.changed, self.mask)[1]
        self.assertEqual(result.getpixel((0, 0)), (213, 102, 119, 255))

    def test_blank_and_unbounded(self):
        for m in (0, 255):
            with self.assertRaises(ValueError):
                protected_edit(self.base, self.changed, Image.new("L", (10, 10), m))

    def test_identity_rejected(self):
        with self.assertRaises(ValueError):
            protected_edit(self.base, self.base, self.mask)

    def test_wrong_format(self):
        with self.assertRaises(ValueError):
            protected_edit(self.base, self.changed, self.mask.convert("RGB"))

    def test_wrong_dimensions(self):
        with self.assertRaises(ValueError):
            protected_edit(self.base, self.changed.resize((9, 10)), self.mask)

    def test_empty_diff_rejected(self):
        import numpy as np

        with self.assertRaises(ValueError):
            difference(self.base, self.changed, np.ones((10, 10), dtype=bool))

    def test_layer_order_visibility_clipping(self):
        layers = [
            Layer("隐藏", self.changed, visible=False),
            Layer("边缘", self.changed, -9, 9, opacity=0.5),
            Layer("底色", self.base),
        ]
        before = write_ora(self.ora, self.base.size, layers)
        shape, after = read_ora(self.ora)
        self.assertEqual([layer.name for layer in after], [layer.name for layer in layers])
        self.assertFalse(after[0].visible)
        self.assertEqual(after[1].x, -9)
        self.assertEqual(after[1].opacity, 0.5)
        self.assertEqual(render(shape, after).tobytes(), before.tobytes())
        self.assertEqual(difference(self.base, before)["changed"], 1)

    def test_no_overwrite(self):
        self.ora.write_bytes(b"preserve")
        with self.assertRaises(FileExistsError):
            write_ora(self.ora, (10, 10), [Layer("a", self.base)])
        self.assertEqual(self.ora.read_bytes(), b"preserve")

    def test_ora_limits(self):
        for size in [(0, 0), (9000, 1), (6000, 6000)]:
            with self.assertRaises(ValueError):
                bounds(size)

    def bad_xml(self, xml, exc=ValueError):
        with zipfile.ZipFile(self.ora, "x") as z:
            z.writestr("mimetype", "image/openraster")
            z.writestr("stack.xml", xml)
        with self.assertRaises(exc):
            read_ora(self.ora)

    def test_traversal(self):
        self.bad_xml('<image w="1" h="1"><stack><layer src="data/../../out.png"/></stack></image>')

    def test_unsafe_xml(self):
        self.bad_xml('<!DOCTYPE image><image w="1" h="1"/>', DTDForbidden)

    def test_blend_not_silently_ignored(self):
        self.bad_xml(
            '<image w="1" h="1"><stack><layer composite-op="svg:multiply"/></stack></image>'
        )

    def test_reject_group(self):
        self.bad_xml('<image w="1" h="1"><stack><stack/></stack></image>')


class Provenance(Workspace):
    def test_families(self):
        for family_name, paths in [
            (
                "desk-writing",
                [
                    "approved/desk-writing_night.png",
                    "deltas/desk-writing_calm__look-up.png",
                    "close/desk-writing_calm_line.webp",
                ],
            ),
            ("cafe", ["away/cafe-coaster-day.png", "souvenirs/lca.place.cafe.coaster.png"]),
        ]:
            for path in paths:
                self.assertEqual(
                    family("src/renderer/src/assets/character/taozi/" + path), family_name
                )

    def test_hash_conflict_entire_group_quarantined(self):
        rows = [
            dict(sha256=sha, family=group, path="x.png", state="adopted")
            for sha, group in [("a", "cafe"), ("a", "bookstore"), ("b", "cafe")]
        ]
        partition(rows)
        self.assertEqual({r["split"] for r in rows}, {"quarantine"})

    def test_no_candidate_in_holdout(self):
        rows = [dict(sha256="x", family="cafe", path="x.png", state="candidate")]
        partition(rows)
        self.assertEqual(rows[0]["split"], "quarantine")

    def test_scope(self):
        with self.assertRaises(ValueError):
            scoped(self.folder, "../escape")

    def test_tampering(self):
        self.ora.write_bytes(b"a")
        seal(self.folder)
        self.assertEqual(verify(self.folder), 1)
        self.ora.write_bytes(b"b")
        with self.assertRaises(ValueError):
            verify(self.folder)

    def test_unlisted_change(self):
        seal(self.folder)
        self.ora.touch()
        with self.assertRaises(ValueError):
            verify(self.folder)

    def test_incomplete_request_not_replayed(self):
        submissions = []

        def fail(*args):
            submissions.append(args)
            raise TimeoutError()

        with self.assertRaises(TimeoutError):
            execute(self.folder, "taesd", fail)
        with self.assertRaises(FileExistsError):
            execute(self.folder, "taesd", fail)
        self.assertEqual(len(submissions), 1)
        self.assertTrue((self.folder / "taesd.intent.json").exists())

    def test_no_missing_output(self):
        def mock(route, *args):
            if route == "prompt":
                return {"prompt_id": "1"}
            return {
                "1": {
                    "status": {"completed": True},
                    "outputs": {"5": {"images": [{"type": "output", "filename": "missing.png"}]}},
                }
            }

        with self.assertRaises(ValueError):
            execute(self.folder, "taesd", mock)

    def test_model_allowlist(self):
        with self.assertRaises(ValueError):
            graph("unknown")

    @unittest.skipUnless(TEMPLATES.exists(), "requires optional ComfyUI templates")
    def test_recipes(self):
        tasks = set()
        for model in PROFILES:
            for seed in SEEDS:
                g, info = compile_profile(model, seed)
                self.assertEqual(g["8"]["inputs"]["seed"], seed)
                self.assertFalse(info["executed"])
                self.assertEqual(len(info["weights"]), 1 if model == "sdxl" else 3)
                self.assertEqual(g["5"]["class_type"], "SaveImage")
                tasks.add(g["6"]["inputs"]["text"])
        self.assertEqual(len(tasks), 1)
