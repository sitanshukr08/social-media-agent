"""Optional live browser smoke test. The server and its local model runtime must be running."""
import argparse
from pathlib import Path
from urllib.parse import urljoin, urlsplit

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


def run(options):
    origin = urlsplit(options.url)
    if origin.hostname not in {"127.0.0.1", "localhost", "::1"} or origin.scheme != "http":
        raise ValueError("Use a local HTTP studio address.")
    with sync_playwright() as tools:
        browser = tools.chromium.launch(channel=options.channel, args=[
            "--use-fake-device-for-media-stream",
            "--use-fake-ui-for-media-stream",
            "--use-file-for-fake-audio-capture=" + str(options.reference.resolve()),
        ])
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(options.url)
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
        page.locator("#voicePanel summary").click()
        page.get_by_role("button", name="Record microphone").click()
        expect(page.get_by_role("button", name="Stop recording")).to_be_visible(timeout=10000)
        page.wait_for_timeout(3500)
        page.get_by_role("button", name="Stop recording").click()
        expect(page.locator("#refPlayer")).to_be_visible()
        page.wait_for_function("document.querySelector('#refPlayer').duration >= 3")
        page.locator("#ref").set_input_files(options.reference)
        page.get_by_role("button", name="Enroll voice").click()
        expect(page.locator("#enrollMessage")).to_contain_text("confirm speaker permission")
        page.locator("#consent").check()
        page.get_by_role("button", name="Enroll voice").click()
        expect(page.locator("#enrollMessage")).to_contain_text("Voice enrolled", timeout=120000)
        page.get_by_role("button", name="Generate speech preview").click()
        expect(page.locator("#wavLink")).to_be_visible(timeout=300000)
        wav = page.request.get(urljoin(options.url, page.locator("#wavLink").get_attribute("href")))
        assert wav.ok and wav.body()[:4] == b"RIFF"
        if options.render:
            page.get_by_role("button", name="Render Reel", exact=True).click()
            check_preview(page)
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
        assert not errors, errors
        print("Browser passed. Reopen:", job_url)
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="Loopback Studio URL")
    for arg in ("visual", "narration", "reference"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--script", required=True, help="Text spoken in the supplied authorized recordings")
    parser.add_argument("--channel", default="msedge", help="Installed Playwright Chromium browser channel")
    parser.add_argument("--render", action="store_true", help="Exercise real model rendering and caption re-export")
    run(parser.parse_args())
