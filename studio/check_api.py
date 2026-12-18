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
    def test_stock_voice_local_selection(self):
        import base64
        import io
        import json
        import subprocess
        import wave
        from . import stock
        from .review_package import review_note

        url = self.url + "/stock-take"
        self.assertEqual(self.client.get("/stock-voices").json()["voices"], [])
        self.assertEqual(self.client.post(url, json={}).status_code, 409)
        approved = self.client.post(self.url + "/approve", json={}).json()
        body = dict(script=approved["script"], speaker="cosette", style="clear")
        self.assertEqual(self.client.post(url, json=body).status_code, 503)
        self.assertEqual(
            self.client.post(url, json=dict(body, speaker="../file")).status_code, 422
        )
        stream = io.BytesIO()
        with wave.open(stream, "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", ""))
            wav.writeframes(bytes(32000))
        cue = {"start": 0.1, "end": 0.9, "text": body["script"]}

        def reader(cmd, **kwargs):
            self.assertEqual(json.loads(kwargs["input"])["text"], body["script"])
            self.assertNotIn(body["script"], cmd)
            data = {"wav": base64.b64encode(stream.getvalue()).decode(), "cues": [cue]}
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(data).encode())

        with (
            patch.object(stock, "settings", return_value=["local", "-B", "reader.py"]),
            patch.object(stock.subprocess, "run", side_effect=reader),
        ):
            result = self.client.post(url, json=body)
            self.assertEqual(result.status_code, 201, result.text)
        self.assertIsNone(self.client.get(self.url).json()["narration"])
        take = dict(
            script=body["script"],
            audio_id=result.json()["audio_id"],
            previous=None,
            use_timing=True,
        )
        chosen = self.client.post(self.url + "/audition", json=take)
        self.assertEqual(chosen.json()["captions"], [cue])
        self.assertFalse(chosen.json()["auto_captions"])
        self.assertEqual(
            chosen.json()["stock_take"], {"speaker": "cosette", "style": "clear"}
        )
        self.assertIn("CC BY-NC 4.0", review_note(chosen.json(), "a" * 64))
        with (
            patch.object(stock, "settings", return_value=["local"]),
            patch.object(
                stock.subprocess,
                "run",
                return_value=subprocess.CompletedProcess(
                    [],
                    0,
                    stdout=json.dumps(
                        {
                            "wav": base64.b64encode(stream.getvalue()).decode(),
                            "cues": [dict(cue, text="Wrong script")],
                        }
                    ).encode(),
                ),
            ),
        ):
            self.assertEqual(self.client.post(url, json=body).status_code, 502)
        self.assertEqual(self.client.get(self.url).json()["narration"],chosen.json()["narration"])
        self.assertEqual(self.client.get(self.url+"/narration").content,stream.getvalue())

    def test_speech_eyes_are_optional_and_change_the_render(self):
        folder = jobs.directory(self.key)
        job = jobs.read(folder)
        job.update(status="ready", approved=True, visual="still.png",
                   visual_type="portrait", narration="spoken.wav")
        jobs.save(folder, job)
        for invalid in [None, 1, "yes", True]:
            self.assertEqual(self.client.post(self.url + "/render",
                json={"speech_eyes": invalid}).status_code, 422)
        job.update(visual="motion.mp4", visual_type="donor")
        jobs.save(folder, job)
        with patch("studio.jobs.subprocess.Popen") as worker:
            self.client.post(self.url + "/render", json={})
            worker.assert_not_called()
            changed = self.client.post(self.url + "/render", json={"speech_eyes": True})
            self.assertEqual(changed.status_code, 202)
            self.assertTrue(changed.json()["speech_eyes"])
            worker.assert_called_once()

    def test_mouth_finish_selection_and_reset(self):
        folder = jobs.directory(self.key)
        job = jobs.read(folder)
        job.update(status="ready", approved=True, visual="motion.mp4",
                   visual_type="donor", narration="spoken.wav")
        jobs.save(folder, job)
        endpoint = self.url + "/render"
        with patch("studio.jobs.subprocess.Popen") as worker:
            for bad in (None, True, {}, "custom", "polished"):
                self.assertEqual(self.client.post(endpoint, json={"mouth_finish": bad}).status_code, 422)
            worker.assert_not_called()
            for mode in ("steady", "combined", "detail", "polished", "complete", "standard"):
                job["release"] = {"sha256": "a"*64}
                jobs.save(folder, job)
                response = self.client.post(endpoint, json={"finish":True, "mouth_finish":mode})
                self.assertEqual(response.status_code, 202)
                job = response.json()
                self.assertEqual(job["mouth_finish"], mode)
                self.assertNotIn("release", job)
                job.update(status="ready")
                jobs.save(folder, job)
                self.client.post(endpoint, json={})
            self.assertEqual(worker.call_count, 6)

    def test_finish_invalidates_preview_and_requires_motion(self):
        folder = jobs.directory(self.key)
        job = jobs.read(folder)
        job.update(status="ready", approved=True, visual="still.png",
                   visual_type="portrait", narration="spoken.wav")
        jobs.save(folder, job)
        for invalid in [None,1,"yes",True]:
            self.assertEqual(self.client.post(self.url + "/render",
                json={"finish":invalid}).status_code,422)
        job.update(visual_type="donor",visual="motion.mp4",release={"approved":True})
        jobs.save(folder, job)
        with patch("studio.jobs.subprocess.Popen") as proc:
            r=self.client.post(self.url + "/render",json={"finish":True})
            self.assertEqual(r.status_code,202)
            self.assertTrue(r.json()["finish"])
            self.assertNotIn("release",r.json())
            proc.assert_called_once()
            current=jobs.read(folder)
            current.update(status="ready",finish_report={"frames":200})
            jobs.save(folder,current)
            self.client.post(self.url+"/render",json={})
            proc.assert_called_once()
            for invalid in [{"pause_rest": 1}, {"pause_rest": True, "finish": False}]:
                self.assertEqual(self.client.post(self.url+"/render", json=invalid).status_code, 422)
            current["release"] = {"approved": True}
            jobs.save(folder, current)
            r = self.client.post(self.url+"/render", json={"pause_rest": True})
            self.assertEqual(r.status_code, 202)
            self.assertNotIn("release", r.json())
            self.assertTrue(r.json()["pause_rest"])
            self.assertEqual(proc.call_count,2)
            current = jobs.read(folder)
            current.update(status="ready", finish_report={"frames":200, "pause_frames":[23]})
            jobs.save(folder, current)
            self.client.post(self.url+"/render", json={})
            self.assertEqual(proc.call_count,2)
            r=self.client.post(self.url+"/render",json={"finish":False})
            self.assertNotIn("finish_report",r.json())
            self.assertFalse(r.json()["pause_rest"])
            self.assertEqual(proc.call_count,3)

    def test_short_source_keeps_qualifier(self):
        from . import planner
        source = "Noon sun. Damp soil.\nMoved to shade. One pot only."
        plans = [[dict(line=str(i)) for _ in range(3)] for i in range(3)]
        planner.anchor_short_notes(plans, ["Noon sun.", "Damp soil.", "Moved to shade.",
                                            "One pot only."], source)
        self.assertEqual(plans[1][2]["evidence"], "Moved to shade. One pot only.")
        self.assertEqual(plans[0][0]["line"], "0")

    def test_source_plan(self):
        from . import planner
        import json
        brief = "Try both setups. Compare the echo."
        hooks = [dict(line=line, shot="Show the microphone.", source=1)
                 for line in ("Hear the echo?", "Try a duvet.", "Listen closely.")]
        body = [dict(line="Record twice.", shot="Wide view.", source=2),
                dict(line="Listen.", shot="Show headphones.", source=999)]
        answer = json.dumps(dict(hooks=hooks, body=body))
        response = Mock(stdout=json.dumps(dict(message=dict(content=answer))))
        with patch.object(planner.subprocess, "run", return_value=response):
            options = self.client.post("/plans", json={"brief": brief}).json()["options"]
        self.assertEqual(len(options), 3)
        self.assertEqual(options[0][1]["evidence"], "Compare the echo.")
        self.assertEqual(options[0][2]["evidence"], "")
        draft = dict(brief=brief, beats=options[1], url="https://example.org/demo")
        draft["beats"][1]["line"] = "Record both versions."
        draft["beats"][1]["evidence"] = "Fake citation"
        job = self.client.post("/jobs", json=draft).json()
        self.assertFalse(job["approved"])
        self.assertEqual(job["script"], "Try a duvet. Record both versions. Listen.")
        self.assertEqual(job["plan"]["beats"][1]["evidence"], "")
        url = "/jobs/" + job["id"]
        self.assertEqual(self.client.get(url).json()["plan"]["url"], draft["url"])
        clone = self.client.post(url + "/duplicate", json={}).json()
        self.assertEqual(clone["plan"], job["plan"])
        self.assertNotEqual(clone["id"], job["id"])
        for bad in [dict(brief=" "), dict(brief="x"*4001), dict(beats=[]),
                    dict(url="file:///etc/hosts"), dict(url="https://user:pass@example.org")]:
            self.assertEqual(self.client.post("/jobs", json={**draft, **bad}).status_code, 422)
        with patch.object(planner.subprocess, "run", side_effect=OSError):
            self.assertEqual(self.client.post("/plans", json={"brief": brief}).status_code, 422)

    def test_silence_recheck_preserves_first_reading_and_audio(self):
        import wave
        from pathlib import Path
        from .audition import check

        def result(words):
            return ([Mock(text=words)], None)

        with tempfile.TemporaryDirectory() as tmp, patch("studio.audition._recognizer") as factory:
            path = Path(tmp) / "take.wav"
            pcm = bytes([4, 8, 16, 32]) * 8000
            with wave.open(str(path), "wb") as f:
                f.setparams((2, 2, 8000, 0, "NONE", ""))
                f.writeframes(pcm)
            before = path.read_bytes()
            read = factory.return_value.transcribe
            read.side_effect = [result("back back"), result("back")]
            outcome = check(path, "back")
            self.assertTrue(outcome["issues"])
            self.assertEqual(outcome["recheck"]["issues"], [])
            replay = read.call_args.args[0]
            with wave.open(replay, "rb") as f:
                self.assertEqual(f.readframes(8000), pcm)
                self.assertEqual(f.readframes(56000), bytes(56000 * 4))
            read.side_effect = [result("back"), result("back")]
            self.assertTrue(check(path, "back again")["recheck"]["issues"])
            read.side_effect = [result("back"), RuntimeError("second pass failed")]
            with self.assertLogs(level="ERROR"):
                self.assertTrue(check(path, "back again")["issues"])
            read.side_effect = [result("back")]
            self.assertNotIn("recheck", check(path, "back"))
            self.assertEqual(path.read_bytes(), before)

    def test_audition_checks(self):
        from .audition import compare
        self.assertEqual(compare("It's fine.", "Its fine")["issues"], [])
        self.assertIn("repeat", compare("Try again", "Try again try again")["issues"][0])
        self.assertIn("missing", compare("One two three", "one three")["issues"][0])
        self.assertIn("Expected", compare("one two", "one three")["issues"][0])
        with patch("studio.audition._recognizer", side_effect=ImportError):
            from .audition import check
            with self.assertLogs(level="ERROR"):
                self.assertEqual(check("unused.wav", "one"), {"unavailable": True})

    def test_audition_selection(self):
        import wave
        from . import voice
        def recording(stream):
            with wave.open(stream, "wb") as wav:
                wav.setparams((1, 2, 16000, 0, "NONE", ""))
                wav.writeframes(bytes(32000))
        audio_id = voice._store("audio", ".wav", recording)
        source = voice.audio_path(audio_id)
        script = self.client.post(self.url + "/approve", json={}).json()["script"]
        data = dict(audio_id=audio_id, previous=None, script=script)
        url = self.url + "/audition"
        self.assertEqual(self.client.post(url, json=data).status_code, 409)
        source.with_suffix(".sha256").write_text(voice.script_digest(script))
        self.assertEqual(self.client.post(url, json=dict(data, previous="old")).status_code, 409)
        self.assertEqual(self.client.post(url, json=data).status_code, 200)
        self.assertEqual(self.client.get(self.url + "/narration").content, source.read_bytes())
        self.client.put(self.url + "/script", json={"script": "Different words"})
        self.assertEqual(self.client.post(url, json=data).status_code, 409)
        self.assertEqual(self.client.get(self.url + "/narration").status_code, 404)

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

    def test_performance_copy_keeps_only_verified_generation_stages(self):
        folder = jobs.directory(self.key)
        source = jobs.read(folder)
        cache = folder / "cache"
        cache.mkdir()

        def put(base, data, suffix):
            name = hashlib.sha256(data).hexdigest() + suffix
            (base / name).write_bytes(data)
            return name

        digest = put(cache, b"original", ".mp4")[:-4]
        source.update(
            status="ready",
            approved=True,
            preview_sha256=digest,
            visual_type="donor",
            visual=put(folder, b"visual", ".mp4"),
            narration=put(folder, b"voice", ".wav"),
            has_narration=True,
            release={"sha256": digest},
            finish=True,
            finish_report={"frames": 20},
            stock_take={"speaker": "fantine", "style": "contrast"},
        )
        for key, suffix in [
            ("audio", ".wav"),
            ("avatar", ".mp4"),
            ("vertical", ".mp4"),
        ]:
            file = put(cache, key.encode(), suffix)
            source["checkpoints"][key] = {"key": file[:-4], "sha256": file[:-4]}
        jobs.save(folder, source)
        url = self.url + "/finish-variant"
        self.assertEqual(
            self.client.post(url, json={"sha256": "0" * 64}).status_code, 422
        )
        response = self.client.post(url, json={"sha256": digest})
        self.assertEqual(response.status_code, 201, response.text)
        copy = response.json()
        self.assertFalse(copy["approved"])
        self.assertEqual(copy["status"], "draft")
        self.assertEqual(copy["stock_take"], source["stock_take"])
        self.assertEqual(set(copy["checkpoints"]), {"audio", "avatar"})
        for name in ("release", "preview_sha256", "finish_report"):
            self.assertNotIn(name, copy)
        self.assertEqual(jobs.read(folder), source)
        ref = "/jobs/" + copy["id"] + "/reference"
        self.assertEqual(
            self.client.get(ref, params={"sha256": "bad"}).status_code, 409
        )
        (cache / (digest + ".mp4")).write_bytes(b"corrupted")
        self.assertEqual(
            self.client.get(ref, params={"sha256": digest}).content, b"original"
        )
        self.assertEqual(
            self.client.post(url, json={"sha256": digest}).status_code, 422
        )
        self.assertEqual(len(jobs.library()), 2)
        (jobs.directory(copy["id"]) / "reference.mp4").write_bytes(b"edited")
        self.assertEqual(
            self.client.get(ref, params={"sha256": digest}).status_code, 409
        )

    def test_legacy_episode_and_independent_variant(self):
        folder = jobs.directory(self.key)
        source = jobs.read(folder)
        source.pop("title")
        visual = "a" * 64 + ".png"
        (folder / visual).write_bytes(b"fixture portrait")
        source.update(
            status="ready",
            approved=True,
            visual=visual,
            visual_type="portrait",
            has_narration=True,
            narration="private.wav",
            profile_id="private",
            captions=[{"start": 0, "end": 1, "text": "source captions"}],
            checkpoints={"voice": "private"},
            preview_sha256="revision",
            release={"sha256": "revision"},
            provider_id="original-delivery",
        )
        jobs.save(folder, source)
        listing = self.client.get("/jobs").json()["jobs"]
        self.assertEqual(len(listing), 1)
        self.assertTrue(listing[0]["reviewed"])
        self.assertEqual(listing[0]["title"], source["brief"])
        self.assertNotIn("private", str(listing))
        response = self.client.post(
            self.url + "/duplicate", json={"title": "Episode two"}
        )
        self.assertEqual(response.status_code, 201, response.text)
        draft = response.json()
        self.assertNotEqual(draft["id"], self.key)
        self.assertEqual(
            (draft["title"], draft["script"]), ("Episode two", source["script"])
        )
        self.assertEqual(draft["status"], "draft")
        for field in (
            "approved",
            "narration",
            "has_narration",
            "profile_id",
            "captions",
            "checkpoints",
        ):
            self.assertFalse(draft[field], field)
        for field in ("release", "preview_sha256", "provider_id"):
            self.assertNotIn(field, draft)
        variant = jobs.directory(draft["id"])
        self.assertEqual((variant / visual).read_bytes(), b"fixture portrait")
        self.client.put(
            "/jobs/" + draft["id"] + "/script", json={"script": "Another episode."}
        ).raise_for_status()
        self.assertEqual(jobs.read(folder), source)
        self.assertEqual(self.client.get("/jobs").json()["jobs"][0]["id"], draft["id"])
        self.assertEqual(
            self.client.post(self.url + "/duplicate", json={"title": 1}).status_code,
            422,
        )
        (folder / visual).unlink()
        self.assertEqual(self.client.post(self.url + "/duplicate").status_code, 404)
        self.assertEqual(len(jobs.library()), 2)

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
