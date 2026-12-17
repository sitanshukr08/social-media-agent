"""Media-free checks for the causal upper-incisor stabilizer."""

import importlib.util
import unittest

import numpy as np

from studio.dental import DentalStabilizer


def sample(seam=0, brightness=175, center=160):
    points = np.zeros((468, 2))
    points[[61, 291]] = ((center - 80, 120), (center + 80, 120))
    frame = np.full((240, 320, 3), (46, 63, 149), dtype=np.uint8)
    if seam is not None:
        frame[115:125, center - 24:center + 24] = brightness
        frame[115:125, center + seam - 1:center + seam + 2] = 72
    return frame, points


@unittest.skipUnless(importlib.util.find_spec("cv2"), "Requires the avatar environment")
class DentalTests(unittest.TestCase):
    def test_seam_shift_reduced_inside_existing_teeth(self):
        d = DentalStabilizer()
        self.assertFalse(d.apply(*sample()))
        frame, points = sample(2, 189)
        original = frame.copy()
        self.assertTrue(d.apply(frame, points))
        changed = np.any(original != frame, axis=2)
        self.assertFalse(changed[:115].any() or changed[125:].any())
        self.assertFalse(changed[:, :136].any() or changed[:, 184:].any())
        # The dark trough has moved back toward center. It remains a single seam.
        trough = np.flatnonzero(frame[120, :, 1][136:184] < 120) + 136
        self.assertLess(abs(trough.mean() - 160), 2)
        self.assertTrue(np.all(np.diff(trough) == 1))
        self.assertGreaterEqual(frame[120, 150, 1], 180)
        self.assertLess(frame[120, 150, 1], 189)

    def test_closure_resets_history_and_reopening_is_untouched(self):
        d = DentalStabilizer()
        for seam in (0, None, 2):
            frame, points = sample(seam)
            original = frame.copy()
            self.assertFalse(d.apply(frame, points))
            np.testing.assert_array_equal(original, frame)

    def test_skip_ambiguous_and_discontinuous_inputs(self):
        for x, y in [(50, 120), (160, 0), (185, 120), (np.nan, 120)]:
            d = DentalStabilizer()
            d.apply(*sample())
            frame, points = sample(2)
            original = frame.copy()
            points[[61, 291]] += (x - 160, y - 120)
            self.assertFalse(d.apply(frame, points))
            np.testing.assert_array_equal(original, frame)

    def test_no_seam_or_only_one_side(self):
        for start in (136, 162):
            d = DentalStabilizer()
            d.apply(*sample())
            frame, points = sample(None)
            frame[115:125, start:184] = 186
            original = frame.copy()
            self.assertFalse(d.apply(frame, points))
            np.testing.assert_array_equal(original, frame)

    def test_whole_face_motion_moves_the_anchor(self):
        d = DentalStabilizer()
        d.apply(*sample())
        frame, points = sample(center=164)
        original = frame.copy()
        self.assertFalse(d.apply(frame, points))
        np.testing.assert_array_equal(original, frame)
