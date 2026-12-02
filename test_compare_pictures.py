import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from studio import compare_pictures as compare


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe") and importlib.util.find_spec("numpy"),
                     "requires FFmpeg, ffprobe and NumPy")
class PictureReviewTests(unittest.TestCase):
    def setUp(self):
        self.space = TemporaryDirectory()
        self.addCleanup(self.space.cleanup)
        self.base = Path(self.space.name)
        self.left = self.base / "left.mp4"
        self.right = self.base / "right.mp4"
        self.wav = self.base / "approved.wav"
        self.bundle = self.base / "new bundle"

        for path, angle in [(self.left, "0"), (self.right, "90")]:
            self.ffmpeg("-f", "lavfi", "-i", "testsrc2=s=160x120:r=24000/1001",
                        "-f", "lavfi", "-i", "sine=frequency=250",
                        "-frames:v", "10", "-vf", "hue=h=" + angle, "-c:v", "libx264",
                        "-threads", "1", "-c:a", "aac", "-shortest", str(path))
        # The source WAV legitimately ends inside the next fractional video frame.
        self.ffmpeg("-f", "lavfi", "-i", "sine=frequency=773:sample_rate=44100:duration=0.43",
                    "-af", "pan=stereo|c0=c0|c1=-1*c0", "-c:a", "pcm_s16le", str(self.wav))

    @staticmethod
    def ffmpeg(*args):
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", *args], check=True)

    def build(self):
        return compare.build(self.left, self.right, self.wav, self.bundle, "Original %", "Candidate's face")

    def test_fractional_frame_bundle_matches_both_pictures_and_all_audio(self):
        report = self.build()
        self.assertEqual(set(p.name for p in self.bundle.iterdir()), {"comparison.mp4", "receipt.json"})
        self.assertEqual(report, json.loads((self.bundle / "receipt.json").read_text()))
        self.assertEqual(report["native_frames_checked"], 10)
        self.assertTrue(report["identical_presentation_timestamps"])
        self.assertGreater(report["wav_minus_video_seconds"], 0)
        self.assertLess(report["wav_minus_video_seconds"], 1 / 24)
        self.assertEqual(len(report["audio"]["zero_lag_correlations"]), 2)
        self.assertTrue(all(score > .97 for score in report["audio"]["zero_lag_correlations"]))
        self.assertTrue(all(p["frames_checked"] == 10 for p in report["panels"]))
        movie = self.bundle / "comparison.mp4"
        self.assertEqual(report["comparison_sha256"], hashlib.sha256(movie.read_bytes()).hexdigest())
        with self.assertRaises(FileExistsError):
            self.build()

    def test_mismatched_timing_and_failed_verification_leave_no_partial_bundle(self):
        mismatch = self.base / "other.mp4"
        self.ffmpeg("-f", "lavfi", "-i", "testsrc2=s=160x120:r=25", "-frames:v", "10",
                    "-c:v", "libx264", "-threads", "1", str(mismatch))
        original = self.right
        self.right = mismatch
        with self.assertRaisesRegex(ValueError, "timestamps"):
            self.build()
        self.right = original
        before = set(self.base.iterdir())
        with patch.object(compare, "check_audio", side_effect=ValueError("failed late")):
            with self.assertRaisesRegex(ValueError, "failed late"):
                self.build()
        self.assertEqual(before, set(self.base.iterdir()))
        self.assertFalse(self.bundle.exists())

    def test_excess_audio_is_refused_without_trimming(self):
        self.wav = self.base / "long.wav"
        self.ffmpeg("-f", "lavfi", "-i", "sine=duration=1", str(self.wav))
        with self.assertRaisesRegex(ValueError, "WAV and picture duration"):
            self.build()
        self.assertFalse(self.bundle.exists())


if __name__ == "__main__":
    unittest.main()
