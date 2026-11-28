from array import array
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import wave

import reel


class PrivateExportTests(unittest.TestCase):
    def setUp(self):
        self.workspace = tempfile.TemporaryDirectory()
        self.addCleanup(self.workspace.cleanup)
        self.root = Path(self.workspace.name)
        self.wav = self.root / "approved voice.wav"
        self.output = self.root / "review.mp4"
        samples = array("h", (round(8000 * math.sin(2*math.pi*440*i/16000)) for i in range(16000)))
        if sys.byteorder != "little":
            samples.byteswap()
        with wave.open(str(self.wav), "wb") as f:
            f.setparams((1, 2, 16000, 0, "NONE", ""))
            f.writeframes(samples.tobytes())

    def ffmpeg(self, *args):
        return subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", "-xerror", *map(str,args)])

    def test_still_exports_from_cli_without_overwrite(self):
        still = self.root / "portrait.png"
        self.ffmpeg("-f","lavfi","-i","color=blue:s=90x160","-frames:v","1","-threads","1",still)
        subprocess.run([sys.executable, reel.__file__, still, self.wav, self.output], check=True)
        before = self.output.stat()
        with self.assertRaises(FileExistsError):
            reel.render(still, self.wav, self.output)
        self.assertEqual(before.st_ino, self.output.stat().st_ino)
        self.ffmpeg("-i",self.output,"-f","null","-")

    def test_moving_input_keeps_only_approved_audio_and_holds_last_frame(self):
        source = self.root / "moving source.mp4"
        self.ffmpeg("-f","lavfi","-i","testsrc2=s=320x180:r=30",
                    "-f","lavfi","-i","sine=frequency=1000","-t","1","-c:v","libx264","-c:a","aac",source)
        reel.render(source, self.wav, self.output)
        def frame(t):
            return self.ffmpeg("-ss",t,"-i",self.output,"-frames:v","1","-vf","scale=32:32",
                               "-pix_fmt","gray","-f","rawvideo","-")
        self.assertNotEqual(frame("0.1"), frame("0.7"))
        self.assertLess(max(abs(a-b) for a,b in zip(frame("2"),frame("14"))),4)
        pcm = array("h")
        pcm.frombytes(self.ffmpeg("-i",self.output,"-vn","-ar","16000","-ac","1","-f","s16le","-"))
        if sys.byteorder != "little":
            pcm.byteswap()
        # The 440 Hz narration replaces the source's 1 kHz tone; its tail is silent.
        tone = sum(x * math.sin(2*math.pi*440*i/16000) for i,x in enumerate(pcm[:16000]))
        self.assertGreater(tone / 16000, 3000)
        self.assertLess(max(map(abs,pcm[32000:])),10)

    def test_invalid_inputs_leave_no_output(self):
        fake = self.root / "bad.png"
        fake.write_bytes(b"not an image")
        with self.assertRaises(subprocess.CalledProcessError):
            reel.render(fake, self.wav, self.output)
        self.assertFalse(self.output.exists())
        with wave.open(str(self.wav),"wb") as f:
            f.setparams((1,2,16000,0,"NONE",""))
            f.writeframes(bytes(16 * 16000 * 2))
        with self.assertRaisesRegex(ValueError,"15 seconds"):
            reel.render(fake,self.wav,self.output)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
