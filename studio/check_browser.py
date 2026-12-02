"""Optional live browser smoke test. The server and its local model runtime must be running."""
import argparse
import hashlib
import zipfile
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit

from playwright.sync_api import expect, sync_playwright


def check_preview(page):
    expect(page.locator("#preview")).to_be_visible(timeout=900000)
    expect(page.locator("#mp4Link")).to_be_visible()
    page.wait_for_function("""() => {
        const movie = document.querySelector("#preview");
        return movie.readyState >= 2 && movie.videoHeight > movie.videoWidth
            && Math.abs(movie.duration - 15) < 0.1;
    }""", timeout=30000)
    page.locator("#preview").evaluate("""async movie => {
        movie.muted = true;
        await movie.play();
    }""")
    page.wait_for_function("document.querySelector('#preview').currentTime > 0.1")
    page.locator("#preview").evaluate("movie => movie.pause()")
    page.locator("#preview").evaluate("movie => { movie.currentTime = 1.5 / 30 }")
    expect(page.locator("#frameNumber")).to_have_text("Frame 2 of 450")
    page.get_by_role("button", name="Previous frame").click()
    expect(page.locator("#frameNumber")).to_have_text("Frame 1 of 450")
    expect(page.locator("#previousFrame")).to_be_disabled()
    page.get_by_role("button", name="Next frame").click()
    expect(page.locator("#frameNumber")).to_have_text("Frame 2 of 450")
    page.wait_for_function("""() => {
        const video = document.querySelector("#preview");
        return video.paused && !video.seeking && Math.abs(video.currentTime - 1.5 / 30) < .001;
    }""")


def check_library(page, original_url, rendered, artifacts=None, variant_narration=None, variant_script="The lantern is ready. Let us record the scene again."):
    original_id = parse_qs(urlsplit(original_url).query)["job"][0]
    base = urljoin(original_url, "/jobs/")
    original = page.request.get(base + original_id).json()
    if rendered:
        digest = original["preview_sha256"]
        expect(page.locator("#packageLink")).to_have_attribute("href", f"/jobs/{original_id}/review-package?sha256={digest}")
        with page.expect_download(timeout=60000) as pending:
            page.locator("#packageLink").click()
        with zipfile.ZipFile(pending.value.path()) as archive:
            assert sorted(archive.namelist()) == ["REVIEW.txt", "captions.srt", "preview.mp4"]
            assert hashlib.sha256(archive.read("preview.mp4")).hexdigest() == digest
            assert "Private test caption." in archive.read("captions.srt").decode("utf-8")
            assert digest in archive.read("REVIEW.txt").decode("utf-8")
            assert archive.testzip() is None
    page.locator("#library summary").click()
    page.locator("#refreshLibrary").click()
    source = page.locator(f'#episodeRows [data-job="{original_id}"]')
    expect(source.locator("strong")).to_have_text("Browser test episode")
    expect(source.locator("p")).to_have_text(original["brief"])
    expect(source.locator("small")).to_contain_text("Script approved")
    if rendered:
        expect(source.locator("small")).to_contain_text("Reviewed")
    page.once("dialog", lambda prompt: prompt.accept("Browser test variant"))
    source.get_by_role("button", name="Duplicate as draft").click()
    expect(page.locator("#episodeTitle")).to_have_text("Browser test variant")
    expect(page.locator("#state")).to_have_text("draft")
    expect(page.locator("#packageLink")).to_be_hidden()
    assert page.locator("#preview").get_attribute("src") is None
    variant_id = parse_qs(urlsplit(page.url).query)["job"][0]
    assert variant_id != original_id
    page.get_by_label("Spoken script").fill(variant_script)
    page.get_by_role("button", name="Save draft").click()
    expect(page.locator("#jobMessage")).to_have_text("Draft saved.")
    variant = page.request.get(base + variant_id).json()
    assert variant["script"] != original["script"] and not variant["approved"]
    page.reload()
    expect(page.locator("#episodeTitle")).to_have_text("Browser test variant")
    if rendered:
        page.get_by_role("button", name="Approve script").click()
        expect(page.locator("#state")).to_have_text("approved")
        if variant_narration:
            page.locator("#narration").set_input_files(variant_narration)
            expect(page.locator("#audioInfo")).to_contain_text("Recorded narration saved")
        page.get_by_role("button", name="Render Reel", exact=True).click()
        check_preview(page)
        page.locator("#handoff").click()
        expect(page.locator("#releaseMessage")).to_contain_text("approved for handoff")
        with page.expect_download(timeout=60000) as downloaded:
            page.locator("#packageLink").click()
        download = downloaded.value
        state = page.request.get(base + variant_id).json()
        with zipfile.ZipFile(download.path()) as archive:
            assert sorted(archive.namelist()) == ["REVIEW.txt", "captions.srt", "preview.mp4"]
            video = archive.read("preview.mp4")
            assert hashlib.sha256(video).hexdigest() == state["release"]["sha256"] == state["preview_sha256"]
            assert state["preview_sha256"] != original["preview_sha256"]
            assert archive.testzip() is None
        if artifacts:
            artifacts.mkdir(parents=True, exist_ok=True)
            zip_path = artifacts / f"variant-{variant_id}.zip"
            movie_path = artifacts / f"variant-{variant_id}.mp4"
            download.save_as(zip_path)
            movie_path.write_bytes(video)
            print("Verified variant artifacts:", zip_path, movie_path, flush=True)
    page.locator("#library summary").click()
    expect(page.locator(f'#episodeRows [data-job="{variant_id}"] strong')).to_have_text("Browser test variant")
    source.get_by_role("button", name="Open", exact=True).click()
    expect(page.locator("#episodeTitle")).to_have_text("Browser test episode")
    expect(page.get_by_label("Spoken script")).to_have_value(original["script"])
    reopened = page.request.get(base + original_id).json()
    for field in ["script", "status", "approved", "captions", "release", "preview_sha256", "visual", "narration"]:
        assert original.get(field) == reopened.get(field), field
    if rendered:
        check_preview(page)
    print("Library reopened original after variant edit:", variant_id, flush=True)


def render_source(page):
    page.get_by_role("button", name="Render Reel", exact=True).click()
    check_preview(page)
    expect(page.locator("#packageLink")).to_be_visible()
    page.reload()
    expect(page.locator("#preview")).to_be_visible()
    expect(page.locator("#cueRows .cue")).not_to_have_count(0)
    previous_preview = page.locator("#mp4Link").get_attribute("href")
    page.locator("#cueRows .cue").first.locator('input[type="text"]').fill("Private test caption.")
    with page.expect_response(lambda r: r.url.endswith("/render") and r.request.method == "POST") as started:
        page.locator("#export").click()
    assert started.value.ok
    page.wait_for_function("""before => {
        const link = document.querySelector("#mp4Link");
        return !link.hidden && link.getAttribute("href") !== before;
    }""", arg=previous_preview, timeout=120000)
    expect(page.locator("#state")).to_have_text("ready", timeout=120000)
    page.reload()
    expect(page.locator("#cueRows .cue").first.locator('input[type="text"]')).to_have_value("Private test caption.", timeout=120000)
    page.locator("#handoff").click()
    expect(page.locator("#releaseMessage")).to_contain_text("approved for handoff")


def check_voice(page, reference):
    page.locator("#voicePanel summary").click()
    page.get_by_role("button", name="Record microphone").click()
    expect(page.get_by_role("button", name="Stop recording")).to_be_visible(timeout=10000)
    page.wait_for_timeout(3500)
    page.get_by_role("button", name="Stop recording").click()
    expect(page.locator("#refPlayer")).to_be_visible()
    page.wait_for_function("document.querySelector('#refPlayer').duration >= 3")
    page.locator("#ref").set_input_files(reference)
    page.get_by_role("button", name="Enroll voice").click()
    expect(page.locator("#enrollMessage")).to_contain_text("confirm speaker permission")
    page.locator("#consent").check()
    page.get_by_role("button", name="Enroll voice").click()
    expect(page.locator("#enrollMessage")).to_contain_text("Voice enrolled", timeout=360000)
    page.get_by_role("button", name="Generate speech preview").click()
    expect(page.locator("#wavLink")).to_be_visible(timeout=300000)
    wav = page.request.get(urljoin(page.url, page.locator("#wavLink").get_attribute("href")))
    assert wav.ok and wav.body()[:4] == b"RIFF"


def run(options):
    origin = urlsplit(options.url)
    if origin.hostname not in {"127.0.0.1", "localhost", "::1"} or origin.scheme != "http":
        raise ValueError("Use a local HTTP studio address.")
    with sync_playwright() as tools:
        browser = tools.chromium.launch(channel=options.channel, args=[
            "--use-fake-device-for-media-stream",
            "--use-fake-ui-for-media-stream",
            *(["--use-file-for-fake-audio-capture=" + str(options.reference.resolve())] if options.reference else []),
        ])
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(options.url)
        page.get_by_label("Episode title (optional)").fill("Browser test episode")
        page.get_by_label("Creative brief").fill("A short private audio study.")
        page.get_by_role("button", name="Draft script").click()
        expect(page.get_by_label("Spoken script")).to_have_value("A short private audio study.")
        page.get_by_label("Spoken script").fill(options.script)
        job_url = page.url
        page.get_by_role("button", name="Save draft").click()
        expect(page.locator("#jobMessage")).to_have_text("Draft saved.")
        page.get_by_role("button", name="Approve script").click()
        expect(page.locator("#state")).to_have_text("approved")
        assert page.get_by_label("Spoken script").get_attribute("readonly") is not None

        page.reload()
        expect(page.locator("#state")).to_have_text("approved")
        page.locator("#visual").set_input_files({"name": "bad.png", "mimeType": "image/png", "buffer": b"bad"})
        expect(page.locator("#mediaMessage")).to_have_class("message error")
        page.locator("#visual").set_input_files(options.visual)
        expect(page.locator("#visualInfo")).to_contain_text("Saved picture")
        page.locator("#narration").set_input_files(options.narration)
        expect(page.locator("#audioInfo")).to_contain_text("Recorded narration saved")
        page.locator("#removeNarration").click()
        expect(page.locator("#removeNarration")).to_be_hidden()
        expect(page.locator("#render")).to_be_disabled()
        page.locator("#narration").set_input_files(options.narration)
        expect(page.locator("#audioInfo")).to_contain_text("Recorded narration saved")
        if not options.episode_only:
            check_voice(page, options.reference)
        if options.render:
            render_source(page)
        check_library(page, job_url, options.render, options.artifacts, options.variant_narration, options.variant_script)
        assert not errors, errors
        print("Browser passed. Reopen:", job_url)
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="Loopback Studio URL")
    for arg in ("visual", "narration"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--script", required=True, help="Text spoken in the supplied authorized recordings")
    parser.add_argument("--channel", default="msedge", help="Installed Playwright Chromium browser channel")
    parser.add_argument("--render", action="store_true", help="Exercise real model rendering and caption re-export")
    parser.add_argument("--artifacts", type=Path, help="Save the rendered variant review ZIP and its verified MP4 here")
    parser.add_argument("--reference", type=Path, help="Permitted reference WAV for the voice test")
    parser.add_argument("--episode-only", action="store_true", help="Test the episode flow with recorded synthetic narration instead of enrolling a voice")
    parser.add_argument("--variant-narration", type=Path, help="Optional separate recording of the variant script")
    parser.add_argument("--variant-script", default="The lantern is ready. Let us record the scene again.", help="Exact text for the variant cut")
    args = parser.parse_args()
    if not args.episode_only and not args.reference:
        parser.error("--reference is required for the voice test")
    if args.episode_only and args.render and not args.variant_narration:
        parser.error("--episode-only --render requires --variant-narration and its matching --variant-script")
    run(args)
