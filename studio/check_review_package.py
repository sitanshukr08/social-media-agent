"""HTTP checks for the private, revision-pinned review download."""

import asyncio
import hashlib
import io
import os
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from fastapi.testclient import TestClient

from . import jobs, review_package
from .server import app
from .subtitles import srt


class ReviewPackageTests(unittest.TestCase):
    def setUp(self):
        self.space = tempfile.TemporaryDirectory()
        self.addCleanup(self.space.cleanup)
        env = patch.dict(os.environ, {"STUDIO_HOME": self.space.name})
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(app, base_url="http://127.0.0.1")
        self.addCleanup(self.client.close)
        self.job = jobs.create("Private draft note.")
        self.folder = jobs.directory(self.job["id"])
        self.movie = b"exact fixture movie"
        self.digest = hashlib.sha256(self.movie).hexdigest()
        self.snapshot = self.folder / "cache" / (self.digest + ".mp4")
        self.snapshot.parent.mkdir()
        self.snapshot.write_bytes(self.movie)
        # A current download must open the digest-named immutable snapshot.
        (self.folder / "preview.mp4").write_bytes(b"mutable alias")
        self.job.update(
            status="ready",
            preview_sha256=self.digest,
            visual_type="donor",
            narration="private-recording.wav",
            profile_id="private-profile",
            captions=[
                {"start": 0, "end": 1.023, "text": "Café & tea"},
                {"start": 1.023, "end": 2, "text": "A {quiet} ending."},
            ],
        )
        jobs.save(self.folder, self.job)
        self.url = "/jobs/" + self.job["id"] + "/review-package"

    def test_package_matches_snapshot_and_only_contains_review_materials(self):
        for approval, expected in [
            (None, "Awaiting"),
            ("1" * 64, "Awaiting"),
            (self.digest, "Approved for private handoff."),
        ]:
            with self.subTest(approval=approval):
                self.job["release"] = {"sha256": approval}
                jobs.save(self.folder, self.job)
                response = self.client.get(self.url, params={"sha256": self.digest})
                self.assertEqual(
                    response.status_code,
                    200,
                    response.text[:100] if response.is_error else "",
                )
                self.assertEqual(response.headers["content-type"], "application/zip")
                self.assertEqual(
                    int(response.headers["content-length"]), len(response.content)
                )
                with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                    self.assertEqual(
                        sorted(archive.namelist()),
                        ["REVIEW.txt", "captions.srt", "preview.mp4"],
                    )
                    self.assertEqual(archive.read("preview.mp4"), self.movie)
                    note = archive.read("REVIEW.txt").decode()
                    self.assertIn(expected, note)
                    self.assertIn(self.digest, note)
                    self.assertIn("MuseTalk", note)
                    self.assertIn("uploaded WAV", note)
                    for private in [
                        self.space.name,
                        self.job["id"],
                        self.job["brief"],
                        self.job["narration"],
                        self.job["profile_id"],
                    ]:
                        self.assertNotIn(private, note)
                    self.assertEqual(
                        archive.read("captions.srt").decode(),
                        "1\n00:00:00,000 --> 00:00:01,023\nCafé &amp; tea\n\n"
                        "2\n00:00:01,023 --> 00:00:02,000\nA {quiet} ending.\n\n",
                    )

    def test_empty_captions_and_safe_burn_text(self):
        self.assertEqual(srt([]), "")
        cues = [{"start": 1, "end": 2, "text": "<b>Hello</b> {x}"}]
        self.assertIn("&lt;b&gt;Hello&lt;/b&gt; ｛x｝", srt(cues, for_burn=True))
        self.assertIn("&lt;b&gt;Hello&lt;/b&gt; {x}", srt(cues))
        self.job.update(narration=None, visual_type="portrait", captions=[])
        jobs.save(self.folder, self.job)
        response = self.client.get(self.url, params={"sha256": self.digest})
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            self.assertEqual(archive.read("captions.srt"), b"")
            self.assertIn(b"OpenVoice V2", archive.read("REVIEW.txt"))
            self.assertIn(b"portrait", archive.read("REVIEW.txt"))

    def test_refuses_missing_stale_corrupt_and_unready_revisions(self):
        self.assertEqual(self.client.get(self.url).status_code, 422)
        self.assertEqual(
            self.client.get(self.url, params={"sha256": "../../cache"}).status_code, 422
        )
        self.assertEqual(
            self.client.get(self.url, params={"sha256": "1" * 64}).status_code, 409
        )
        with jobs.locked(self.folder):
            self.assertEqual(
                self.client.get(self.url, params={"sha256": self.digest}).status_code,
                409,
            )
        self.snapshot.write_bytes(b"corrupt")
        self.assertEqual(
            self.client.get(self.url, params={"sha256": self.digest}).status_code, 409
        )
        self.snapshot.unlink()
        response = self.client.get(self.url, params={"sha256": self.digest})
        self.assertEqual(response.status_code, 409)
        self.assertNotIn(self.space.name, response.text)
        self.job.update(status="approved")
        jobs.save(self.folder, self.job)
        self.assertEqual(
            self.client.get(self.url, params={"sha256": self.digest}).status_code, 409
        )

    def test_interrupted_download_closes_archive(self):
        response = review_package.download(self.job["id"], self.digest)

        async def disconnect(*args):
            raise ConnectionResetError("Client left.")

        async def interrupted():
            try:
                await response(
                    {"type": "http", "asgi": {"spec_version": "2.4"}},
                    disconnect,
                    disconnect,
                )
            except (Exception, asyncio.CancelledError):
                pass

        asyncio.run(interrupted())
        self.assertTrue(response.archive.closed)
