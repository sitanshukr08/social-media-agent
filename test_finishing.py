"""Finishing regression tests with generated signals and synthetic geometry."""

import importlib.util
import sys
import unittest

import numpy as np

from studio import finish


class Finishing(unittest.TestCase):
    def test_quiet_and_stereo(self):
        audio = np.zeros((24000, 2))
        self.assertEqual(finish.analyze(audio, 8000), (None, []))
        audio[800:6400, 0] = 0.3
        audio[9000:16200, 1] = -0.3
        audio[16400, 0] = 0.0007
        last, ends = finish.analyze(audio, 8000)
        self.assertEqual(last, 16401 / 8000)
        self.assertEqual(ends, [0.8, 2.025])

    @unittest.skipUnless(importlib.util.find_spec("scipy"), "needs motion environment")
    def test_transient_bass_only_and_never_clip(self):
        rate = 16000
        t = np.arange(rate * 2) / rate
        signal = 0.2 * np.sin(2 * np.pi * 270 * t)
        bass = np.sin(2 * np.pi * 90 * t)
        master = np.column_stack((signal, -signal))
        master[t >= 1] = 0
        copy, edits = finish.mix(master, rate, [1])
        self.assertFalse(edits)
        np.testing.assert_array_equal(copy, master)
        master[:, 0] += np.where((t >= 0.83) & (t < 1), 0.09, 0.006) * bass
        master[:, 1] = -master[:, 0]
        mixed, edits = finish.mix(master, rate, [1])
        self.assertEqual(edits, [1])
        self.assertLess(np.abs(mixed).max(), 1)
        np.testing.assert_array_equal(mixed[:12000], master[:12000])
        np.testing.assert_array_equal(mixed[17600:], master[17600:])
        np.testing.assert_allclose(mixed[:, 0], -mixed[:, 1])
        band = (t >= 0.86) & (t < 0.96)
        self.assertLess(
            abs(mixed[band, 0] @ bass[band]), 0.7 * abs(master[band, 0] @ bass[band])
        )

    def test_unsafe_mouth(self):
        p = np.zeros((468, 2))
        p[[61, 291, 13, 14]] = [[80, 120], [160, 120], [120, 120], [120, 122]]
        self.assertIsNotNone(finish.mouth(p, 240, 240))
        for index, value in [
            (61, [2, 120]),
            (291, [160, 145]),
            (13, [120, 90]),
            (14, [np.nan, 120]),
        ]:
            unsafe = p.copy()
            unsafe[index] = value
            self.assertIsNone(finish.mouth(unsafe, 240, 240))

    @unittest.skipUnless(importlib.util.find_spec("cv2"), "needs motion environment")
    def test_settle_only_inside_mouth(self):
        image = np.full((300, 300, 3), 100, np.uint8)
        clean = image.copy()
        image[144:156, 130:170] = 220
        image[67:85] = 40
        before = image.copy()
        finish.settle(image, clean, (np.array([150, 150]), np.array([1, 0]), 100), 1)
        np.testing.assert_array_equal(image[:100], before[:100])
        np.testing.assert_array_equal(image[144:156, 130:170], clean[144:156, 130:170])

    @unittest.skipUnless(sys.platform == "linux", "Linux worker")
    def test_delivery_retains_end_cues(self):
        from studio.worker import delivery_frames

        report = {"last_sound": 8.45}
        self.assertEqual(delivery_frames(report, []), 270)
        self.assertEqual(delivery_frames(report, [{"end": 12.1}]), 363)
        self.assertEqual(delivery_frames({"last_sound": 14.9}, []), 450)
        self.assertEqual(delivery_frames(None, []), 450)
        self.assertEqual(delivery_frames({"last_sound": None}, []), 450)
