"""Automatic public clip discovery with no Twitch credentials or live network."""
from datetime import datetime, timezone
import time
from unittest.mock import Mock, patch
from starlette.testclient import TestClient

import clip_discovery as auto
import clip_download as clips
import controller
import dashboard
import media
from preferences import Invalid
from test_twitch import Base, make_clip
import twitch


def listing(slug="PlayOne", login="player", owner="123", age=300, **fields):
    created = datetime.fromtimestamp(time.time()-age, timezone.utc).isoformat()
    return dict(dict(slug=slug, title="Last second save", language="EN", createdAt=created, viewCount=2000,
                     durationSeconds=15, broadcaster=dict(id=owner, login=login), game=dict(name="Game")), **fields)


class Discovery(Base):
    def setUp(self):
        super().setUp()
        self.space = self.enterContext(patch.object(auto.shutil, "disk_usage")).return_value
        self.space.free = 5*1024**3
        self.config = dict(auto.DEFAULTS, permission=True, enabled=True, perDay=1, sources="")

    def search(self, *rows):
        auto.configure(self.state, self.config)
        with patch.object(auto, "directory", return_value=(rows, [])):
            self.assertTrue(auto.tick(self.state))

    def test_requires_opt_in_and_valid_sources(self):
        self.assertFalse(auto.tick(self.state))
        with self.assertRaises(Invalid):
            auto.request(self.state)
        for settings in (dict(permission=1), dict(scope="channels"), dict(scope="games"),
                         dict(scope="channels", sources="https://example.org/bad"), dict(period="all"),
                         dict(every=0), dict(perDay=True), dict(perDay=26), dict(minSeconds=4)):
            with self.subTest(settings), self.assertRaises(Invalid):
                auto.configure(self.state, dict(self.config, **settings))
        self.assertFalse(auto.status(self.state)["config"]["enabled"])
        cfg = auto.validate(dict(self.config, scope="channels", sources="@Player\ntwitch.tv/Player/clips"))
        self.assertEqual(cfg["sources"], ["player"])
        cfg = auto.validate(dict(self.config, scope="games", sources="Just Chatting\nGame"))
        self.assertEqual(cfg["sources"], ["Just Chatting", "Game"])

    def test_rank_filters_and_diversity(self):
        rows = [listing(), listing(), listing("Again", viewCount=1500), listing("Other", "next", "456", viewCount=800),
                listing("Hidden"), listing("Saved"), listing("Old", age=auto.DAY+10), listing("Brief", durationSeconds=6),
                listing("Danish", language="da"), listing("Quiet", viewCount=499), listing("../bad"), {}]
        saved = dict(Hidden=dict(status="hidden"), Saved=dict(status="ready"))
        jobs = auto.ranked(rows, self.config, saved, time.time())
        self.assertEqual([j["id"] for j in jobs], ["PlayOne", "Other", "Again"])
        cfg = dict(self.config, scope="channels", sources=["next"])
        self.assertEqual([j["id"] for j in auto.ranked(rows, cfg, saved, time.time())], ["Other"])

    def test_persistent_limit_editor_credit_and_manual_review(self):
        self.search(listing(), listing("Extra", viewCount=800))
        self.assertEqual(auto.status(self.state)["remaining"], 2)
        def extract(url, site, directory):
            make_clip(directory/"video.mp4", 7, "160x90")
            return [dict(channel_id="123", channel="Player", uploader="Creator", duration=7)]
        with patch.object(clips, "extract", side_effect=extract):
            self.assertTrue(auto.tick(self.state))
        self.assertFalse(self.web.calls)
        self.assertEqual(clips.status(self.state)["jobs"], [])
        row = twitch.records(self.state)["PlayOne"]
        self.assertEqual((row["how"], row["clipper"], row["game"]), ("Twitch discovery", "Creator", "Game"))
        (source, key, item), = media.queue(controller.INBOX, self.state, {}, controller.EXCHANGE)
        self.assertTrue(item["twitch"]["imported"])
        with patch.object(controller.autopilot, "admission", return_value="existing") as admit:
            info, _ = controller.inspect_source(source, key, item, False)
            admit.assert_not_called()
        self.assertIsNone(info["session"])
        auto.configure(self.state, dict(enabled=False))
        auto.configure(self.state, self.config)
        auto.request(self.state)
        self.assertFalse(auto.tick(self.state))
        status = auto.status(self.state)
        self.assertEqual(status["today"], 1)
        self.assertEqual(status["next"], row["ready"]+auto.DAY)
        with patch.object(auto.time, "time", return_value=status["next"]+1), patch.object(
                auto, "directory", return_value=([], [])):
            self.assertTrue(auto.tick(self.state))
            self.assertEqual(auto.status(self.state)["today"], 0)

    def test_switching_off_during_search_discards_selection(self):
        def stop(config):
            auto.configure(self.state, dict(enabled=False))
            return [listing()], []
        auto.configure(self.state, self.config)
        with patch.object(auto, "directory", side_effect=stop):
            auto.tick(self.state)
        self.assertFalse(auto.tick(self.state))
        self.assertEqual(auto.status(self.state)["remaining"], 0)

    def test_hidden_and_changed_broadcaster(self):
        self.search(listing(), listing("Next", viewCount=800))
        twitch.save_records(self.state, dict(PlayOne=dict(status="hidden")))
        with patch.object(clips, "extract") as extract:
            auto.tick(self.state)
            extract.assert_not_called()
        def changed(url, site, directory):
            (directory/"video.mp4").write_bytes(b"unexpected owner")
            return [dict(channel_id="456", channel="NewOwner")]
        with patch.object(clips, "extract", side_effect=changed):
            auto.tick(self.state)
        self.assertIn("broadcaster", auto.status(self.state)["error"])
        self.assertEqual(list(twitch.records(self.state)), ["PlayOne"])

    def test_retry_backoff_and_storage_check(self):
        auto.configure(self.state, self.config)
        with patch.object(auto, "directory", side_effect=OSError("private detail")) as query:
            self.space.free = 100
            auto.tick(self.state)
            query.assert_not_called()
            self.assertIn("2 GB", auto.status(self.state)["error"])
            self.space.free = 5*1024**3
            auto.request(self.state)
            auto.tick(self.state)
            self.assertFalse(auto.tick(self.state))
            status = auto.status(self.state)
            self.assertGreater(status["next"], time.time()+3500)
            self.assertNotIn("private detail", str(status))
            query.assert_called_once()

    def test_manual_downloads_have_priority(self):
        stop = Mock()
        stop.is_set.side_effect = [False, True]
        with patch.object(clips, "step", return_value=True), patch.object(auto, "tick") as tick:
            auto.monitor(stop, self.state)
            tick.assert_not_called()

    def test_dashboard_controls(self):
        password = self.root/"password"
        password.write_text("only-for-testing-123456")
        with patch.object(dashboard, "PASSWORD", password), patch.object(dashboard, "PAUSES", {}):
            client = TestClient(dashboard.app)
            self.addCleanup(client.close)
            client.auth = ("admin", password.read_text())
            route = "/api/settings/twitch-discovery"
            self.assertEqual(client.post(route, json=self.config).status_code, 403)
            client.headers["X-Afterframe"] = "console"
            self.assertEqual(client.post(route, json={}).status_code, 400)
            status = client.post(route, json=self.config).json()["twitch"]["discovery"]
            self.assertTrue(status["config"]["enabled"])
            self.assertNotIn("pending", status)
            self.assertEqual(client.post("/api/settings/twitch-discover-now", json={}).status_code, 200)
            self.assertEqual(client.post(route, json=dict(enabled=False)).status_code, 200)
            self.assertFalse(auto.status(self.state)["config"]["enabled"])
