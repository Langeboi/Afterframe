"""Public downloads use isolated test folders and a synthetic local video."""
import os
import subprocess
import unittest
from pathlib import Path
import tempfile
from unittest.mock import patch
from starlette.testclient import TestClient

import clip_download as clips
import controller
from common import read
import render
import worker
import dashboard
import media
from preferences import Invalid
from test_twitch import Base, make_clip
import twitch
import twitch_edit

YT = "https://youtu.be/0123456789A"
TW = "https://clips.twitch.tv/RareClip"
IG = "https://www.instagram.com/reel/SomePost/"
TT = "https://www.tiktok.com/@player/video/1234567890123456"


class PublicClips(Base):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        path = Path(temp.name)/"test.mp4"
        make_clip(path, seconds=7, size="160x90")
        cls.video = path.read_bytes()

    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(clips.shutil, "disk_usage")).return_value.free = 5*1024**3

    def fake(self, url, site, directory, limit=None):
        if limit:
            self.assertIn("range=30d", url)
            self.assertEqual(limit, 5)
            return [dict(url=TW, language="EN", duration=7, view_count=3),
                    dict(url=TW+"Extra", view_count=50, language="en"),
                    dict(url=TW+"French", language="fr"), dict(url=TW+"Long", duration=420),
                    dict(url="https://localhost/secrets")]
        (directory/"video.mp4").write_bytes(self.video)
        return [dict(title="Great play", channel="Player", uploader="Creator", id="1234567890123456",
                     duration=7, categories=["Game"])]

    def submit(self, **args):
        clips.enqueue(self.state, dict(permission=True, **args))

    def jobs(self):
        return clips.status(self.state)["jobs"]

    def drain(self):
        for _ in range(12):
            if not clips.step(self.state):
                return
        self.fail("Batch did not finish")

    def test_strict_canonical_links(self):
        for link in ("file:///etc/hosts", "http://127.0.0.1/vid", "https://youtube.com@127.0.0.1/watch?v=0123456789A",
                     "https://clips.twitch.tv.bad/RareClip", "https://clips.twitch.tv/../../bad",
                     "https://youtube.com/playlist?list=video", "http://[", "https://twitch.tv/stream", TT+"/more"):
            with self.subTest(link=link), self.assertRaises(Invalid):
                clips.parse_link(link)
        self.assertEqual(clips.parse_link(TW), clips.parse_link("www.twitch.tv/player/clip/RareClip?ref=discard"))
        self.assertEqual(clips.parse_link(YT), clips.parse_link("youtube.com/shorts/0123456789A?si=discard"))
        self.assertEqual(clips.parse_link(IG)["site"], "Instagram")
        self.assertEqual(clips.parse_link(IG), clips.parse_link("instagram.com/player/reel/SomePost/"))
        self.assertEqual(clips.parse_link("https://vm.tiktok.com/ZAbCdef/")["site"], "TikTok")

    def test_no_account_channel_and_links_reach_editor_once(self):
        self.submit(links="\n".join([YT, YT+"?t=20", TW, IG, TT]), channels="@player\nhttps://www.twitch.tv/player/clips?range=7d", period="30d", limit=5)
        with patch.object(clips, "extract", side_effect=self.fake) as run:
            self.drain()
            self.assertEqual(run.call_count, 6)
        self.assertFalse(self.web.calls)
        self.assertEqual(len([j for j in self.jobs() if j["status"]=="ready"]), 5)
        self.assertEqual(self.jobs()[-1]["views"], 50)
        self.assertEqual(twitch.records(self.state)["RareClip"]["clipper"], "Creator")
        jobs = list(media.queue(controller.INBOX, self.state, {}, controller.EXCHANGE))
        self.assertEqual(len(jobs), 5)
        source, key, item = next(j for j in jobs if j[2]["twitch"]["platform"]=="YouTube")
        with patch.object(controller.autopilot, "admission", return_value="existing") as admit:
            info, _ = controller.inspect_source(source, key, item, False)
            admit.assert_not_called()
        self.assertIsNone(info["session"])
        plan = twitch_edit.plan(source, info, [])
        controller.validate(plan, info["duration"], 5)
        published = twitch_edit.publication(plan[0])
        self.assertIn("YouTube", plan[0]["credit"])
        self.assertIn("Player on YouTube", published["description"])
        self.assertNotIn("Twitch", str(published))
        self.submit(links=TW)
        with patch.object(clips, "extract") as run:
            self.drain()
            run.assert_not_called()
        self.assertEqual(self.jobs()[0]["status"], "duplicate")

    @unittest.skipUnless(os.getenv("SMOKE"), "set SMOKE=1 to run FFmpeg")
    def test_video_only_post_becomes_manual_short_without_whisper(self):
        def silent(url, site, directory, limit=None):
            subprocess.run(render.FF+["-f","lavfi","-i","testsrc2=s=160x90:r=25:d=7",
                           "-c:v","libx264",str(directory/"video.mp4")], check=True)
            return [dict(title="A quiet moment", uploader="Creator")]
        self.submit(links=IG)
        with patch.object(clips, "extract", side_effect=silent):
            self.drain()
        self.assertEqual(self.jobs()[0]["status"], "ready", self.jobs())
        (source, key, item), = media.queue(controller.INBOX, self.state, {}, controller.EXCHANGE)
        with patch.dict(render.PROFILE, encoder="x264", threads=2), patch.object(worker, "run_speech") as speech, patch.object(
                worker, "ollama_ready", return_value=False), patch.object(twitch_edit, "facecam", return_value=None):
            controller.process(source, key, item)
        speech.assert_not_called()
        record = read(controller.OUT/key/"episode.json")
        self.assertIsNone(record["session"])
        clip, = record["clips"]
        self.assertIn("Creator on Instagram", clip["description"])
        self.assertEqual(clip["sync"]["count"], 0)

    def test_retry_stop_and_restart(self):
        self.submit(links=YT+"\n"+TW+"\n"+IG)
        with self.assertRaises(Invalid):
            self.submit(links=TT)
        batch = clips.status(self.state)
        batch["jobs"][0]["status"] = "working"
        clips.save(self.state, batch)
        with patch.object(clips, "extract", side_effect=OSError("sensitive")):
            clips.step(self.state)
        self.assertNotIn("sensitive", str(self.jobs()))
        with patch.object(clips, "extract", side_effect=self.fake):
            clips.step(self.state)
            clips.control(self.state, "stop")
            self.assertEqual([j["status"] for j in self.jobs()], ["failed", "ready", "stopped"])
            clips.control(self.state, "retry")
            self.drain()
        self.assertTrue(all(j["status"] == "ready" for j in self.jobs()))

    def test_reject_invalid_media_and_low_disk(self):
        self.submit(links=YT)
        def invalid(*args):
            result = self.fake(*args)
            (args[2]/"video.mp4").write_bytes(b"bad")
            return result
        with patch.object(clips, "extract", side_effect=invalid):
            self.drain()
        self.assertIn("readable", self.jobs()[0]["message"])
        self.assertFalse(twitch.records(self.state))
        self.assertFalse(list(twitch.folder(self.state).iterdir()))
        clips.control(self.state, "retry")
        clips.shutil.disk_usage.return_value.free = 100
        with patch.object(clips, "extract") as run:
            self.drain()
            run.assert_not_called()
        self.assertIn("2 GB", self.jobs()[0]["message"])

    def test_http_download_checks_permission_and_limits(self):
        password = self.root/"password"
        password.write_text("only-for-testing-123456")
        with patch.object(dashboard, "PASSWORD", password), patch.object(dashboard, "PAUSES", {}):
            client = TestClient(dashboard.app)
            self.addCleanup(client.close)
            client.auth = ("admin", "only-for-testing-123456")
            route = "/api/settings/twitch-download"
            self.assertEqual(client.post(route, json={"links": TW}).status_code, 403)
            client.headers["X-Afterframe"] = "console"
            for data in [dict(links=TW), dict(links=TW, permission=1), dict(permission=True,channels="a1\nb2\nc3",limit=100),
                         dict(permission=True, channels="stream", period="invalid"), dict(permission=True, links=YT+"\nexample.com")]:
                self.assertEqual(client.post(route, json=data).status_code, 400)
            result = client.post(route, json=dict(permission=True,links=YT+"?token=drop")).json()["twitch"]
            self.assertFalse(result["connected"])
            self.assertNotIn("token", str(result["batch"]))
            self.assertEqual(result["batch"]["jobs"][0]["status"], "waiting")
            self.assertEqual(client.post("/api/settings/twitch-stop", json={}).status_code, 200)
            self.assertEqual(self.jobs()[0]["status"], "stopped")
