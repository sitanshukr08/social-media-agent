"""Trusted local CLI. Connecting a provider never publishes a job."""
import argparse
import json
from pathlib import Path
import sys

from . import Publisher


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--state-dir", type=Path, default=Path.home() / ".social-media-agent" / "publishing")
    sub = p.add_subparsers(dest="action", required=True)
    for name in ("connect", "preview", "approve", "publish", "status"):
        cmd = sub.add_parser(name)
        cmd.add_argument("provider", choices=["youtube", "instagram"])
        if name != "connect":
            cmd.add_argument("job_id")
        if name == "preview":
            cmd.add_argument("media_path")
            cmd.add_argument("--title", required=True)
            cmd.add_argument("--caption", default="")
            cmd.add_argument("--visibility")
        if name == "approve":
            cmd.add_argument("preview_id")
    args = vars(p.parse_args())
    pub = Publisher(args.pop("state_dir"))
    action = args.pop("action")
    try:
        result = getattr(pub, action)(**args)
    except Exception as exc:
        # Third-party OAuth exceptions may include callbacks, tokens or app secrets.
        if action == "connect":
            print("Connection failed. Check the OS vault, OAuth configuration and account eligibility.", file=sys.stderr)
        else:
            from .wire import ProviderError
            safe = type(exc) in (ValueError, PermissionError, ProviderError)
            print(str(exc) if safe else "Operation failed. Check local state and resume the same job.", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
