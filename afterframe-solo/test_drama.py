"""Plot, script and voices of an invented drama, with a stand-in for the language model."""
import re
from unittest.mock import patch

import longform as lf
import longform_drama as drama
import longform_writer as writer
import preferences
import test_longform


class Writing(test_longform.Base):
    def setUp(self):
        super().setUp()
        self.prompts, self.cut = [], 0
        item = patch.object(writer, "ask", self.ask)
        item.start()
        self.addCleanup(item.stop)

    def ask(self, name, prompt, schema, tokens=0, warmth=0, style=""):
        fields = set(schema["required"])
        self.prompts.append((fields, prompt))
        self.assertEqual(style, writer.DRAMA_STYLE)
        if "twists" in fields:
            people = [dict(name=n, role="adult", wants="love", hides=f"the secret of {n}") for n in ("Clara", "Jonas", "Edie")]
            return dict(title="The second chair", logline="Two people meet.", truth="He was sent.", narrator="clara", ending="She stays.", people=people,
                        twists=[dict(reveal=f"Twist number {n}.", clues=[f"clue {n}a", f"clue {n}b"]) for n in (1, 2, 3)])
        if fields == {"scenes"}:
            first, last = map(int, re.search(r"Plan scenes (\d+) to (\d+)", prompt).groups())
            return dict(scenes=[dict(title=f"Scene {n}", place="the kitchen", people=["Clara", "jonas", "A stranger"], happens=f"They argue {n}.") for n in range(first, last+1)])
        if fields == {"world", "people", "places", "objects"}:
            return dict(world="A town.", people=[dict(name=n, face="an adult", clothes="a coat", voice=f"The voice of {n}.", marks="none") for n in ("Clara", "Jonas", "Edie")],
                        places=[dict(name="the kitchen", looks="white tiles")], objects=[])
        if fields == {"lines"}:
            n = re.search(r"Write scene (\d+)", prompt)[1]
            return dict(lines=[dict(speaker=who, line=f"In scene {n} there is line {k} with quite a few words for {who}.") for k in range(5) for who in ("Narrator", "Jonas", "Nobody")])
        if fields == {"doubts"}:
            return dict(doubts=[dict(number=1, reason="She is not his sister")] if "contradict the plan" in prompt else [])
        return test_longform.fake_ask(name, prompt, schema)

    def planned(self, **data):
        self.sid = lf.create(self.state, dict(topic="A table for two", kind="drama", minutes=12, **data))["id"]
        return self.do("plot")

    def approve(self):
        with lf.editing(self.state, self.sid) as story:
            lf.save(story, dict(plot=dict(story["plot"], ok=True)))

    def test_clues_always_come_before_their_twist(self):
        for cards in range(4, 47):
            for count in range(1, 7):
                twists = [dict(reveal=f"r{n}", clues=[f"c{n}-{k}" for k in range(3)]) for n in range(count)]
                plan = drama.schedule(twists, cards)
                at = {x: n for n, c in enumerate(plan) for x in c["clues"]+c["reveals"]}
                self.assertEqual(len(at), count*4)
                for n in range(count):
                    self.assertTrue(all(at[f"c{n}-{k}"] < at[f"r{n}"] for k in range(3)), (cards, count))
                self.assertEqual(sorted(range(count), key=lambda n: at[f"r{n}"]), list(range(count)))

    def test_the_script_waits_for_an_approved_plot(self):
        story = self.planned()
        self.assertIsNone(story["problem"])
        self.assertEqual((len(story["plot"]["cards"]), story["plot"]["ok"], story["plot"]["narrator"], story["scenes"]), (9, False, "Clara", []))
        self.assertEqual(story["title"], "The second chair")
        self.assertEqual(story["plot"]["cards"][0]["people"], ["Clara", "Jonas"])
        for kind in ("script", "full", "test"):
            with self.assertRaisesRegex(preferences.Invalid, "approve"):
                lf.request(self.state, self.sid, dict(kind=kind))
        self.approve()
        story = self.do("script")
        self.assertIsNone(story["problem"])
        self.assertEqual(list(dict.fromkeys(s["chapter"] for s in story["scenes"])), [f"Scene {n}" for n in range(1, 10)])
        ids = {c["name"]: c["id"] for c in story["cast"]}
        self.assertEqual({s["by"] for s in story["scenes"]}, {"", ids["Jonas"]})
        self.assertEqual(story["narrator"], ids["Clara"])
        self.assertTrue(all(s["shot"] for s in lf.leads(story)))
        self.assertLess(len(lf.leads(story)), len(story["scenes"])/2)
        self.assertTrue(story["scenes"][0]["doubt"])

    def test_secrets_stay_out_of_earlier_scenes(self):
        self.planned()
        self.approve()
        self.do("script")
        cards = self.now()["plot"]["cards"]
        for fields, prompt in self.prompts:
            if fields == {"lines"}:
                n = int(re.search(r"Write scene (\d+)", prompt)[1])-1
                hidden = prompt.partition("Secret until a later scene")[2].partition("Write scene")[0]
                open_part = prompt.replace(hidden, "")
                for i, card in enumerate(cards):
                    for twist in card["reveals"]:
                        self.assertEqual(twist in hidden, i > n)
                        self.assertEqual(twist in open_part, i <= n)
                self.assertNotIn("the secret of", prompt)

    def test_a_stopped_script_goes_on_and_keeps_approved_faces(self):
        self.planned()
        self.approve()
        ask, seen = self.ask, []

        def stop(name, prompt, schema, *rest, **more):
            if schema["required"] == ["lines"]:
                seen.append(prompt)
                if len(seen) == 3:
                    lf.stop(self.state, self.sid)
            return ask(name, prompt, schema, *rest, **more)
        with patch.object(writer, "ask", stop):
            story = self.do("script")
        self.assertTrue(0 < story["draft"]["done"] < 9)
        with lf.editing(self.state, self.sid) as story:
            story["cast"][0]["portraits"] = [dict(file="portrait-c1-00000000.jpg", digest="x")]
        story = self.do("script")
        self.assertIsNone(story["draft"])
        lines = [s["line"] for s in story["scenes"]]
        self.assertEqual(len(lines), len(set(lines)))
        self.do("script")
        self.assertEqual(len(self.now()["cast"][0]["portraits"]), 1)

    def test_a_plot_can_be_edited_but_not_broken(self):
        plan = self.planned()["plot"]
        for change in (dict(people="x"), dict(extra=1), dict(ok="yes"), dict(cards=[dict(title="x")]), dict(twists=[dict(reveal="x", clues="y")]), dict(logline="x"*401)):
            with self.assertRaises(preferences.Invalid), lf.editing(self.state, self.sid) as story:
                lf.save(story, dict(plot={**plan, **change}))
        self.assertEqual(self.now()["plot"], plan)

    def test_an_hour_fits(self):
        self.sid = lf.create(self.state, dict(topic="A table for two", kind="drama", minutes=60))["id"]
        self.assertEqual(len(self.do("plot")["plot"]["cards"]), 46)
        self.assertGreaterEqual(lf.SCENE_LIMIT, 60*lf.WORDS_PER_MINUTE/12)
        with self.assertRaises(preferences.Invalid):
            lf.create(self.state, dict(topic="x", kind="drama", minutes=61))


class Voices(test_longform.Base):
    def setUp(self):
        super().setUp()
        self.sid = lf.create(self.state, dict(sample="table-nine"))["id"]

    def spoken(self):
        return {b["text"]: b["voice"] for k, b in self.studio.calls if k == "speak"}

    def test_everyone_speaks_with_their_own_voice(self):
        story = self.do("voice")
        self.assertIsNone(story["problem"])
        voices, speech = self.spoken(), {c["name"]: c["speech"] for c in story["cast"]}
        self.assertEqual(voices["Table nine. It should be booked for two."]["description"], speech["Jonas"])
        self.assertEqual(voices["It was October. It had rained for nine days, and nobody was hungry."]["description"], speech["Clara"])      # She narrates.
        jonas = next(c["id"] for c in story["cast"] if c["name"] == "Jonas")
        with lf.editing(self.state, self.sid) as story:
            lf.edit_cast(story, "cast-save", jonas, dict(name="Jonas", looks="a coat", voice="british"))
        changed = [s["by"] for s in story["scenes"] if lf.voice_state(story, s) != "ready"]
        self.assertEqual(changed, [jonas]*4)
        with lf.editing(self.state, self.sid) as story:
            lf.save(story, dict(settings=dict(telling="narrator")))
        self.assertEqual({lf.voice_of(story, s)["description"] for s in story["scenes"]}, {speech["Clara"]})
        with lf.editing(self.state, self.sid) as story:
            lf.save(story, dict(narrator=""))
            lf.edit_scene(story, story["scenes"][0]["id"], dict(by=jonas))
        self.assertEqual(lf.voice_of(story, story["scenes"][0]), lf.VOICES["anchor"][1])

    def test_removing_a_character_clears_its_lines(self):
        story = self.now()
        with lf.editing(self.state, self.sid) as story:
            lf.edit_cast(story, "cast-remove", story["narrator"], {})
        self.assertEqual((story["narrator"], [s["by"] for s in story["scenes"][:2]]), ("", ["", ""]))
        self.assertEqual(lf.voice_of(story, story["scenes"][0]), lf.VOICES["anchor"][1])
