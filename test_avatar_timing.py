from pathlib import Path
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
import wave

if os.name != "posix":
    raise unittest.SkipTest("The production worker uses Linux file locks.")

from studio.avatar import conditioning_indices, mouth_alpha, single_face
from studio.compare_timing import pad_to_frame


class TimingTests(unittest.TestCase):
    def test_lip_mask_protects_donor_skin_and_covers_open_mouth(self):
        import numpy as np

        face = np.zeros((468, 2))
        with self.assertRaisesRegex(ValueError, "lip corners"):
            mouth_alpha(face, 220, 260)
        face[[61, 291]] = [[70, 145], [150, 135]]
        face[[0, 17, 13, 14]] = [[110, 123], [110, 182], [110, 132], [110, 162]]
        alpha = mouth_alpha(face, 220, 260)
        self.assertTrue(np.isfinite(alpha).all())
        self.assertTrue(np.all((alpha >= 0) & (alpha <= 1)))
        for x, y in face[[61, 291, 0, 17, 13, 14]].astype(int):
            self.assertEqual(alpha[y, x], 1)
        for x, y in [(110, 70), (25, 140), (195, 140), (110, 218)]:
            self.assertEqual(alpha[y, x], 0)
        self.assertTrue(np.any((alpha > 0) & (alpha < 1)))

    def test_tracking_retries_only_an_empty_detection(self):
        face = object()
        primary, load = Mock(), Mock()
        primary.process.return_value = SimpleNamespace(multi_face_landmarks=[face])
        self.assertIs(single_face(primary, load, b"frame", 2), face)
        load.assert_not_called()
        primary.process.return_value.multi_face_landmarks = [face, object()]
        with self.assertRaisesRegex(ValueError, "frame 2"):
            single_face(primary, load, b"frame", 2)
        load.assert_not_called()
        primary.process.return_value.multi_face_landmarks = None
        load.return_value.process.return_value = SimpleNamespace(multi_face_landmarks=[face])
        self.assertIs(single_face(primary, load, b"frame", 2), face)
        for ambiguous in ([], [face, object()]):
            load.return_value.process.return_value.multi_face_landmarks = ambiguous
            with self.assertRaisesRegex(ValueError, "frame 2"):
                single_face(primary, load, b"frame", 2)

    def test_only_conditioning_moves(self):
        self.assertEqual(conditioning_indices(4, 0), [0, 1, 2, 3])
        self.assertEqual(conditioning_indices(4, 1), [0, 0, 1, 2])
        self.assertEqual(conditioning_indices(4, -1), [1, 2, 3, 3])
        self.assertEqual(conditioning_indices(1, 3), [0])

    def test_master_preserves_stereo_samples_and_pads_only_the_tail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rate, width, frames, fps in [(22050, 2, 22051, 24), (8000, 1, 8137, 30), (48000, 2, 48000, 25)]:
                with self.subTest(rate=rate):
                    src, out = root / "in.wav", root / "out.wav"
                    data = bytes([33, 65]) * (width * frames)
                    with wave.open(str(src), "wb") as f:
                        f.setparams((2, width, rate, 0, "NONE", "not compressed"))
                        f.writeframes(data)
                    padded = pad_to_frame(src, out, fps)
                    with wave.open(str(out), "rb") as f:
                        self.assertEqual(f.getnchannels(), 2)
                        self.assertEqual(f.getnframes(), frames + padded)
                        self.assertEqual(f.readframes(frames), data)
                        silence = bytes([128 if width == 1 else 0])
                        self.assertEqual(f.readframes(padded), silence * padded * 2 * width)
                    self.assertLess(padded, rate / fps + 1)
                    if frames == rate:
                        self.assertEqual(padded, 0)
