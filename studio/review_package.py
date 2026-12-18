"""Download the current cut and its review materials as a private ZIP."""

from functools import partial
import hashlib
import re
import tempfile
import zipfile

from fastapi import HTTPException
from fastapi.responses import StreamingResponse

from . import jobs
from .subtitles import srt


class ReviewDownload(StreamingResponse):
    def __init__(self, archive, digest):
        self.archive = archive
        size = archive.tell()
        archive.seek(0)
        super().__init__(
            iter(partial(archive.read, 256 * 1024), b""),
            media_type="application/zip",
            headers={
                "Content-Length": str(size),
                "Content-Disposition": f'attachment; filename="review-{digest[:12]}.zip"',
            },
        )

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.archive.close()


def review_note(job, digest):
    approved = (job.get("release") or {}).get("sha256") == digest
    review = (
        "Approved for private handoff."
        if approved
        else "Awaiting handoff approval. Play the cut and check the captions."
    )
    picture = {
        "portrait": "SoulX FlashHead Lite animated the supplied portrait.",
        "donor": "MuseTalk 1.5 generated lip motion over the supplied continuous footage.",
    }.get(job.get("visual_type"), "Picture source details were not recorded.")
    if job.get("stock_take") and job.get("narration"):
        take = job["stock_take"]
        attribution = {
            "cosette": "Expresso ex04-ex02 (CC BY-NC 4.0). Noncommercial only.",
            "fantine": "VCTK p244 (CC BY 4.0).",
            "alba": "Alba MacKenna. Check applicable voice terms.",
        }
        voice = (
            f"Pocket TTS stock narration, {take['speaker']} ({take['style']}). "
            f"{attribution[take['speaker']]} See https://huggingface.co/kyutai/tts-voices"
        )
    elif job.get("narration"):
        voice = "The narration came from an uploaded WAV."
    elif job.get("profile_id"):
        voice = (
            "Kokoro and OpenVoice V2 synthesized the narration using an enrolled voice."
        )
    else:
        voice = "Narration source details were not recorded."
    return (
        "Private preview review\n\n"
        f"{review}\nThis status applies to preview.mp4 with SHA-256\n{digest}\n\n"
        f"{picture}\n{voice}\n\n"
        "Creator and source credits are not recorded here. Confirm the speaker and visual "
        "credits, licenses, and required attribution with the creator before reuse.\n"
    )


def download(key, digest):
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise HTTPException(422, "Supply the preview's lowercase SHA-256 digest.")
    folder = jobs.directory(key)
    with jobs.locked(folder):
        job = jobs.read(folder)
        if job["status"] != "ready" or job.get("preview_sha256") != digest:
            raise HTTPException(409, "Render and select the current preview revision.")
        try:
            movie = (folder / "cache" / (digest + ".mp4")).open("rb")
        except FileNotFoundError:
            raise HTTPException(409, "The preview snapshot is missing.") from None
    # Hold the immutable snapshot's descriptor after releasing the job lock so
    # edits and simultaneous downloads can proceed while this copy is written.
    with movie:
        archive = tempfile.TemporaryFile(dir=folder)
        try:
            copied = hashlib.sha256()
            with zipfile.ZipFile(archive, "w") as package:
                with package.open("preview.mp4", "w") as member:
                    for block in iter(partial(movie.read, 1024 * 1024), b""):
                        copied.update(block)
                        member.write(block)
                if copied.hexdigest() != digest:
                    raise HTTPException(
                        409, "The preview snapshot failed its digest check."
                    )
                package.writestr("captions.srt", srt(job["captions"]).encode("utf-8"))
                package.writestr("REVIEW.txt", review_note(job, digest).encode("utf-8"))
            return ReviewDownload(archive, digest)
        except BaseException:
            archive.close()
            raise
