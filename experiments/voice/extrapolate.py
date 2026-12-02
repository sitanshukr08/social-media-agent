"""Compare speaker embedding extrapolation against Studio's unmodified target."""
import argparse
import hashlib
import json
import os
import re
import time
from pathlib import Path
from unittest.mock import patch

import numpy as np
import soundfile as sf
import torch

from run import Engine, SPEAKERS, enrollment


def generate(data, phase):
    folder = data / "supplemental" / phase
    folder.mkdir(parents=True, exist_ok=True)
    if phase == "dev":
        variants = {"baseline": 1.0, "alpha125": 1.25, "alpha150": 1.5}
        ids = range(72, 75)
    else:
        winner = json.loads((folder.parent / "selection.json").read_text())["winner"]
        variants = {"baseline": 1.0, winner: {"alpha125": 1.25, "alpha150": 1.5}[winner]}
        ids = range(101, 105)
        data = folder.parent / "confirmation-input"
    engine = Engine()
    torch.set_num_threads(2)
    original = engine.model.voice_conversion
    rows = []
    for speaker in SPEAKERS:
        target = engine.embed(enrollment(data, speaker, range(60, 64)), 16000)
        lines = json.loads((data / speaker / "lines.json").read_text())
        for i in ids:
            uid = f"a{i:04d}"
            source_hashes = set()
            for variant, alpha in variants.items():
                torch.manual_seed(12 + i)
                def convert(spec, count, source, target, tau):
                    if tau != 0:
                        raise ValueError("Unexpected noise setting")
                    source_hashes.add(hashlib.sha256(spec.cpu().numpy().tobytes()).hexdigest())
                    adjusted = target if alpha == 1.0 else source + alpha * (target - source)
                    return original(spec, count, source, adjusted, tau=tau)
                started = time.perf_counter()
                with patch.object(engine.model, "voice_conversion", convert):
                    audio, rate = engine.speak(lines[uid], target)
                elapsed = time.perf_counter() - started
                path = folder / variant / speaker / (uid + ".wav")
                path.parent.mkdir(parents=True, exist_ok=True)
                sf.write(path, audio, rate)
                rows.append(dict(speaker=speaker, uid=uid, variant=variant, carrier="af_heart",
                                 alpha=alpha, tau=0.0, seconds=elapsed, duration=len(audio)/rate,
                                 clipped_fraction=float(np.mean(np.abs(audio) >= 1))))
            if len(source_hashes) != 1:
                raise ValueError("Carrier spectrum differs across paired trials")
            control = folder / "carrier" / "af_heart" / (uid + ".wav")
            if not control.exists():
                control.parent.mkdir(parents=True, exist_ok=True)
                torch.manual_seed(12 + i)
                with torch.inference_mode():
                    pieces = [a.numpy() for sent in re.split(r"(?<=[.!?])\s+", lines[uid])
                              for _, _, a in engine.carrier(sent, voice=engine.carrier_voice)]
                sf.write(control, np.concatenate(pieces), 24000)
        print(phase, speaker, flush=True)
    (folder / "timing.json").write_text(json.dumps(rows, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("data", type=Path)
    parser.add_argument("phase", choices=("dev", "confirm"))
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("asr", type=Path)
    args = parser.parse_args()
    if hasattr(os, "sched_setaffinity"):
        os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:2])
    generate(args.data, args.phase)
    from score import score
    if args.phase == "confirm":
        score(args.data / "supplemental" / "confirmation-input", "../confirm", args.checkpoint, args.asr)
    else:
        score(args.data, "supplemental/dev", args.checkpoint, args.asr)
