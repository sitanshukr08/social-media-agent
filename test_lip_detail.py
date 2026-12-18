"""Synthetic checks for lip contrast and post-speech closure."""

import importlib.util
import unittest

import numpy as np

from studio.lip_detail import definition
from studio.finish import settle


@unittest.skipUnless(importlib.util.find_spec("cv2"), "Requires the motion environment")
class MouthFinishTests(unittest.TestCase):
    def setUp(self):
        self.points = np.zeros((468, 2))
        self.points[[61, 291]] = [[80, 160], [240, 160]]

    def test_detail_bounds_and_no_new_extremes(self):
        import cv2

        x = np.full((320, 320, 3), 50, np.uint8)
        x[:, 140:180] = [175, 185, 200]
        x = cv2.GaussianBlur(x, (11, 11), 2)
        before = x.copy()
        self.assertTrue(definition(x, self.points))
        self.assertLessEqual(abs(x.astype(int) - before).max(), 8)
        np.testing.assert_array_equal(x[:115], before[:115])
        np.testing.assert_array_equal(x[215:], before[215:])
        np.testing.assert_array_equal(x[:, :66], before[:, :66])
        kernel = np.ones((3, 3), np.uint8)
        self.assertTrue(np.all(x <= cv2.dilate(before, kernel)))
        self.assertTrue(np.all(x >= cv2.erode(before, kernel)))

    def test_no_detail_for_flat_missing_or_unsafe(self):
        img = np.full((320, 320, 3), 125, np.uint8)
        self.assertFalse(definition(img, None))
        self.assertFalse(definition(img, self.points))
        for left in [[0, 0], [np.nan, 130], [218, 160], [70, 80]]:
            p = self.points.copy()
            p[61] = left
            self.assertFalse(definition(img, p))

    def test_closing_highlight_is_local_and_only_during_transition(self):
        geometry = (np.array([160, 160]), np.array([1, 0]), 160)
        raw = np.full((320, 320, 3), 90, np.uint8)
        original = raw.copy()
        raw[145:183, 110:210] = 210
        for phase in (1 / 6, 2 / 6, 0.5, 1):
            a = raw.copy()
            b = raw.copy()
            settle(a, original, geometry, phase)
            settle(b, original, geometry, phase, clean_contact=True)
            if phase in (1 / 6, 1):
                np.testing.assert_array_equal(a, b)
            else:
                self.assertTrue(np.all(b <= a))
                np.testing.assert_array_equal(a[:150], b[:150])
                np.testing.assert_array_equal(a[:, 220:], b[:, 220:])
        # A narrow highlight centered on the aperture remains narrow under compression.
        raw[:] = 90
        raw[169:171, 110:210] = 230
        a = raw.copy()
        settle(a, original, geometry, 0.5)
        settle(raw, original, geometry, 0.5, clean_contact=True)
        self.assertGreater(np.count_nonzero(raw != a), 0)
