"""Optional local transcription for short speech previews."""
from difflib import SequenceMatcher
from functools import lru_cache
import logging
import os
import re
import threading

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


def check(path, text):
    try:
        with _lock:
            segments, _ = _recognizer().transcribe(
                str(path), language="en", temperature=0, condition_on_previous_text=False
            )
            transcript = " ".join(segment.text.strip() for segment in segments)
    except Exception:
        logging.exception("Local speech preview transcription failed")
        return {"unavailable": True}
    return compare(text, transcript)
