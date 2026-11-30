"""Optional bridge to the companion publishing package, bound to the reviewed Reel."""

import importlib.util
import os
from pathlib import Path
from fastapi import HTTPException
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from . import jobs

PROVIDERS = ("youtube", "instagram")
EXPOSE = (
    "job_id",
    "provider",
    "account_id",
    "preview_id",
    "title",
    "caption",
    "visibility",
    "size",
    "sha256",
    "status",
    "remote_id",
    "container_id",
)


def publisher():
    if importlib.util.find_spec("publishing") is None:
        raise HTTPException(
            503, "Install the companion publishing package to configure destinations."
        )
    from publishing import Publisher

    return Publisher(
        Path(
            os.environ.get(
                "STUDIO_PUBLISHING_HOME", Path.home() / ".social-media-agent/publishing"
            )
        )
    )


def connected(p):
    found = []
    for name in PROVIDERS:
        try:
            p.accounts.account(name)
            found.append(name)
        except Exception:
            # A missing credential store or a disconnected account is an available setup action.
            continue
    return found


def action(key, provider, op, data):
    if provider not in PROVIDERS:
        raise HTTPException(404, "Unknown destination.")
    folder = jobs.directory(key)
    with jobs.locked(folder):
        p = publisher()
        job = jobs.read(folder)
        digest = job.get("release", {}).get("sha256")
        if op != "status" and (
            not digest
            or job["status"] != "ready"
            or digest != jobs.sha(folder / "preview.mp4")
        ):
            raise HTTPException(409, "Review and approve the current cut first.")
        try:
            if op == "preview":
                result = p.preview(
                    key,
                    provider,
                    folder / "preview.mp4",
                    title=data.get("title"),
                    caption=data.get("caption", ""),
                    visibility=data.get("visibility"),
                )
                if result["sha256"] != digest:
                    raise HTTPException(409, "Snapshot differs from the approved cut.")
            else:
                result = p.status(key, provider)
                if op != "status":
                    if (
                        data.get("preview_id") != result["preview_id"]
                        or digest != result["sha256"]
                    ):
                        raise HTTPException(
                            409, "The destination preview changed. Review it again."
                        )
                    if op == "approve":
                        result = p.approve(key, provider, result["preview_id"])
                    elif op == "publish":
                        if result["status"] == "preview":
                            raise HTTPException(
                                409, "Approve this destination preview first."
                            )
                        # Check again inside the publisher's ledger lock before any upload.
                        advance = p.providers.advance

                        def advance_reviewed(record, *args):
                            if (
                                record["preview_id"] != data["preview_id"]
                                or record["sha256"] != digest
                            ):
                                raise ValueError("Submission revision changed.")
                            return advance(record, *args)

                        p.providers.advance = advance_reviewed
                        result = p.publish(key, provider)
                    elif op == "video":
                        return FileResponse(result["path"], media_type="video/mp4")
        except HTTPException:
            raise
        except KeyError:
            raise HTTPException(
                404, "No destination preview exists for this job."
            ) from None
        except (PermissionError, ValueError) as exc:
            raise HTTPException(409, str(exc)) from None
        except Exception:
            # Provider failures may contain credentials or bearer upload URLs.
            raise HTTPException(
                503,
                "Destination unavailable. Check account setup and saved job status.",
            ) from None
        return {k: result.get(k) for k in EXPOSE}


def routes(app, payload):
    from fastapi import Request

    @app.get("/destinations")
    def discovery():
        if importlib.util.find_spec("publishing") is None:
            return {"available": False, "providers": []}
        return {"available": True, "providers": connected(publisher())}

    @app.get("/jobs/{key}/destinations/{provider}/status")
    def status(key: str, provider: str):
        return action(key, provider, "status", {})

    @app.get("/jobs/{key}/destinations/{provider}/video")
    def video(key: str, provider: str, preview_id: str):
        return action(key, provider, "video", {"preview_id": preview_id})

    @app.post("/jobs/{key}/destinations/{provider}/{op}")
    async def perform(key: str, provider: str, op: str, req: Request):
        if op not in ("preview", "approve", "publish"):
            raise HTTPException(404, "Unknown destination action.")
        return await run_in_threadpool(action, key, provider, op, await payload(req))
