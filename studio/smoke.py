"""Run the actual local job API and verify that caption edits reuse the avatar."""

import argparse
import hashlib
import json
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("visual", type=Path)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--narration", type=Path)
    source.add_argument("--profile", help="Existing authorized enrollment ID")
    p.add_argument("--script", required=True)
    p.add_argument("--url", default="http://127.0.0.1:8767")
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    origin = urlsplit(args.url)
    if origin.scheme != "http" or origin.hostname not in {"localhost", "127.0.0.1"}:
        p.error("Use a loopback studio URL.")
    args.out.mkdir(parents=True, exist_ok=False)

    def http(method, path, data=None, kind="application/json"):
        if data is not None and kind == "application/json":
            data = json.dumps(data).encode()
        with urlopen(
            Request(
                args.url + path,
                data=data,
                headers={"Content-Type": kind},
                method=method,
            ),
            timeout=300,
        ) as res:
            return res.read()

    def record(name, value):
        (args.out / name).write_text(json.dumps(value, indent=2), encoding="utf-8")

    job = json.loads(http("POST", "/jobs", {"brief": args.script}))
    path = "/jobs/" + job["id"]
    record("job-id.json", {"id": job["id"]})
    http("PUT", path + "/script", {"script": args.script})
    http("POST", path + "/approve", {})
    types = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".mp4": "video/mp4",
    }
    http(
        "PUT",
        path + "/visual",
        args.visual.read_bytes(),
        types[args.visual.suffix.lower()],
    )
    if args.narration:
        http("PUT", path + "/narration", args.narration.read_bytes(), "audio/wav")

    def render(payload):
        start = time.monotonic()
        http("POST", path + "/render", payload)
        while time.monotonic() - start < 1800:
            try:
                state = json.loads(http("GET", path))
            except HTTPError as exc:
                if exc.code < 500:
                    raise
                time.sleep(2)
                continue
            except (ConnectionError, URLError):
                time.sleep(2)
                continue
            if state["status"] == "ready":
                return state, time.monotonic() - start
            if state["status"] == "failed":
                raise RuntimeError(state["error"])
            time.sleep(2)
        raise TimeoutError("Render is still running. Resume the job by ID.")

    baseline, render_time = render({"profile_id": args.profile} if args.profile else {})
    (args.out / "first.mp4").write_bytes(http("GET", path + "/preview"))
    if (
        hashlib.sha256((args.out / "first.mp4").read_bytes()).hexdigest()
        != baseline["preview_sha256"]
    ):
        raise RuntimeError("Downloaded preview differs from job receipt.")
    # Same text, revised caption timing; preserve all underlying speech and motion.
    cues = baseline["captions"]
    if not cues:
        raise RuntimeError("Expected draft captions.")
    cues[0]["start"] = round((cues[0]["start"] + cues[0]["end"]) / 2, 3)
    http("PUT", path + "/captions", {"captions": cues})
    revised, reexport_time = render({})
    if (
        revised["checkpoints"] != baseline["checkpoints"]
        or revised["preview_sha256"] == baseline["preview_sha256"]
    ):
        raise RuntimeError(
            "Caption-only export did not preserve the generation checkpoints."
        )
    movie = http("GET", path + "/preview")
    if hashlib.sha256(movie).hexdigest() != revised["preview_sha256"]:
        raise RuntimeError("Revised video failed digest verification.")
    (args.out / "preview.mp4").write_bytes(movie)
    record(
        "checks.json",
        {
            "id": job["id"],
            "baseline": baseline["preview_sha256"],
            "revised": revised["preview_sha256"],
            "checkpoints": revised["checkpoints"],
            "render_seconds": render_time,
            "reexport_seconds": reexport_time,
        },
    )
    print(args.url + "/?job=" + job["id"], flush=True)


if __name__ == "__main__":
    main()
