"""Read-back tests for native conversions, independent of Krita and of trial files."""

import unittest
from unittest.mock import patch
from pathlib import Path

from PIL import Image

from atelier.canvas import Layer, render
from atelier.ab.native_check import divergence, fingerprint, placed, hidden_frames


class CanvasCheck(unittest.TestCase):
    def test_transparent_rgb_is_counted(self):
        a = Image.new("RGBA", (8, 7))
        b = a.copy()
        b.putpixel((2, 3), (72, 81, 46, 0))
        b.putpixel((1, 1), (2, 1, 5, 1))
        self.assertEqual(divergence(a, b), dict(changed=2, peak=81, over_2=2, over_8=1, hidden=1))

    def test_padding_is_in_canvas_coordinates(self):
        a = Layer("a", Image.new("RGBA", (2, 3), "blue"), 4, 1)
        b = Layer("b", Image.new("RGBA", (1, 2), "blue"), 4, 1)
        left = placed((8, 9), a)
        self.assertEqual(divergence(left, placed((8, 9), b))["changed"], 4)
        self.assertEqual(fingerprint(left), fingerprint(render((8, 9), [a])))

    def test_hidden_changes_require_replay(self):
        base = Layer("parent", Image.new("RGBA", (4, 6), "white"))
        src = Layer("quiet lids", Image.new("RGBA", (2, 1), "blue"), 2, 1, False)
        dst = Layer("quiet lids", Image.new("RGBA", (2, 1), "green"), 2, 1, False)
        old = [src, base]
        new = [dst, base]
        self.assertEqual(divergence(render((4, 6), old), render((4, 6), new))["changed"], 0)
        active = Layer("quiet lids", src.image, 2, 1, True)
        proof = fingerprint(render((4, 6), [active, base]))
        with patch(
            "atelier.ab.native_check.read",
            return_value={"steps": {"close": {"layers": ["quiet lids"], "rendered": proof}}},
        ):
            results = hidden_frames("03-acting", Path("mock.ora"), (4, 6), old, new)
        self.assertEqual(results["close"]["changed"], 2)

    def test_unknown_exposure_is_rejected(self):
        a = Layer("parent", Image.new("RGBA", (4, 6), "white"))
        plan = {"steps": {"close": {"layers": ["retired pose"], "rendered": "not a digest"}}}
        with patch("atelier.ab.native_check.read", return_value=plan), self.assertRaises(RuntimeError):
            hidden_frames("03-acting", Path("mock.ora"), (4, 6), [a], [a])


if __name__ == "__main__":
    unittest.main()
