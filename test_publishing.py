import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from publishing import Publisher
from publishing.accounts import Accounts
from publishing.providers import Providers
from publishing.wire import ProviderError

SESSION = "https://www.googleapis.com/upload/session?upload_id=example"
UPLOAD = "https://rupload.facebook.com/ig-api-upload/v25.0/42"


def reply(code=200, **data):
    return code, {}, data


class PublishingTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.media = self.root / "fixture.mp4"
        self.media.write_bytes(b"test bytes")
        self.accounts = Mock()
        self.accounts.account.return_value = "123"
        self.accounts.token_for.return_value = "test-token"
        self.send = Mock()
        self.restart()

    def restart(self):
        self.pub = Publisher(self.root / "state", accounts=self.accounts, providers=Providers(self.send))

    def preview(self, provider="youtube", **kw):
        return self.pub.preview("job", provider, self.media, title="Sample", caption="Caption", **kw)

    def approve(self, provider="youtube"):
        r = self.preview(provider)
        return self.pub.approve("job", provider, r["preview_id"])

    def step(self, provider="youtube"):
        return self.pub.publish("job", provider)

    def test_preview_and_approval_are_local_and_bound(self):
        r = self.preview()
        self.assertEqual(r["visibility"], "private")
        with self.assertRaises(PermissionError):
            self.step()
        self.approve()
        self.preview(visibility="unlisted")
        with self.assertRaises(ValueError):
            self.pub.approve("job", "youtube", r["preview_id"])
        with self.assertRaises(PermissionError):
            self.step()
        self.accounts.token_for.assert_not_called()
        self.send.assert_not_called()

    def test_two_workers_send_only_one_upload(self):
        from concurrent.futures import ThreadPoolExecutor
        self.approve()
        self.send.side_effect = [(200, {"location": SESSION}, {}), reply(308), reply(201, id="video")]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.step(), range(2)))
        self.assertEqual([r["remote_id"] for r in results], ["video", "video"])
        self.assertEqual(self.send.call_count, 3)

    def test_snapshot_and_account_guard(self):
        r = self.approve()
        self.media.write_bytes(b"replaced original")
        self.assertEqual(Path(r["path"]).read_bytes(), b"test bytes")
        self.accounts.token_for.side_effect = ValueError("Connected account changed")
        with self.assertRaises(ValueError):
            self.step()
        self.accounts.token_for.assert_called_once_with("youtube", "123")
        Path(r["path"]).write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "snapshot"):
            self.step()
        self.send.assert_not_called()

    def test_youtube_resume_from_server_offset_then_reconcile_lost_ack(self):
        self.approve()
        self.send.side_effect = [(200, {"location": SESSION}, {}), (308, {"range": "bytes=0-3"}, {}),
                                 ProviderError("lost response"), reply(201, id="video")]
        with self.assertRaises(ProviderError):
            self.step()
        create, probe, chunk = self.send.call_args_list
        self.assertEqual(create.kwargs["payload"]["status"]["privacyStatus"], "private")
        self.assertEqual(probe.kwargs["headers"]["Content-Range"], "bytes */10")
        self.assertEqual(chunk.kwargs["headers"]["Content-Range"], "bytes 4-9/10")
        self.assertEqual(chunk.kwargs["body"], b" bytes")
        self.restart()
        self.assertNotIn("session", self.pub.status("job", "youtube"))
        r = self.step()
        self.assertEqual((r["status"], r["remote_id"]), ("published", "video"))
        self.assertEqual(self.send.call_args.args, ("PUT", SESSION))
        self.assertEqual(self.step(), r)
        self.assertEqual(self.send.call_count, 4)

    def test_expired_youtube_session_stops(self):
        self.approve()
        self.send.side_effect = [(200, {"location": SESSION}, {}), reply(410)]
        self.assertEqual(self.step()["status"], "unknown")
        with self.assertRaises(ValueError):
            self.preview()
        self.step()
        self.assertEqual(self.send.call_count, 2)

    def test_instagram_reconciles_ambiguous_commit_without_reposting(self):
        self.approve("instagram")
        self.send.side_effect = [reply(id="42", uri=UPLOAD), reply(success=True),
                                 reply(status_code="FINISHED"), ProviderError("lost response"),
                                 reply(status_code="FINISHED"), reply(status_code="PUBLISHED")]
        r = self.step("instagram")
        self.assertEqual(r["visibility"], "public")
        self.assertNotIn("upload_uri", r)
        create, upload = self.send.call_args_list
        self.assertEqual(create.kwargs["form"]["upload_type"], "resumable")
        self.assertEqual(upload.args, ("POST", UPLOAD))
        self.assertEqual(upload.kwargs["headers"]["file_size"], "10")
        with self.assertRaises(ProviderError):
            self.step("instagram")
        self.restart()
        self.assertEqual(self.step("instagram")["status"], "committing")
        result = self.step("instagram")
        self.assertEqual((result["status"], result["container_id"], result["remote_id"]), ("published", "42", None))
        self.assertEqual(self.step("instagram"), result)
        self.assertEqual([c.args[0] for c in self.send.call_args_list], ["POST","POST","GET","POST","GET","GET"])

    def test_instagram_failed_processing_allows_new_review(self):
        self.approve("instagram")
        self.send.side_effect = [reply(id="42", uri=UPLOAD), ProviderError("lost upload reply"),
                                 reply(status_code="ERROR")]
        with self.assertRaises(ProviderError):
            self.step("instagram")
        r = self.step("instagram")
        self.assertEqual(r["status"], "failed_before_publish")
        self.assertEqual(self.preview("instagram")["status"], "preview")
        self.assertFalse(any("media_publish" in c.args[1] for c in self.send.call_args_list))

    def test_instagram_success_records_media_id(self):
        self.approve("instagram")
        self.send.side_effect = [reply(id="42", uri=UPLOAD), reply(success=True), reply(status_code="IN_PROGRESS"),
                                 reply(status_code="FINISHED"), reply(id="987")]
        self.step("instagram")
        self.assertEqual(self.step("instagram")["status"], "processing")
        self.assertEqual(self.step("instagram")["remote_id"], "987")
        self.assertEqual(self.send.call_args.kwargs["form"], {"creation_id":"42"})

    def test_provider_redirect_host_is_rejected_before_sending_bytes(self):
        self.approve("instagram")
        self.send.side_effect = [reply(id="42", uri="https://example.invalid/upload")]
        with self.assertRaises(ProviderError):
            self.step("instagram")
        self.assertEqual(self.send.call_count, 1)

    def test_connected_identity_is_checked_before_token_use(self):
        accounts = Accounts(self.root)
        with patch.object(accounts, "read", return_value={"id":"222","token":"test-token"}):
            with self.assertRaises(ValueError):
                accounts.token_for("instagram", "123")

    def test_meta_oauth_checks_state_before_exchange(self):
        env = {"META_APP_ID":"1","META_APP_SECRET":"sample","META_CONFIG_ID":"2",
               "META_REDIRECT_URI":"https://example.invalid/callback","META_PAGE_ID":"3"}
        with patch.dict("os.environ", env), patch("publishing.accounts.webbrowser.open"), \
                patch("publishing.accounts.getpass.getpass", return_value=env["META_REDIRECT_URI"]+"?state=x&code=y"), \
                patch("publishing.accounts.request") as send:
            with self.assertRaisesRegex(ValueError, "callback"):
                Accounts.meta_connect()
            send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
