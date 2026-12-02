"""Development-only sensitivity test for enrollment length and independent synthesis seeds."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
from statistics import median
import time

import numpy as np
import soundfile as sf
import torch

from run import Engine, enrollment, f0, read


def generate(data):
    engine = Engine()
    torch.set_num_threads(2)
    folder = data / "stress"
    rows = []
    for speaker in ("slt", "clb"):
        lines = json.loads((data / speaker / "lines.json").read_text())
        # a0061 is the first shared enrollment utterance >= 3 seconds for both speakers.
        references = {
            "full": enrollment(data, speaker, range(60, 64)),
            "single": read(data / speaker / "a0061.wav")[0],
        }
        for condition, samples in references.items():
            if not 3 <= len(samples) / 16000 <= 30:
                raise ValueError("Enrollment outside Studio input duration")
            embedding = engine.embed(samples, 16000)
            for seed in (12, 34, 56):
                variant = f"{condition}-seed{seed}"
                out = folder / variant / speaker
                out.mkdir(exist_ok=True, parents=True)
                for uid in ("a0072", "a0073", "a0074"):
                    torch.manual_seed(seed)
                    start = time.perf_counter()
                    wav, rate = engine.speak(lines[uid], embedding)
                    elapsed = time.perf_counter() - start
                    sf.write(out / (uid + ".wav"), wav, rate)
                    rows.append(dict(speaker=speaker, uid=uid, variant=variant, condition=condition,
                                     seed=seed, carrier="af_heart", duration=len(wav)/rate,
                                     seconds=elapsed, enrollment_seconds=len(samples)/16000))
                print(speaker, variant, flush=True)
    (folder / "timing.json").write_text(json.dumps(rows, indent=2))


def evaluate(data, checkpoint, asr):
    from score import score
    import importlib.metadata as metadata

    folder = data / "stress"
    carriers = folder / "carrier" / "af_heart"
    carriers.mkdir(parents=True, exist_ok=True)
    for uid in ("a0072", "a0073", "a0074"):
        shutil.copyfile(data / "dev" / "carrier" / "af_heart" / (uid + ".wav"), carriers / (uid + ".wav"))
    score(data, "stress", checkpoint, asr)
    rows = [r for r in json.loads((folder / "scores.json").read_text()) if r["kind"] == "clone"]
    details = []
    for condition in ("full", "single"):
        for speaker in ("clb", "slt"):
            for seed in (12, 34, 56):
                subset = [r for r in rows if (r["condition"], r["speaker"], r["seed"]) == (condition, speaker, seed)]
                details.append(dict(condition=condition, speaker=speaker, seed=seed,
                                    correct=sum(r["winner"]==speaker for r in subset), n=len(subset),
                                    errors=sum(r["errors"] for r in subset), words=sum(r["words"] for r in subset),
                                    winners=[r["winner"] for r in subset], median_margin=median(r["margin"] for r in subset)))
    (folder / "summary.json").write_text(json.dumps(details, indent=2))
    # Seeds share a prompt and target. Preserve the six paired prompt comparisons.
    pairs = []
    for speaker in ("clb", "slt"):
        for uid in ("a0072", "a0073", "a0074"):
            conditions = {}
            for condition in ("full", "single"):
                trials = [r for r in rows if (r["speaker"], r["uid"], r["condition"]) == (speaker, uid, condition)]
                trials.sort(key=lambda r: r["seed"])
                margins = [r["margin"] for r in trials]
                digests = [hashlib.sha256((folder/r["variant"]/speaker/(uid+".wav")).read_bytes()).hexdigest()
                           for r in trials]
                conditions[condition] = dict(winners=[r["winner"] for r in trials],
                                             unique_renders=len(set(digests)),
                                             median_margin=median(margins), margin_range=max(margins)-min(margins),
                                             errors=[r["errors"] for r in trials])
            pairs.append(dict(speaker=speaker, uid=uid, conditions=conditions,
                              single_minus_full_margin=conditions["single"]["median_margin"]-conditions["full"]["median_margin"]))
    (folder / "pairs.json").write_text(json.dumps(pairs, indent=2))
    receipt = {
        "prompts": ["a0072", "a0073", "a0074"],
        "target_speakers": ["clb", "slt"],
        "gallery_speakers": ["bdl", "clb", "rms", "slt"],
        "versions": {name: metadata.version(name)
                     for name in ("torch", "kokoro", "faster-whisper", "ctranslate2")},
        "verifier_weights_sha256": hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
        "asr_weights_sha256": hashlib.sha256((asr / "model.bin").read_bytes()).hexdigest(),
        "score_sha256": hashlib.sha256((folder / "scores.json").read_bytes()).hexdigest(),
    }
    references = {}
    for speaker in receipt["target_speakers"]:
        for condition, samples in [
            ("single", read(data / speaker / "a0061.wav")[0]),
            ("full", enrollment(data, speaker, range(60, 64))),
        ]:
            references[f"{speaker}-{condition}"] = {
                "duration_s": len(samples) / 16000,
                "rms_dbfs": float(10 * np.log10(np.mean(samples**2))),
                "median_f0_hz": f0(samples, 16000),
                "clipped_samples": int(np.count_nonzero(np.abs(samples) >= 32767 / 32768)),
            }
    receipt["references"] = references
    (folder / "receipt.json").write_text(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("data", type=Path)
    p.add_argument("stage", choices=("generate", "evaluate"))
    p.add_argument("--checkpoint", type=Path)
    p.add_argument("--asr", type=Path)
    args = p.parse_args()
    if args.stage == "generate":
        generate(args.data)
    elif args.checkpoint and args.asr:
        evaluate(args.data, args.checkpoint, args.asr)
    else:
        p.error("Evaluation requires --checkpoint and --asr")
