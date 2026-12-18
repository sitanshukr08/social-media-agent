"""Private English zero-shot synthesis with a local Kokoro carrier and OpenVoice V2."""
import io
import hashlib
import json
import os
import re
import sys
import threading
import uuid
from functools import lru_cache
from math import gcd
from tempfile import NamedTemporaryFile

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from .paths import home

_lock = threading.Lock()


class Engine:
    def __init__(self):
        import numpy as np
        import torch
        from scipy.signal import resample_poly

        assets = home() / "models/voice"
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        sys.path.insert(0, str(assets / "upstream"))
        from kokoro import KModel, KPipeline
        from openvoice.mel_processing import spectrogram_torch
        from openvoice.models import SynthesizerTrn
        import en_core_web_sm  # noqa: F401 - verify the installed offline language data

        self.np, self.torch = np, torch
        self.resample = resample_poly
        self.mel = spectrogram_torch
        torch.set_num_threads(4)
        kokoro = assets / "kokoro"
        self.carrier_voice = str(kokoro / "af_heart.pt")
        carrier = KModel(repo_id="hexgrad/Kokoro-82M", config=str(kokoro / "config.json"),
                         model=str(kokoro / "kokoro-v1_0.pth")).eval()
        self.carrier = KPipeline(lang_code="a", repo_id="hexgrad/Kokoro-82M", model=carrier, device="cpu")
        folder = assets / "converter"
        cfg = json.loads((folder / "config.json").read_text())
        self.cfg = cfg["data"]
        self.model = SynthesizerTrn(0, self.cfg["filter_length"] // 2 + 1,
                                    n_speakers=0, **cfg["model"]).eval()
        weights = torch.load(folder / "checkpoint.pth", map_location="cpu", weights_only=True)
        self.model.load_state_dict(weights["model"], strict=True)

    def spectrum(self, samples, rate):
        sr = self.cfg["sampling_rate"]
        common = gcd(sr, rate)
        y = self.resample(samples, sr // common, rate // common).astype("float32")
        return self.mel(self.torch.from_numpy(y)[None], self.cfg["filter_length"], sr,
                        self.cfg["hop_length"], self.cfg["win_length"])

    def embed(self, samples, rate):
        with self.torch.inference_mode():
            return self.model.ref_enc(self.spectrum(samples, rate).transpose(1, 2)).unsqueeze(-1).numpy()

    def speak(self, text, target):
        with self.torch.inference_mode():
            pieces = []
            for sentence in re.split(r"(?<=[.!?])\s+", text):
                pieces.extend(a.numpy() for _, _, a in self.carrier(sentence, voice=self.carrier_voice))
            if not pieces:
                raise HTTPException(422, "Enter pronounceable English text.")
            spec = self.spectrum(self.np.concatenate(pieces), 24000)
            source = self.model.ref_enc(spec.transpose(1, 2)).unsqueeze(-1)
            count = self.torch.tensor([spec.size(-1)])
            y = self.model.voice_conversion(spec, count, source, self.torch.from_numpy(target), tau=0.0)[0][0, 0].numpy()
            if not self.np.isfinite(y).all() or self.np.max(self.np.abs(y)) < .001:
                raise RuntimeError("The model produced invalid audio.")
            return y, self.cfg["sampling_rate"]


@lru_cache(maxsize=1)
def _engine():
    try:
        return Engine()
    except (OSError, ImportError, RuntimeError, ValueError) as exc:
        raise HTTPException(503, "Voice models unavailable. Run bash install-voice.sh.") from exc


def ready():
    # Only report ready after real model initialization. Synthesis shares this instance.
    try:
        with _lock:
            _engine()
        return True
    except HTTPException:
        return False


def _item(folder, key, ext):
    try:
        path = home() / folder / (uuid.UUID(key).hex + ext)
    except (TypeError, ValueError, AttributeError):
        raise HTTPException(404, "Unknown ID.") from None
    if not path.is_file():
        raise HTTPException(404, "Unknown ID.")
    return path


def audio_path(key):
    return _item("audio", key, ".wav")


def _store(folder, ext, write):
    dest = home() / folder
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = uuid.uuid4().hex
    tmp = NamedTemporaryFile(dir=dest, delete=False)
    try:
        with tmp:
            write(tmp)
        os.replace(tmp.name, dest / (key + ext))
    finally:
        if os.path.exists(tmp.name):
            os.unlink(tmp.name)
    return key


def enroll(data):
    import numpy as np
    import soundfile as sf
    try:
        with sf.SoundFile(io.BytesIO(data)) as f:
            rate = f.samplerate
            if (f.format not in {"WAV", "WAVEX"} or f.channels not in (1, 2)
                    or not 8000 <= rate <= 96000 or not 3 <= len(f) / rate <= 30):
                raise ValueError()
            samples = f.read(dtype="float32", always_2d=True).mean(axis=1)
    except (RuntimeError, ValueError):
        raise HTTPException(422, "Use a 3–30 second mono or stereo WAV at 8–96 kHz.") from None
    if not np.isfinite(samples).all() or np.max(abs(samples)) > 1.1 or np.count_nonzero(abs(samples) > .005) < .35 * rate:
        raise HTTPException(422, "The recording is invalid, silent, or too quiet.")
    with _lock:
        emb = _engine().embed(samples, rate)
    return {"profile_id": _store("profiles", ".npy", lambda f: np.save(f, emb, allow_pickle=False))}


def synthesize(profile_id, text):
    import numpy as np
    import soundfile as sf
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 500 or not any(c.isalnum() for c in text):
        raise HTTPException(422, "Enter 1–500 characters of English text.")
    emb = np.load(_item("profiles", profile_id, ".npy"), allow_pickle=False)
    with _lock:
        y, rate = _engine().speak(text.strip(), emb)
    key = _store("audio", ".wav", lambda f: sf.write(f, y, rate, subtype="PCM_16", format="WAV"))
    audio_path(key).with_suffix(".sha256").write_text(script_digest(text))
    return {"audio_id": key, "url": f"/audio/{key}", "duration": len(y) / rate}


def script_digest(text):
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


async def _body(req, limit):
    data = bytearray()
    async for chunk in req.stream():
        if len(data) + len(chunk) > limit:
            raise HTTPException(413, "Input too large.")
        data.extend(chunk)
    return bytes(data)


def routes(app):
    @app.post("/profiles", status_code=201)
    async def profile(req: Request):
        if req.headers.get("x-voice-consent") != "yes":
            raise HTTPException(403, "Confirm permission to synthesize speech in this voice.")
        if req.headers.get("content-type", "").split(";")[0] != "audio/wav":
            raise HTTPException(415, "Send a WAV body as audio/wav.")
        return await run_in_threadpool(enroll, await _body(req, 12 * 1024 * 1024))

    @app.post("/synthesize", status_code=201)
    async def generate(req: Request):
        if req.headers.get("content-type", "").split(";")[0] != "application/json":
            raise HTTPException(415, "Send JSON.")
        try:
            data = json.loads(await _body(req, 8192))
        except (ValueError, UnicodeError):
            raise HTTPException(422, "Invalid JSON.") from None
        if not isinstance(data, dict):
            raise HTTPException(422, "Expected a JSON object.")
        return await run_in_threadpool(synthesize, data.get("profile_id"), data.get("text"))

    @app.get("/audio/{key}")
    def audio(key: str):
        return FileResponse(audio_path(key), media_type="audio/wav")
