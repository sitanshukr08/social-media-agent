"""Build a private, labeled A/B review bundle from two pictures and one PCM WAV.

Run python -m studio.compare_pictures --help. Requires FFmpeg with drawtext/libx264,
ffprobe and NumPy. Supply media you have permission to review together.
"""

import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import wave


def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def timeline(path):
    info = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-select_streams", "v:0",
        "-show_frames", "-show_streams", "-show_entries",
        "stream=width,height,time_base,duration_ts,sample_aspect_ratio:frame=best_effort_timestamp", "-of", "json", str(path),
    ]))
    if not info.get("streams"):
        raise ValueError("Supply a decodable picture sequence.")
    stream = info["streams"][0]
    metadata = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-select_streams", "v:0",
        "-show_streams", "-of", "json", str(path),
    ]))["streams"][0]
    tick = Fraction(stream["time_base"])
    if stream.get("sample_aspect_ratio", "1:1") not in {"1:1", "N/A"} or any(
        item.get("rotation", 0) % 360 for item in metadata.get("side_data_list", [])
    ):
        raise ValueError("Normalize rotated or non-square-pixel pictures before comparing.")
    try:
        pts = [int(frame["best_effort_timestamp"]) * tick for frame in info["frames"]]
        duration = int(stream["duration_ts"]) * tick
    except (KeyError, ValueError) as error:
        raise ValueError("Pictures require explicit timestamps and duration.") from error
    if not pts or pts[0] != 0 or any(b <= a for a, b in zip(pts, pts[1:])) or pts[-1] >= duration:
        raise ValueError("Pictures require increasing timestamps beginning at zero.")
    return (stream["width"], stream["height"]), pts, duration


def decode(path, *options):
    return subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-xerror", "-protocol_whitelist", "file",
        "-i", str(path), *options, "pipe:1",
    ])


def check_panel(source, comparison, crop):
    import numpy as np

    def thumbnails(path, crop_filter):
        raw = decode(path, "-map", "0:v:0", "-vf", crop_filter + "scale=72:90:flags=area,format=gray",
                     "-vsync", "0", "-threads", "1", "-f", "rawvideo")
        return np.frombuffer(raw, np.uint8).reshape(-1, 72 * 90).astype(np.int16)

    reference = thumbnails(source, "")
    actual = thumbnails(comparison, f"crop={crop},")
    if reference.shape != actual.shape:
        raise ValueError("A comparison panel changed frame count.")
    error = np.abs(reference - actual).mean(axis=1)
    earlier = np.full(len(error), np.inf)
    later = earlier.copy()
    earlier[1:] = np.abs(actual[1:] - reference[:-1]).mean(axis=1)
    later[:-1] = np.abs(actual[:-1] - reference[1:]).mean(axis=1)
    if error.max() > 4:
        raise ValueError("A panel failed its decoded-picture check.")
    return {
        "thumbnail_width": 72, "thumbnail_height": 90, "frames_checked": len(error),
        "mean_absolute_luma_error": float(error.mean()),
        "max_frame_mean_absolute_luma_error": float(error.max()),
        "same_index_closest_or_tied_vs_adjacent": int((error <= np.minimum(earlier, later)).sum()),
    }


def check_audio(master, comparison, duration, channels):
    import numpy as np

    audio = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
        "stream=channels,start_time,duration", "-of", "json", str(comparison),
    ]))["streams"]
    if len(audio) != 1 or int(audio[0]["channels"]) != channels:
        raise ValueError("Expected one audio stream with the original channel count.")
    if abs(float(audio[0]["start_time"])) > .001 or abs(float(audio[0]["duration"]) - float(duration)) > .002:
        raise ValueError("Export changed the soundtrack origin or duration.")

    def pcm(path):
        raw = decode(path, "-map", "0:a:0", "-ar", "16000", "-f", "f32le")
        return np.frombuffer(raw, np.float32).reshape(-1, channels)

    original, decoded = pcm(master), pcm(comparison)
    if len(decoded) + 1 < len(original):
        raise ValueError("Exported audio ends before the master.")
    count = min(len(original), len(decoded))
    correlations = []
    for channel in range(channels):
        x = original[:count, channel]
        y = decoded[:count, channel]
        if x.std() < 1e-6:
            if np.max(np.abs(x - y)) > .002:
                raise ValueError("A near-constant audio channel changed.")
            correlations.append(None)
        else:
            score = float(np.corrcoef(x, y)[0, 1])
            if not score >= .97:
                raise ValueError("Audio did not match the master at zero lag.")
            correlations.append(score)
    return {"samples_checked_per_channel_at_16khz": count, "zero_lag_correlations": correlations}


def build(left, right, audio, output_dir, left_label, right_label):
    """Atomically create a new directory containing comparison.mp4 and receipt.json."""
    left, right, audio = (Path(p).resolve(strict=True) for p in (left, right, audio))
    out = Path(output_dir).resolve()
    if out.exists():
        raise FileExistsError("Choose a new output directory.")
    geometry, pts, duration = timeline(left)
    if (geometry, pts, duration) != timeline(right):
        raise ValueError("Match panel dimensions, native picture timestamps and duration first.")
    width, height = geometry
    if width % 2 or height % 2:
        raise ValueError("Supply even picture dimensions for 4:2:0 delivery.")
    with wave.open(str(audio), "rb") as wav:
        rate, channels = wav.getframerate(), wav.getnchannels()
        audio_duration = Fraction(wav.getnframes(), rate)
    # A natural PCM boundary can fall just before or after the last video frame.
    # Mux the entire WAV, and report the difference; never stretch, trim or pad it.
    if not audio_duration or abs(audio_duration - duration) > duration - pts[-1] + Fraction(1, rate):
        raise ValueError("Match WAV and picture duration to within one final frame. "
                         "Prepare trailing WAV silence explicitly if needed.")
    labels = [left_label, right_label]
    if any(not s.strip() or len(s) > 48 or any(c in s for c in "\n\r\0") for s in labels):
        raise ValueError("Use two single-line labels of 1–48 characters.")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as temp:
        work = Path(temp)
        bundle = work / "bundle"
        bundle.mkdir()
        movie = bundle / "comparison.mp4"
        bar = 64
        graph = []
        for index, label in enumerate(labels):
            (work / f"label{index}.txt").write_text(label, encoding="utf-8")
            size = min(26, max(1, int((width - 8) / len(label))))
            graph.append(
                f"[{index}:v]setsar=1,pad=iw:ih+{bar}:0:{bar}:black,"
                f"drawtext=font=DejaVuSans:textfile=label{index}.txt:expansion=none:"
                f"fontcolor=white:fontsize={size}:x=(w-text_w)/2:y=({bar}-text_h)/2[v{index}]"
            )
        graph.append("[v0][v1]hstack=inputs=2[out]")
        subprocess.run([
            "ffmpeg", "-nostdin", "-v", "error", "-xerror", "-filter_complex_threads", "2",
            "-protocol_whitelist", "file", "-i", str(left), "-protocol_whitelist", "file", "-i", str(right),
            "-i", str(audio), "-filter_complex", ";".join(graph), "-map", "[out]", "-map", "2:a:0",
            "-map_metadata", "-1", "-map_chapters", "-1", "-vsync", "0", "-c:v", "libx264",
            "-crf", "16", "-preset", "fast", "-threads", "4", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(movie),
        ], cwd=work, check=True)
        if timeline(movie) != ((2 * width, height + bar), pts, duration):
            raise ValueError("Export changed picture geometry or presentation timing.")
        panels = [check_panel(source, movie, f"{width}:{height}:{i * width}:{bar}")
                  for i, source in enumerate((left, right))]
        report = {
            "labels": labels, "left_sha256": digest(left), "right_sha256": digest(right),
            "wav_sha256": digest(audio), "comparison_sha256": digest(movie),
            "native_frames_checked": len(pts), "video_duration_seconds": float(duration),
            "wav_duration_seconds": float(audio_duration),
            "wav_minus_video_seconds": float(audio_duration - duration),
            "first_pts_seconds": str(pts[0]), "last_pts_seconds": str(pts[-1]),
            "pts_sha256": hashlib.sha256("\n".join(map(str, pts)).encode()).hexdigest(),
            "identical_presentation_timestamps": True, "panels": panels,
            "audio": check_audio(audio, movie, audio_duration, channels),
        }
        (bundle / "receipt.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        # The destination becomes visible only after both files have passed validation.
        bundle.rename(out)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("left", "right", "audio", "output_dir", "left_label", "right_label"):
        parser.add_argument(name)
    print(json.dumps(build(**vars(parser.parse_args())), indent=2))


if __name__ == "__main__":
    main()
