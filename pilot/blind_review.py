"""Build an offline blinded visual review from synchronized, pre-trimmed local clips."""

import argparse
import csv
from fractions import Fraction
import html
import json
from pathlib import Path
import secrets
import subprocess
import tempfile
import zipfile

from .pilot import ff


def timeline(path):
    data = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-protocol_whitelist",
                "file",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=time_base,r_frame_rate:frame=best_effort_timestamp",
                "-of",
                "json",
                str(path),
            ]
        )
    )
    (stream,) = data["streams"]
    stamps = [int(f["best_effort_timestamp"]) for f in data["frames"]]
    rate, tick = Fraction(stream["r_frame_rate"]), Fraction(stream["time_base"])
    if len(stamps) < 2 or rate <= 0 or tick <= 0:
        raise ValueError("Supply a multi-frame constant-rate clip")
    if any(b <= a for a, b in zip(stamps, stamps[1:])) or any(
        abs((stamp - stamps[0]) * tick - i / rate) > tick / 2
        for i, stamp in enumerate(stamps)
    ):
        raise ValueError("Frames do not follow the stated native cadence")
    return rate, len(stamps)


def compose(paths, audio, rate, count, target):
    inputs = []
    for path in [*paths, audio]:
        inputs.extend(["-protocol_whitelist", "file", "-i", path])
    panels = [
        f"[{i}:v:0]setpts=PTS-STARTPTS,scale=400:400:force_original_aspect_ratio=decrease,"
        f"pad=400:400:(ow-iw)/2:(oh-ih)/2,setsar=1[p{i}]"
        for i in range(3)
    ]
    ff(
        *inputs,
        "-filter_complex_threads",
        "1",
        "-filter_complex",
        ";".join(panels + ["[p0][p1][p2]hstack=inputs=3[v]"]),
        "-map",
        "[v]",
        "-map",
        "3:a:0",
        "-af",
        "asetpts=PTS-STARTPTS",
        "-t",
        str(float(count / rate)),
        "-map_metadata",
        "-1",
        "-map_chapters",
        "-1",
        "-c:v",
        "libx264",
        "-crf",
        "15",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        target,
    )
    if timeline(target) != (rate, count):
        raise ValueError("Encoded review changed the frame timeline")


def build(manifest, target):
    manifest = Path(manifest).resolve(strict=True)
    spec = json.loads(manifest.read_text(encoding="utf-8-sig"))
    rows = spec["cases"]
    if not rows or not isinstance(rows, list):
        raise ValueError("Supply at least one case")
    target = Path(target).resolve()
    if target.exists():
        raise FileExistsError("Choose a new review output directory")
    target.parent.mkdir(parents=True, exist_ok=True)
    # Balance the two placements across cases without disclosing either mapping.
    assignments = [i % 2 for i in range(len(rows))]
    if secrets.randbelow(2):
        assignments = [1 - i for i in assignments]
    secrets.SystemRandom().shuffle(assignments)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        result = Path(tmp) / "result"
        share = result / "review"
        share.mkdir(parents=True)
        cards, key = [], {}
        with (share / "ratings.csv").open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(
                [
                    "case",
                    "source_frame",
                    "panel",
                    "closed_or_open",
                    "teeth_or_artifact",
                    "preference",
                ]
            )
            for i, (row, flip) in enumerate(zip(rows, assignments), 1):
                paths = [
                    (manifest.parent / row[k]).resolve(strict=True)
                    for k in ("reference", "first", "second", "audio")
                ]
                if not all(p.is_file() for p in paths):
                    raise ValueError(
                        "Each case requires three local clips and one local audio master"
                    )
                rate, count = timeline(paths[0])
                if any(timeline(p) != (rate, count) for p in paths[1:3]):
                    raise ValueError(
                        f"Case {i} requires identical source and candidate rates and frame counts"
                    )
                audio = json.loads(
                    subprocess.check_output(
                        [
                            "ffprobe",
                            "-v",
                            "error",
                            "-protocol_whitelist",
                            "file",
                            "-select_streams",
                            "a:0",
                            "-show_entries",
                            "stream=duration",
                            "-of",
                            "json",
                            str(paths[3]),
                        ]
                    )
                )
                if abs(
                    Fraction(audio["streams"][0]["duration"]) - count / rate
                ) > Fraction(1, 1000):
                    raise ValueError(
                        f"Case {i} audio duration differs from picture by more than 1 ms"
                    )
                start = row["source_frame"]
                if type(start) is not int or start < 0:
                    raise ValueError("Use a nonnegative source frame offset")
                if flip:
                    paths[1], paths[2] = paths[2], paths[1]
                key[str(i)] = {
                    "A": "second" if flip else "first",
                    "B": "first" if flip else "second",
                }
                name = f"case-{i}.mp4"
                compose(paths[:3], paths[3], rate, count, share / name)
                for panel in ("A", "B"):
                    writer.writerow([i, "", panel, "", "", ""])
                cards.append(f"""<article data-rate="{float(rate)}" data-start="{start}" data-count="{count}">
<h2>Case {i}</h2><p>Source frame {start} &ndash; {start + count - 1}, {rate} fps
&middot; begins at {float(start / rate):.3f} s in the original.</p>
<div class="labels"><span>Filmed reference</span><span>Generated A</span><span>Generated B</span></div>
<video aria-label="Case {i} synchronized comparison" controls playsinline preload="metadata" src="{name}"></video>
<div class="controls"><button type="button" data-step="-1">Previous frame</button>
<output>Frame 0</output><button type="button" data-step="1">Next frame</button></div></article>""")
        css = """body{max-width:72rem;margin:auto;padding:1.5rem;font:1rem/1.5 system-ui,sans-serif;
color:#202725;background:#faf9f5}h1,h2{line-height:1.15}article{margin:2.5rem 0}
video{display:block;width:100%;background:#151a17}.labels,.controls{display:flex;align-items:center;
text-align:center;gap:.5rem}.labels span{flex:1;background:#e3eae2;padding:.35rem}
.controls{justify-content:center;margin-top:.5rem;flex-wrap:wrap}button{padding:.5rem .9rem;font:inherit}
output{font-variant-numeric:tabular-nums}footer{border-top:1px solid #a9b2a9;padding-top:1rem}"""
        script = """for(const card of document.querySelectorAll('article')){
const v=card.querySelector('video'),out=card.querySelector('output'),rate=+card.dataset.rate,
last=+card.dataset.count-1,start=+card.dataset.start;
const frame=()=>Math.min(last,Math.floor(v.currentTime*rate+0.0001));
const show=()=>{out.textContent='Frame '+frame()+' / source '+(start+frame());};
for(const event of ['loadedmetadata','timeupdate','seeked'])v.addEventListener(event,show);
for(const b of card.querySelectorAll('button'))b.onclick=()=>{v.pause();
v.currentTime=(Math.max(0,Math.min(last,frame()+Number(b.dataset.step)))+0.25)/rate;};
}"""
        page = (
            '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" '
            'content="width=device-width,initial-scale=1"><title>Private motion review</title>'
            f"<style>{css}</style><main><h1>Private motion review</h1><p>Play each case with its recorded "
            "audio, then step through the lip closures and reopenings. Record the source frame, panel and "
            "reason for each preference in ratings.csv. Each row uses its own blinded order.</p>"
            + "".join(cards)
            + "<footer>"
            + html.escape(spec["credit"])
            + "</footer></main>"
            + f"<script>{script}</script></html>"
        )
        (share / "index.html").write_text(page, encoding="utf-8")
        (result / "operator-key.json").write_text(
            json.dumps(key, indent=2), encoding="utf-8"
        )
        with zipfile.ZipFile(result / "review.zip", "x") as archive:
            for path in sorted(share.iterdir()):
                archive.write(path, path.name)
        result.rename(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.manifest, args.output)
