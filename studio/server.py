"""Local-only production API. Launch with python -m studio.server."""

import json
import os
from pathlib import Path
import shutil
import tempfile
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import audition, destinations, jobs, planner, voice


os.umask(0o077)
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
voice.routes(app)


@app.middleware("http")
async def local(req, next_handler):
    origin = req.headers.get("origin")
    if origin and origin != "http://" + req.headers.get("host", ""):
        return JSONResponse(
            {"detail": "Cross-origin request rejected."}, status_code=403
        )
    result = await next_handler(req)
    result.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
        }
    )
    return result


@app.exception_handler(ValueError)
async def invalid(req, exc):
    return JSONResponse({"detail": str(exc)}, status_code=422)


@app.exception_handler(FileNotFoundError)
async def missing(req, exc):
    return JSONResponse({"detail": str(exc)}, status_code=404)


@app.exception_handler(BlockingIOError)
async def busy(req, exc):
    return JSONResponse({"detail": str(exc)}, status_code=409)


async def payload(req):
    if req.headers.get("content-type", "").split(";")[0] != "application/json":
        raise HTTPException(415, "Send a JSON object.")
    buf = bytearray()
    async for chunk in req.stream():
        if len(buf) + len(chunk) > 32768:
            raise HTTPException(413, "JSON is too large.")
        buf.extend(chunk)
    try:
        value = json.loads(buf)
    except (ValueError, UnicodeError):
        raise ValueError("Invalid JSON.") from None
    if not isinstance(value, dict):
        raise ValueError("Send a JSON object.")
    return value


@app.get("/")
def index():
    return FileResponse(Path(__file__).with_name("index.html"))


@app.get("/health")
def health():
    from . import avatar

    return {
        "ready": voice.ready(),
        "model": "OpenVoice V2",
        "base": "Kokoro-82M",
        "bind": "loopback",
        "avatar": avatar.readiness(),
    }


@app.get("/jobs")
def list_jobs():
    return {"jobs": jobs.library()}


@app.post("/jobs/{key}/duplicate", status_code=201)
async def duplicate_job(key: str, req: Request):
    body = await payload(req) if req.headers.get("content-type") else {}
    return await run_in_threadpool(
        jobs.duplicate, jobs.directory(key), body.get("title")
    )


@app.post("/jobs/{key}/finish-variant", status_code=201)
async def finish_variant(key: str, req: Request):
    body = await payload(req)
    return await run_in_threadpool(
        jobs.finish_variant, jobs.directory(key), body.get("sha256"), body.get("title")
    )


@app.get("/jobs/{key}/reference")
def reference_preview(key: str, sha256: str):
    folder = jobs.directory(key)
    reference = jobs.read(folder).get("reference")
    path = folder / "reference.mp4"
    if (not reference or reference["sha256"] != sha256 or not path.is_file()
            or jobs.sha(path) != sha256):
        raise HTTPException(409, "Original comparison is unavailable.")
    return FileResponse(path, media_type="video/mp4")


@app.post("/plans")
async def plan(req: Request):
    body = await payload(req)
    source = planner.source_text(body.get("brief"))
    planner.attribution(body.get("url", ""))
    options = await run_in_threadpool(planner.generate, source)
    return {"options": options}


@app.post("/jobs", status_code=201)
async def create(req: Request):
    body = await payload(req)
    brief = body.get("brief")
    if not isinstance(brief, str):
        raise ValueError("Supply a text brief.")
    if "beats" in body:
        brief = planner.source_text(brief)
        beats = planner.validate(body["beats"], brief)
        plan = {"beats": beats, "url": planner.attribution(body.get("url", ""))}
        return jobs.create(brief, body.get("title"), plan=plan)
    return jobs.create(brief, body.get("title"))


@app.get("/jobs/{key}")
def status(key: str):
    return jobs.status(jobs.directory(key))


@app.put("/jobs/{key}/script")
async def edit_script(key: str, req: Request):
    script = (await payload(req)).get("script")
    if not isinstance(script, str) or not 1 <= len(script.strip()) <= 500:
        raise ValueError("Use 1–500 characters for the spoken script.")
    folder = jobs.directory(key)
    with jobs.locked(folder):
        job = jobs.read(folder)
        if script.strip() != job["script"]:
            job.pop("stock_take", None)
            job.update(
                script=script.strip(),
                approved=False,
                narration=None,
                has_narration=False,
                captions=[],
                auto_captions=True,
            )
            jobs.invalidate(folder, job)
            jobs.save(folder, job)
        return job


@app.post("/jobs/{key}/approve")
def approve(key: str):
    folder = jobs.directory(key)
    with jobs.locked(folder):
        job = jobs.read(folder)
        if not job["approved"]:
            job.update(approved=True, status="approved")
            jobs.save(folder, job)
        return job


async def upload(key, req, visual):
    folder = jobs.directory(key)
    types = (
        {"image/png": ".png", "image/jpeg": ".jpg", "video/mp4": ".mp4"}
        if visual
        else {"audio/wav": ".wav", "audio/x-wav": ".wav"}
    )
    ext = types.get(req.headers.get("content-type", "").split(";")[0])
    if not ext:
        raise HTTPException(415, "Unsupported media type.")
    limit = 128 * 1024 * 1024 if ext == ".mp4" else 24 * 1024 * 1024
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        temp = Path(tmp) / ("upload" + ext)
        size = 0
        with temp.open("wb") as f:
            async for chunk in req.stream():
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, "Upload exceeds size limit.")
                f.write(chunk)
        if visual:
            await run_in_threadpool(jobs.inspect_visual, temp, ext == ".mp4")
        else:
            await run_in_threadpool(jobs.wav_info, temp)
        name = await run_in_threadpool(jobs.sha, temp) + ext
        with jobs.locked(folder):
            job = jobs.read(folder)
            field = "visual" if visual else "narration"
            if job[field] != name:
                temp.replace(folder / name)
                job[field] = name
                if visual:
                    job["visual_type"] = "donor" if ext == ".mp4" else "portrait"
                    job.pop("speech_eyes", None)
                    job.pop("eye_timeline", None)
                    job.pop("finish", None)
                    job.pop("pause_rest", None)
                    job.pop("mouth_finish", None)
                    job.pop("finish_report", None)
                else:
                    job.pop("stock_take", None)
                    job["has_narration"] = True
                jobs.invalidate(folder, job)
                jobs.save(folder, job)
            return job


@app.put("/jobs/{key}/visual")
async def visual(key: str, req: Request):
    return await upload(key, req, True)


@app.put("/jobs/{key}/narration")
async def narration(key: str, req: Request):
    return await upload(key, req, False)


@app.get("/jobs/{key}/narration")
def saved_narration(key: str):
    folder = jobs.directory(key)
    name = jobs.read(folder)["narration"]
    if not name:
        raise HTTPException(404, "No narration saved.")
    return FileResponse(folder / name, media_type="audio/wav")


@app.get("/stock-voices")
def stock_voices():
    from . import stock

    return {"voices": stock.SPEAKERS if stock.settings() else []}


@app.post("/jobs/{key}/stock-take", status_code=201)
async def stock_take(key: str, req: Request):
    from . import stock

    body = await payload(req)
    job = jobs.read(jobs.directory(key))
    if not job["approved"] or job["script"] != body.get("script"):
        raise HTTPException(
            409, "Approve the matching script before generating speech."
        )
    return await run_in_threadpool(
        stock.synthesize, job["script"], body.get("speaker"), body.get("style")
    )


@app.post("/jobs/{key}/audition")
async def choose_take(key: str, req: Request):
    body = await payload(req)
    source = voice.audio_path(body.get("audio_id"))
    folder = jobs.directory(key)
    jobs.wav_info(source)
    name = jobs.sha(source) + ".wav"
    with jobs.locked(folder):
        job = jobs.read(folder)
        if not job["approved"] or job["script"] != body.get("script"):
            raise HTTPException(409, "Approve the matching script before selecting a take.")
        digest = source.with_suffix(".sha256")
        if not digest.is_file() or digest.read_text() != voice.script_digest(job["script"]):
            raise HTTPException(409, "Generate a new take with the approved script.")
        timed = body.get("use_timing", False)
        if type(timed) is not bool:
            raise ValueError("use_timing must be true or false.")
        if timed:
            cue_path = source.with_suffix(".cues.json")
            if not cue_path.is_file():
                raise ValueError("This take has no generated timing.")
            cues = json.loads(cue_path.read_text())
            jobs.check_captions(cues)
        if job["narration"] == name and (not timed or job["captions"] == cues):
            return job
        if "previous" not in body or job["narration"] != body["previous"]:
            raise HTTPException(409, "Narration changed. Refresh before replacing it.")
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            staged = Path(temp) / name
            shutil.copyfile(source, staged)
            staged.replace(folder / name)
        job.update(narration=name, has_narration=True)
        stock_file = source.with_suffix(".stock.json")
        if stock_file.is_file():
            job["stock_take"] = json.loads(stock_file.read_text())
        else:
            job.pop("stock_take", None)
        if timed:
            job.update(captions=cues, auto_captions=False)
        jobs.invalidate(folder, job)
        jobs.save(folder, job)
        return job


@app.post("/audio/{audio_id}/check")
async def check_audio(audio_id: str, req: Request):
    path = voice.audio_path(audio_id)
    text = (await payload(req)).get("text")
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 500:
        raise ValueError("Supply the preview script.")
    return await run_in_threadpool(audition.check, path, text)


@app.delete("/jobs/{key}/narration")
def clear_narration(key: str):
    folder = jobs.directory(key)
    with jobs.locked(folder):
        job = jobs.read(folder)
        if job["narration"]:
            job.update(narration=None, has_narration=False)
            job.pop("stock_take", None)
            jobs.invalidate(folder, job)
            jobs.save(folder, job)
        return job


@app.put("/jobs/{key}/captions")
async def captions(key: str, req: Request):
    cues = (await payload(req)).get("captions")
    jobs.check_captions(cues)
    folder = jobs.directory(key)
    with jobs.locked(folder):
        job = jobs.read(folder)
        if job["auto_captions"] or cues != job["captions"]:
            job.update(captions=cues, auto_captions=False)
            jobs.invalidate(folder, job)
            jobs.save(folder, job)
        return job


@app.post("/jobs/{key}/render", status_code=202)
async def render(key: str, req: Request):
    body = await payload(req)
    if "mouth_finish" in body and not isinstance(body["mouth_finish"], str):
        raise ValueError("Select a mouth finish.")
    for option in ("speech_eyes", "finish", "pause_rest"):
        if option in body and type(body[option]) is not bool:
            raise ValueError(f"{option} must be true or false.")
    profile = body.get("profile_id")
    if profile is not None:
        try:
            profile = uuid.UUID(profile).hex
        except (AttributeError, TypeError, ValueError):
            raise ValueError("Invalid profile ID.") from None
    return await run_in_threadpool(
        jobs.start, jobs.directory(key), profile, body.get("speech_eyes"), body.get("finish"),
        body.get("pause_rest"), body.get("mouth_finish")
    )


@app.get("/jobs/{key}/preview")
def preview(key: str, sha256: str = None):
    folder = jobs.directory(key)
    current = jobs.status(folder)
    if sha256 and sha256 != current.get("preview_sha256"):
        raise HTTPException(409, "This preview revision is stale.")
    if current["status"] != "ready":
        raise HTTPException(409, "Render the current revision first.")
    return FileResponse(
        folder / "cache" / (current["preview_sha256"] + ".mp4"), media_type="video/mp4"
    )


@app.post("/jobs/{key}/approve-preview")
async def approve_preview(key: str, req: Request):
    digest = (await payload(req)).get("sha256")
    folder = jobs.directory(key)
    with jobs.locked(folder):
        job = jobs.read(folder)
        if (
            job["status"] != "ready"
            or digest != job.get("preview_sha256")
            or digest != await run_in_threadpool(jobs.sha, folder / "preview.mp4")
        ):
            raise HTTPException(
                409, "The cut changed. Review the current video before approving."
            )
        job["release"] = {"sha256": digest, "preview": "preview.mp4"}
        jobs.save(folder, job)
        return job


@app.post("/reels", status_code=202)
async def legacy_reel(req: Request):
    audio = voice.audio_path((await payload(req)).get("audio_id"))
    visual = Path(os.environ.get("STUDIO_DEFAULT_PORTRAIT", ""))
    if not visual.is_file():
        raise HTTPException(
            503, "Set STUDIO_DEFAULT_PORTRAIT to an authorized PNG or JPEG."
        )
    jobs.wav_info(audio)
    jobs.inspect_visual(visual, False)
    job = jobs.create("Voice study.")
    folder = jobs.directory(job["id"])
    image_name = jobs.sha(visual) + visual.suffix.lower()
    audio_name = jobs.sha(audio) + ".wav"
    shutil.copyfile(visual, folder / image_name)
    shutil.copyfile(audio, folder / audio_name)
    job.update(
        approved=True,
        visual=image_name,
        visual_type="portrait",
        narration=audio_name,
        has_narration=True,
        auto_captions=False,
    )
    jobs.save(folder, job)
    jobs.start(folder, None)
    return {"reel_id": job["id"], "status_url": "/reels/" + job["id"]}


@app.get("/reels/{key}")
def legacy_status(key: str):
    result = status(key)
    return {
        "status": result["status"],
        "url": f"/reels/{key}/video",
        "detail": result["error"],
    }


@app.get("/reels/{key}/video")
def legacy_video(key: str):
    return preview(key)


destinations.routes(app, payload)


@app.get("/jobs/{key}/review-package")
def review_package(key: str, sha256: str):
    from .review_package import download

    return download(key, sha256)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host="127.0.0.1",
        port=int(os.environ.get("STUDIO_PORT", "8767")),
        access_log=False,
    )
