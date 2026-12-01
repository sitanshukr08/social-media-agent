#!/usr/bin/env bash
# Python 3.10, Linux/WSL2, NVIDIA GPU and ffmpeg/ffprobe required.
set -euo pipefail
umask 077
root="$(cd -- "$(dirname -- "$0")" && pwd)"
export STUDIO_AVATAR_HOME="${STUDIO_AVATAR_HOME:-${STUDIO_HOME:-$HOME/.local/share/social-media-agent}/avatar}"
case "$STUDIO_AVATAR_HOME" in /*) ;; *) echo 'Set an absolute STUDIO_AVATAR_HOME' >&2; exit 2;; esac
pybin="${PYTHON:-python3.10}"
"$pybin" -c 'import sys; assert sys.version_info[:2] == (3,10), "Use Python 3.10"'
for program in git ffmpeg ffprobe; do command -v "$program" >/dev/null; done
muse="$STUDIO_AVATAR_HOME/musetalk/venv"
soul="$STUDIO_AVATAR_HOME/soulx/venv"
mkdir -p "$STUDIO_AVATAR_HOME"/{soulx,musetalk}
"$pybin" -m venv "$muse"
"$pybin" -m venv "$soul"
"$muse/bin/python" -m pip install 'pip==25.3'
"$muse/bin/python" -m pip install --extra-index-url https://download.pytorch.org/whl/cu121 'torch==2.5.1+cu121' 'torchvision==0.20.1+cu121'
"$muse/bin/python" -m pip install -r "$root/avatar-requirements.txt"
# The portrait worker uses a different Transformers/Diffusers pair over the common GPU libraries.
"$soul/bin/python" -m pip install --no-deps 'diffusers==0.35.2' 'transformers==4.57.3' 'tokenizers==0.22.1' 'huggingface-hub==0.36.0' 'accelerate==1.8.1'
"$soul/bin/python" -c 'from pathlib import Path; import sys,sysconfig; (Path(sysconfig.get_path("purelib"))/"studio-common.pth").write_text(str(Path(sys.argv[1])/"lib/python3.10/site-packages")+"\n")' "$muse"
"$muse/bin/python" "$root/avatar_install.py"
echo 'Avatar workers installed.'
