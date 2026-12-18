"""Visible upper seam motion and absence of edits across a contact."""
import importlib.util
import unittest

import numpy as np

from studio.dental_detail import DentalDetail
from test_dental import sample


@unittest.skipUnless(importlib.util.find_spec("cv2"), "Requires the avatar environment")
class DentalDetailTests(unittest.TestCase):
    def test_visible_seam_moves_without_changing_off_rows_or_range(self):
        model = DentalDetail()
        self.assertFalse(model.apply(*sample()))
        frame, points = sample(2, brightness=201)
        before = frame.copy()
        self.assertTrue(model.apply(frame, points))
        changed = np.any(frame != before, axis=2)
        self.assertFalse(changed[:115].any() or changed[125:].any())
        self.assertFalse(changed[:, :136].any() or changed[:, 184:].any())
        line = frame[120, 136:184, 1]
        self.assertTrue(line.min() >= 72 and line.max() <= 201)
        seam = np.flatnonzero(line < 125) - 24
        self.assertTrue(np.all(np.diff(seam) == 1))
        self.assertLess(abs(seam.mean()), 1)

    def test_reopening_does_not_reuse_previous_teeth(self):
        for mode in ("closed", "one_side", "two_rows", "flat"):
            model = DentalDetail()
            model.apply(*sample())
            frame, points = sample(2)
            if mode == "closed":
                frame[:] = (46, 63, 149)
            elif mode == "one_side":
                frame[:, 163:] = (46, 63, 149)
            elif mode == "two_rows":
                frame[117:] = (46, 63, 149)
            else:
                frame[115:125, 136:184] = 177
            for image, track in [(frame, points), sample(2)]:
                before = image.copy()
                self.assertFalse(model.apply(image, track), mode)
                np.testing.assert_array_equal(before, image)

    def test_jump_and_invalid_tracks(self):
        for offset in ((17, 0), (0, 16), (np.nan, 0), (0, -120)):
            model = DentalDetail()
            model.apply(*sample())
            frame, points = sample(2)
            points[[61, 291]] += offset
            self.assertFalse(model.apply(frame, points))
