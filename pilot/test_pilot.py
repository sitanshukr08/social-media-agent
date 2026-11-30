"""End-to-end media plumbing with original tones and FFmpeg test patterns."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from .pilot import ff, run, VARIANTS


class PilotFixture(unittest.TestCase):
    def test_private_trial(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            run("init", root, "dev")
            with self.assertRaises(ValueError):
                run("prepare", root, "dev")
            (root / "pilot.json").write_text(json.dumps({"kind": "fixture", "local_use_approved": True}))
            for i, variant in enumerate(VARIANTS):
                ff("-f", "lavfi", "-i", f"sine=frequency={320+i*100}:duration=20", root / f"enrollment/{variant}.wav")
            ff("-f", "lavfi", "-i", "color=blue:s=64x64", "-frames:v", "1", "-threads", "1", root / "donor/portrait.png")
            ff("-f", "lavfi", "-i", "testsrc2=s=64x64:r=24:d=20", root / "donor/motion.mp4")
            for folder, color in [("evaluation", "red"), ("sealed", "green")]:
                ff("-f", "lavfi", "-i", f"color={color}:s=64x64:r=24:d=10", "-f", "lavfi", "-i",
                   "sine=frequency=440:duration=10", "-shortest", root / folder / "filmed.mp4")
                (root / folder / "line.txt").write_text(folder)
            run("prepare", root, "dev")
            self.assertEqual({p.name for p in (root/"prepare-dev").iterdir()},
                             {"motion.mp4", "real.wav", "portrait.png", "line.txt", *(v+".wav" for v in VARIANTS)})
            renders = root / "renders/dev"
            renders.mkdir()
            for v in VARIANTS:
                shutil.copyfile(root/"prepare-dev/real.wav", renders/(v+".wav"))
            for v in ("chronological", "hybrid", "real-avatar", "clone-avatar"):
                shutil.copyfile(root/"evaluation/filmed.mp4", renders/(v+".mp4"))
            for action in ("listen", "methods", "compare"):
                run(action, root, "dev")
            self.assertEqual(set(json.loads((root/"operator/listen-dev-key.json").read_text()).values()),
                             {"recorded", *VARIANTS})
            with self.assertRaises(ValueError):
                run("prepare", root, "sealed")
            (root/"operator/settings.json").write_text('{"selected_variant":"pauses","renderer":"fixture"}')
            run("lock", root, "dev")
            run("prepare", root, "sealed")
            (root/"sealed/line.txt").write_text("changed")
            with self.assertRaises(ValueError):
                run("prepare", root, "sealed")
