"""Development-only attribution check for pooling with an identical carrier per pair."""
import argparse
import hashlib
import json
import time
from pathlib import Path
from unittest.mock import patch

import soundfile as sf
import torch

from run import Engine, enrollment
from score import score


def generate(data):
    engine = Engine()
    torch.set_num_threads(2)
    folder = data / "matched-enrollment"
    records = []
    for speaker in ("slt", "clb"):
        lines = json.loads((data / speaker / "lines.json").read_text())
        targets = {name: engine.embed(enrollment(data, speaker, range(60, end)), 16000)
                   for name, end in (("baseline", 64), ("pooled", 68))}
        for idx in range(72, 75):
            uid = f"a{idx:04}"
            pair_hashes = []
            original = engine.model.voice_conversion

            def record_input(spec, count, source, target, tau):
                pair_hashes.append(hashlib.sha256(spec.numpy().tobytes()).hexdigest())
                return original(spec, count, source, target, tau=tau)

            for name, target in targets.items():
                torch.manual_seed(12 + idx)
                start = time.perf_counter()
                with patch.object(engine.model, "voice_conversion", record_input):
                    audio, rate = engine.speak(lines[uid], target)
                elapsed = time.perf_counter() - start
                dest = folder / name / speaker / (uid + ".wav")
                dest.parent.mkdir(parents=True, exist_ok=True)
                sf.write(dest, audio, rate)
                records.append(dict(speaker=speaker, uid=uid, variant=name, carrier=None,
                                    source_sha256=pair_hashes[-1], duration=len(audio)/rate, seconds=elapsed))
            if len(pair_hashes) != 2 or pair_hashes[0] != pair_hashes[1]:
                raise RuntimeError(f"Carrier mismatch for {speaker}/{uid}")
    (folder / "timing.json").write_text(json.dumps(records, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("asr", type=Path)
    args = parser.parse_args()
    if not (args.data / "matched-enrollment/timing.json").exists():
        generate(args.data)
    score(args.data, "matched-enrollment", args.checkpoint, args.asr)
