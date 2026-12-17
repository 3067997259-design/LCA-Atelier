import unittest
from PIL import Image
import numpy as np
import cv2

from atelier.ab.diagnostics import flow
from atelier.ab.pigment import path
from atelier.ab.book import project, slip
from atelier.ab.plates import changes


class IndependentChecks(unittest.TestCase):
    def test_flow_on_subsampled_points(self):
        a = (np.random.default_rng(63).random((180, 180)) * 224).astype(np.uint8)
        a = cv2.GaussianBlur(a, (5, 5), 1.25)
        b = cv2.warpAffine(a, np.float32([[1, 0, 4], [0, 1, -5]]), (180, 180))
        grid = np.indices((100, 100)).reshape(2, -1).T.astype(np.float32) + 40
        for im, expected in [(a, [0, 0]), (b, [4, -5])]:
            dv, ok, _ = flow(Image.fromarray(a), Image.fromarray(im), grid[::7], 88)
            self.assertGreater(ok.mean(), 0.82)
            np.testing.assert_allclose(np.median(dv[ok], axis=0), np.array(expected), atol=0.1)

    def test_plane(self):
        a, b = [slip(k) for k in ("v1", "v2")]
        self.assertGreater(changes(a, b).sum(), 100)
        self.assertFalse(changes(a, b)[:100].any())
        self.assertEqual(a.getchannel("A").tobytes(), b.getchannel("A").tobytes())
        cast, m = project(a)
        x, y = np.rint(cv2.perspectiveTransform(np.array([[[47, 44]]], np.float32), m).ravel()).astype(int)
        self.assertEqual(cast.getpixel((x, y))[3], 0)

    def test_curve_endpoints_kept(self):
        out = path("8 10 C11 4 23 4 29 10 L20 19 Q8 21 8 10Z")
        np.testing.assert_allclose(out[[0, -1]], [[8, 10], [8, 10]])
