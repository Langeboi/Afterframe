"""Twitch is always faked here. Clip edits run through the real planner and, with SMOKE=1, FFmpeg."""
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import numpy as np

import controller
import dashboard as d
import media
from preferences import Invalid
import render
from render import FF, probe
import twitch
import twitch_edit
import worker
from common import read, write
from starlette.testclient import TestClient

CLIENT = "abcdefghij0123456789abcdefghij"


def make_clip(path, seconds=12, size="640x360"):
    subprocess.run(FF+["-f", "lavfi", "-i", f"testsrc2=s={size}:r=30", "-f", "lavfi", "-i", "sine=frequency=500",
                       "-t", str(seconds), "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(path)], check=True)


class FakeTwitch:
    """Answers the endpoints Solo uses and records each request."""
    def __init__(self):
        self.calls = []
        self.pending = 1
        self.editors = {"1", "2"}
        self.refreshed = 0
        self.video = b""
        self.expired = set()
        self.clips = [self.clip("OwnClip", "1", 20), self.clip("FriendClip", "2", 5000), self.clip("FriendSmall", "2", 900),
                      self.clip("BigClip", "3", 90000), self.clip("Danish", "3", 80000, language="da"),
                      self.clip("TooShort", "3", 70000, duration=4)]
        self.names = {"1": ("me", "Me"), "2": ("friend", "Friend"), "3": ("bigstar", "BigStar")}

    @staticmethod
    def clip(key, owner, views, **extra):
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time()-7200))
        return dict(dict(id=key, broadcaster_id=owner, broadcaster_name={"1": "Me", "2": "Friend", "3": "BigStar"}[owner],
                         creator_name="Viewer", game_id="77", language="en", title="What a save", view_count=views,
                         created_at=stamp, duration=12.0), **extra)

    def fail(self, code, message):
        raise HTTPError("https://twitch", code, message, {}, io.BytesIO(json.dumps(dict(status=code, message=message)).encode()))

    def __call__(self, request, timeout=None):
        if isinstance(request, str):
            return io.BytesIO(self.video)
        url = urlsplit(request.full_url)
        query = parse_qs(url.query)
        form = {k: v[0] for k, v in parse_qs((request.data or b"").decode()).items()}
        self.calls.append((url.path, query, form))
        return io.BytesIO(json.dumps(self.answer(url.path, query, form, request)).encode())

    def answer(self, path, query, form, request):
        if path == "/oauth2/device":
            return dict(device_code="device", user_code="ABCD-EFGH", expires_in=1800, interval=5,
                        verification_uri="https://www.twitch.tv/activate?device-code=ABCDEFGH")
        if path == "/oauth2/token":
            if form["grant_type"] == "refresh_token":
                if form["refresh_token"] != f"refresh{self.refreshed}":
                    self.fail(400, "Invalid refresh token")
                self.refreshed += 1
            elif self.pending:
                self.pending -= 1
                self.fail(400, "authorization_pending")
            return dict(access_token=f"access{self.refreshed}", refresh_token=f"refresh{self.refreshed}", expires_in=14400)
        token = request.get_header("Authorization").split()[-1]
        if token in self.expired:
            self.fail(401, "Invalid OAuth token")
        if path == "/oauth2/validate":
            return {}
        if path == "/helix/users":
            wanted = query.get("login", []), query.get("id", [])
            rows = [dict(id=k, login=a, display_name=b) for k, (a, b) in self.names.items()]
            return dict(data=[r for r in rows if r["login"] in wanted[0] or r["id"] in wanted[1]] if query else rows[:1])
        if path == "/helix/games/top":
            return dict(data=[dict(id="77", name="Rocket League")])
        if path == "/helix/games":
            return dict(data=[dict(id="77", name="Rocket League")] if "77" in query.get("id", []) or "Rocket League" in query.get("name", []) else [])
        if path == "/helix/clips":
            rows = [c for c in self.clips if c["id"] in query.get("id", []) or c["broadcaster_id"] in query.get("broadcaster_id", [])
                    or c["game_id"] in query.get("game_id", [])]
            return dict(data=sorted(rows, key=lambda c: -c["view_count"]), pagination={})
        if path == "/helix/clips/downloads":
            if query["broadcaster_id"][0] not in self.editors:
                self.fail(403, "The user is not an editor")
            return dict(data=[dict(clip_id=query["clip_id"][0], landscape_download_url="https://production.assets.clips.twitchcdn.net/x.mp4",
                                   portrait_download_url=None)])
        raise AssertionError(path)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        paths = {}
        for name in ("STATE", "EXCHANGE", "INBOX", "OUT"):
            paths[name] = self.root/name.lower()
            paths[name].mkdir()
        (self.root/"credentials").mkdir()
        self.state = paths["STATE"]
        for module in (controller, d):
            self.enterContext(patch.multiple(module, **paths))
        self.enterContext(patch.object(twitch, "EXCHANGE", paths["EXCHANGE"]))
        self.enterContext(patch.object(twitch.youtube, "DIRECTORY", self.root/"credentials"))
        self.enterContext(patch.dict(os.environ, STATE=str(self.state), SETTLE_SECONDS="0", LIBRARY_SCAN_SECONDS="0", UPLOAD_MODE="off"))
        self.enterContext(patch.dict(worker.SETTINGS, clear=True))
        self.web = self.enterContext(patch.object(twitch, "urlopen", FakeTwitch()))

    def connect(self):
        self.web.pending = 0
        twitch.begin(CLIENT)
        self.assertTrue(twitch.poll(self.state))

    def options(self, **values):
        write(self.state/"twitch-settings.json", twitch.validate(dict(twitch.defaults(), **values)))


class Account(Base):
    def test_sign_in_waits_for_approval(self):
        with self.assertRaises(Invalid):
            twitch.begin("https://dev.twitch.tv")
        twitch.begin(" "+CLIENT+" ")
        self.assertEqual(twitch.status(self.state)["flow"]["code"], "ABCD-EFGH")
        self.assertNotIn("device", str(twitch.status(self.state)["flow"].values()).replace("device-code", ""))
        self.assertFalse(twitch.poll(self.state))
        self.assertTrue(twitch.poll(self.state))
        info = twitch.status(self.state)
        self.assertEqual((info["connected"], info["login"], info["flow"]), (True, "me", None))
        self.assertNotIn("access0", str(info))
        self.assertNotIn("refresh0", str(info))
        self.assertEqual((twitch.youtube.DIRECTORY/"twitch.json").stat().st_mode & 0o777, 0o600)
        twitch.disconnect(self.state)
        self.assertFalse(twitch.status(self.state)["connected"])

    def test_expired_token_is_replaced_once(self):
        self.connect()
        self.web.expired.add("access0")
        twitch.api("games/top", first=1)
        self.assertEqual(twitch.account()["refresh"], "refresh1")
        data = twitch.account()
        twitch.save_account(dict(data, expires=time.time()-5, refresh="already-used"))
        with self.assertRaisesRegex(Invalid, "Connect Twitch again"):
            twitch.session()
        self.assertFalse(twitch.account())

    def test_settings(self):
        data = twitch.validate(dict(twitch.defaults(), approved=["https://www.twitch.tv/Friend", "@friend", " "], games=["Rocket League"]))
        self.assertEqual(data["approved"], ["friend"])
        for bad in (dict(every=0), dict(perDay=26), dict(minViews=True), dict(watch=["no spaces allowed"]), dict(games=["<b>"]), dict(extra=1)):
            with self.assertRaises(Invalid):
                twitch.validate({**twitch.defaults(), **bad})


class Collecting(Base):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.file = Path(cls.folder.name)/"clip.mp4"
        make_clip(cls.file)

    def setUp(self):
        super().setUp()
        self.web.video = self.file.read_bytes()

    def saved(self):
        return {k: v["status"] for k, v in twitch.records(self.state).items()}

    def test_only_approved_channels_download(self):
        self.connect()
        self.options(approved=["friend"])
        self.assertEqual(twitch.run(self.state), 3)
        # Danish and too short clips are left out. The big streamer's clip is listed, not fetched.
        self.assertEqual(self.saved(), dict(OwnClip="ready", FriendClip="ready", FriendSmall="ready", BigClip="new"))
        asked = {q["broadcaster_id"][0] for path, q, _ in self.web.calls if path == "/helix/clips/downloads"}
        self.assertEqual(asked, {"1", "2"})
        info = twitch.status(self.state)
        self.assertEqual([c["id"] for c in info["clips"]], ["BigClip"])
        self.assertFalse(info["clips"][0]["auto"])
        jobs = list(media.queue(controller.INBOX, self.state, {}, controller.EXCHANGE))
        self.assertEqual({key for _, key, _ in jobs}, {r["key"] for r in info["recent"]})
        self.assertEqual({item["kind"] for _, _, item in jobs}, {"twitch"})
        # A second search neither repeats nor forgets them.
        self.assertEqual(twitch.run(self.state), 0)
        self.assertEqual(self.saved()["FriendClip"], "ready")

    def test_clips_can_be_queued_while_a_movie_is_running(self):
        (controller.INBOX/"Long Movie (2020).mp4").touch()
        started = []
        overtaken = []
        with patch.dict(os.environ, LIBRARY_SCAN_SECONDS="3600"):
            def process(path, key, item, admitted):
                started.append(item["kind"])
                if len(started) > 1:
                    (controller.OUT/key).mkdir()
                    return
                # The controller is busy, so nothing rescans the library.
                self.connect()
                self.options(approved=["friend"])
                twitch.run(self.state)
                rows = media.catalog(controller.INBOX, self.state)["items"]
                clips = [k for k, v in rows.items() if v["kind"] == "twitch"]
                self.assertEqual(len(clips), 3)
                self.assertTrue(admitted())
                media.prioritize(self.state, controller.EXCHANGE, controller.OUT, rows, clips[0], False)
                self.assertEqual(media.priority(self.state)["keys"], [clips[0]])
                media.prioritize(self.state, controller.EXCHANGE, controller.OUT, rows, clips[1], False, "clips")
                self.assertEqual(set(media.priority(self.state)["front"]), set(clips))
                overtaken.append(not admitted())
            seen = {}
            with patch.object(controller, "process", side_effect=process):
                controller.tick(seen)
                self.assertEqual(overtaken, [True])
                controller.tick(seen)
        self.assertEqual(started, ["movie", "twitch"])
        movie = next(k for k, v in media.catalog(controller.INBOX, self.state)["items"].items() if v["kind"] == "movie")
        with self.assertRaises(Invalid):
            media.prioritize(self.state, controller.EXCHANGE, controller.OUT, media.catalog(controller.INBOX, self.state)["items"], movie, False, "clips")
        # A removed clip leaves the queue at once too.
        next(twitch.folder(self.state).glob("*.mp4")).unlink()
        self.assertEqual(sum(v["kind"] == "twitch" for v in media.catalog(controller.INBOX, self.state)["items"].values()), 2)

    def test_daily_limit_takes_the_most_popular_first(self):
        self.connect()
        self.options(approved=["friend"], perDay=1)
        self.assertEqual(twitch.run(self.state), 1)
        self.assertEqual(self.saved()["FriendClip"], "ready")
        self.assertEqual(twitch.run(self.state), 0)
        self.options(approved=["friend"], perDay=0)
        self.assertEqual(twitch.run(self.state), 0)

    def test_missing_permission_is_explained_and_retried(self):
        self.connect()
        self.options(approved=["bigstar"])
        twitch.run(self.state)
        self.assertIn("BigStar has not made", twitch.records(self.state)["BigClip"]["error"])
        self.web.editors.add("3")
        twitch.run(self.state)
        self.assertEqual(self.saved()["BigClip"], "ready")

    def test_unknown_names_are_reported(self):
        self.connect()
        self.options(watch=["nobody_here"], games=["Rocket Leage"])
        twitch.run(self.state)
        self.assertEqual(twitch.status(self.state)["missing"], ["nobody_here", "Rocket Leage"])

    def test_offline_search_is_reported(self):
        self.connect()
        with patch.object(twitch, "urlopen", side_effect=OSError("offline")):
            twitch.run(self.state)
        info = twitch.status(self.state)
        self.assertIn("could not be reached", info["error"])
        self.assertFalse(info["running"])
        self.assertLess(info["next"], time.time()+3700)

    def test_finished_sources_are_tidied(self):
        self.connect()
        self.options(approved=["friend"], perDay=1)
        twitch.run(self.state)
        rows = twitch.records(self.state)
        rows["FriendClip"]["ready"] -= twitch.KEEP_SOURCE+5
        twitch.save_records(self.state, rows)
        path = twitch.folder(self.state)/"FriendClip.mp4"
        twitch.tidy(self.state)
        self.assertTrue(path.exists())   # Not edited yet.
        job = twitch.EXCHANGE/rows["FriendClip"]["key"]
        job.mkdir()
        write(job/"done.json", {})
        twitch.tidy(self.state)
        self.assertFalse(path.exists())
        self.assertEqual(self.saved()["FriendClip"], "done")

    def test_dashboard(self):
        password = self.root/"password"
        password.write_text("only-for-testing-123456")
        with patch.object(d, "PASSWORD", password), patch.object(d, "PAUSES", {}):
            client = TestClient(d.app)
            self.addCleanup(client.close)
            client.auth = ("admin", "only-for-testing-123456")
            url = "/api/twitch/BigClip?permission=yes"
            self.assertEqual(client.post(url, content=b"x").status_code, 403)
            client.headers["X-Afterframe"] = "console"
            self.assertEqual(client.get("/twitch.js").status_code, 200)
            send = lambda op, **data: client.post("/api/settings/twitch-"+op, json=data)
            self.assertEqual(send("run").status_code, 400)
            self.assertEqual(send("connect", client="nope").status_code, 400)
            self.assertEqual(send("connect", client=CLIENT).json()["twitch"]["flow"]["code"], "ABCD-EFGH")
            self.connect()
            self.assertEqual(send("settings", **dict(twitch.defaults(), every=99)).status_code, 400)
            self.assertEqual(send("settings", **dict(twitch.defaults(), every=12)).json()["twitch"]["config"]["every"], 12)
            for bad in ("https://example.com/BigClip", "https://clips.twitch.tv/", None):
                self.assertEqual(send("add", url=bad).status_code, 400)
            added = send("add", url="https://www.twitch.tv/bigstar/clip/BigClip?x=1").json()["twitch"]
            self.assertEqual(added["clips"][0]["title"], "What a save")
            self.assertEqual(client.post("/api/twitch/BigClip", content=self.web.video).status_code, 400)
            self.assertEqual(client.post("/api/twitch/Unknown1?permission=yes", content=self.web.video).status_code, 400)
            self.assertIn("readable", client.post(url, content=b"not a video").json()["error"])
            with patch.object(twitch, "MAX_BYTES", 1000):
                self.assertEqual(client.post(url, content=self.web.video).status_code, 413)
            rows = twitch.records(self.state)
            rows["BigClip"]["seconds"] = 40
            twitch.save_records(self.state, rows)
            self.assertIn("right file", client.post(url, content=self.web.video).json()["error"])
            rows["BigClip"]["seconds"] = 12
            twitch.save_records(self.state, rows)
            done = client.post(url, content=self.web.video)
            self.assertEqual(done.json()["twitch"]["recent"][0]["how"], "Added by hand")
            self.assertEqual(client.post(url, content=self.web.video).status_code, 400)
            self.assertEqual([p.suffix for p in sorted(twitch.folder(self.state).iterdir())], [".json", ".mp4"])
            self.assertEqual(send("hide", clip="BigClip").status_code, 400)
            media.catalog(d.INBOX, self.state, refresh=True)
            job = client.get("/api/state").json()["jobs"][0]
            self.assertEqual((job["kind"], job["origin"]), ("twitch", "twitch"))


class Editing(Base):
    SOURCE = dict(id="FriendClip", url="https://clips.twitch.tv/FriendClip", title="What a save", streamer="Friend", login="friend",
                  clipper="Viewer", game="Rocket League", views=5000, created=0)

    def words(self):
        text = "Wait he is going for it no way he actually saved that oh my god".split()
        return [[1+i*.4, 1.35+i*.4, w] for i, w in enumerate(text)]

    def test_plan_is_valid_with_and_without_speech(self):
        info = dict(twitch=self.SOURCE, duration=12.0)
        def writer(task, payload, schema):
            return dict(title="Friend saves it at the last second", headline="No way he saved that", description="Friend goes for the save and actually saved it.")
        with patch.object(twitch_edit, "loudest", return_value=6.2):
            spoken = twitch_edit.plan(Path("x"), info, self.words(), writer)
            silent = twitch_edit.plan(Path("x"), info, [], None)
        for plan in (spoken, silent):
            controller.validate(plan, 12.0, twitch_edit.SHORTEST)
            self.assertEqual((plan[0]["start"], plan[0]["end"]), (0, 12.0))
            self.assertEqual(plan[0]["credit"], "twitch.tv/friend")
        self.assertEqual(spoken[0]["edit"]["turn"], 6.2)
        text = twitch_edit.publication(spoken[0])
        for part in ("Clip from Friend on Twitch · Rocket League", self.SOURCE["url"], "https://www.twitch.tv/friend", "Clipped by Viewer"):
            self.assertIn(part, text["description"])

    def test_invented_or_failing_text_keeps_the_twitch_title(self):
        wild = dict(title="Friend wins $90000 in Paris tonight", headline="He wins $90000", description="Friend wins 90000 dollars in Paris with Messi.")
        for writer in (lambda *a: wild, lambda *a: {}, unittest.mock.Mock(side_effect=OSError("down"))):
            text = twitch_edit.wording(self.SOURCE, self.words(), writer)
            self.assertEqual(text["title"], "What a save")
            self.assertNotIn("90000", str(text))

    def test_facecam_is_steady_small_and_off_centre(self):
        cam = [[(.12+i*.001, .2, .06)] for i in range(12)]
        self.assertIsNotNone(twitch_edit.steady_face(cam))
        self.assertIsNone(twitch_edit.steady_face([[(.5, .4, .2)]]*12))
        self.assertIsNone(twitch_edit.steady_face([[(.1+.07*i, .2, .06)] for i in range(12)]))
        self.assertIsNone(twitch_edit.steady_face(cam[:3]+[[]]*9))

    def test_camera_crop_stays_inside_the_overlay(self):
        rng = np.random.default_rng(3)
        frames = rng.integers(60, 200, (12, 540, 960)).astype(np.uint8)
        frames[:, 20:200, 20:340] = 235      # A bright webcam box over a moving game.
        x, y, w, h = twitch_edit.camera(frames, (.18, .19, .06), 16/9)
        self.assertGreaterEqual(x*960, 19)
        self.assertGreaterEqual(y*540, 19)
        self.assertLessEqual((x+w)*960, 341)
        self.assertLessEqual((y+h)*540, 201)
        self.assertAlmostEqual(w*960/(h*540), 1080/640, delta=.02)

    @unittest.skipUnless(os.getenv("SMOKE"), "set SMOKE=1 to run FFmpeg")
    def test_clip_becomes_a_short(self):
        library = twitch.folder(self.state)
        source = library/"FriendClip.mp4"
        make_clip(source)
        write(library/"FriendClip.json", self.SOURCE)
        def speech(job, *_):
            write(job/"words.json", self.words())
        for box in (None, (.02, .05, .3, .3161)):
            with self.subTest(facecam=bool(box)), patch.dict(render.PROFILE, encoder="x264", threads=4, device="cpu", speech="tiny"), \
                    patch.object(worker, "run_speech", side_effect=speech), \
                    patch.object(worker, "ollama_ready", side_effect=ConnectionRefusedError), \
                    patch.object(twitch_edit, "facecam", return_value=box):
                (path, key, item), = media.queue(controller.INBOX, self.state, {}, controller.EXCHANGE)
                controller.process(path, key, item)
                record = read(controller.OUT/key/"episode.json")
                clip, = record["clips"]
                file = controller.OUT/key/clip["file"]
                info = probe(file)
                video = next(s for s in info["streams"] if s["codec_type"] == "video")
                self.assertEqual((video["width"], video["height"]), (1080, 1920))
                self.assertAlmostEqual(float(info["format"]["duration"]), 12, delta=.6)
                self.assertIn("Clip from Friend on Twitch", clip["description"])
                self.assertEqual(twitch.youtube.destination(record), "twitch")
                shutil.rmtree(controller.OUT/key)
                shutil.rmtree(controller.EXCHANGE/key)
                for old in self.state.glob(key+"*"):
                    old.unlink()


if __name__ == "__main__":
    unittest.main()
