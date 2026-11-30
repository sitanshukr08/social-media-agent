"""Offline state-machine checks. The avatar fixture isolates restart and export behavior."""

from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

if os.name != "posix":
    raise unittest.SkipTest("The production worker uses Linux file locks.")

from studio import jobs, worker


class ProductionJobTests(unittest.TestCase):
    def setUp(self):
        space = tempfile.TemporaryDirectory()
        self.addCleanup(space.cleanup)
        self.directory = Path(space.name)
        env = patch.dict(os.environ, {"STUDIO_HOME": str(self.directory)})
        env.start()
        self.addCleanup(env.stop)

    def test_resume_rechecks_lock_and_persists_failure(self):
        info = jobs.create("An opening thought. A short takeaway.")
        folder = jobs.directory(info["id"])
        info["status"] = "rendering"
        jobs.save(folder, info)
        with jobs.locked(folder):
            self.assertEqual(jobs.status(folder)["status"], "rendering")
        self.assertEqual(jobs.status(folder)["status"], "failed")
        self.assertEqual(jobs.read(folder)["status"], "failed")
        with self.assertRaises(FileNotFoundError):
            jobs.directory("../other")

    def test_completed_worker_releases_lock_before_library_shutdown(self):
        job = jobs.create("Test the completed state.")
        folder = jobs.directory(job["id"])
        # Simulate a slow interpreter finalizer after the worker has saved its state.
        code = (
            "import atexit,sys,time; from studio import jobs,worker; "
            "atexit.register(time.sleep,2); "
            "atexit.register(lambda: (jobs.directory(sys.argv[1])/'done').touch()); "
            "worker.produce=lambda folder: None; worker.main()"
        )
        with jobs.locked(folder) as lock:
            process = subprocess.Popen(
                [sys.executable, "-c", code, job["id"], str(lock.fileno())],
                pass_fds=(lock.fileno(),),
            )
        try:
            for _ in range(100):
                if (folder / "done").exists():
                    break
                time.sleep(0.02)
            self.assertTrue((folder / "done").exists())
            self.assertIsNone(process.poll())
            with jobs.locked(folder):
                pass
        finally:
            self.assertEqual(process.wait(timeout=5), 0)

    def test_bad_caption_intervals(self):
        for time in [float("nan"), -1, 16, 0]:
            with self.assertRaises(ValueError):
                jobs.check_captions([{"text": "word", "start": 0, "end": time}])

    def test_caption_retry_reuses_inference_and_preserves_audio(self):
        info = jobs.create("A quiet scene.")
        folder = jobs.directory(info["id"])
        wav = folder / "source.wav"
        movie = folder / "fixture.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=300:duration=1",
                str(wav),
            ],
            check=True,
        )
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=s=64x64:d=1",
                "-c:v",
                "libx264",
                str(movie),
            ],
            check=True,
        )
        info.update(
            approved=True, visual=movie.name, narration=wav.name, status="rendering"
        )
        jobs.save(folder, info)
        with patch(
            "studio.avatar.render",
            side_effect=lambda visual, audio, out: shutil.copyfile(visual, out),
        ) as model:
            worker.produce(folder)
            first = jobs.read(folder)
            self.assertEqual(first["status"], "ready")
            before = first["preview_sha256"]

            def soundtrack():
                return subprocess.check_output(
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-i",
                        str(folder / "preview.mp4"),
                        "-map",
                        "0:a:0",
                        "-c:a",
                        "copy",
                        "-f",
                        "hash",
                        "-",
                    ]
                )

            audio_hash = soundtrack()
            first.update(
                captions=[{"text": "Changed caption", "start": 2, "end": 4}],
                auto_captions=False,
            )
            first["release"] = {"sha256": before}
            jobs.invalidate(folder, first)
            self.assertNotIn("release", first)
            jobs.save(folder, first)
            worker.produce(folder)
            after = jobs.read(folder)
            self.assertEqual(after["checkpoints"], first["checkpoints"])
            self.assertNotEqual(before, after["preview_sha256"])
            self.assertEqual(audio_hash, soundtrack())
            model.assert_called_once()


if __name__ == "__main__":
    unittest.main()
