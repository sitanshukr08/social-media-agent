"""Synthetic media-free regression checks for the optional eye compositor."""

import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import wave

import numpy as np

from studio import speech_eyes as eyes


def track():
    points = np.zeros((8, 478, 2))
    for start, ids, iris in zip((50, 180), eyes.EYES, (468, 473)):
        theta = np.arange(16) * np.pi / 8
        points[:, ids, 0] = start + 35 * (1 - np.cos(theta))
        points[:, ids, 1] = 100 - 10 * np.sin(theta)
        points[:, iris, :] = [start + 35, 100]
    return points


class EyeTiming(unittest.TestCase):
    def events(self, pcm):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.wav"
            with wave.open(str(path), "wb") as f:
                f.setparams((1, 2, 16000, 0, "NONE", "NONE"))
                f.writeframes(np.asarray(pcm, dtype="<i2").tobytes())
            return eyes.timeline(path)

    def test_silence_and_pad(self):
        self.assertEqual(self.events(np.zeros(32000)), {"blinks": [], "gaze": []})
        tone = 6000 * np.sin(np.arange(32000) * 0.3)
        clip = np.r_[tone, np.zeros(8000)]
        self.assertEqual(self.events(clip), self.events(np.r_[clip, np.zeros(80000)]))

    def test_only_internal_pauses_and_no_redirected_gaze(self):
        tone = 1500 * np.sin(np.arange(56000) * 0.12)
        tone[18000:22000] *= 5
        a = self.events(np.r_[tone, np.zeros(8000), tone, np.zeros(8000)])
        b = self.events(np.r_[tone, np.zeros(16000), tone, np.zeros(8000)])
        self.assertEqual(len(a["blinks"]), 1)
        self.assertEqual(a, b)
        self.assertEqual(a["gaze"], [])
        self.assertEqual(self.events(np.r_[tone, np.zeros(48000)])["blinks"], [])
        self.assertEqual(self.events(np.r_[tone, np.zeros(3200), tone])["blinks"], [])
        shifted = self.events(np.r_[np.zeros(8000), tone, np.zeros(8000), tone])
        self.assertAlmostEqual(shifted["blinks"][0] - a["blinks"][0], .5)
        multiple = self.events(np.tile(np.r_[tone, np.zeros(8000)], 4))
        self.assertGreaterEqual(min(np.diff(multiple["blinks"])), 4.5)

    def test_reject_unknown_natural_or_unstable_motion(self):
        p = track()
        self.assertTrue(eyes.safe_track(p, 320, 200))
        self.assertFalse(eyes.safe_track(p[:, :468], 320, 200))
        self.assertFalse(eyes.safe_track(p, 240, 200))
        for point, value in [
            (159, [85, 109]),
            (33, [np.nan, 100]),
            (468, [100, 100]),
            (33, [61, 100]),
        ]:
            changed = p.copy()
            changed[3, point] = value
            self.assertFalse(eyes.safe_track(changed, 320, 200))

    @unittest.skipUnless(importlib.util.find_spec("cv2"), "requires avatar OpenCV")
    def test_pair_and_locality(self):
        image = np.random.default_rng(4).integers(0, 256, (200, 320, 3), dtype=np.uint8)
        cues = {"blinks": [1], "gaze": [[3, 0.7]]}
        for t in (1, 3, 5):
            result = image.copy()
            eyes.animate(result, track()[0], t, cues)
            diff = np.any(result != image, axis=2)
            self.assertFalse(diff[135:].any() or diff[:55].any() or diff[:, :30].any())
            self.assertEqual(bool(diff[:, :150].any()), t == 1)
            self.assertEqual(bool(diff[:, 150:].any()), t == 1)
