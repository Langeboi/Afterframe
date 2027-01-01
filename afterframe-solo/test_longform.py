"""Long videos with stand-ins for the language, picture and voice models. FFmpeg and the files are real."""
from contextlib import ExitStack
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import time
from unittest import TestCase, skipUnless
from unittest.mock import patch
import urllib.error
import urllib.request
import wave

from PIL import Image

from common import read, write
import controller
import longform as lf
import longform_run as run
import longform_video as video
import longform_writer as writer
import preferences
import resources

sys.path.insert(0, str(Path(__file__).with_name("studio")))
import server as studio_server  # noqa: E402


def recording(seconds):
    data = io.BytesIO()
    with wave.open(data, "wb") as f:
        f.setparams((1, 2, 24000, 0, "NONE", ""))
        f.writeframes((b"\x10\x20"*12+b"\xf0\xe0"*12)*int(1000*seconds))
    return data.getvalue()


class FakeStudio:
    """Answers at once and remembers what it was asked."""
    def __init__(self):
        self.calls, self.fail, self.released, self.hook = [], {}, 0, None

    def make(self, kind, body, note, check):
        check()
        self.calls.append((kind, body))
        if self.hook:
            self.hook(kind, body)
        if self.fail.get(kind, 0):
            self.fail[kind] -= 1
            raise RuntimeError(f"No {kind} today")
        if kind == "speak":
            return recording(1), dict(seconds=1.0)
        data = io.BytesIO()
        Image.new("RGB", (body["width"], body["height"]), (len(self.calls)*9 % 255, 90, 60)).save(data, "PNG")
        return data.getvalue(), {}

    def release(self):
        self.released += 1

    def count(self, kind):
        return sum(k == kind for k, _ in self.calls)


def fake_ask(name, prompt, schema, tokens=0, warmth=0, style=""):
    fields = set(schema["required"])
    if fields == {"title", "chapters"}:
        return dict(title="The flower that cost a house", chapters=[dict(title="Snow", beats=["A bulb is sold."]), dict(title="Crash", beats=["Nobody bids."])])
    if fields == {"lines"}:
        chapter = "Snow" if '"Snow"' in prompt else "Crash"
        return dict(lines=[f"{chapter} line number {n} tells the people of Haarlem something quite new today." for n in range(7)])
    if fields == {"world", "people", "objects"}:
        return dict(world="Holland in 1637.", people=[dict(name="the merchant", looks="a black hat"), dict(name="weaver", looks="a grey cap")],
                    objects=[dict(name="tulip root", looks="a brown onion-shaped root")])
    if fields == {"pictures"}:
        lines = [x for x in prompt.splitlines() if x[:1].isdigit() and ". " in x[:4]]
        return dict(pictures=[dict(number=n, shot=f"The merchant holds the tulip root {n}.", who=["merchant"], label="Haarlem, 1637" if n == 1 else "") for n in range(1, len(lines)+1)])
    if fields == {"doubts"}:
        return dict(doubts=[dict(number=2, reason="The year is not in the facts")])
    if fields == {"title", "description"}:
        return dict(title="Video title", description="What it is about.")
    if fields == {"line"}:
        return dict(line="A better line.")
    if fields == {"facts"}:
        return dict(facts=["Tulips were sold in 1637."])
    raise AssertionError(fields)


class Base(TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(TemporaryDirectory()))
        self.state, self.out, self.exchange = root/"state", root/"out", root/"work"
        for path in (self.state, self.out, self.exchange):
            path.mkdir()
        self.studio = FakeStudio()
        for target, name, value in ((run, "studio", self.studio), (run, "EXCHANGE", self.exchange), (run.Turns, "spent", 0.0), (run.Turns, "shorts", False),
                                    (run.Turns, "begun", set()), (writer, "ask", fake_ask), (writer, "ready", lambda *_: None), (writer, "release", lambda *_: None),
                                    (controller, "STATE", self.state), (controller, "EXCHANGE", self.exchange)):
            stack.enter_context(patch.object(target, name, value))
        stack.enter_context(patch.dict(resources.PROFILE, dict(encoder="x264", llm="qwen3:4b")))

    def story(self, script="# One\nFirst line here. \n\nSecond line here.\n\nThird line here.", **data):
        story = lf.create(self.state, dict(title="Tulips", topic="Tulip mania", script=script, **data))
        self.sid = story["id"]
        with lf.editing(self.state, self.sid) as story:
            story["settings"]["lookup"] = "off"
            story["cast"] = [dict(id="c1", kind="person", name="merchant", looks="a black hat", picture=None),
                             dict(id="c2", kind="thing", name="tulip root", looks="a brown root", picture=None)]
            for item in story["scenes"]:
                item.update(shot="The merchant stands in the snow.", who=["c1"])
            if story["scenes"]:
                story["scenes"][0]["who"] = ["c1", "c2"]
        return story

    def now(self):
        return lf.load(self.state, self.sid)

    def ids(self):
        return [s["id"] for s in self.now()["scenes"]]

    def do(self, kind, **data):
        lf.request(self.state, self.sid, dict(kind=kind, **data))
        run.work(self.state, self.out)
        return self.now()


class Editing(Base):
    def test_script_is_split_into_lines_that_fit_a_picture(self):
        rows = lf.pieces("# Start\nOne short sentence. "+"This sentence has exactly eight words in it. "*3+"\n# End\nLast one.")
        self.assertEqual([r[0] for r in rows], ["Start"]*(len(rows)-1)+["End"])
        self.assertTrue(all(len(r[1].split()) <= 24 for r in rows))
        self.assertEqual(" ".join(r[1] for r in rows).split(), ("One short sentence. "+"This sentence has exactly eight words in it. "*3+"Last one.").split())

    def test_an_edit_only_marks_what_it_affects(self):
        self.story()
        self.do("full")
        first, second, third = self.ids()

        def states():
            story = self.now()
            return [(lf.voice_state(story, s), lf.picture_state(story, s)) for s in story["scenes"]]
        self.assertEqual(states(), [("ready", "ready")]*3)
        with lf.editing(self.state, self.sid) as story:
            lf.edit_scene(story, first, dict(line="Changed words."))
            lf.edit_scene(story, second, dict(shot="Another place."))
            lf.edit_scene(story, third, dict(pause=1.5, label="HERE"))
        self.assertEqual(states(), [("changed", "ready"), ("ready", "changed"), ("ready", "ready")])
        self.assertTrue(lf.detail(self.state, self.sid)["videos"]["full"]["changed"])
        before = len(self.studio.calls)
        self.do("full")
        self.assertEqual([k for k, _ in self.studio.calls[before:]], ["speak", "draw"])
        self.assertFalse(lf.detail(self.state, self.sid)["videos"]["full"]["changed"])

    def test_approved_pictures_are_kept_until_asked_for(self):
        self.story()
        self.do("full")
        first = self.ids()[0]
        with lf.editing(self.state, self.sid) as story:
            lf.edit_scene(story, first, dict(ok=dict(picture=True)))
            story["settings"]["look"] = "Pencil."
        before = self.studio.count("draw")
        # The new look also makes the line-up outdated, which every other picture copies from.
        self.do("full")
        self.assertEqual(self.studio.count("draw")-before, 3)
        self.assertEqual(len(self.now()["scenes"][0]["takes"]), 1)
        self.do("picture", scenes=[first], count=2)
        story = self.now()
        self.assertEqual((len(story["scenes"][0]["takes"]), story["scenes"][0]["pick"]), (3, 2))

    def test_scenes_split_join_and_move(self):
        self.story()
        first, second, third = self.ids()
        with lf.editing(self.state, self.sid) as story:
            lf.arrange(story, "split", first, dict(at=5))
            self.assertEqual([s["line"] for s in story["scenes"][:2]], ["First", "line here."])
            lf.arrange(story, "join", first, {})
            self.assertEqual(story["scenes"][0]["line"], "First line here.")
            lf.arrange(story, "move", first, dict(by=1))
            self.assertEqual([s["id"] for s in story["scenes"]], [second, first, third])
            for op, target, data in (("move", second, dict(by=-1)), ("split", first, dict(at=0)), ("join", third, {}), ("move", "s99", dict(by=1))):
                with self.assertRaises(preferences.Invalid):
                    lf.arrange(story, op, target, data)

    def test_bad_values_are_refused_and_nothing_is_saved(self):
        self.story()
        before = self.now()
        for change in (dict(settings=dict(minutes=99)), dict(settings=dict(voice="nobody")), dict(settings=dict(extra=1)), dict(id="x"), dict(sheet=4)):
            with self.assertRaises(preferences.Invalid), lf.editing(self.state, self.sid) as story:
                lf.save(story, change)
        for name in ("../queue.json", "story.json", "picture-s1-xx.jpg", ".lock"):
            with self.assertRaises(preferences.Invalid):
                lf.asset(self.state, self.sid, name)
        for sid in ("../state", "story-zzzzzzzz", "story-00000000"):
            with self.assertRaises(preferences.Invalid):
                lf.load(self.state, sid)
        self.assertEqual(self.now(), before)

    def test_new_story_copies_settings(self):
        story = self.story()
        with lf.editing(self.state, self.sid) as story:
            story["settings"].update(voice="grandpa", world="Holland")
        other = lf.create(self.state, dict(topic="Wall Street", **{"from": self.sid}))
        self.assertEqual((other["settings"]["voice"], other["settings"]["world"]), ("grandpa", ""))


class Writing(Base):
    def test_topic_to_reviewable_script(self):
        self.sid = lf.create(self.state, dict(topic="Tulip mania", notes="Tulips were sold.", minutes=1))["id"]
        with lf.editing(self.state, self.sid) as story:
            story["settings"]["lookup"] = "off"
        story = self.do("script")
        self.assertIsNone(story["problem"])
        self.assertEqual({s["chapter"] for s in story["scenes"]}, {"Snow", "Crash"})
        self.assertTrue(all(s["shot"] and s["who"] == [story["cast"][0]["id"], story["cast"][2]["id"]] for s in story["scenes"]))
        self.assertEqual([c["name"] for c in story["cast"]], ["merchant", "weaver", "tulip root"])
        self.assertEqual(story["scenes"][1]["doubt"], "The year is not in the facts")
        self.assertEqual((story["publish"]["title"], story["title"], story["draft"]), ("Video title", "The flower that cost a house", None))
        self.assertIn("1637", story["facts"])
        # A second script keeps the first one for a change of mind.
        first = [s["id"] for s in story["scenes"]]
        story = self.do("script")
        self.assertNotEqual([s["id"] for s in story["scenes"]], first)
        with lf.editing(self.state, self.sid) as story:
            lf.save(story, dict(restore=True))
        self.assertEqual(self.ids(), first)

    def test_stopped_script_continues_where_it_was(self):
        self.sid = lf.create(self.state, dict(topic="Tulip mania", minutes=1))["id"]
        with lf.editing(self.state, self.sid) as story:
            story["settings"]["lookup"] = "off"
        written = []

        def ask(name, prompt, schema, *rest, **more):
            if schema["required"] == ["lines"]:
                written.append(prompt)
                if len(written) == 1:
                    lf.stop(self.state, self.sid)
            return fake_ask(name, prompt, schema)
        with patch.object(writer, "ask", ask):
            story = self.do("script")
            done, count = story["draft"]["done"], len(story["scenes"])
            self.assertTrue(story["draft"] and count)
            story = self.do("script")
        self.assertIsNone(story["draft"])
        self.assertEqual(len({s["line"] for s in story["scenes"]}), len(story["scenes"]))
        self.assertEqual(done, 1)
        self.assertGreater(len(story["scenes"]), count)

    def test_without_a_model_the_reason_is_shown(self):
        self.story()
        with patch.object(writer, "ready", side_effect=writer.NoWriter("Paste your own script")):
            story = self.do("rewrite", scenes=[self.ids()[0]], note="shorter")
        self.assertEqual(story["problem"]["reason"], "Paste your own script")
        story = self.do("rewrite", scenes=[self.ids()[0]], note="shorter")
        self.assertEqual((story["scenes"][0]["line"], story["problem"]), ("A better line.", None))


class Making(Base):
    def test_full_run_makes_a_correct_video(self):
        self.story()
        with lf.editing(self.state, self.sid) as story:
            story["settings"].update(motion="slow", music="ambient", speed=1.25, pause=.2)
            story["scenes"][0]["label"] = "HAARLEM, 1637"
        story = self.do("full")
        self.assertIsNone(story["problem"])
        self.assertEqual(lf.tasks(self.state), [])
        # Three scenes of one second at 1.25 times the speed, with a short pause, in whole frames.
        self.assertAlmostEqual(story["videos"]["full"]["seconds"], 3.0, places=1)
        saved = self.out/"Long videos"/story["videos"]["full"]["saved"]
        self.assertEqual(saved.read_bytes(), (self.state/"stories"/self.sid/"full.mp4").read_bytes())
        self.assertIn("First line here.", saved.with_suffix(".srt").read_text())
        self.assertGreaterEqual(self.studio.released, 1)

    def test_references_reach_the_picture_model(self):
        self.story()
        self.do("full")
        drawn = [b for k, b in self.studio.calls if k == "draw"]
        self.assertEqual([len(b["images"]) for b in drawn], [0, 0, 2, 1, 1])
        self.assertIn("exactly like the object in Picture 2", drawn[2]["prompt"])
        self.assertIn("stick figure", drawn[3]["prompt"])
        self.assertNotIn("tulip root", drawn[3]["prompt"])

    def test_test_run_uses_only_its_scenes(self):
        self.story()
        first, second, third = self.ids()
        story = self.do("test", scenes=[second])
        self.assertEqual([bool(s["takes"]) for s in story["scenes"]], [False, True, False])
        self.assertEqual((story["videos"]["test"]["scenes"], "full" in story["videos"]), (1, False))
        self.assertFalse((self.out/"Long videos").exists())

    def test_change_a_picture_from_the_shown_version(self):
        self.story()
        self.do("full")
        first = self.ids()[0]
        self.do("change", scenes=[first], note="make the hat red")
        kind, body = self.studio.calls[-1]
        self.assertTrue(body["prompt"].startswith("Edit Picture 1. Make the hat red."))
        item = self.now()["scenes"][0]
        self.assertEqual((len(item["takes"]), item["takes"][1]["change"], lf.picture_state(self.now(), item)), (2, "make the hat red", "ready"))

    def test_voices_and_picture_models_can_be_compared(self):
        self.story()
        first = self.ids()[0]
        story = self.do("voices", scenes=[first])
        self.assertEqual(set(story["samples"]), set(lf.VOICES))
        self.assertIsNone(story["scenes"][0]["audio"])
        for model in ("klein", "ming"):
            story = self.do("picture", scenes=[first], model=model)
        self.assertEqual([x["model"] for x in story["scenes"][0]["takes"]], ["klein", "ming"])

    def test_one_failure_is_retried_and_lasting_ones_are_reported(self):
        self.story()
        self.studio.fail = dict(draw=1)
        self.assertIsNone(self.do("picture")["problem"])
        with lf.editing(self.state, self.sid) as story:
            for item in story["scenes"]:
                item["takes"] = []
        self.studio.fail = dict(draw=99)
        story = self.do("full")
        self.assertIn("No draw today", story["problem"]["reason"])
        self.assertEqual(lf.tasks(self.state), [])
        self.assertTrue(all(s["audio"] for s in story["scenes"]))


class Sharing(Base):
    """Shorts must continue after every kind of ending."""
    def test_shorts_wait_only_while_story_work_exists(self):
        self.story()
        self.assertTrue(controller.media_allowed())
        lf.request(self.state, self.sid, dict(kind="full"))
        self.assertFalse(controller.media_allowed())
        (self.exchange/"processing.pause").touch()
        run.work(self.state, self.out)
        self.assertEqual(self.studio.calls, [])
        (self.exchange/"processing.pause").unlink()
        self.studio.fail = dict(speak=99)
        run.work(self.state, self.out)
        self.assertTrue(controller.media_allowed())
        lf.request(self.state, self.sid, dict(kind="full"))
        lf.stop(self.state, self.sid)
        self.assertTrue(controller.media_allowed())

    def test_damaged_queue_never_blocks_shorts(self):
        lf.root(self.state).mkdir()
        for text in ("", "{", "{}", "[1]", '[{"id": 3}]', "null"):
            (lf.root(self.state)/"queue.json").write_text(text)
            self.assertTrue(controller.media_allowed(), text)
            run.work(self.state, self.out)

    def test_crashing_task_is_set_aside(self):
        self.story()
        lf.request(self.state, self.sid, dict(kind="full"))

        class Killed(BaseException):
            pass

        def die(*_):
            raise Killed()
        self.studio.hook = die
        for _ in range(3):
            run.Turns.begun = set()   # A new process
            with self.assertRaises(Killed):
                run.work(self.state, self.out)
            self.assertFalse(controller.media_allowed())
        run.Turns.begun = set()
        run.work(self.state, self.out)
        self.assertIn("restarted three times", self.now()["problem"]["reason"])
        self.assertTrue(controller.media_allowed())

    def test_long_runs_take_turns_and_lose_nothing(self):
        self.story()
        lf.request(self.state, self.sid, dict(kind="full"))
        with patch.object(run, "TURN_SECONDS", -1):
            run.work(self.state, self.out)
        self.assertTrue(run.Turns.shorts and controller.media_allowed())
        self.assertGreaterEqual(self.studio.released, 1)
        run.work(self.state, self.out)      # Still the turn of Shorts.
        self.assertEqual(self.studio.calls, [])
        # A small job does not wait for the title to finish.
        lf.request(self.state, self.sid, dict(kind="rewrite", scenes=[self.ids()[0]], note="shorter"))
        self.assertFalse(controller.media_allowed())
        run.shorts_done(self.state, None)
        run.work(self.state, self.out)
        self.assertEqual(self.now()["scenes"][0]["line"], "A better line.")
        self.assertTrue(run.Turns.shorts and controller.media_allowed())
        run.shorts_done(self.state, True)
        self.assertFalse(controller.media_allowed())
        run.work(self.state, self.out)
        self.assertIn("full", self.now()["videos"])

    def test_small_job_goes_first_during_a_full_run(self):
        self.story()
        first = self.ids()[0]

        def ask(kind, body):
            self.studio.hook = None
            lf.request(self.state, self.sid, dict(kind="rewrite", scenes=[first], note="shorter"))
        self.studio.hook = ask
        story = self.do("full")
        self.assertEqual((story["scenes"][0]["line"], lf.voice_state(story, story["scenes"][0])), ("A better line.", "ready"))
        self.assertIn("full", story["videos"])

    def test_resumed_picture_request_makes_no_extra_versions(self):
        self.story()
        first = self.ids()[0]
        lf.request(self.state, self.sid, dict(kind="picture", scenes=[first], count=3))
        stop = self.exchange/"processing.pause"

        def pause(kind, body):
            if len(self.now()["scenes"][0]["takes"]) == 1:
                stop.touch()
        self.studio.hook = pause
        run.work(self.state, self.out)
        self.assertEqual(len(self.now()["scenes"][0]["takes"]), 2)
        stop.unlink()
        self.studio.hook = None
        run.work(self.state, self.out)
        self.assertEqual(len(self.now()["scenes"][0]["takes"]), 3)

    def test_deleting_a_story_during_its_run(self):
        self.story()
        self.studio.hook = lambda *_: lf.delete(self.state, self.sid)
        lf.request(self.state, self.sid, dict(kind="full"))
        run.work(self.state, self.out)
        self.assertEqual((lf.tasks(self.state), lf.listing(self.state)), ([], []))


class StudioService(TestCase):
    """The real HTTP service and client, with stand-ins for the models."""
    def setUp(self):
        self.http = studio_server.serve(0)
        self.studio = studio_server.Handler.studio
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        address = patch.object(run, "STUDIO", f"http://127.0.0.1:{self.http.server_port}")
        address.start()
        self.addCleanup(address.stop)
        self.body = dict(model="klein", prompt="A hill", width=512, height=512, seed=1, images=[])

    def test_jobs_run_fail_and_stop(self):
        def draw(job, spec):
            job.say("Drawing")
            if spec["prompt"] == "bad":
                raise RuntimeError("Out of memory")
            while spec["prompt"] == "slow":
                job.check()
                time.sleep(.01)
            job.result.write_bytes(b"picture")
        self.studio.painter.draw = draw
        client = run.Studio()
        self.assertEqual(client.make("draw", self.body, lambda _: None, lambda: None)[0], b"picture")
        with self.assertRaisesRegex(RuntimeError, "Out of memory"):
            client.make("draw", dict(self.body, prompt="bad"), lambda _: None, lambda: None)
        notes = []

        def check():
            if "Drawing" in notes:
                raise run.Stopped()
        with self.assertRaises(run.Stopped):
            client.make("draw", dict(self.body, prompt="slow"), notes.append, check)
        client.release()
        self.assertEqual(client.make("draw", self.body, lambda _: None, lambda: None)[0], b"picture")

    def test_bad_requests_are_refused(self):
        for body in ({}, dict(self.body, model="other"), dict(self.body, width=500), dict(self.body, images=["%"])):
            with self.assertRaisesRegex(RuntimeError, "400"):
                run.Studio().make("draw", body, lambda _: None, lambda: None)

    def test_missing_service_fails_in_time(self):
        with patch.object(run, "STUDIO", "http://127.0.0.1:1"), patch.object(run, "SILENT_SECONDS", 0), self.assertRaises(run.Unavailable):
            run.Studio().make("draw", self.body, lambda _: None, lambda: None)
        with patch.object(run, "STUDIO", "http://127.0.0.1:1"):
            run.Studio().release()


try:
    from starlette.testclient import TestClient
    import dashboard as d
except (ImportError, RuntimeError):
    TestClient = None


@skipUnless(TestClient, "Install Starlette and httpx for dashboard tests")
class Page(Base):
    def setUp(self):
        super().setUp()
        password = self.exchange/"password"
        password.write_text("only-for-testing-123456")
        for name, value in dict(STATE=self.state, OUT=self.out, EXCHANGE=self.exchange, PASSWORD=password).items():
            item = patch.object(d, name, value)
            item.start()
            self.addCleanup(item.stop)
        self.client = TestClient(d.app)
        self.addCleanup(self.client.close)
        self.client.auth = ("admin", "only-for-testing-123456")
        self.client.headers["X-Afterframe"] = "console"

    def post(self, op, data=None, status=200, sid=None):
        answer = self.client.post(f"/api/stories/{sid or self.sid}/{op}", json=data or {})
        self.assertEqual(answer.status_code, status, answer.text)
        return answer.json()

    def test_whole_visit(self):
        for name in ("stories.js", "stories.css"):
            self.assertEqual(self.client.get("/"+name).status_code, 200)
        self.sid = self.post("create", dict(topic="Tulips", script="One line.\n\nTwo lines.", notes="x"*50000), sid="new")["id"]
        first, second = [s["id"] for s in self.client.get("/api/stories/"+self.sid).json()["scenes"]]
        self.assertEqual(self.post("scene", dict(id=first, shot="A hill"))["scenes"][0]["shot"], "A hill")
        self.assertIn("under 600", self.post("scene", dict(id=first, line="x"*601), 400)["error"])
        self.post("scene", dict(id=second, shot="A lake"))
        cast = self.post("cast-add", dict(kind="person", name="Clerk", looks="a coat"))["cast"][0]["id"]
        self.post("cast-save", dict(id=cast, name="Clerk", looks="a green coat"))
        self.assertEqual(self.post("run", dict(kind="full"))["tasks"][0]["name"], "Full run")
        self.assertIn("already", self.post("run", dict(kind="test"), 400)["error"])
        run.work(self.state, self.out)
        story = self.client.get("/api/stories/"+self.sid).json()
        self.assertEqual((story["problem"], story["counts"]["voice"], story["sheetState"]), (None, 2, "ready"))
        for name, kind in ((story["scenes"][0]["takes"][0]["file"], "image/jpeg"), (story["scenes"][0]["audio"]["file"], "audio/wav"), ("full.mp4", "video/mp4")):
            self.assertEqual(self.client.get(f"/story/{self.sid}/{name}").headers["content-type"], kind)
        self.assertEqual(self.client.get(f"/story/{self.sid}/story.json").status_code, 404)
        self.assertIn("attachment", self.client.get(f"/story/{self.sid}/full.mp4?download").headers["content-disposition"])
        self.assertEqual(self.post("approve", dict(part="picture", scenes=[first, second]))["counts"]["ok"]["picture"], 2)
        self.assertEqual(len(self.client.get("/api/stories").json()["stories"]), 1)
        self.post("delete")
        self.assertEqual(self.client.get("/api/stories/"+self.sid).status_code, 404)

    def test_other_sites_and_strangers_are_refused(self):
        self.story()
        self.assertEqual(self.client.post(f"/api/stories/{self.sid}/delete", json={}, headers={"X-Afterframe": ""}).status_code, 403)
        self.client.auth = None
        self.assertEqual(self.client.get("/api/stories").status_code, 401)
