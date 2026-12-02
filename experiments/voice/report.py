"""Create an anonymous, private listening packet and summarize speaker-level metrics."""
import csv
import hashlib
import html
import json
import os
from pathlib import Path
import secrets
import shutil
import statistics as st
import sys
import subprocess
from tempfile import TemporaryDirectory

data=Path(sys.argv[1])
stage=sys.argv[2]
folder=data/stage
rows=json.loads((folder/"scores.json").read_text())
summary={}
for variant in sorted({r["variant"] for r in rows}):
    summary[variant]={}
    for kind in ("real","carrier","clone"):
        subset=[r for r in rows if r["variant"]==variant and r["kind"]==kind]
        if not subset:
            continue
        records={}
        for speaker in ["all","bdl","clb","rms","slt"]:
            group=[r for r in subset if speaker=="all" or r["speaker"]==speaker]
            controls={(r["speaker"],r["uid"]):r for r in rows if r["kind"]=="real" and r["variant"]==variant}
            records[speaker]=dict(n=len(group),correct=sum(r["winner"]==r["speaker"] for r in group),
                errors=sum(r["errors"] for r in group), words=sum(r["words"] for r in group),
                margin=round(st.median(r["margin"] for r in group),4),
                mean_target=round(st.mean(r["scores"][r["speaker"]] for r in group),4),
                median_f0=round(st.median(r["f0"] for r in group),1),
                median_abs_f0_error_hz=round(st.median(abs(r["f0"]-controls[r["speaker"],r["uid"]]["f0"]) for r in group),1),
                median_abs_f0_span_error_semitones=round(st.median(abs(r["f0_span_semitones"]-controls[r["speaker"],r["uid"]]["f0_span_semitones"]) for r in group),2),
                median_abs_duration_error_s=round(st.median(abs(r["wav_seconds"]-controls[r["speaker"],r["uid"]]["wav_seconds"]) for r in group),3))
            if kind=="clone":
                records[speaker]["median_rtf"]=round(st.median(r["seconds"]/r["duration"] for r in group),3)
        summary[variant][kind]=records
(folder/"summary.json").write_text(json.dumps(summary,indent=2))

if stage not in {"test", "replicate"} and "--blind" not in sys.argv[3:]:
    sys.exit()

# A published packet is immutable so listener ratings survive repeat invocations.
out = folder / "blind"
key_path = folder / "operator-key.json"
if out.exists() or key_path.exists():
    if (out / "index.html").is_file() and key_path.is_file():
        sys.exit()
    raise SystemExit("Incomplete listening packet present. Preserve any ratings and move it before retrying.")

ffmpeg = os.environ.get("FFMPEG") or shutil.which("ffmpeg")
if not ffmpeg:
    raise SystemExit("Install FFmpeg or set FFMPEG to the executable to prepare listening copies.")


def prepare_audio(source, target):
    """Keep timing and convert all listening copies to a common playback level and format."""
    subprocess.run([
        ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-n", "-i", str(source),
        "-map", "0:a:0", "-map_metadata", "-1", "-af", "loudnorm=I=-23:TP=-2:LRA=11",
        "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-fflags", "+bitexact",
        "-flags:a", "+bitexact", str(target),
    ], check=True)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


rng = secrets.SystemRandom()
key = {}
sections = []
# Same-text genuine impostor controls. Pair the specific SLT/CLB confusion both ways.
decoys = {"slt": "clb", "clb": "slt", "bdl": "rms", "rms": "bdl"}
with TemporaryDirectory(dir=folder) as temp:
    staging = Path(temp)
    packet = staging / "blind"
    packet.mkdir()
    panel_ids = set()
    for speaker, impostor in decoys.items():
        baseline = [
            r for r in rows
            if r["speaker"] == speaker and r["kind"] == "clone" and r["variant"] == "baseline"
        ]
        canonical = min(baseline, key=lambda r: r["uid"])
        hard = min((r for r in baseline if r["uid"] != canonical["uid"]),
                   key=lambda r: (r["margin"], r["uid"]))
        for rule, trial in (("first_prompt", canonical), ("lowest_remaining_baseline_margin", hard)):
            uid = trial["uid"]
            panel = secrets.token_hex(6)
            while panel in panel_ids:
                panel = secrets.token_hex(6)
            panel_ids.add(panel)
            reference = panel + "-reference.wav"
            prepare_audio(data / speaker / "a0068.wav", packet / reference)
            choices = [("real", speaker, data / speaker / (uid + ".wav")),
                       ("impostor", impostor, data / impostor / (uid + ".wav"))]
            choices.extend((v, speaker, folder / v / speaker / (uid + ".wav")) for v in summary)
            rng.shuffle(choices)
            players = []
            for index, (condition, source_speaker, path) in enumerate(choices, 1):
                filename = f"{panel}-{index}.wav"
                prepare_audio(path, packet / filename)
                key[filename] = dict(speaker=speaker, uid=uid, kind=condition, selection=rule,
                                     source_speaker=source_speaker, sha256=digest(path),
                                     listening_sha256=digest(packet / filename))
                players.append(f"<p>Take {index} <audio controls preload='none' src='{filename}'></audio></p>")
            sections.append(f"<section><h2>{panel}</h2><p>Reference voice <audio controls preload='none' "
                            f"src='{reference}'></audio></p><p>{html.escape(trial['expected'])}</p>"
                            f"{''.join(players)}</section>")
    rng.shuffle(sections)
    (packet / "index.html").write_text(
        "<!doctype html><html lang='en'><meta charset=utf-8><title>Blind listening</title>"
        "<style>body{font:16px system-ui;max-width:44em;margin:auto;padding:1em}section{border-top:"
        "1px solid #aaa;padding:.5em 0}audio{vertical-align:middle}h2{font-size:1.15em}</style>"
        "<h1>Blind listening</h1><p>Listen first to the reference voice, then rate each numbered take "
        "from 1 (poor) to 5 (excellent) for resemblance to the reference, intelligibility, and naturalness. "
        "In ratings.csv record the panel and take, any defect, and the time in seconds where you heard it. "
        "Use the same headphones and playback volume throughout.</p>" + "".join(sections) + "</html>",
        encoding="utf-8",
    )
    with (packet / "ratings.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["sample", "likeness", "intelligibility", "naturalness", "defect", "timestamp_s", "reviewer"])
        for name in sorted(key):
            writer.writerow([name, "", "", "", "", "", ""])
    # Reserve the key atomically before publishing the separately shareable reviewer directory.
    with key_path.open("x", encoding="utf-8") as file:
        json.dump(key, file, indent=2)
    packet.rename(out)
