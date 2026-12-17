"""Render one approved job. Only complete checkpoints are reused on retry."""

import hashlib
import json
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


def burn(base, captions, target, temp):
    if not captions:
        shutil.copyfile(base, target)
        return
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
            "-vf",
            "subtitles=captions.srt:force_style='FontName=DejaVu Sans,FontSize=13,Outline=1,MarginV=30'",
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
            avatar_key = fingerprint("avatar-lips-eyes-v1", job["visual"], jobs.sha(audio))
        elif (job["visual"].endswith(".mp4")
                and job["checkpoints"].get("avatar", {}).get("key") != legacy):
            avatar_key = fingerprint("avatar-lips-v2", job["visual"], jobs.sha(audio))
        picture = stage(
            "avatar",
            avatar_key,
            ".mp4",
            animate,
        )
        base = stage(
            "vertical",
            fingerprint("vertical-crf14", jobs.sha(picture), jobs.sha(audio)),
            ".mp4",
            lambda path: vertical_export(picture, audio, path, crf=14),
        )
        if job["auto_captions"]:
            job["captions"] = propose_cues(job["script"], seconds)
        output = temp / "preview.mp4"
        burn(base, job["captions"], output, temp)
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
