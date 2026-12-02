"""Development-only sensitivity of four-way retrieval to verifier gallery construction."""
import argparse
import hashlib
import json
import statistics
from pathlib import Path

import numpy as np
import torch
from resemblyzer import VoiceEncoder, preprocess_wav

from run import SPEAKERS, enrollment, read

CHECKPOINT_SHA = "39373b86598fa3da9fcddee6142382efe09777e8d37dc9c0561f41f0070f134e"
GALLERY_IDS = tuple(range(68, 72))
DEV_IDS = ("a0072", "a0073", "a0074")
KINDS = ("real", "baseline", "pooled")


def normalize(vector):
    norm = np.linalg.norm(vector)
    if not np.isfinite(norm) or norm <= 0:
        raise ValueError("Invalid verifier embedding")
    return vector / norm


def evaluate(data, checkpoint):
    if hashlib.sha256(checkpoint.read_bytes()).hexdigest() != CHECKPOINT_SHA:
        raise ValueError("Unexpected encoder checkpoint")
    torch.set_num_threads(2)
    encoder = VoiceEncoder("cpu", weights_fpath=checkpoint)

    def embed(samples, rate):
        return encoder.embed_utterance(preprocess_wav(samples, rate))

    galleries = {"concat": {}, "centroid": {}}
    for idx in GALLERY_IDS:
        galleries[f"omit_a{idx:04}"] = {}
    for speaker in SPEAKERS:
        galleries["concat"][speaker] = embed(enrollment(data, speaker, GALLERY_IDS), 16000)
        individual = {
            idx: normalize(embed(*read(data / speaker / f"a{idx:04}.wav")))
            for idx in GALLERY_IDS
        }
        galleries["centroid"][speaker] = normalize(np.mean(list(individual.values()), axis=0))
        for idx in GALLERY_IDS:
            kept = [individual[j] for j in GALLERY_IDS if j != idx]
            galleries[f"omit_a{idx:04}"][speaker] = normalize(np.mean(kept, axis=0))

    dev = data / "dev"
    frozen_path = dev / "scores.json"
    frozen = {}
    for row in json.loads(frozen_path.read_text()):
        if row["kind"] == "real" and row["variant"] == "baseline":
            frozen["real", row["speaker"], row["uid"]] = row
        if row["kind"] == "clone" and row["variant"] in KINDS:
            frozen[row["variant"], row["speaker"], row["uid"]] = row

    rows = []
    largest_delta = 0
    for kind in KINDS:
        for speaker in SPEAKERS:
            for uid in DEV_IDS:
                folder = data if kind == "real" else dev / kind
                embedding = embed(*read(folder / speaker / (uid + ".wav")))
                original = frozen[kind, speaker, uid]
                for method, gallery in galleries.items():
                    scores = {s: float(ref @ embedding) for s, ref in gallery.items()}
                    winner = max(scores, key=scores.get)
                    if method == "concat":
                        delta = max(abs(scores[s] - original["scores"][s]) for s in SPEAKERS)
                        largest_delta = max(largest_delta, delta)
                        if winner != original["winner"] or delta > 1e-5:
                            raise ValueError(f"Could not reproduce baseline gallery on {speaker}/{uid}")
                    rival = max((s for s in SPEAKERS if s != speaker), key=scores.get)
                    rows.append(dict(kind=kind, speaker=speaker, uid=uid, method=method,
                                     scores=scores, winner=winner, strongest_rival=rival,
                                     margin=scores[speaker] - scores[rival]))

    summary = []
    for method in galleries:
        for kind in KINDS:
            for speaker in ("all", *SPEAKERS):
                cases = [r for r in rows if r["method"] == method and r["kind"] == kind
                         and (speaker == "all" or r["speaker"] == speaker)]
                summary.append(dict(
                    method=method, kind=kind, speaker=speaker, n=len(cases),
                    correct=sum(r["winner"] == r["speaker"] for r in cases),
                    wins_by_speaker={s: sum(r["winner"] == s for r in cases) for s in SPEAKERS},
                    median_margin=statistics.median(r["margin"] for r in cases)))
    receipt = dict(scope="Post-hoc development diagnostic", checkpoint_sha256=CHECKPOINT_SHA,
                   frozen_dev_sha256=hashlib.sha256(frozen_path.read_bytes()).hexdigest(),
                   max_abs_difference_reproducing_concat=largest_delta, summary=summary, rows=rows)
    output = dev / "gallery-sensitivity.json"
    output.write_text(json.dumps(receipt, indent=2))
    print(output, "cases", len(frozen), "scores", len(rows), "max delta", largest_delta)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("checkpoint", type=Path)
    args = parser.parse_args()
    evaluate(args.data, args.checkpoint)
