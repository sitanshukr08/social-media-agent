"""Prepare a private, 15-second portrait video from approved local media."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import wave


def render(visual, narration, output, *, crf=20):
    if output.suffix.lower() != ".mp4":
        raise ValueError("Choose an .mp4 output name.")
    if output.exists():
        raise FileExistsError(f"Output already exists: {output}")
    visual = visual.resolve(strict=True)
    narration = narration.resolve(strict=True)
    if not visual.is_file() or visual.suffix.lower() not in {".png", ".jpg", ".jpeg", ".mp4", ".mov"}:
        raise ValueError("Choose a local PNG, JPEG, MP4 or MOV visual.")
    with wave.open(str(narration), "rb") as wav:
        frames, rate = wav.getnframes(), wav.getframerate()
        if not 8000 <= rate <= 192000 or wav.getnchannels() not in {1, 2} or not 0 < frames <= 15 * rate:
            raise ValueError("Use a nonempty 8–192 kHz mono or stereo PCM WAV up to 15 seconds.")
        if len(wav.readframes(frames)) != frames * wav.getnchannels() * wav.getsampwidth():
            raise ValueError("The WAV ends before its declared sample count.")

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        movie = Path(temp) / "review.mp4"
        # Hold the final frame of short visuals. Audio is the narration only.
        filters = ("scale=iw*if(gt(sar\\,0)\\,sar\\,1):ih,setsar=1,scale=1080:1920:force_original_aspect_ratio=decrease:"
                   "force_divisible_by=2,setsar=1,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,"
                   "fps=30,tpad=stop_mode=clone:stop_duration=15")
        args = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-protocol_whitelist", "file"]
        if visual.suffix.lower() in {".jpg", ".jpeg", ".png"}:
            args += ["-loop", "1", "-framerate", "30"]
        args += ["-i", str(visual), "-protocol_whitelist", "file", "-i", str(narration),
                 "-map", "0:v:0", "-map", "1:a:0", "-map_metadata", "-1", "-map_chapters", "-1",
                 "-vf", filters, "-af", "apad", "-t", "15", "-c:v", "libx264",
                 "-preset", "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p",
                 "-c:a", "aac", "-ar", "48000", "-b:a", "128k", "-movflags", "+faststart", str(movie)]
        subprocess.run(args, check=True)
        streams = json.loads(subprocess.check_output([
            "ffprobe", "-v", "error", "-show_streams", "-of", "json", str(movie)
        ]))["streams"]
        if len(streams) != 2 or [s["codec_name"] for s in streams] != ["h264", "aac"]:
            raise ValueError("Export did not produce H.264 video and AAC audio.")
        video = streams[0]
        if ((video["width"], video["height"], int(video["nb_frames"])) != (1080, 1920, 450)
                or any(abs(float(s["duration"]) - 15) > .025 for s in streams)):
            raise ValueError("Export failed portrait, frame count or duration checks.")
        # Publish the checked file atomically without overwriting a concurrent export.
        os.link(movie, output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("visual", type=Path)
    parser.add_argument("narration", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        render(args.visual, args.narration, args.output)
    except (OSError, EOFError, ValueError, wave.Error, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Could not create review video: {exc}\n")
    print(args.output.resolve())


if __name__ == "__main__":
    main()
