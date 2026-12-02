"""Compare MuseTalk's normal audio conditioning to a fixed native-frame shift locally."""

import argparse
from fractions import Fraction
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import wave

from . import avatar, jobs


def pad_to_frame(source, output, fps):
    """Keep every PCM sample and pad only to the next complete output video frame."""
    with wave.open(str(source), "rb") as src:
        rate, frames = src.getframerate(), src.getnframes()
        video_frames = -(-frames * fps // rate)
        target = -(-video_frames * rate // fps)
        with wave.open(str(output), "wb") as dest:
            dest.setparams(src.getparams())
            dest.writeframes(src.readframes(frames))
            sample = bytes([128]) if src.getsampwidth() == 1 else bytes(src.getsampwidth())
            dest.writeframes(sample * (target - frames) * src.getnchannels())
        return target - frames


def compare(donor, audio, out, delay):
    from .compare_pictures import build

    if delay == 0 or abs(delay) > 3:
        raise ValueError("Choose a nonzero conditioning shift of up to three frames.")
    donor, audio = donor.resolve(strict=True), audio.resolve(strict=True)
    if donor.suffix.lower() != ".mp4":
        raise ValueError("Use a continuous MP4 donor.")
    jobs.wav_info(audio)
    metadata = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-select_streams", "v:0",
        "-show_entries", "stream=avg_frame_rate", "-of", "json", str(donor),
    ]))["streams"]
    if not metadata:
        raise ValueError("No video stream in donor.")
    rate = Fraction(metadata[0]["avg_frame_rate"])
    fps = int(rate) if rate in (24, 25, 30) else 25
    out = out.absolute()
    if out.exists():
        raise FileExistsError("Choose a new experiment directory.")
    out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        work = Path(temp) / "experiment"
        work.mkdir(mode=0o700)
        master = work / "master.wav"
        pad_samples = pad_to_frame(audio, master, fps)
        elapsed = {}
        for name, shift in (("baseline", 0), ("challenger", delay)):
            started = time.monotonic()
            avatar.render(donor, master, work / (name + ".mp4"), conditioning_delay_frames=shift)
            elapsed[name] = round(time.monotonic() - started, 3)
        build(work / "baseline.mp4", work / "challenger.mp4", master, work / "review",
              "Production", f"Conditioning delay {delay:+d} frame(s)")
        report = {
            "donor_sha256": jobs.sha(donor), "original_wav_sha256": jobs.sha(audio),
            "master_sha256": jobs.sha(master), "tail_padding_samples_per_channel": pad_samples,
            "output_fps": fps, "delay_frames": delay, "delay_ms": 1000 * delay / fps,
            "elapsed_seconds_including_gpu_queue": elapsed,
            "renderer_sha256": jobs.sha(Path(avatar.__file__)),
        }
        (work / "run.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        work.rename(out)
    return out / "review" / "comparison.mp4"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("donor", "audio", "output_directory"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--delay-frames", type=int, default=1,
                        help="Positive values use earlier speech features on the current donor frame.")
    args = parser.parse_args()
    try:
        result = compare(args.donor, args.audio, args.output_directory, args.delay_frames)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
    print(result)


if __name__ == "__main__":
    main()
