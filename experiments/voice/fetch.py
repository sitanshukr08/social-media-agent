"""Prepare or verify the exact public inputs for the private CPU voice benchmark."""
import argparse
import hashlib
import io
import json
import os
import shutil
import tempfile
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlencode, urlparse
from urllib.request import urlopen

REV = "b88ad416e092c4dfdffc6071f4b8e2d057a160f9"
SPEAKERS = ("bdl", "clb", "rms", "slt")
IDS = {f"a{i:04}" for i in (*range(60, 75), *range(81, 85), *range(91, 95))}
AUDIO_DIGEST = "0fa2e1ba5ed2432532d98365ba100e58d25b57cd341e70da8bf51efb3c2da417"
TEXT_DIGEST = "88afafd6df0f9ad7bd7031441c5e196e106a237b984e1eea6572a0eb6cfb1fb1"
LICENSE = "https://huggingface.co/datasets/kth-tmh/cmu_arctic/raw/8c47484d8875cfac5a6b605e6cc364320ab123ba/LICENSE"
LICENSE_SHA = "1ec6f74bf2725a56673c685256fe4109e72df55cd44f99a0a0e78e52fcfe0936"
KOKORO = "https://huggingface.co/hexgrad/Kokoro-82M/resolve/f3ff3571791e39611d31c381e3a41a3af07b4987/voices/"
VOICES = {
    "af_bella.pt": "8cb64e02fcc8de0327a8e13817e49c76c945ecf0052ceac97d3081480e8e48d6",
    "af_nicole.pt": "c5561808bcf5250fe8c5f5de32caf2d94f27e57e95befdb098c5c85991d4c5da",
    "am_adam.pt": "ced7e284aba12472891be1da3ab34db84cc05cc02b5889535796dbf2d8b0cb34",
    "am_michael.pt": "9a443b79a4b22489a5b0ab7c651a0bcd1a30bef675c28333f06971abbd47bd37",
}
WHISPER = "https://huggingface.co/Systran/faster-whisper-base.en/resolve/3d3d5dee26484f91867d81cb899cfcf72b96be6c/"
ASR = {
    "config.json": "f3bc3821e9fc76a27bae538e11ae5b677dcdd352b4600429ce7951d398569aeb",
    "model.bin": "2a166925539a16005f14ff328359f9b9adb9dc4fb631bb3b227526862e93e2ef",
    "tokenizer.json": "929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df",
    "vocabulary.txt": "ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf",
}


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as src:
        for block in iter(lambda: src.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def asset(path, url, expected, verify):
    if path.is_file() and digest(path) == expected:
        return
    if verify:
        raise ValueError(f"Missing or unexpected hash: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        staged = Path(tmp.name)
    try:
        with urlopen(url, timeout=90) as response, staged.open("wb") as dst:
            shutil.copyfileobj(response, dst)
        if digest(staged) != expected:
            raise ValueError(f"SHA-256 mismatch for {path.name}")
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)


def fetch(out, speaker, *, ids=IDS, offset=57, length=40):
    params = urlencode(dict(dataset="MikhailT/cmu-arctic", config="default", split=speaker, offset=offset, length=length))
    with urlopen("https://datasets-server.huggingface.co/rows?" + params, timeout=60) as response:
        rows = json.load(response)["rows"]
    folder = out / speaker
    folder.mkdir(parents=True, exist_ok=True)
    lines, hashes = {}, {}
    for row in rows:
        item = row["row"]
        uid = item["file"].removeprefix(speaker + "-").removesuffix(".wav")
        if uid not in ids:
            continue
        if uid in lines:
            raise ValueError(f"Duplicate corpus ID {speaker}/{uid}")
        url = next(a["src"] for a in item["audio"] if a["type"] == "audio/wav")
        loc = urlparse(url)
        if item["speaker"] != speaker or loc.hostname != "datasets-server.huggingface.co" or "/" + REV + "/" not in loc.path:
            raise ValueError("Dataset revision or speaker mismatch")
        with urlopen(url, timeout=60) as response:
            raw = response.read()
        with wave.open(io.BytesIO(raw)) as wav:
            if (wav.getnchannels(), wav.getframerate(), wav.getsampwidth()) != (1, 16000, 2):
                raise ValueError("Unexpected corpus PCM format")
        (folder / (uid + ".wav")).write_bytes(raw)
        hashes[uid] = hashlib.sha256(raw).hexdigest()
        lines[uid] = item["text"]
    if set(lines) != ids:
        raise ValueError(f"Incomplete corpus IDs for {speaker}")
    (folder / "lines.json").write_text(json.dumps(lines, indent=2), encoding="utf-8")
    return hashes


def verify_corpus(dest):
    hashes = {}
    texts = {}
    for speaker in SPEAKERS:
        folder = dest / speaker
        texts[speaker] = json.loads((folder / "lines.json").read_text(encoding="utf-8"))
        for uid in IDS:
            hashes[speaker + "/" + uid] = digest(folder / (uid + ".wav"))
    for item, expected in [(hashes, AUDIO_DIGEST), (texts, TEXT_DIGEST)]:
        encoded = json.dumps(item, sort_keys=True, separators=(",", ":")).encode()
        if hashlib.sha256(encoded).hexdigest() != expected:
            raise ValueError("Corpus WAV or transcript set differs from the frozen inputs")
    return hashes


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--asr", type=Path, help="Use an existing Whisper directory or download there")
    parser.add_argument("--verify", action="store_true", help="Read-only, offline verification")
    args = parser.parse_args()
    os.umask(0o077)
    dest = args.output
    if not args.verify:
        dest.mkdir(parents=True, exist_ok=True)
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda s: fetch(dest, s), SPEAKERS))
    hashes = verify_corpus(dest)
    asset(dest / "LICENSE.txt", LICENSE, LICENSE_SHA, args.verify)
    for name, expected in VOICES.items():
        asset(dest / name, KOKORO + name, expected, args.verify)
    folder = args.asr or dest / "asr"
    for name, expected in ASR.items():
        asset(folder / name, WHISPER + name, expected, args.verify)
    if not args.verify:
        (dest / "sources.json").write_text(json.dumps({"revision": REV, "sha256": hashes}, indent=2))
    print(f"Verified {len(hashes)} WAVs, transcripts, license, four carriers and Whisper base.en.")
