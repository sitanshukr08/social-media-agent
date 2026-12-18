"""Synthetic tests for stock delivery and opt-in pause timing."""

import importlib.util
import unittest

import numpy as np

from studio import phrase_rest as rest
from studio.pocket_reader import delivery


class Delivery(unittest.TestCase):
    def test_old_takes_unchanged(self):
        for style, seed in [("warm", 66), ("clear", 41)]:
            self.assertEqual(
                delivery("A duvet, then what?", 2, 4, style),
                ("A doovay, then what?", seed + 2, 0.23),
            )
            self.assertEqual(
                delivery("Enough.", 3, 4, style), ("Enough.", seed + 3, 0.35)
            )

    def test_contrast(self):
        for style, seed in [("contrast", 43), ("lift", 77)]:
            self.assertEqual(delivery("One.", 0, 3, style), ("One.", 66, 0.31))
            self.assertEqual(
                delivery("Try with and without, then stop.", 1, 3, style),
                ("Try with, and without — then stop.", 67, 0.14),
            )
            self.assertEqual(
                delivery("Notice it?", 2, 3, style), ("Notice it?", seed, 0.35)
            )
            self.assertEqual(
                delivery("Unrelated words.", 2, 5, style),
                ("Unrelated words.", 68, 0.22),
            )


class PauseRest(unittest.TestCase):
    def test_only_interior_silences(self):
        x = np.zeros((32000, 2))
        self.assertFalse(rest.pauses(x, 8000))
        x[4000:8000] = [0.1, -0.1]
        x[12000:14000, 1] = 0.1
        x[16000:22000, 0] = -0.1
        x[28000, 0] = 0.1
        self.assertEqual(rest.pauses(x, 8000), [(1, 1.5)])
        x[10000, 1] = -0.002
        self.assertFalse(rest.pauses(x, 8000))

    def test_guards_protect_complete_frames(self):
        gap = (1.111, 1.48)
        for fps in [24, 25, 30]:
            weights = np.array([rest.weight(i, fps, gap) for i in range(fps * 2)])
            use = np.flatnonzero(weights)
            self.assertGreater(len(use), 3)
            self.assertGreater(use[0] / fps, gap[0] + 0.012)
            self.assertLessEqual((use[-1] + 1) / fps, gap[1] - 0.04)
            self.assertLessEqual(weights.max(), 1.0)
            self.assertGreater(weights.max(), 0.9)
            self.assertLess(np.abs(np.diff(weights)).max(), 0.5)

    @unittest.skipUnless(importlib.util.find_spec("cv2"), "motion environment")
    def test_opening_only(self):
        points = np.zeros((468, 2))
        points[[61, 291, 13, 14]] = [[100, 150], [200, 150], [150, 140], [150, 160]]
        image = np.full((300, 300, 3), 90, np.uint8)
        image[142:158, 115:185] = 185
        before = image.copy()
        self.assertFalse(rest.relax(image, points, 0))
        self.assertFalse(rest.relax(image, None, 1))
        for idx, xy in [
            (61, [147, 150]),
            (61, [np.nan, 150]),
            (14, [150, 142]),
            (13, [150, 105]),
        ]:
            invalid = points.copy()
            invalid[idx] = xy
            self.assertFalse(rest.relax(image, invalid, 1))
        np.testing.assert_array_equal(before, image)
        self.assertTrue(rest.relax(image, points, 0.9))
        y, x = np.where(np.any(image != before, axis=-1))
        self.assertGreater(len(y), 0)
        self.assertLess(np.max(abs(y - 150)), 39)
        self.assertLess(np.max(abs(x - 150)), 51)
