"""Render one approved job. Only complete checkpoints are reused on retry."""

import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import traceback

from reel import render as vertical_export
from . import jobs
from .subtitles import srt


def fingerprint(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def propose_cues(script, duration):
    words = script.split()
    return [
        {
            "start": round(duration * i / len(words), 3),
            "end": round(duration * min(i + 6, len(words)) / len(words), 3),
            "text": " ".join(words[i : i + 6]),
        }
        for i in range(0, len(words), 6)
    ]


def delivery_frames(report, captions):
    """Keep a short rest after the final sound and every requested caption."""
    if not report or report.get("last_sound") is None:
        return 450
    end = max(1.5, report["last_sound"] + .55, max((c["end"] for c in captions), default=0))
    return min(450, math.ceil(30 * end))


def finish_take(visual, picture, audio, temp, target, pause_rest=False, mouth_finish="standard"):
    from .avatar import model_home

    python = model_home() / "musetalk/venv/bin/python"
    subprocess.run(
        [str(python), "-B", str(Path(__file__).with_name("finish.py")),
         str(visual), str(picture), str(audio), str(temp),
         "--mouth=" + mouth_finish, *(["--pause-rest"] if pause_rest else [])],
        env=dict(os.environ, OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1"),
        check=True,
    )
    vertical_export(temp / "finished.mp4", temp / "mix.wav", target, crf=14)
    return json.loads((temp / "finish.json").read_text())


def burn(base, captions, target, temp, frames=450):
    if not captions and frames == 450:
        shutil.copyfile(base, target)
        return
    if captions:
        (temp / "captions.srt").write_text(srt(captions, for_burn=True), encoding="utf-8")
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-i",
            str(base),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-t",
            str(frames / 30),
            "-vf",
            "subtitles=captions.srt:force_style='FontName=DejaVu Sans,FontSize=13,Outline=1,MarginV=30'" if captions else "null",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "16",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(target),
        ],
        cwd=temp,
        check=True,
    )


def produce(folder):
    job = jobs.read(folder)
    cache = folder / "cache"
    cache.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as workspace:
        temp = Path(workspace)

        def stage(name, key, suffix, make):
            target = cache / (key + suffix)
            record = job["checkpoints"].get(name, {})
            if (
                record.get("key") != key
                or not target.exists()
                or jobs.sha(target) != record.get("sha256")
            ):
                artifact = temp / (name + suffix)
                make(artifact)
                if not artifact.is_file() or not artifact.stat().st_size:
                    raise ValueError(f"The {name} stage produced no output.")
                artifact.replace(target)
                job["checkpoints"][name] = {"key": key, "sha256": jobs.sha(target)}
                jobs.save(folder, job)
            return target

        if job["narration"]:
            source = folder / job["narration"]
        else:

            def synth(path):
                from . import voice

                result = voice.synthesize(job["profile_id"], job["script"])
                shutil.copyfile(voice.audio_path(result["audio_id"]), path)

            source = stage(
                "speech",
                fingerprint("voice-v1", job["script"], job["profile_id"]),
                ".wav",
                synth,
            )
        seconds = jobs.wav_info(source)

        def pad(path):
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-xerror",
                    "-i",
                    str(source),
                    "-af",
                    "apad",
                    "-t",
                    "15",
                    "-c:a",
                    "pcm_s16le",
                    str(path),
                ],
                check=True,
            )

        audio = stage("audio", fingerprint("pad-v1", jobs.sha(source)), ".wav", pad)

        def animate(path):
            from . import avatar

            if job.get("speech_eyes"):
                avatar.render(folder / job["visual"], audio, path, speech_eyes=True)
                job["eye_timeline"] = json.loads(path.with_suffix(".eyes.json").read_text())
            else:
                job.pop("eye_timeline", None)
                avatar.render(folder / job["visual"], audio, path)

        # A caption-only revision must reuse the original approved performance.
        legacy = fingerprint("avatar-v1", job["visual"], jobs.sha(audio))
        avatar_key = legacy
        if job.get("speech_eyes"):
            old_eyes = fingerprint("avatar-lips-eyes-v1", job["visual"], jobs.sha(audio))
            # Caption-only edits retain the original take, including its eye timing.
            avatar_key = (old_eyes if job["checkpoints"].get("avatar", {}).get("key") == old_eyes
                          else fingerprint("avatar-lips-eyes-v2", job["visual"], jobs.sha(audio)))
        elif (job["visual"].endswith(".mp4")
                and job["checkpoints"].get("avatar", {}).get("key") != legacy):
            avatar_key = fingerprint("avatar-lips-v2", job["visual"], jobs.sha(audio))
        picture = stage(
            "avatar",
            avatar_key,
            ".mp4",
            animate,
        )
        def compose(path):
            if job.get("finish"):
                job["finish_report"] = finish_take(
                    folder / job["visual"], picture, audio, temp, path, job.get("pause_rest", False),
                    job.get("mouth_finish", "standard")
                )
            else:
                vertical_export(picture, audio, path, crf=14)

        version = "vertical-finish-v1" if job.get("finish") else "vertical-crf14"
        if job.get("finish") and job.get("pause_rest"):
            version = "vertical-pause-rest-v1"
        if job.get("finish") and job.get("mouth_finish", "standard") != "standard":
            version += "-mouth-v1-" + job["mouth_finish"]
        base = stage(
            "vertical",
            fingerprint(version, jobs.sha(picture), jobs.sha(audio)),
            ".mp4",
            compose,
        )
        if job["auto_captions"]:
            job["captions"] = propose_cues(job["script"], seconds)
        output = temp / "preview.mp4"
        report = job.get("finish_report") if job.get("finish") else None
        frames = delivery_frames(report, job["captions"])
        burn(base, job["captions"], output, temp, frames)
        if report is not None:
            info = json.loads(subprocess.check_output(
                ["ffprobe","-v","error","-show_streams","-of","json",str(output)]
            ))["streams"]
            if (len(info)!=2 or int(info[0]["nb_frames"]) != frames
                    or any(abs(float(stream["duration"]) - frames/30) > .04 for stream in info)):
                raise ValueError("Finished audio and picture durations do not match.")
            report["frames"] = frames
        subprocess.run(
            ["ffmpeg", "-v", "error", "-xerror", "-i", str(output), "-f", "null", "-"],
            check=True,
        )
        digest = jobs.sha(output)
        snapshot = cache / (digest + ".mp4")
        output.replace(snapshot)
        os.link(snapshot, output)
        output.replace(folder / "preview.mp4")
        job.update(status="ready", error=None, preview_sha256=digest)
        jobs.save(folder, job)


def main():
    os.umask(0o077)
    folder = jobs.directory(sys.argv[1])
    try:
        produce(folder)
    except Exception as exc:
        traceback.print_exc()
        job = jobs.read(folder)
        detail = getattr(exc, "detail", None) or str(exc)
        job.update(status="failed", error=detail[:1500] or type(exc).__name__)
        jobs.save(folder, job)
        sys.exit(1)
    finally:
        # ML library shutdown can outlast export. Release the job as soon as its state is durable.
        os.close(int(sys.argv[2]))


if __name__ == "__main__":
    main()
