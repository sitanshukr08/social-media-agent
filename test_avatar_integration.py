"""Opt-in GPU smoke tests. Supply a rights-cleared portrait, matching-duration donor and WAV."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
import wave



@unittest.skipUnless(os.name=="posix" and os.environ.get("STUDIO_AVATAR_FIXTURES"), "set STUDIO_AVATAR_FIXTURES for GPU tests")
class AvatarIntegration(unittest.TestCase):
    def test_both_backends(self):
        from studio import avatar
        fixture = Path(os.environ["STUDIO_AVATAR_FIXTURES"])
        with wave.open(str(fixture/"audio.wav"), "rb") as wav:
            duration = wav.getnframes()/wav.getframerate()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(os.environ.get("STUDIO_AVATAR_RESULTS", tmp))
            for backend, filename in [("soulx","portrait.png"), ("musetalk","donor.mp4")]:
                with self.subTest(backend=backend):
                    target = out/(backend+".mp4")
                    self.assertTrue(avatar.readiness()[backend])
                    started = time.monotonic()
                    avatar.render(fixture/filename, fixture/"audio.wav", target)
                    elapsed = time.monotonic()-started
                    streams = json.loads(subprocess.check_output(["ffprobe","-v","error","-count_frames",
                        "-show_streams","-of","json",str(target)]))["streams"]
                    self.assertEqual(len(streams), 1)
                    self.assertEqual(streams[0]["codec_name"], "h264")
                    self.assertLess(abs(float(streams[0]["duration"])-duration), .05)
                    self.assertGreater(int(streams[0]["nb_read_frames"]), 1)
                    hashes = subprocess.check_output(["ffmpeg","-v","error","-i",str(target),"-vf",
                        "fps=3,scale=96:96","-f","framemd5","-"],text=True)
                    distinct = len({r.rsplit(",",1)[-1] for r in hashes.splitlines() if not r.startswith("#")})
                    self.assertGreater(distinct, 1)
                    if os.environ.get("STUDIO_AVATAR_RESULTS"):
                        report = {"backend": backend, "wall_seconds": round(elapsed,2),
                                  "width": streams[0]["width"], "height": streams[0]["height"],
                                  "decoded_frames": int(streams[0]["nb_read_frames"]),
                                  "duration": float(streams[0]["duration"]), "fps": streams[0]["avg_frame_rate"],
                                  "full_decode": "pass", "distinct_3fps_thumbnails": distinct}
                        for name,path in [("visual",fixture/filename),("audio",fixture/"audio.wav"),("picture",target)]:
                            report[name+"_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
                        target.with_suffix(".json").write_text(json.dumps(report,indent=2)+"\n")


if __name__=="__main__":
    unittest.main()
