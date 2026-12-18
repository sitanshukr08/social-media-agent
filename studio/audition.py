"""Optional local transcription for short speech previews."""
from difflib import SequenceMatcher
from functools import lru_cache
import io
import logging
import os
import re
import threading
import wave

from .paths import home

_lock = threading.Lock()


def compare(script, transcript):
    def words(text):
        return re.findall(r"[a-z0-9]+", re.sub("['’]", "", text.lower()))

    expected, heard = words(script), words(transcript)
    issues = []
    matcher = SequenceMatcher(None, expected, heard, autojunk=False)
    for op, i, j, a, b in matcher.get_opcodes():
        missing = " ".join(expected[i:j])
        extra = " ".join(heard[a:b])
        if op == "delete":
            issues.append(f'Possibly missing “{missing}”.')
        elif op == "insert":
            repeated = any(expected[k:k+b-a] == heard[a:b] for k in range(len(expected)))
            label = "Possible repeat" if repeated else "Extra words"
            issues.append(f'{label} “{extra}”.')
        elif op == "replace":
            issues.append(f'Expected “{missing}”, heard “{extra}”.')
    return {"transcript": transcript, "issues": issues}


@lru_cache(maxsize=1)
def _recognizer():
    from faster_whisper import WhisperModel

    path = os.environ.get("STUDIO_WHISPER_DIR") or home() / "models/whisper/base.en"
    return WhisperModel(str(path), device="cpu", compute_type="int8",
                        cpu_threads=2, local_files_only=True)


def _read(model, source):
    segments, _ = model.transcribe(
        source, language="en", temperature=0, condition_on_previous_text=False
    )
    return " ".join(segment.text.strip() for segment in segments)


def _padded(path):
    """Append digital silence in memory. Never trim or replace the saved take."""
    with wave.open(str(path), "rb") as f:
        rate, count = f.getframerate(), f.getnframes()
        if (f.getsampwidth() != 2 or f.getnchannels() not in (1, 2)
                or not 8000 <= rate <= 48000 or not 0 < count <= 15 * rate):
            return None
        out = io.BytesIO()
        with wave.open(out, "wb") as dest:
            dest.setparams(f.getparams())
            dest.writeframes(f.readframes(count))
            dest.writeframes(bytes(max(rate, 8 * rate - count) * 2 * f.getnchannels()))
    out.seek(0)
    return out


def check(path, text):
    try:
        with _lock:
            model = _recognizer()
            result = compare(text, _read(model, str(path)))
            if result["issues"]:
                try:
                    padded = _padded(path)
                    if padded is not None:
                        second = compare(text, _read(model, padded))
                        result["recheck"] = second
                except Exception:
                    logging.exception("Optional silence recheck failed")
            return result
    except Exception:
        logging.exception("Local speech preview transcription failed")
        return {"unavailable": True}
