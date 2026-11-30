#!/usr/bin/env bash
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")"
export STUDIO_HOME="${STUDIO_HOME:-$HOME/.local/share/social-media-agent}"
case "$STUDIO_HOME" in /*) ;; *) echo "STUDIO_HOME must be an absolute path" >&2; exit 2;; esac
for cmd in ffmpeg ffprobe; do command -v "$cmd" >/dev/null || { echo "Missing $cmd" >&2; exit 2; }; done
runtime="$STUDIO_HOME/venv/bin/python"
[[ -x "$runtime" ]] || { echo "Run bash install-voice.sh before starting the studio." >&2; exit 2; }
exec "$runtime" -B -m studio.server
