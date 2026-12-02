"""Pair the frozen challenger and baseline on the exact same speaker and utterance."""
import json
from collections import Counter
from pathlib import Path
from statistics import median
import sys


def paired(root, split, variant):
    records = json.loads((root / split / "scores.json").read_text())
    cases = {(r["speaker"], r["uid"], r["variant"]): r for r in records if r["kind"] == "clone"}
    changes = []
    for (speaker, uid, condition), baseline in cases.items():
        if condition != "baseline":
            continue
        candidate = cases[speaker, uid, variant]
        changes.append({
            "speaker": speaker,
            "uid": uid,
            "base": baseline["winner"],
            "candidate": candidate["winner"],
            "base_margin": baseline["margin"],
            "candidate_margin": candidate["margin"],
            "margin_change": candidate["margin"] - baseline["margin"],
            "word_error_change": candidate["errors"] - baseline["errors"],
        })
    summary = {}
    for speaker in ("all", "bdl", "clb", "rms", "slt"):
        group = [row for row in changes if speaker == "all" or row["speaker"] == speaker]
        summary[speaker] = {
            "trials": len(group),
            "positive_margin_changes": sum(r["margin_change"] > 0 for r in group),
            "median_paired_margin_change": median(r["margin_change"] for r in group),
            "baseline_winners": dict(Counter(r["base"] for r in group)),
            "challenger_winners": dict(Counter(r["candidate"] for r in group)),
            "word_error_change": sum(r["word_error_change"] for r in group),
        }
    (root / split / "paired.json").write_text(json.dumps(changes, indent=2))
    (root / split / "paired-summary.json").write_text(json.dumps(summary, indent=2))
    print(split, summary["all"])


if __name__ == "__main__":
    data = Path(sys.argv[1])
    challenger = json.loads((data / "freeze.json").read_text())["challenger"]
    for stage in ("dev", "test", "replicate"):
        paired(data, stage, challenger)
