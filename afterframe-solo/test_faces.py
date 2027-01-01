"""Realistic stories: portraits, the face check and mending. The face finder is real, the picture model and the face reader are stand-ins."""
import base64
import io
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

import faces
import longform as lf
import longform_samples
import longform_run as run
import longform_writer as writer
import preferences
import test_longform
from test_longform import studio_server

LOOKS = {"Clara": ((225, 185, 160), (60, 35, 25)), "Jonas": (((205, 165, 140)), (200, 170, 110)), "Stranger": ((120, 80, 60), (20, 20, 20))}


def head(im, cx, cy, h, skin, hair):
    """A simple shaded face that the face finder accepts."""
    layer = Image.new("RGBA", (h*2, h*2), (0, 0, 0, 0))
    d, c, u = ImageDraw.Draw(layer), h, h/2
    dark, mid = tuple(int(v*.72) for v in skin), tuple(int(v*.88) for v in skin)
    d.ellipse((c-u*.92, c-u*1.25, c+u*.92, c+u*.95), fill=hair)
    d.rectangle((c-u*.3, c+u*.6, c+u*.3, c+u*1.4), fill=mid)
    d.ellipse((c-u*.72, c-u*.95, c+u*.72, c+u), fill=skin)
    d.chord((c-u*.8, c-u*1.1, c+u*.8, c-u*.1), 195, 345, fill=hair)
    for x in (c-u*.33, c+u*.33):
        y = c-u*.12
        d.ellipse((x-u*.2, y-u*.12, x+u*.2, y+u*.14), fill=dark)
        d.ellipse((x-u*.16, y-u*.08, x+u*.16, y+u*.08), fill=(245, 245, 245))
        d.ellipse((x-u*.08, y-u*.08, x+u*.08, y+u*.08), fill=(50, 40, 35))
    d.polygon([(c-u*.05, c-u*.1), (c+u*.05, c-u*.1), (c+u*.14, c+u*.3), (c-u*.14, c+u*.3)], fill=mid)
    d.ellipse((c-u*.14, c+u*.22, c+u*.14, c+u*.36), fill=dark)
    d.ellipse((c-u*.28, c+u*.5, c+u*.28, c+u*.66), fill=(165, 80, 80))
    layer = layer.filter(ImageFilter.GaussianBlur(h/60))
    im.paste(layer, (round(cx-c), round(cy-c)), layer)


def png(im):
    data = io.BytesIO()
    im.save(data, "PNG")
    return data.getvalue()


class SkinReader:
    """Tells people apart by the colour of their cheeks."""
    def alignCrop(self, image, face):
        x, y, w, h = (round(float(v)) for v in face[:4])
        return image[y+round(h*.55):y+round(h*.7), x+round(w*.12):x+round(w*.28)]

    def feature(self, cheek):
        colour = cheek.reshape(-1, 3).mean(0)[::-1]
        return np.exp([[-np.linalg.norm(colour-skin)/12 for skin, _ in LOOKS.values()]])


class Base(test_longform.Base):
    def setUp(self):
        super().setUp()
        reader = patch.object(faces, "reader", SkinReader)
        reader.start()
        self.addCleanup(reader.stop)
        self.wrong, self.mending = [], True    # wrong: who appears instead, for the next scene drawings.
        self.studio.make = self.make
        self.asked = []

    def make(self, kind, body, note, check):
        check()
        self.asked.append((kind, body))
        if kind == "speak":
            return test_longform.recording(1), dict(seconds=1.0)
        prompt, im = body["prompt"], Image.new("RGB", (body["width"], body["height"]), (110, 120, 130))
        if prompt.startswith("Casting portrait"):
            head(im, im.width/2, im.height*.45, 600, *LOOKS[next(n for n in LOOKS if f"{n} is" in prompt)])
        elif prompt.startswith("Edit Picture 1. Make the person"):
            with Image.open(io.BytesIO(base64.b64decode(body["images"][0]))) as source:
                im = source.convert("RGB")
            if self.mending:
                # The stand-in knows its person by the portrait it was given.
                with Image.open(io.BytesIO(base64.b64decode(body["images"][1]))) as portrait:
                    skin = portrait.convert("RGB").getpixel((round(portrait.width*.42), round(portrait.height*.49)))
                who = min(LOOKS, key=lambda n: sum(abs(a-b) for a, b in zip(LOOKS[n][0], skin)))
                head(im, 512, 512, 430, *LOOKS[who])
        elif prompt.startswith("A new photograph"):
            shown = [n for n in ("Clara", "Jonas") if f"{n} is the person" in prompt]
            if self.wrong:
                shown = self.wrong.pop(0)
            for n, name in enumerate(shown):
                head(im, 500+600*n, 430, 300, *LOOKS[name])
        return png(im), {}

    def drama(self, who=(("Clara",),)):
        story = lf.create(self.state, dict(title="Two", topic="Two people", script="\n\n".join(f"Line number {n} here." for n in range(len(who))), kind="drama"))
        self.sid = story["id"]
        with lf.editing(self.state, self.sid) as story:
            for name in ("Clara", "Jonas"):
                story["cast"].append(lf.member(story, "person", name, "a coat", f"an adult called {name}"))
            story["cast"].append(lf.member(story, "place", "the kitchen", "white tiles"))
            ids = {c["name"]: c["id"] for c in story["cast"]}
            for item, names in zip(story["scenes"], who):
                item.update(shot="Close-up.", who=[ids[n] for n in names])
        self.assertEqual((story["settings"]["sheet"], story["settings"]["motion"]), ("zimage", "slow"))
        return ids

    def drawings(self, start):
        return sum(b["prompt"].startswith(start) for k, b in self.asked if k == "draw")

    def files(self):
        return {p.name for p in (self.state/"stories"/self.sid).glob("picture-*.jpg")}


class Drama(Base):
    def test_portraits_come_first_and_every_scene_copies_them(self):
        self.drama([("Clara",), ("Clara", "Jonas", "the kitchen"), ("the kitchen",)])
        story = self.do("full")
        self.assertIsNone(story["problem"])
        self.assertEqual([c["name"] for c in story["cast"] if c["portraits"]], ["Clara", "Jonas"])
        scenes = [b for _, b in self.asked if b.get("prompt", "").startswith("A new photograph")]
        self.assertEqual([len(b["images"]) for b in scenes], [1, 3, 1])
        self.assertIn("Keep the face of Jonas exactly as in Picture 2", scenes[1]["prompt"])
        self.assertIn("same place as in Picture 3", scenes[1]["prompt"])
        self.assertEqual([[f["score"] is not None and f["score"] > .9 for f in s["takes"][0]["faces"] or []] for s in story["scenes"]], [[True], [True, True], []])
        detail = lf.detail(self.state, self.sid)
        self.assertEqual([s["faceState"] for s in detail["scenes"]], ["good", "good", "none"])
        face = story["scenes"][0]["takes"][0]["faces"][0]["file"]
        self.assertTrue(lf.asset(self.state, self.sid, face).is_file())
        # Everything is up to date, so another run draws nothing.
        before = len(self.asked)
        self.do("full")
        self.assertEqual(len(self.asked), before)

    def test_a_wrong_face_is_mended_and_the_original_is_kept_beside_it(self):
        self.drama([("Clara", "Jonas")])
        self.wrong = [("Stranger", "Jonas")]
        story = self.do("picture")
        takes = story["scenes"][0]["takes"]
        self.assertEqual((self.drawings("A new photograph"), self.drawings("Edit Picture 1")), (1, 1))
        self.assertEqual((len(takes), takes[0].get("extra"), takes[1]["mended"], story["scenes"][0]["pick"]), (2, True, [story["cast"][0]["id"]], 1))
        self.assertLess(takes[0]["faces"][0]["score"], .42)
        self.assertGreater(takes[1]["faces"][0]["score"], .9)
        self.assertEqual(lf.face_state(story, story["scenes"][0]), "good")
        # Only the head of the wrong person changed.
        folder = self.state/"stories"/self.sid
        with Image.open(folder/takes[0]["file"]) as a, Image.open(folder/takes[1]["file"]) as b:
            change = np.abs(np.asarray(a, int)-np.asarray(b, int)).max(2)
        self.assertGreater(change[300:550, 400:600].max(), 40)
        self.assertLess(change[:, 850:].max(), 12)
        self.assertEqual(lf.drawn(story["scenes"][0]), 1)
        # One more version means one more, although two pictures are stored.
        story = self.do("picture", scenes=[story["scenes"][0]["id"]], count=1)
        self.assertEqual(lf.drawn(story["scenes"][0]), 2)

    def test_when_nothing_helps_the_best_drawing_is_kept_for_review(self):
        self.drama()
        self.wrong, self.mending = [("Stranger",)]*3, False
        story = self.do("picture")
        self.assertIsNone(story["problem"])
        take = story["scenes"][0]["takes"][0]
        self.assertEqual((self.drawings("A new photograph"), len(story["scenes"][0]["takes"]), take["tries"]), (3, 1, 3))
        self.assertEqual(lf.face_state(story, story["scenes"][0]), "check")
        self.assertEqual(self.files(), {take["file"], take["file"].replace(".jpg", "-small.jpg")})

    def test_a_second_drawing_helps(self):
        self.drama()
        self.wrong, self.mending = [("Stranger",)], False
        story = self.do("picture")
        self.assertEqual((len(story["scenes"][0]["takes"]), story["scenes"][0]["takes"][0]["tries"], lf.face_state(story, story["scenes"][0])), (1, 2, "good"))

    def test_a_stopped_attempt_leaves_no_files(self):
        self.drama()
        self.wrong = [("Stranger",)]*3
        make = self.studio.make

        def stop(kind, body, note, check):
            if body["prompt"].startswith("Edit"):
                lf.stop(self.state, self.sid)
            return make(kind, body, note, check)
        self.studio.make = stop
        story = self.do("picture")
        self.assertEqual((story["scenes"][0]["takes"], self.files()), ([], set()))

    def test_without_the_check_pictures_are_still_made(self):
        self.drama()
        with patch.object(faces, "reader", side_effect=faces.Unavailable("No network")):
            story = self.do("picture")
        self.assertEqual((story["problem"], lf.face_state(story, story["scenes"][0])), (None, "unchecked"))
        story = self.do("faces")
        self.assertEqual(lf.face_state(story, story["scenes"][0]), "good")
        with lf.editing(self.state, self.sid) as story:
            lf.save(story, dict(settings=dict(match="off")))
        self.assertEqual(lf.face_state(story, story["scenes"][0]), "none")

    def test_hidden_faces_are_reported(self):
        self.drama([("Clara", "Jonas")])
        self.wrong = [("Jonas",)]
        story = self.do("picture")
        scores = [f["score"] for f in story["scenes"][0]["takes"][0]["faces"]]
        self.assertIsNone(scores[0])
        self.assertGreater(scores[1], .9)
        self.assertEqual(lf.face_state(story, story["scenes"][0]), "hidden")

    def test_what_makes_a_portrait_outdated(self):
        ids = self.drama([("Clara",), ("Jonas",)])
        self.do("picture")
        drawn = self.drawings("Casting")
        with lf.editing(self.state, self.sid) as story:
            lf.edit_cast(story, "cast-save", ids["Clara"], dict(name="Clara", looks="a red dress", face="an adult called Clara"))
            story["settings"]["look"] = "Black and white."
        story = self.do("picture")
        self.assertEqual(self.drawings("Casting"), drawn)     # New clothes or another look leave the face alone.
        story = self.do("object", object=ids["Clara"])
        self.assertEqual((self.drawings("Casting"), story["cast"][0]["portrait"]), (drawn+1, 1))
        self.assertEqual([lf.picture_state(story, s) for s in story["scenes"]], ["changed", "ready"])
        with lf.editing(self.state, self.sid) as story:
            lf.edit_cast(story, "cast-save", ids["Clara"], dict(name="Clara", looks="a red dress", portrait=0))
        self.assertEqual([lf.picture_state(story, s) for s in story["scenes"]], ["ready", "ready"])

    def test_lookalikes_are_pointed_out(self):
        self.drama()
        with patch.dict(LOOKS, Jonas=LOOKS["Clara"]):
            self.assertEqual(len(self.do("cast")["alike"]), 1)

    def test_the_example_is_complete(self):
        story = lf.create(self.state, dict(sample="table-nine"))
        names = {c["id"]: c for c in story["cast"]}
        self.assertEqual([c["kind"] for c in story["cast"]], ["person"]*5+["place"]*2)
        self.assertTrue(all(s["shot"] and s["who"] for s in lf.leads(story)))
        self.assertEqual(len(lf.leads(story)), 8)
        for s in story["scenes"]:
            self.assertTrue(s["focus"] in lf.AREAS or s["focus"] in lf.lead(story, s)["who"], s["line"])
        for s in lf.leads(story):
            self.assertLessEqual(sum(names[x]["kind"] == "person" for x in s["who"]), 2)
            for c in names.values():
                if c["kind"] == "person":
                    self.assertEqual(c["name"] in s["shot"], c["id"] in s["who"], s["shot"])
        self.assertEqual(len(longform_samples.TABLE_NINE["scenes"]), len(story["scenes"]))

    def test_refusals(self):
        self.drama()
        for data in (dict(kind="drama", topic="x", sample="other"), dict(kind="opera", topic="x")):
            with self.assertRaises(preferences.Invalid):
                lf.create(self.state, data)
        with self.assertRaises(preferences.Invalid), lf.editing(self.state, self.sid) as story:
            lf.save(story, dict(settings=dict(kind="illustrated")))
        for data in (dict(kind="script"), dict(kind="picture", scenes=self.ids(), model="zimage")):
            with self.assertRaises(preferences.Invalid):
                lf.request(self.state, self.sid, data)
        with self.assertRaises(ValueError):
            studio_server.drawing(dict(model="zimage", prompt="x", width=512, height=512, seed=1, images=[base64.b64encode(b"x").decode()]))

    def test_stories_from_before_the_update_still_open(self):
        story = lf.create(self.state, dict(topic="Tulips", script="One line."))
        path = self.state/"stories"/story["id"]/"story.json"
        old = lf.read(path)
        for key in ("kind", "match"):
            del old["settings"][key]
        del old["alike"]
        old["cast"] = [dict(id="c9", kind="person", name="merchant", looks="a hat", picture=None)]
        lf.write(path, old)
        detail = lf.detail(self.state, story["id"])
        self.assertEqual((detail["settings"]["kind"], detail["cast"][0]["portraits"], detail["scenes"][0]["faceState"]), ("illustrated", [], "none"))
        with lf.editing(self.state, story["id"]) as story:
            lf.save(story, dict(settings=dict(minutes=5)))

    def test_cast_and_shots_for_a_pasted_script(self):
        story = lf.create(self.state, dict(title="Two", topic="Two", script="Clara waits.\n\nClara: He is late.", kind="drama"))
        self.sid, styles = story["id"], []

        def ask(name, prompt, schema, tokens=0, warmth=0, style=""):
            styles.append(style)
            fields = set(schema["required"])
            if fields == {"world", "people", "places", "objects"}:
                return dict(world="A town.", people=[dict(name="Clara", face="a woman of 30", clothes="a coat", voice="A calm woman.", marks="a scar"), dict(name="Nobody", face="", clothes="x", voice="", marks="")],
                            places=[dict(name="the kitchen", looks="white tiles")], objects=[])
            return test_longform.fake_ask(name, prompt, schema) if fields != {"pictures"} else dict(
                pictures=[dict(number=n, shot="Clara sits in the kitchen.", who=["Clara"], label="") for n in (1, 2)])
        with patch.object(writer, "ask", ask):
            story = self.do("shots")
        self.assertEqual([(c["kind"], c["face"]) for c in story["cast"]], [("person", "a woman of 30"), ("place", "")])
        self.assertEqual(story["scenes"][0]["who"], [c["id"] for c in story["cast"]])
        self.assertEqual(set(styles), {writer.DRAMA_STYLE})
        self.assertEqual([(s["line"], s["by"]) for s in story["scenes"]], [("Clara waits.", ""), ("He is late.", story["cast"][0]["id"])])
        self.assertEqual(lf.voice_of(story, story["scenes"][1])["description"], "A calm woman.")


class References(test_longform.TestCase):
    def test_a_portrait_keeps_its_shape(self):
        import pictures
        self.assertEqual(pictures.fitted((1664, 928), 1344, 768), (1344, 768))
        w, h = pictures.fitted((960, 1216), 1344, 768)
        self.assertAlmostEqual(w/h, 960/1216, delta=.02)
        self.assertLess(w*h, 1344*768*1.04)
        with Image.open(io.BytesIO(pictures.padded(png(Image.new("RGB", (960, 1216))), 1664, 928))) as im:
            self.assertEqual(im.size, (1664, 928))
