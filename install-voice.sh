#!/usr/bin/env bash
set -euo pipefail
umask 077
root="$(cd -- "$(dirname -- "$0")" && pwd)"
export STUDIO_HOME="${STUDIO_HOME:-$HOME/.local/share/social-media-agent}"
case "$STUDIO_HOME" in /*) ;; *) echo 'STUDIO_HOME must be an absolute path' >&2; exit 2;; esac
python_bin="${PYTHON:-python3.10}"
"$python_bin" -c 'import sys; assert sys.version_info[:2] == (3,10), "Use Python 3.10"'
mkdir -p "$STUDIO_HOME"
export TMPDIR="$STUDIO_HOME/.install/tmp"
export PIP_CACHE_DIR="$STUDIO_HOME/.install/pip-cache"
mkdir -p "$TMPDIR" "$PIP_CACHE_DIR"
"$python_bin" -m venv --copies "$STUDIO_HOME/venv"
py="$STUDIO_HOME/venv/bin/python"
"$py" -m pip install --disable-pip-version-check "pip==25.3"
"$py" -m pip install --index-url https://download.pytorch.org/whl/cpu "torch==2.5.1+cpu"
"$py" -m pip install -r "$root/voice-requirements.txt"
"$py" "$root/voice_install.py"
echo "Installed voice runtime at $STUDIO_HOME/venv/bin/python"
