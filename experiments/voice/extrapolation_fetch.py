"""Fetch extra confirmation cases only after the supplemental dev gate passes."""
import argparse
import json
from pathlib import Path
import shutil

import fetch


def prepare(data):
    winner = json.loads((data / "supplemental" / "selection.json").read_text())["winner"]
    if winner not in {"alpha125", "alpha150"}:
        raise SystemExit("The development gate did not select a candidate.")
    dest = data / "supplemental" / "confirmation-input"
    dest.mkdir(parents=True, exist_ok=True)
    receipts = {}
    ids = {f"a{i:04}" for i in range(101, 105)}
    for speaker in ("bdl", "clb", "rms", "slt"):
        receipts[speaker] = fetch.fetch(dest, speaker, ids=ids, offset=98, length=10)
        for uid in (*range(60, 64), *range(68, 72)):
            name = f"a{uid:04d}.wav"
            shutil.copyfile(data / speaker / name, dest / speaker / name)
    (dest / "sources.json").write_text(json.dumps(receipts, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("data", type=Path)
    prepare(parser.parse_args().data)
