"""Private production jobs. A worker inherits the job lock across service restarts."""

from contextlib import contextmanager
import fcntl
import hashlib
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
import wave


from .paths import home
from . import planner


def directory(key):
    try:
        folder = home() / "jobs" / uuid.UUID(key).hex
    except (ValueError, TypeError, AttributeError):
        raise FileNotFoundError("Unknown job.") from None
    if not (folder / "job.json").is_file():
        raise FileNotFoundError("Unknown job.")
    return folder


def save(folder, job):
    temp = folder / "job.tmp"
    temp.write_text(json.dumps(job, indent=2), encoding="utf-8")
    temp.replace(folder / "job.json")


def read(folder):
    return json.loads((folder / "job.json").read_text(encoding="utf-8"))


@contextmanager
def locked(folder):
    with (folder / "job.lock").open("a+b") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise BlockingIOError(
                "The job is busy. Retry when the current operation finishes."
            ) from None
        yield lock


def status(folder):
    job = read(folder)
    if job["status"] == "rendering":
        try:
            with locked(folder):
                job = read(folder)
                if job["status"] == "rendering":
                    job.update(
                        status="failed",
                        error="Worker stopped. Retry to resume from completed checkpoints.",
                    )
                    save(folder, job)
        except BlockingIOError:
            pass
    return job


def new_draft(brief, title=None):
    words = brief.split()
    if not words or len(brief) > 4000:
        raise ValueError("Enter a brief of 1–4000 characters.")
    # A factual, editable extract from the supplied brief needs no external LLM.
    sentences = re.split(r"(?<=[.!?])\s+|\n+", brief.strip())
    script = []
    for sentence in sentences:
        if len(" ".join(script + [sentence]).split()) > 32:
            break
        script.append(sentence.strip())
    draft = " ".join(script) or " ".join(words[:32]).rstrip(",;:") + "."
    job = dict(
        id=uuid.uuid4().hex,
        title=episode_title(brief, title),
        brief=brief,
        script=draft[:500],
        approved=False,
        status="draft",
        visual_type=None,
        visual=None,
        has_narration=False,
        narration=None,
        profile_id=None,
        captions=[],
        auto_captions=True,
        error=None,
        checkpoints={},
    )
    return job


def episode_title(brief, title=None):
    if title is None or title == "":
        return brief.strip().splitlines()[0][:80]
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 80:
        raise ValueError("Use an episode title of 1–80 characters.")
    return " ".join(title.split())


def create(brief, title=None, *, plan=None):
    job = new_draft(brief, title)
    if plan:
        job.update(plan=plan, script=planner.script(plan["beats"]))
    folder = home() / "jobs" / job["id"]
    folder.mkdir(mode=0o700, parents=True)
    save(folder, job)
    return job


def library():
    root = home() / "jobs"
    rows = []
    for folder in root.glob("*"):
        record = folder / "job.json"
        if not re.fullmatch(r"[0-9a-f]{32}", folder.name) or not record.is_file():
            continue
        job = status(folder)
        digest = job.get("preview_sha256")
        rows.append(
            dict(
                id=folder.name,
                title=job.get("title") or episode_title(job["brief"]),
                brief=job["brief"],
                status=job["status"],
                approved=job["approved"],
                reviewed=bool(
                    job["status"] == "ready"
                    and digest
                    and job.get("release", {}).get("sha256") == digest
                ),
                updated_at=datetime.fromtimestamp(
                    record.stat().st_mtime, timezone.utc
                ).isoformat(),
            )
        )
    return sorted(rows, key=lambda row: (row["updated_at"], row["id"]), reverse=True)


def duplicate(folder, title=None):
    with locked(folder):
        source = read(folder)
        parent_title = source.get("title") or episode_title(source["brief"])
        variant_title = (
            parent_title[:70] + " · Variant" if title in (None, "") else title
        )
        draft = new_draft(source["brief"], variant_title)
        draft["script"] = source["script"]
        if "plan" in source:
            draft["plan"] = source["plan"]
        with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
            staged = Path(tmp) / draft["id"]
            staged.mkdir(mode=0o700)
            visual = source["visual"]
            if visual:
                if not re.fullmatch(r"[0-9a-f]{64}\.(png|jpe?g|mp4)", visual):
                    raise ValueError("The source visual has an unrecognized filename.")
                shutil.copyfile(folder / visual, staged / visual)
                draft.update(visual=visual, visual_type=source["visual_type"])
            save(staged, draft)
            staged.rename(folder.parent / draft["id"])
        return draft


def invalidate(folder, job):
    job.pop("release", None)
    job.pop("preview_sha256", None)
    (folder / "preview.mp4").unlink(missing_ok=True)
    job.update(status="approved" if job["approved"] else "draft", error=None)


def finish_variant(folder, digest, title=None):
    """Copy an exact motion performance for finishing. Carry no approvals."""
    with locked(folder):
        source = read(folder)
        if (
            not isinstance(digest, str)
            or not re.fullmatch(r"[0-9a-f]{64}", digest)
            or source.get("preview_sha256") != digest
            or source["status"] != "ready"
        ):
            raise ValueError(
                "Select the current preview before copying the performance."
            )
        if source.get("visual_type") != "donor" or not source.get("narration"):
            raise ValueError("Use a motion donor and a saved narration.")
        draft = new_draft(source["brief"], title or source["title"][:64] + " · Finish")
        for key in (
            "script",
            "plan",
            "visual",
            "visual_type",
            "narration",
            "has_narration",
            "stock_take",
            "captions",
            "auto_captions",
            "speech_eyes",
            "eye_timeline",
            "finish",
            "pause_rest",
            "mouth_finish",
        ):
            if key in source:
                draft[key] = source[key]

        with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
            staged = Path(tmp) / draft["id"]
            cache = staged / "cache"
            cache.mkdir(mode=0o700, parents=True)

            def copy_verified(src, dst, expected):
                if src.is_symlink() or not src.is_file():
                    raise ValueError(
                        "A source file is missing. Render the original again."
                    )
                shutil.copyfile(src, dst)
                if sha(dst) != expected:
                    raise ValueError("Source checksum mismatch. Copy cancelled.")

            for key, suffix in (("visual", ".mp4"), ("narration", ".wav")):
                name = source[key]
                if not re.fullmatch(r"[0-9a-f]{64}" + re.escape(suffix), name):
                    raise ValueError("Unrecognized media name.")
                copy_verified(folder / name, staged / name, name[:-4])
            for key, suffix in (("audio", ".wav"), ("avatar", ".mp4")):
                stage = source["checkpoints"].get(key, {})
                if not re.fullmatch(r"[0-9a-f]{64}", stage.get("key", "")):
                    raise ValueError("Missing performance checkpoint.")
                name = stage["key"] + suffix
                copy_verified(
                    folder / "cache" / name, cache / name, stage.get("sha256")
                )
                draft["checkpoints"][key] = stage
            copy_verified(
                folder / "cache" / (digest + ".mp4"), staged / "reference.mp4", digest
            )
            draft["reference"] = {
                "job": source["id"],
                "sha256": digest,
                "avatar": source["checkpoints"]["avatar"]["sha256"],
                "audio": source["checkpoints"]["audio"]["sha256"],
            }
            save(staged, draft)
            staged.rename(folder.parent / draft["id"])
        return draft


def check_captions(cues):
    previous = 0
    if not isinstance(cues, list) or len(cues) > 60:
        raise ValueError("Supply at most 60 timed caption cues.")
    for c in cues:
        if (
            not isinstance(c, dict)
            or not isinstance(c.get("text"), str)
            or not 1 <= len(c["text"].strip()) <= 300
        ):
            raise ValueError("Each cue needs 1–300 characters of text.")
        start, end = c.get("start"), c.get("end")
        if (
            not all(type(v) in (float, int) and math.isfinite(v) for v in [start, end])
            or not previous <= start < end <= 15
            or round(start * 1000) >= round(end * 1000)
        ):
            raise ValueError("Use ordered, non-overlapping cues within 0–15 seconds.")
        previous = end


def wav_info(path):
    try:
        with wave.open(str(path), "rb") as f:
            rate, count = f.getframerate(), f.getnframes()
            if (
                f.getnchannels() not in (1, 2)
                or f.getsampwidth() not in (1, 2, 3, 4)
                or not 8000 <= rate <= 192000
                or not 0 < count <= rate * 15
            ):
                raise ValueError(
                    "Use up to 15 seconds of mono or stereo PCM WAV, 8–192 kHz."
                )
            if len(f.readframes(count)) != count * f.getnchannels() * f.getsampwidth():
                raise ValueError("Truncated WAV.")
            return count / rate
    except (wave.Error, EOFError):
        raise ValueError("Expected PCM WAV narration.") from None


def inspect_visual(path, donor):
    data = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-show_streams",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
    )
    if data.returncode:
        raise ValueError("Cannot decode this visual.")
    streams = json.loads(data.stdout)["streams"]
    pictures = [s for s in streams if s["codec_type"] == "video"]
    if (
        len(pictures) != 1
        or not 0 < pictures[0]["width"] * pictures[0]["height"] <= 32_000_000
    ):
        raise ValueError("Supply one supported picture or one moving video.")
    v = pictures[0]
    if donor and (
        float(v.get("duration", 0)) < 14.999 or int(v.get("nb_frames", 0)) < 24
    ):
        raise ValueError(
            "The continuous donor must contain at least 15 seconds of motion."
        )
    if not donor and v["codec_name"] not in {"mjpeg", "png"}:
        raise ValueError("Choose a PNG or JPEG portrait.")


def start(folder, profile, speech_eyes=None, finish=None, pause_rest=None, mouth_finish=None):
    with locked(folder) as lock:
        job = read(folder)
        if (
            not job["approved"]
            or not job["visual"]
            or not (job["narration"] or profile or job["profile_id"])
        ):
            raise ValueError(
                "Approve the script, add a visual and supply narration or an enrolled profile."
            )
        profile = profile or job["profile_id"]
        previous = job.get("speech_eyes", False)
        previous_finish = job.get("finish", False)
        if finish is None:
            finish = previous_finish
        if finish and job["visual_type"] != "donor":
            raise ValueError("Automatic finishing requires a continuous MP4.")
        previous_rest = job.get("pause_rest", False)
        if pause_rest is None:
            pause_rest = previous_rest and finish
        if pause_rest and not finish:
            raise ValueError("Relaxing the mouth during pauses requires finishing.")
        previous_mouth = job.get("mouth_finish", "standard")
        if mouth_finish is None:
            mouth_finish = previous_mouth if finish else "standard"
        if mouth_finish not in ("standard", "detail", "steady", "combined", "polished", "complete"):
            raise ValueError("Unknown mouth finish.")
        if mouth_finish != "standard" and not finish:
            raise ValueError("Select finishing before adjusting mouth detail.")
        if speech_eyes is None:
            speech_eyes = previous
        if speech_eyes and job["visual_type"] != "donor":
            raise ValueError("Speech-driven eyes require a continuous MP4.")
        if (job["status"] == "ready" and profile == job["profile_id"]
                and speech_eyes == previous and finish == previous_finish
                and pause_rest == previous_rest and mouth_finish == previous_mouth):
            return job
        invalidate(folder, job)
        job.update(status="rendering", profile_id=profile, speech_eyes=speech_eyes, finish=finish)
        job["pause_rest"] = pause_rest
        job["mouth_finish"] = mouth_finish
        if not finish:
            job.pop("finish_report", None)
        save(folder, job)
        with (folder / "worker.log").open("ab") as log:
            try:
                worker = subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "studio.worker",
                        folder.name,
                        str(lock.fileno()),
                    ],
                    cwd=Path(__file__).resolve().parents[1],
                    stdout=log,
                    stderr=log,
                    stdin=subprocess.DEVNULL,
                    start_new_session=True,
                    pass_fds=(lock.fileno(),),
                )
            except OSError:
                job.update(status="failed", error="Could not launch local worker.")
                save(folder, job)
                raise
        threading.Thread(target=worker.wait, daemon=True).start()
        return job


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()
