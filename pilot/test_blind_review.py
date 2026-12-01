"""Portable-review acceptance with generated colors and a recorded tone fixture."""

import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import wave
import zipfile

from .blind_review import build, timeline
from .pilot import ff


class BlindReviewTest(unittest.TestCase):
    def test_three_panels_and_external_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, color in (("ref", "red"), ("first", "lime"), ("second", "blue")):
                ff(
                    "-f",
                    "lavfi",
                    "-i",
                    f"color={color}:s=96x112:r=24",
                    "-frames:v",
                    "12",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    root / (name + ".mp4"),
                )
            ff("-f", "lavfi", "-i", "sine=f=660:r=16000:d=0.5", root / "tone.wav")
            row = dict(
                reference="ref.mp4",
                first="first.mp4",
                second="second.mp4",
                audio="tone.wav",
                source_frame=240,
            )
            manifest = root / "local.json"
            manifest.write_text(
                json.dumps({"credit": "Fixture & test", "cases": [row]})
            )
            out = root / "result"
            build(manifest, out)
            with zipfile.ZipFile(out / "review.zip") as z:
                self.assertEqual(
                    sorted(z.namelist()), ["case-1.mp4", "index.html", "ratings.csv"]
                )
                page = z.read("index.html").decode()
                self.assertIn("10.000 s", page)
                self.assertIn("Fixture &amp; test", page)
                self.assertNotIn("first.mp4", page)
                self.assertIsNone(z.testzip())
            movie = out / "review" / "case-1.mp4"
            self.assertEqual(timeline(movie), (24, 12))
            order = json.loads((out / "operator-key.json").read_text())["1"]
            rgb = subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    str(movie),
                    "-an",
                    "-vf",
                    "scale=3:1",
                    "-frames:v",
                    "1",
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "rgb24",
                    "-",
                ]
            )
            colors = [max(range(3), key=lambda j: rgb[3 * i + j]) for i in range(3)]
            self.assertEqual(
                colors,
                [
                    0,
                    1 if order["A"] == "first" else 2,
                    1 if order["B"] == "first" else 2,
                ],
            )
            audio = subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    str(movie),
                    "-map",
                    "0:a:0",
                    "-t",
                    "0.5",
                    "-ar",
                    "16000",
                    "-ac",
                    "1",
                    "-f",
                    "s16le",
                    "-",
                ]
            )
            self.assertEqual(len(audio), 16000)
            self.assertTrue(any(audio))
            with self.assertRaises(FileExistsError):
                build(manifest, out)
            with wave.open(str(root / "short.wav"), "wb") as wav:
                wav.setparams((1, 2, 16000, 0, "NONE", ""))
                wav.writeframes(bytes(1600))
            row["audio"] = "short.wav"
            manifest.write_text(json.dumps({"credit": "fixture", "cases": [row]}))
            with self.assertRaisesRegex(ValueError, "audio duration"):
                build(manifest, root / "invalid")
            self.assertFalse((root / "invalid").exists())
