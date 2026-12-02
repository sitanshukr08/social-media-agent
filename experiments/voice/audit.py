"""Check corpus separation, trial completeness and speaker decisions without a model."""
import argparse
import hashlib
import itertools
import json
import math
import wave
from pathlib import Path

SPEAKERS = ("bdl", "clb", "rms", "slt")
SPLITS = {"dev": range(72, 75), "test": range(81, 85), "replicate": range(91, 95)}


def check(condition, description):
    if not condition:
        raise ValueError(description)


def audit(root, split):
    ids = set(range(60, 72)).union(*SPLITS.values())
    hashes = set()
    prompts = {}
    for speaker, idx in itertools.product(SPEAKERS, sorted(ids)):
        uid = f"a{idx:04}"
        path = root / speaker / (uid + ".wav")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        check(digest not in hashes, f"Repeated source recording: {path}")
        hashes.add(digest)
        with wave.open(str(path)) as recording:
            check((recording.getframerate(), recording.getnchannels(), recording.getsampwidth()) ==
                  (16000, 1, 2), f"Unexpected corpus format: {path}")
        text = json.loads((path.parent / "lines.json").read_text())[uid]
        check(prompts.setdefault(uid, text) == text, f"Unpaired corpus prompt: {uid}")
    variants = ["baseline", "enroll_b", "pooled", "matched"]
    if split != "dev":
        freeze = json.loads((root / "freeze.json").read_text())
        actual = hashlib.sha256((root / "dev" / "scores.json").read_bytes()).hexdigest()
        check(actual == freeze["development_scores_sha256"], "Development receipt changed")
        variants = freeze["variants"]
    rows = json.loads((root / split / "scores.json").read_text())
    expected = set(itertools.product(variants, SPEAKERS, [f"a{i:04}" for i in SPLITS[split]],
                                     ["real", "carrier", "clone"]))
    observed = set()
    for row in rows:
        speaker = row["speaker"]
        key = row["variant"], speaker, row["uid"], row["kind"]
        check(key not in observed, f"Duplicate trial: {key}")
        observed.add(key)
        values = row["scores"]
        check(set(values) == set(SPEAKERS) and all(math.isfinite(v) for v in values.values()),
              f"Invalid gallery: {key}")
        rivals = [values[s] for s in SPEAKERS if s != speaker]
        check(row["winner"] == max(values, key=values.get) and
              math.isclose(row["margin"], values[speaker] - max(rivals), abs_tol=1e-8),
              f"Inconsistent retrieval: {key}")
        check(prompts[row["uid"]] == row["expected"], f"Transcript mismatch: {key}")
    check(expected == observed, "Incomplete or unexpected trial set")
    print(f"{split}: {len(hashes)} distinct corpus files, {len(observed)} verified score rows")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("split", choices=SPLITS)
    args = parser.parse_args()
    audit(args.data, args.split)
