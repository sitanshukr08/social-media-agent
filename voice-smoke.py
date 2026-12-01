"""Check the installed voice endpoints on a local running Studio using a synthetic input."""
import argparse
import io
import json
import subprocess
import tempfile
import wave
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--url", default="http://127.0.0.1:8767")
    p.add_argument("--output", required=True, type=Path, help="New output WAV path")
    p.add_argument("--reference", type=Path, help="A permitted synthetic fixture WAV in place of eSpeak NG")
    args = p.parse_args()
    if urlsplit(args.url).hostname not in {"127.0.0.1", "localhost"}:
        p.error("Use a loopback Studio URL.")
    if args.output.exists():
        p.error("Choose an unused output path.")
    base = args.url.rstrip("/")
    if args.reference:
        payload = args.reference.read_bytes()
    else:
        with tempfile.TemporaryDirectory() as temp:
            reference = Path(temp) / "reference.wav"
            subprocess.run(["espeak-ng", "-s", "145", "-w", str(reference),
                            "Our little recording room opens every morning beside the garden."], check=True)
            payload = reference.read_bytes()

    def post(path, data, ctype, **extra):
        request = Request(base + path, data=data, headers={"Content-Type": ctype, **extra})
        with urlopen(request, timeout=180) as response:
            assert response.status == 201
            return json.load(response)

    def rejected(code, path, data, ctype, **headers):
        try:
            post(path, data, ctype, **headers)
        except HTTPError as exc:
            assert exc.code == code, (path, exc.code, code)
        else:
            raise AssertionError(f"{path} accepted invalid input")

    rejected(403, "/profiles", payload, "audio/wav")
    rejected(422, "/profiles", b"invalid", "audio/wav", **{"X-Voice-Consent": "yes"})
    rejected(404, "/synthesize", b'{"profile_id":"missing","text":"Hello"}', "application/json")
    rejected(422, "/synthesize", b'{"text":"  "}', "application/json")
    profile = post("/profiles", payload, "audio/wav", **{"X-Voice-Consent": "yes"})
    message = "Three blue lights are visible through the window."
    speech = post("/synthesize", json.dumps({**profile, "text": message}).encode(), "application/json")
    with urlopen(base + speech["url"], timeout=30) as response:
        assert response.status == 200 and response.headers.get_content_type() == "audio/wav"
        wav = response.read()
    with wave.open(io.BytesIO(wav)) as f:
        assert (f.getnchannels(), f.getframerate(), f.getsampwidth()) == (1, 22050, 2)
        assert abs(f.getnframes() / f.getframerate() - speech["duration"]) < .001
        assert any(f.readframes(f.getnframes()))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("xb") as f:
        f.write(wav)
    print(json.dumps({"fixture": args.reference.name if args.reference else "eSpeak NG synthetic voice", "text": message,
                      "duration": speech["duration"], "output": str(args.output.resolve())}, indent=2))


if __name__ == "__main__":
    main()
