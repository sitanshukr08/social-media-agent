"""Offline provider UI regression. The browser intercepts every request before network I/O."""
import argparse
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


def check(channel):
    html = Path(__file__).with_name("index.html").read_text(encoding="utf-8")
    job_id, digest = "a" * 32, "b" * 64
    job = dict(id=job_id, status="ready", approved=True, brief="Test cut",
               script="Test words.", release={"sha256": digest}, preview_sha256=digest,
               captions=[], visual_type="donor", has_narration=True)
    receipts, calls = {}, []
    names = ["youtube", "instagram"]

    def intercept(route):
        req = route.request
        path = urlsplit(req.url).path
        if path == "/":
            return route.fulfill(content_type="text/html;charset=utf-8", body=html)
        if path == "/jobs/" + job_id:
            return route.fulfill(json=job)
        if path == "/destinations":
            return route.fulfill(json={"available": True, "providers": names})
        if "/destinations/" not in path:
            return route.abort()
        provider, action = path.split("/")[-2:]
        if action == "video":
            return route.abort()
        if action == "status":
            if provider in receipts:
                return route.fulfill(json=receipts[provider])
            return route.fulfill(status=404, json={"detail":"No preview."})
        payload = req.post_data_json
        calls.append((provider, action, payload))
        if action == "preview":
            state = dict(payload, provider=provider, preview_id="offline-id",
                         account_id="offline-account", status="preview", sha256=digest)
            receipts[provider] = state
        elif action == "approve":
            assert receipts[provider]["status"] == "preview"
            receipts[provider]["status"] = "approved"
        elif action == "publish":
            assert receipts[provider]["status"] in {"approved", "uploading"}
            receipts[provider].update(status="published", remote_id="offline-id")
        else:
            raise AssertionError(action)
        return route.fulfill(json=receipts[provider])

    with sync_playwright() as tools:
        browser = tools.chromium.launch(channel=channel)
        page = browser.new_page()
        page.route("**/*", intercept)
        page.goto("http://127.0.0.1:19876/?job=" + job_id)
        expect(page.locator("#provider")).to_have_value("youtube")
        expect(page.locator("#visibility")).to_have_value("private")
        page.locator("#createSnapshot").click()
        expect(page.locator("#receiptInfo")).to_contain_text(digest)
        expect(page.locator("#submitSnapshot")).to_be_hidden()
        assert [action for _,action,_ in calls] == ["preview"]
        page.locator("#approveSnapshot").click()
        expect(page.locator("#submitSnapshot")).to_have_text("Upload to YouTube (private)")
        assert [action for _,action,_ in calls] == ["preview", "approve"]
        page.locator("#providerCaption").fill("Changed caption")
        expect(page.locator("#submitSnapshot")).to_be_hidden()
        page.locator("#provider").select_option("instagram")
        expect(page.locator("#visibility")).to_be_disabled()
        expect(page.locator("#visibility")).to_have_value("public")
        page.locator("#createSnapshot").click()
        page.locator("#approveSnapshot").click()
        expect(page.locator("#submitSnapshot")).to_have_text("Publish publicly to Instagram")
        receipts["instagram"]["status"] = "uploading"
        page.locator("#checkSubmission").click()
        expect(page.locator("#submitSnapshot")).to_have_text("Resume submission")
        page.locator("#submitSnapshot").click()
        expect(page.locator("#receiptInfo")).to_contain_text("published")
        expect(page.locator("#submitSnapshot")).to_be_hidden()
        assert calls[-1] == ("instagram", "publish", {"preview_id": "offline-id"})
        assert all(action != "publish" or provider == "instagram" for provider,action,_ in calls)
        for status in ("unknown", "failed_before_publish"):
            receipts["instagram"]["status"] = status
            page.locator("#checkSubmission").click()
            expect(page.locator("#receiptInfo")).to_contain_text(status)
            expect(page.locator("#submitSnapshot")).to_be_hidden()
        names.clear()
        page.reload()
        expect(page.locator("#connectHint")).to_be_visible()
        expect(page.locator("#destinationPanel")).to_be_hidden()
        job["release"] = {}
        page.reload()
        expect(page.locator("#handoff")).to_be_visible()
        expect(page.locator("#destinationPanel")).to_be_hidden()
        expect(page.locator("#connectHint")).to_be_hidden()
        browser.close()
        print("Offline provider UI passed. Every browser request was intercepted.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel",default="msedge")
    check(parser.parse_args().channel)
