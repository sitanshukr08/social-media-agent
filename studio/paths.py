"""Resolve the private, durable production directory."""
import os
from pathlib import Path


def home():
    path = Path(os.environ.get("STUDIO_HOME", Path.home() / ".local/share/social-media-agent"))
    if not path.is_absolute():
        raise ValueError("STUDIO_HOME must be absolute.")
    return path
