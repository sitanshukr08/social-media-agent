"""CPU ARCTIC carrier/enrollment benchmark. Audio and evaluator outputs stay outside Git."""
import argparse
import json
from pathlib import Path
import sys
import time

import numpy as np
import soundfile as sf
import torch
from scipy.signal import correlate

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from studio.voice import Engine

SPEAKERS = ("bdl", "clb", "rms", "slt")
VARIANTS = ("baseline", "enroll_b", "pooled", "matched")
SPLITS = {"dev": range(72, 75), "test": range(81, 85), "replicate": range(91, 95)}


def pitch_track(samples, rate):
    """Normalized autocorrelation on voiced frames; conservative pitch/prosody proxy."""
    x = samples[::2]
    hz = rate / 2
    window, step = round(.045 * hz), round(.018 * hz)
    values = []
    for start in range(0, len(x) - window, step):
        frame = x[start:start + window]
        if np.sqrt(np.mean(frame**2)) < .015:
            continue
        frame = (frame - np.mean(frame)) * np.hanning(window)
        ac = correlate(frame, frame, method="fft")[window-1:]
        lo, hi = int(hz/400), int(hz/65)
        lag = lo + np.argmax(ac[lo:hi])
        if ac[lag] > .40 * ac[0]:
            values.append(hz/lag)
    return np.array(values)


def f0(samples, rate):
    track = pitch_track(samples, rate)
    return round(float(np.median(track)), 2) if track.size else 0


def read(path):
    return sf.read(path, dtype="float32")


def enrollment(data, speaker, ids):
    segments = [read(data / speaker / f"a{i:04}.wav")[0] for i in ids]
    return np.concatenate([np.r_[s, np.zeros(2400, dtype=np.float32)] for s in segments])[:480000]


def generate(data, split, variants):
    data = data.resolve()
    split_folder = data / split
    if split_folder.exists() and any(split_folder.iterdir()):
        raise FileExistsError(f"Preserve the existing outputs before starting a fresh run: {split_folder}")
    engine = Engine()
    torch.manual_seed(12)
    stock = {"af_heart": engine.carrier_voice}
    for name in ("af_bella", "af_nicole", "am_adam", "am_michael"):
        weight = data / (name + ".pt")
        if not weight.is_file():
            raise FileNotFoundError(weight)
        stock[name] = str(weight)

    def carrier(text, name):
        with torch.inference_mode():
            return np.concatenate([a.numpy() for _, _, a in engine.carrier(text, voice=stock[name])])

    probe = "The morning air was clear, and the road ahead was quiet."
    pitches = {k: f0(carrier(probe, k), 24000) for k in stock}
    # A stock voice is also a standalone authorized production fixture.
    reel = data / "reel-stock.wav"
    if not reel.exists():
        line = "Maybe we can make this clearer. Pause for a moment, listen to the rhythm, and watch the lips close before the next word begins."
        sf.write(reel, carrier(line, "af_heart"), 24000)
        (data / "reel-stock.txt").write_text(line)
    records = []
    lines = json.loads((data / SPEAKERS[0] / "lines.json").read_text())
    for speaker in SPEAKERS:
        refs = {k: enrollment(data, speaker, ids) for k, ids in
                [("baseline", range(60, 64)), ("enroll_b", range(64, 68)), ("pooled", range(60, 68))]}
        target_f0 = f0(refs["baseline"], 16000)
        closest = min(stock, key=lambda k: abs(np.log(pitches[k] / target_f0)))
        for variant in variants:
            emb = engine.embed(refs["baseline" if variant == "matched" else variant], 16000)
            voice = closest if variant == "matched" else "af_heart"
            engine.carrier_voice = stock[voice]
            for i in SPLITS[split]:
                uid = f"a{i:04}"
                folder = data / split / variant / speaker
                folder.mkdir(exist_ok=True, parents=True)
                t = time.perf_counter()
                signal, rate = engine.speak(lines[uid], emb)
                elapsed = time.perf_counter() - t
                sf.write(folder / (uid + ".wav"), signal, rate)
                control = data / split / "carrier" / voice / (uid + ".wav")
                if not control.exists():
                    control.parent.mkdir(exist_ok=True, parents=True)
                    sf.write(control, carrier(lines[uid], voice), 24000)
                records.append(dict(speaker=speaker, variant=variant, uid=uid, carrier=voice,
                                    seconds=elapsed, duration=len(signal)/rate, pitch_target=target_f0))
            print(split, speaker, variant, flush=True)
    (data / split / "timing.json").write_text(json.dumps(records, indent=2))
    (data / "carrier-f0.json").write_text(json.dumps(pitches, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("data", type=Path)
    p.add_argument("split", choices=SPLITS)
    args = p.parse_args()
    variants = VARIANTS if args.split == "dev" else json.loads((args.data/"freeze.json").read_text())["variants"]
    generate(args.data, args.split, variants)
