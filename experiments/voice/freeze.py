"""Select a challenger using development data, recording the decision before the test."""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


def decide(summary):
    baseline = summary["baseline"]["clone"]
    eligible = []
    for name, experiment in summary.items():
        if name == "baseline":
            continue
        clone = experiment["clone"]
        if clone["all"]["errors"] <= baseline["all"]["errors"] and clone["all"]["correct"] >= baseline["all"]["correct"]:
            eligible.append(name)

    def rank(name):
        clone = summary[name]["clone"]
        slt_gain = clone["slt"]["correct"] > baseline["slt"]["correct"]
        clb_retained = clone["clb"]["correct"] >= baseline["clb"]["correct"]
        return slt_gain and clb_retained, clone["all"]["margin"]

    candidates = eligible or sorted(set(summary) - {"baseline"})
    chosen = max(candidates, key=rank)
    return {"challenger": chosen, "variants": ["baseline", chosen], "eligible": sorted(eligible),
            "status": "eligible challenge" if eligible else "exploratory challenge only"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    root = parser.parse_args().data
    if any((root / split).exists() for split in ("test", "replicate")):
        raise SystemExit("Freeze a fresh run before generating its held-out sets.")
    dev = root / "dev"
    decision = decide(json.loads((dev / "summary.json").read_text()))
    decision["utc"] = datetime.now(timezone.utc).isoformat()
    decision["development_scores_sha256"] = hashlib.sha256((dev / "scores.json").read_bytes()).hexdigest()
    with (root / "freeze.json").open("x") as output:
        json.dump(decision, output, indent=2)
    print(json.dumps(decision, indent=2))
