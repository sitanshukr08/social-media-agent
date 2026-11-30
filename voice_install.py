"""Install verified upstream voice assets in the private per-user data directory."""
import hashlib
import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

KOKORO = "https://huggingface.co/hexgrad/Kokoro-82M/resolve/f3ff3571791e39611d31c381e3a41a3af07b4987/"
CONVERTER = "https://huggingface.co/myshell-ai/OpenVoiceV2/resolve/f36e7edfe1684461a8343844af60babc2efbb727/converter/"
CODE = "https://raw.githubusercontent.com/myshell-ai/OpenVoice/74a1d147b17a8c3092dd5430504bd83ef6c7eb23/"
FILES = {
    "kokoro/config.json": (KOKORO + "config.json", "5abb01e2403b072bf03d04fde160443e209d7a0dad49a423be15196b9b43c17f"),
    "kokoro/kokoro-v1_0.pth": (KOKORO + "kokoro-v1_0.pth", "496dba118d1a58f5f3db2efc88dbdc216e0483fc89fe6e47ee1f2c53f18ad1e4"),
    "kokoro/af_heart.pt": (KOKORO + "voices/af_heart.pt", "0ab5709b8ffab19bfd849cd11d98f75b60af7733253ad0d67b12382a102cb4ff"),
    "converter/config.json": (CONVERTER + "config.json", "9dfff60350b8c63f2c664efd92a61b2516efb22671466960f0e5dfebd881fa47"),
    "converter/checkpoint.pth": (CONVERTER + "checkpoint.pth", "9652c27e92b6b2a91632590ac9962ef7ae2b712e5c5b7f4c34ec55ee2b37ab9e"),
}
for name, digest in {
    "openvoice/__init__.py": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "openvoice/attentions.py": "6a392057838e6051afc8beed43c2d1279d75de8c8b600552e7232ad930b356c3",
    "openvoice/commons.py": "046943d265635c3d9c99195562e703564a26300981a7db5b87d4cd3fd180ae0d",
    "openvoice/mel_processing.py": "b8fd9924f8fb4c5b31031e04464c4a8145104e4bdfc3c29ecb6c485fa3b5c049",
    "openvoice/models.py": "54f9e8284a0e9a89c75cb3163d2694cf34d90a5d05cfbcbf12ccd4f0b1ba2dc8",
    "openvoice/modules.py": "b2376049141934eb63bb4d905920c486a286bec65f0735b78ba52b2fb54564d0",
    "openvoice/transforms.py": "e6798989a0d75cbec45e7e24e3697e1c4886b3664c6a80a452645ef1d2a93f9c",
    "LICENSE": "bb3541f421e6273d3a3e3dd5bdba2bd3b79a3c2eadca65cde9c62c2467903ac0",
}.items():
    FILES["upstream/" + name] = (CODE + name, digest)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def install(base, name):
    url, expected = FILES[name]
    dst = base / name
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_file() and digest(dst) == expected:
        return
    with tempfile.NamedTemporaryFile(dir=dst.parent, delete=False) as temp:
        partial = Path(temp.name)
    try:
        subprocess.run(["curl", "--fail", "--location", "--silent", "--show-error", "--retry", "3",
                        "--connect-timeout", "30", "--max-time", "600", "--output", str(partial), url], check=True)
        if digest(partial) != expected:
            raise ValueError(f"SHA-256 mismatch for {name}")
        partial.replace(dst)
        print(f"Verified {name}", flush=True)
    finally:
        partial.unlink(missing_ok=True)


if __name__ == "__main__":
    os.umask(0o077)
    home = Path(os.environ.get("STUDIO_HOME", Path.home() / ".local/share/social-media-agent"))
    if not home.is_absolute():
        raise ValueError("STUDIO_HOME must be absolute")
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda name: install(home / "models/voice", name), FILES))
