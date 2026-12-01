"""Exercise the application routes without loading GPU models or accessing accounts."""

import importlib.util
import hashlib
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from . import jobs
from .server import app


class ApiTests(unittest.TestCase):
    def setUp(self):
        space = tempfile.TemporaryDirectory()
        self.addCleanup(space.cleanup)
        env = patch.dict(os.environ, {"STUDIO_HOME": space.name})
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(app, base_url="http://127.0.0.1:8767")
        response = self.client.post(
            "/jobs", json={"brief": "The first line. The next line."}
        )
        self.assertEqual(response.status_code, 201)
        self.key = response.json()["id"]
        self.url = "/jobs/" + self.key

    def test_validation_and_isolation(self):
        self.assertEqual(
            self.client.post("/profiles", content=b"not authorized").status_code, 403
        )
        self.assertEqual(
            self.client.post(
                self.url + "/approve", headers={"origin": "https://example.invalid"}
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post("/jobs", json={"brief": "x" * 33000}).status_code, 413
        )
        self.assertEqual(self.client.get("/jobs/not-a-job").status_code, 404)
        self.assertEqual(
            self.client.post(self.url + "/render", json={}).status_code, 422
        )
        self.assertEqual(
            self.client.put(
                self.url + "/visual",
                content=b"bad",
                headers={"Content-Type": "image/png"},
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.post(self.url + "/approve").json()["status"], "approved"
        )
        changed = self.client.put(
            self.url + "/script", json={"script": "A revised line."}
        ).json()
        self.assertFalse(changed["approved"])

    def test_approval_binds_exact_revision(self):
        folder = jobs.directory(self.key)
        data = b"synthetic release test"
        digest = hashlib.sha256(data).hexdigest()
        (folder / "cache").mkdir()
        (folder / "cache" / (digest + ".mp4")).write_bytes(data)
        (folder / "preview.mp4").write_bytes(data)
        job = jobs.read(folder)
        job.update(status="ready", approved=True, preview_sha256=digest)
        jobs.save(folder, job)
        self.assertEqual(
            self.client.get(self.url + "/preview?sha256=stale").status_code, 409
        )
        self.assertEqual(
            self.client.get(self.url + "/preview?sha256=" + digest).content, data
        )
        self.assertEqual(
            self.client.post(
                self.url + "/approve-preview", json={"sha256": "stale"}
            ).status_code,
            409,
        )
        receipt = self.client.post(
            self.url + "/approve-preview", json={"sha256": digest}
        ).json()
        self.assertEqual(receipt["release"]["sha256"], digest)
        revised = self.client.put(self.url + "/captions", json={"captions": []}).json()
        self.assertNotIn("release", revised)
        self.assertEqual(self.client.get(self.url + "/preview").status_code, 409)

    @unittest.skipUnless(
        importlib.util.find_spec("publishing"), "companion publishing package required"
    )
    def test_review_to_provider_without_network(self):
        from publishing import Publisher
        from publishing.providers import Providers

        # The provider transport is injected. No live account or outbound request is used.
        accounts = Mock()
        accounts.account.return_value = "fixture-account"
        accounts.token_for.return_value = "inert"
        transport = Mock(
            side_effect=[
                (200, {"location": "https://www.googleapis.com/upload/fixture"}, {}),
                (308, {}, {}),
                (201, {}, {"id": "fixture-response"}),
            ]
        )

        def local_publisher():
            return Publisher(
                jobs.home() / "fake-provider",
                accounts=accounts,
                providers=Providers(transport),
            )

        with patch("studio.destinations.publisher", side_effect=local_publisher):
            folder = jobs.directory(self.key)
            job = jobs.read(folder)
            media = b"local fixture bytes"
            digest = hashlib.sha256(media).hexdigest()
            (folder / "preview.mp4").write_bytes(media)
            job.update(status="ready", approved=True, preview_sha256=digest)
            jobs.save(folder, job)
            dest = self.url + "/destinations/youtube"
            self.assertEqual(
                self.client.post(
                    dest + "/preview", json={"title": "fixture"}
                ).status_code,
                409,
            )
            self.client.post(
                self.url + "/approve-preview", json={"sha256": digest}
            ).raise_for_status()
            response = self.client.post(dest + "/preview", json={"title": "fixture"})
            response.raise_for_status()
            state = response.json()
            self.assertEqual(
                (state["visibility"], state["sha256"]), ("private", digest)
            )
            token = {"preview_id": state["preview_id"]}
            self.assertEqual(
                self.client.get(dest + "/video", params=token).content, media
            )
            self.assertEqual(
                self.client.post(dest + "/publish", json=token).status_code, 409
            )
            self.assertEqual(
                self.client.post(
                    dest + "/approve", json={"preview_id": "stale"}
                ).status_code,
                409,
            )
            self.client.post(dest + "/approve", json=token).raise_for_status()
            transport.assert_not_called()
            self.assertEqual(
                self.client.post(dest + "/publish", json=token).json()["remote_id"],
                "fixture-response",
            )
            self.assertEqual(
                self.client.post(dest + "/publish", json=token).json()["status"],
                "published",
            )
            self.assertEqual(transport.call_count, 3)


if __name__ == "__main__":
    unittest.main()
