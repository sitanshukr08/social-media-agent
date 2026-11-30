"""Exercise the application routes without loading GPU models or accessing accounts."""
import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from . import jobs
from .server import app


class ApiTests(unittest.TestCase):
    def setUp(self):
        space=tempfile.TemporaryDirectory()
        self.addCleanup(space.cleanup)
        env=patch.dict(os.environ,{"STUDIO_HOME":space.name})
        env.start()
        self.addCleanup(env.stop)
        self.client=TestClient(app,base_url="http://127.0.0.1:8767")
        response=self.client.post("/jobs",json={"brief":"The first line. The next line."})
        self.assertEqual(response.status_code,201)
        self.key=response.json()["id"]
        self.url="/jobs/"+self.key

    def test_validation_and_isolation(self):
        self.assertEqual(self.client.post("/profiles",content=b"not authorized").status_code,403)
        self.assertEqual(self.client.post(self.url+"/approve",headers={"origin":"https://example.invalid"}).status_code,403)
        self.assertEqual(self.client.post("/jobs",json={"brief":"x"*33000}).status_code,413)
        self.assertEqual(self.client.get("/jobs/not-a-job").status_code,404)
        self.assertEqual(self.client.post(self.url+"/render",json={}).status_code,422)
        self.assertEqual(self.client.put(self.url+"/visual",content=b"bad",headers={"Content-Type":"image/png"}).status_code,422)
        self.assertEqual(self.client.post(self.url+"/approve").json()["status"],"approved")
        changed=self.client.put(self.url+"/script",json={"script":"A revised line."}).json()
        self.assertFalse(changed["approved"])

    def test_approval_binds_exact_revision(self):
        folder=jobs.directory(self.key)
        data=b"synthetic release test"
        digest=hashlib.sha256(data).hexdigest()
        (folder/"cache").mkdir()
        (folder/"cache"/(digest+".mp4")).write_bytes(data)
        (folder/"preview.mp4").write_bytes(data)
        job=jobs.read(folder)
        job.update(status="ready",approved=True,preview_sha256=digest)
        jobs.save(folder,job)
        self.assertEqual(self.client.get(self.url+"/preview?sha256=stale").status_code,409)
        self.assertEqual(self.client.get(self.url+"/preview?sha256="+digest).content,data)
        self.assertEqual(self.client.post(self.url+"/approve-preview",json={"sha256":"stale"}).status_code,409)
        receipt=self.client.post(self.url+"/approve-preview",json={"sha256":digest}).json()
        self.assertEqual(receipt["release"]["sha256"],digest)
        revised=self.client.put(self.url+"/captions",json={"captions":[]}).json()
        self.assertNotIn("release",revised)
        self.assertEqual(self.client.get(self.url+"/preview").status_code,409)


if __name__=="__main__":
    unittest.main()
