"""Apply the prespecified extrapolation gate and record paired trial receipts."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median


def summarize(data, phase):
    folder = data / "supplemental" / phase
    path = folder / "scores.json"
    rows = [r for r in json.loads(path.read_text()) if r["kind"] == "clone"]
    originals = {(r["speaker"], r["uid"]): r for r in rows if r["variant"] == "baseline"}
    summary = {}
    for name in sorted({r["variant"] for r in rows}):
        subset = [r for r in rows if r["variant"] == name]
        assert {(r["speaker"], r["uid"]) for r in subset} == set(originals)
        details = {}
        for speaker in ("all", "bdl", "clb", "rms", "slt"):
            selected = [r for r in subset if speaker == "all" or r["speaker"] == speaker]
            deltas = [r["margin"] - originals[r["speaker"], r["uid"]]["margin"] for r in selected]
            details[speaker] = dict(
                trials=len(selected), correct=sum(r["winner"] == r["speaker"] for r in selected),
                word_errors=sum(r["errors"] for r in selected), words=sum(r["words"] for r in selected),
                paired_margin_delta=round(median(deltas), 5),
                median_margin=round(median(r["margin"] for r in selected), 5),
                median_rtf=round(median(r["seconds"] / r["duration"] for r in selected), 4),
                maximum_clipped_fraction=max(r["clipped_fraction"] for r in selected))
        summary[name] = details
    base = summary["baseline"]
    candidates = [v for v, r in summary.items() if r["slt"]["correct"] > base["slt"]["correct"]
                  and r["clb"]["correct"] >= base["clb"]["correct"]
                  and r["all"]["correct"] >= base["all"]["correct"]
                  and r["all"]["word_errors"] <= base["all"]["word_errors"]]
    candidates.sort(key=lambda v: (-summary[v]["slt"]["correct"],
                                   -summary[v]["all"]["paired_margin_delta"], v))
    result = dict(phase=phase, scores_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                  winner=candidates[0] if candidates else None, summary=summary)
    (folder / "decision.json").write_text(json.dumps(result, indent=2))
    if phase == "dev":
        (folder.parent / "selection.json").write_text(json.dumps(result, indent=2))
    for name, stats in summary.items():
        print(name, stats["all"], "SLT", stats["slt"], "CLB", stats["clb"])
    print("winner", result["winner"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("data", type=Path)
    parser.add_argument("phase", choices=("dev", "confirm"))
    args = parser.parse_args()
    summarize(args.data, args.phase)
