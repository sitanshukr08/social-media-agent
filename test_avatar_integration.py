"""Opt-in GPU smoke tests. Supply a rights-cleared portrait, matching-duration donor and WAV."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import wave

from studio import avatar


@unittest.skipUnless(os.environ.get("STUDIO_AVATAR_FIXTURES"), "set STUDIO_AVATAR_FIXTURES for GPU tests")
class AvatarIntegration(unittest.TestCase):
    def test_both_backends(self):
        fixture = Path(os.environ["STUDIO_AVATAR_FIXTURES"])
        with wave.open(str(fixture/"audio.wav"), "rb") as wav:
            duration = wav.getnframes()/wav.getframerate()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(os.environ.get("STUDIO_AVATAR_RESULTS", tmp))
            for backend, filename in [("soulx","portrait.png"), ("musetalk","donor.mp4")]:
                with self.subTest(backend=backend):
                    target = out/(backend+".mp4")
                    self.assertTrue(avatar.readiness()[backend])
                    avatar.render(fixture/filename, fixture/"audio.wav", target)
                    streams = json.loads(subprocess.check_output(["ffprobe","-v","error","-count_frames",
                        "-show_streams","-of","json",str(target)]))["streams"]
                    self.assertEqual(len(streams), 1)
                    self.assertEqual(streams[0]["codec_name"], "h264")
                    self.assertLess(abs(float(streams[0]["duration"])-duration), .05)
                    self.assertGreater(int(streams[0]["nb_read_frames"]), 1)
                    hashes = subprocess.check_output(["ffmpeg","-v","error","-i",str(target),"-vf",
                        "fps=3,scale=96:96","-f","framemd5","-"],text=True)
                    self.assertGreater(len({r.rsplit(",",1)[-1] for r in hashes.splitlines() if not r.startswith("#")}), 1)


if __name__=="__main__":
    unittest.main()
