"""Local creator pilot. Requires Python 3.9+, ffmpeg and ffprobe."""
import argparse
import csv
import http.client
import hashlib
import json
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile


VARIANTS = ("conversational", "animated", "pauses")


def file(root, name):
    path = root / name
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"Missing or linked pilot file: {name}")
    return path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ff(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-n", *map(str, args)], check=True)


def probe(path):
    return json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)
    ]))["streams"]


def duration(path, kind):
    stream = next((s for s in probe(path) if s["codec_type"] == kind), None)
    if not stream:
        raise ValueError(f"Missing {kind} in {path.name}")
    return float(stream["duration"])


def synthesize(staged, out, variants, port):
    def request(method, route, data=None, headers=None):
        client = http.client.HTTPConnection("127.0.0.1", port, timeout=300)
        try:
            client.request(method, route, data, headers or {})
            response = client.getresponse()
            if response.status not in (200, 201):
                raise ValueError(f"Voice service {method} {route} returned {response.status}")
            return response.read()
        finally:
            client.close()

    line = file(staged, "line.txt").read_text(encoding="utf-8-sig").strip()
    for variant in variants:
        profile = json.loads(request("POST", "/profiles", file(staged, variant + ".wav").read_bytes(),
                                     {"Content-Type": "audio/wav", "X-Voice-Consent": "yes"}))
        body = json.dumps({"profile_id": profile["profile_id"], "text": line})
        result = json.loads(request("POST", "/synthesize", body, {"Content-Type": "application/json"}))
        identifier = result["audio_id"]
        if not isinstance(identifier, str) or not identifier.isalnum():
            raise ValueError("Unexpected service audio identifier")
        path = out / (variant + ".wav")
        path.write_bytes(request("GET", "/audio/" + identifier))
        duration(path, "audio")


def run(action, root, stage, port=8767):
    root = Path(root).absolute()
    if root != root.resolve() or any((p / ".git").exists() for p in (root, *root.parents)):
        raise ValueError("Choose a private directory outside all Git checkouts and symlinks")
    if action == "init":
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        for folder in ("enrollment", "donor", "evaluation", "sealed", "renders", "operator"):
            path = root / folder
            if path.resolve() != path:
                raise ValueError("Linked intake directory")
            path.mkdir(mode=0o700, exist_ok=True)
        marker = root / "pilot.json"
        if not marker.exists():
            with marker.open("x") as f:
                json.dump({"version": 1, "local_use_approved": False, "kind": "creator"}, f, indent=2)
        return
    meta = json.loads(file(root, "pilot.json").read_text())
    if meta.get("local_use_approved") is not True or meta.get("kind") not in ("creator", "fixture"):
        raise ValueError("Record actual approval and creator/fixture kind in pilot.json")
    for sub in ("operator", "renders", f"renders/{stage}"):
        if (root / sub).resolve() != root / sub:
            raise ValueError("Linked output directory")
    enroll = [file(root, f"enrollment/{v}.wav") for v in VARIANTS]
    donor = file(root, "donor/portrait.png")
    motion = file(root, "donor/motion.mp4")
    locked = file(root, "sealed/line.txt")
    state = {str(p.relative_to(root)): digest(p) for p in [*enroll, donor, motion, locked, file(root, "sealed/filmed.mp4")]}
    if digest(file(root, "evaluation/filmed.mp4")) == state["sealed/filmed.mp4"]:
        raise ValueError("Record a separate sealed performance")
    if action == "lock":
        settings = file(root, "operator/settings.json")
        config = json.loads(settings.read_text())
        if not isinstance(config, dict) or config.get("selected_variant") not in VARIANTS or not config.get("renderer"):
            raise ValueError("Record selected_variant and renderer before unlocking the sealed line")
        with (root / "operator/lock.json").open("x") as out:
            json.dump({**state, "settings": digest(settings)}, out, indent=2)
        return
    if stage == "sealed":
        expected = json.loads(file(root, "operator/lock.json").read_text())
        if expected != {**state, "settings": digest(file(root, "operator/settings.json"))}:
            raise ValueError("Inputs or settings changed after lock")
    film = file(root, ("sealed" if stage == "sealed" else "evaluation") + "/filmed.mp4")
    target = root / (action + "-" + stage)
    if action == "generate":
        target = root / "renders" / stage
    if target.exists():
        raise ValueError(f"Existing output: {target.name}. Archive it before a new trial.")
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        out = Path(tmp) / "result"
        out.mkdir()
        if action == "prepare":
            lengths = [duration(p, "audio") for p in enroll]
            if not all(20 <= length <= 25.05 for length in lengths):
                raise ValueError("Enrollment must be two distinct lengths within 3–30 seconds")
            if len({digest(p) for p in enroll}) != 3 or digest(motion) in {digest(film), digest(file(root, "sealed/filmed.mp4")), digest(file(root, "evaluation/filmed.mp4"))}:
                raise ValueError("Use independent enrollment and motion recordings")
            if abs(duration(motion, "video") - 20) > 1 or not 9.95 <= duration(film, "video") <= 15.05:
                raise ValueError("Supply 20-second motion and 10-15-second evaluation clips")
            ff("-i", motion, "-map", "0:v:0", "-an", "-map_metadata", "-1", "-c:v", "copy", out / "motion.mp4")
            for src in [*enroll, donor]:
                shutil.copyfile(src, out / src.name)
            script = locked if stage == "sealed" else file(root, "evaluation/line.txt")
            shutil.copyfile(script, out / "line.txt")
            ff("-i", film, "-map", "0:a:0", "-vn", "-c:a", "pcm_s16le", out / "real.wav")
        elif action == "generate":
            staged = root / f"prepare-{stage}"
            script = locked if stage == "sealed" else file(root, "evaluation/line.txt")
            for original in [*enroll, script]:
                if digest(original) != digest(file(staged, original.name)):
                    raise ValueError("Staged voice input changed; prepare a fresh trial")
            synthesize(staged, out, VARIANTS, port)
        elif action == "listen":
            choices = [("recorded", file(root, f"prepare-{stage}/real.wav"))]
            choices.extend((v, file(root, f"renders/{stage}/{v}.wav")) for v in VARIANTS)
            baseline = root / f"renders/{stage}/baseline.wav"
            if baseline.exists():
                choices.append(("prior-baseline", file(root, f"renders/{stage}/baseline.wav")))
            secrets.SystemRandom().shuffle(choices)
            key = {}
            for label, (name, source) in zip("ABCDE", choices):
                ff("-i", source, "-map", "0:a:0", "-map_metadata", "-1", "-ac", "1", "-ar", "24000",
                   "-af", "loudnorm=I=-20:TP=-2:LRA=11", out / f"{label}.wav")
                key[label] = name
            rating(out, list(key))
            players = "".join(f"<p>Sample {label} <audio controls src='{label}.wav'></audio></p>" for label in key)
            (out / "index.html").write_text("<!doctype html><meta charset=utf-8><title>Blind listening</title><h1>Blind listening</h1>" + players + "<p>Record judgments in ratings.csv before opening the operator key.</p>")
            with (root / "operator" / f"listen-{stage}-key.json").open("x") as f:
                json.dump(key, f)
        elif action in ("compare", "methods"):
            sources = []
            if action == "compare":
                sources = [film, file(root, f"renders/{stage}/real-avatar.mp4"), file(root, f"renders/{stage}/clone-avatar.mp4")]
            if action == "methods":
                sources = [film, file(root, f"renders/{stage}/chronological.mp4"), file(root, f"renders/{stage}/hybrid.mp4")]
            length = duration(film, "video")
            if any(abs(duration(p, "video") - length) > 1/24 + 0.001 for p in sources[1:]):
                raise ValueError("Match the three video timelines to within one 24 fps frame")
            filters = [f"[{i}:v]setpts=PTS-STARTPTS,fps=24,scale=360:480:force_original_aspect_ratio=decrease,pad=360:480:(ow-iw)/2:(oh-ih)/2,setsar=1[v{i}]" for i in range(3)]
            filters.append("[v0][v1][v2]hstack=inputs=3[v]")
            for i, label in ([(0, "recorded-audio")] if action == "methods" else [(0, "recorded-audio"), (2, "clone-audio")]):
                duration(sources[i], "audio")
                ff("-i", sources[0], "-i", sources[1], "-i", sources[2], "-filter_complex", ";".join(filters),
                   "-map", "[v]", "-map", f"{i}:a:0", "-t", str(length), "-c:v", "libx264", "-pix_fmt", "yuv420p",
                   "-c:a", "aac", "-movflags", "+faststart", out / f"{label}.mp4")
            rating(out, ["film", "chronological", "hybrid"] if action == "methods" else ["film", "real-avatar", "clone-avatar"])
        out.rename(target)


def rating(out, labels):
    with (out / "ratings.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["candidate", "likeness_1_5", "naturalness_1_5", "sync_1_5", "timestamp_s", "defect", "reviewer", "decision"])
        w.writerows([[label] + [""]*7 for label in labels])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["init", "prepare", "generate", "listen", "compare", "methods", "lock"])
    parser.add_argument("private_directory")
    parser.add_argument("--stage", choices=["dev", "sealed"], default="dev")
    parser.add_argument("--port", type=int, default=8767, help="Local voice service port")
    args = parser.parse_args()
    try:
        run(args.action, args.private_directory, args.stage, args.port)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Pilot: {error}\n")
