"""Development-only comparison with a directly speaker-conditioned speech synthesizer."""
import argparse
import json
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
from speechbrain.inference.speaker import EncoderClassifier
from transformers import SpeechT5ForTextToSpeech, SpeechT5HifiGan, SpeechT5Processor

from run import SPEAKERS, enrollment
from score import score


def generate(data):
    models = data / "speecht5/models"
    output = data / "speecht5/dev"
    output.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(2)
    tts = models / "speecht5_tts"
    processor = SpeechT5Processor.from_pretrained(tts, local_files_only=True)
    model = SpeechT5ForTextToSpeech.from_pretrained(tts, local_files_only=True).eval()
    vocoder = SpeechT5HifiGan.from_pretrained(models / "speecht5_hifigan", local_files_only=True).eval()
    vector_path = str(models / "spkrec-xvect-voxceleb")
    speaker_encoder = EncoderClassifier.from_hparams(
        source=vector_path, savedir=vector_path, overrides={"pretrained_path": vector_path},
        run_opts={"device": "cpu"})
    records = []
    for speaker in SPEAKERS:
        samples = enrollment(data, speaker, range(60, 64))
        with torch.inference_mode():
            vector = speaker_encoder.encode_batch(torch.from_numpy(samples).unsqueeze(0))
            vector = torch.nn.functional.normalize(vector.squeeze(1), dim=-1)
        lines = json.loads((data / speaker / "lines.json").read_text())
        for idx in range(72, 75):
            uid = f"a{idx:04}"
            torch.manual_seed(12 + idx)
            start = time.perf_counter()
            tokens = processor(text=lines[uid], return_tensors="pt").input_ids
            with torch.inference_mode():
                audio = model.generate_speech(tokens, vector, vocoder=vocoder).numpy()
            elapsed = time.perf_counter() - start
            if not np.isfinite(audio).all() or not audio.any():
                raise ValueError("Invalid generated signal")
            path = output / "speecht5" / speaker / (uid + ".wav")
            path.parent.mkdir(exist_ok=True, parents=True)
            sf.write(path, audio, 16000)
            records.append(dict(speaker=speaker, uid=uid, variant="speecht5", carrier=None,
                                seconds=elapsed, duration=len(audio)/16000))
        print("SpeechT5 development", speaker, flush=True)
    (output / "timing.json").write_text(json.dumps(records, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("asr", type=Path)
    args = parser.parse_args()
    data = args.data.resolve()
    if not (data / "speecht5/dev/timing.json").exists():
        generate(data)
    score(data, "speecht5/dev", args.checkpoint, args.asr)
