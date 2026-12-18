"""Local stock narrator. The operator configures the reader, never an HTTP client."""

import base64
import io
import json
from pathlib import Path, PureWindowsPath
import subprocess
import threading
import wave

from fastapi import HTTPException

from . import jobs, voice
from .paths import home

SPEAKERS = ("cosette", "alba", "fantine")
STYLES = ("warm", "clear", "contrast", "lift")
_lock = threading.Lock()


def settings():
    path = home() / "stock.json"
    try:
        config = json.loads(path.read_text(encoding="utf-8-sig"))
        python, reader = config["python"], config["reader"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not (
        isinstance(python, str)
        and isinstance(reader, str)
        and Path(python).is_absolute()
        and Path(python).is_file()
        and (
            (Path(reader).is_absolute() and Path(reader).is_file())
            or PureWindowsPath(reader).is_absolute()
        )
    ):
        return None
    return [python, "-B", reader]


def synthesize(text, speaker, style):
    if speaker not in SPEAKERS or style not in STYLES:
        raise ValueError("Choose a listed stock narrator and delivery.")
    command = settings()
    if not command:
        raise HTTPException(503, "The local stock reader is not installed.")
    data = json.dumps({"text": text, "voice": speaker, "style": style}).encode()
    if not _lock.acquire(blocking=False):
        raise HTTPException(409, "The stock reader is busy. Try again shortly.")
    try:
        result = subprocess.run(
            command, input=data, capture_output=True, timeout=180, check=True
        )
        response = json.loads(result.stdout)
        pcm = base64.b64decode(response["wav"], validate=True)
        cues = response["cues"]
        with wave.open(io.BytesIO(pcm), "rb") as src:
            rate, count = src.getframerate(), src.getnframes()
            duration = count / rate
            if (
                src.getnchannels() != 1
                or src.getsampwidth() != 2
                or not 8000 <= rate <= 48000
                or not 0 < duration <= 90
                or len(src.readframes(count)) != 2 * count
            ):
                raise ValueError("Malformed take.")
    except (
        ValueError,
        KeyError,
        TypeError,
        OSError,
        EOFError,
        wave.Error,
        subprocess.SubprocessError,
        ZeroDivisionError,
    ) as exc:
        raise HTTPException(
            502, "Local speech generation failed. Your saved take is unchanged."
        ) from exc
    finally:
        _lock.release()
    if duration > 15:
        raise HTTPException(
            422,
            f"Take lasted {duration:.1f} seconds. Shorten the script to fit 15 seconds.",
        )
    try:
        jobs.check_captions(cues)
    except ValueError as exc:
        raise HTTPException(502, "Reader returned invalid sentence timing.") from exc
    if (
        not cues
        or " ".join(" ".join(c["text"] for c in cues).split()) != " ".join(text.split())
        or cues[-1]["end"] > duration + 0.001
    ):
        raise HTTPException(502, "Reader timing does not match the approved script.")
    key = voice._store("audio", ".wav", lambda f: f.write(pcm))
    source = voice.audio_path(key)
    source.with_suffix(".cues.json").write_text(json.dumps(cues))
    source.with_suffix(".stock.json").write_text(
        json.dumps({"speaker": speaker, "style": style})
    )
    source.with_suffix(".sha256").write_text(voice.script_digest(text))
    return {
        "audio_id": key,
        "url": f"/audio/{key}",
        "duration": duration,
        "speaker": speaker,
        "style": style,
        "timed": True,
    }
