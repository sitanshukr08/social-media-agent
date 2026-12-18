"""One offline Pocket TTS request per process, using the stock-only checkpoint."""

import base64
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import wave

MANIFEST = Path(__file__).with_name("pocket-model.json")
SPEAKERS = ("cosette", "alba", "fantine")


def verify(folder, download=False):
    import urllib.request
    import shutil

    manifest = json.loads(MANIFEST.read_text())
    for remote, expected in manifest["files"].items():
        path = folder / Path(remote).name
        if download and not path.exists():
            url = (
                "https://huggingface.co/kyutai/pocket-tts-without-voice-cloning/"
                f"resolve/{manifest['rev']}/{remote}"
            )
            with tempfile.TemporaryDirectory(dir=folder) as tmp:
                target = Path(tmp) / path.name
                with (
                    urllib.request.urlopen(url, timeout=120) as src,
                    target.open("wb") as dst,
                ):
                    shutil.copyfileobj(src, dst)
                if digest(target) != expected:
                    raise ValueError("Unexpected download digest.")
                target.replace(path)
        if digest(path) != expected:
            raise ValueError(f"Verify the local stock checkpoint {path.name}.")


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def delivery(line, index, count, style):
    """Return the spoken form, random seed and following silence in seconds."""
    spoken = re.sub(r"\bduvet\b", "doovay", line, flags=re.I)
    seed = (41 if style == "clear" else 66) + index
    gap = 0.23
    if style in ("contrast", "lift"):
        spoken = re.sub(r"\b(with) (and without)\b", r"\1, \2", spoken, flags=re.I)
        spoken = re.sub(r", (then)\b", r" — \1", spoken, flags=re.I)
        if line.endswith("?"):
            seed = 43 if style == "contrast" else 77
        gap = 0.31 if index == 0 else 0.14 if index == count - 2 else 0.22
    return spoken, seed, 0.35 if index == count - 1 else gap


def generate(folder, payload):
    os.environ.update(
        HF_HUB_OFFLINE="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        OMP_NUM_THREADS="1",
        MKL_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
    )
    import numpy as np
    import torch
    import pocket_tts

    voice = payload["voice"]
    text = payload["text"].strip()
    if voice not in SPEAKERS or not text or len(text) > 500:
        raise ValueError("Invalid narrator or script.")
    style = payload["style"]
    temperature = {"warm": 0.48, "clear": 0.3, "contrast": 0.48, "lift": 0.48}[style]
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    torch.use_deterministic_algorithms(True)
    verify(folder)
    source = Path(pocket_tts.__file__).parent / "config/english.yaml"
    config = source.read_text(encoding="utf8")
    for name in ("model.safetensors", "tokenizer.json"):
        config = re.sub(
            r"hf://\S+?/" + re.escape(name) + r"@\S+",
            lambda _: json.dumps(str(folder / name)),
            config,
        )
    if "hf://" in config:
        raise ValueError("Unrecognized model config.")
    with tempfile.TemporaryDirectory() as tmp:
        offline = Path(tmp) / "reader.yaml"
        offline.write_text(config, encoding="utf8")
        model = pocket_tts.TTSModel.load_model(config=offline, temp=temperature)
    model.has_voice_cloning = False
    # Use fixed decoder grouping, independent of the host's scheduling latency.
    model.max_decoder_frames_per_call = 1
    state = model.get_state_for_audio_prompt(folder / (voice + ".safetensors"))
    rate = model.sample_rate
    chunks = [np.zeros(round(0.15 * rate))]
    cues = []
    lines = re.split(r"(?<=[.!?])\s+", text)
    for i, line in enumerate(lines):
        spoken, seed, gap = delivery(line, i, len(lines), style)
        torch.manual_seed(seed)
        samples = model.generate_audio(state, spoken).detach().cpu().numpy().reshape(-1)
        active = np.flatnonzero(abs(samples) > 0.002)
        if not len(active) or not np.all(np.isfinite(samples)):
            raise ValueError("No usable speech.")
        samples = samples[
            max(0, active[0] - round(0.05 * rate)) : active[-1] + round(0.1 * rate)
        ]
        pos = sum(map(len, chunks))
        cues.append(
            dict(
                text=line,
                start=round(pos / rate, 4),
                end=round((pos + len(samples)) / rate, 4),
            )
        )
        chunks.extend([samples, np.zeros(round(rate * gap))])
        if pos + len(samples) > 15 * rate:
            break
    audio = np.concatenate(chunks)
    audio *= min(0.8 / np.max(abs(audio)), 0.085 / np.sqrt(np.mean(audio * audio)))
    data = io.BytesIO()
    with wave.open(data, "wb") as f:
        f.setparams((1, 2, rate, 0, "NONE", ""))
        f.writeframes(np.floor(audio * 32768).astype("<i2").tobytes())
    return {"wav": base64.b64encode(data.getvalue()).decode(), "cues": cues}


if __name__ == "__main__":
    home = Path(
        os.environ.get("STUDIO_HOME", Path.home() / ".local/share/social-media-agent")
    )
    folder = home / "stock-model"
    if sys.argv[1:] == ["--install"]:
        folder.mkdir(mode=0o700, exist_ok=True, parents=True)
        verify(folder, download=True)
        destination = home / "stock.json"
        with destination.open("x") as f:
            json.dump(
                dict(python=sys.executable, reader=str(Path(__file__).resolve())), f
            )
    else:
        with contextlib.redirect_stdout(sys.stderr):
            result = generate(folder, json.loads(sys.stdin.buffer.read(16385)))
        sys.stdout.write(json.dumps(result))
