"""Several lines over one picture: how they are shared out, drawn with care and filmed."""
from unittest.mock import patch

from PIL import Image

import longform as lf
import longform_run as run
import longform_video as video
import longform_writer as writer
import preferences
import test_faces
import test_longform


class Shared(test_longform.Base):
    def setUp(self):
        super().setUp()
        self.story("\n\n".join(f"Line number {n} is here and has exactly ten words." for n in range(6)))
        with lf.editing(self.state, self.sid) as story:
            story["settings"].update(hold=13, motion="slow")
            lf.share(story)

    def shape(self, story=None):
        return [len(g) for g in lf.groups(story or self.now())]

    def edit(self, op, n, **data):
        with lf.editing(self.state, self.sid) as story:
            sid = story["scenes"][n]["id"]
            lf.edit_scene(story, sid, data) if op == "scene" else lf.arrange(story, op, sid, data)
        return self.now()

    def test_lines_are_spread_evenly_and_never_across_chapters(self):
        story = self.now()
        self.assertEqual(self.shape(story), [3, 3])
        for item in story["scenes"][2:]:
            item["chapter"] = "Two"
        story["settings"]["hold"] = 9
        lf.share(story)
        self.assertEqual(self.shape(story), [2, 2, 2])
        story["settings"]["hold"] = 0
        lf.share(story)
        self.assertEqual(self.shape(story), [1]*6)

    def test_one_picture_serves_all_its_lines(self):
        story = self.do("full")
        self.assertEqual((story["problem"], self.studio.count("speak")), (None, 6))
        self.assertEqual([len(s["takes"]) for s in story["scenes"]], [1, 0, 0, 1, 0, 0])
        self.assertEqual((story["videos"]["full"]["scenes"], lf.counts(story)["pictures"], lf.counts(story)["picture"]), (6, 2, 2))
        digest = story["videos"]["full"]["digest"]
        self.assertEqual(digest, lf.video_digest(story, story["scenes"]))
        story = self.edit("scene", 1, focus="left")
        self.assertNotEqual(digest, lf.video_digest(story, story["scenes"]))
        self.assertEqual(lf.counts(story)["draw"], 0)

    def test_a_picture_survives_when_its_first_line_goes_or_moves(self):
        story = self.do("picture")
        file, last = story["scenes"][0]["takes"][0]["file"], story["scenes"][3]["takes"][0]["file"]
        story = self.edit("move", 0, by=1)
        self.assertEqual((self.shape(story), story["scenes"][0]["line"][:13], story["scenes"][0]["takes"][0]["file"]), ([3, 3], "Line number 1", file))
        story = self.edit("remove", 0)
        self.assertEqual((self.shape(story), story["scenes"][0]["takes"][0]["file"], lf.picture_state(story, story["scenes"][0])), ([2, 3], file, "ready"))
        story = self.edit("join", 1)
        self.assertEqual((self.shape(story)), [2, 2])
        self.assertEqual(story["scenes"][2]["takes"][0]["file"], last)
        self.assertEqual(self.shape(self.edit("insert", 1, line="Another line.")), [3, 2])
        story = self.edit("scene", 1, hold=False)
        self.assertEqual((self.shape(story), lf.picture_state(story, story["scenes"][1])), ([1, 2, 2], "missing"))

    def test_requests_for_a_later_line_reach_its_picture(self):
        story = self.do("picture", scenes=[self.ids()[2]])
        self.assertEqual([len(s["takes"]) for s in story["scenes"]], [1, 0, 0, 0, 0, 0])
        story = self.do("test", scenes=self.ids()[4:5])
        self.assertEqual(([len(s["takes"]) for s in story["scenes"]], story["problem"]), ([1, 0, 0, 1, 0, 0], None))

    def test_refusals(self):
        for data in (dict(hold=True), dict(focus="up"), dict(focus="c2"), dict(focus="at:1.2,0.5"), dict(focus=3)):
            with self.assertRaises(preferences.Invalid, msg=data):
                self.edit("scene", 0, **data)
        for spot in ([.5], [2, .5], "left"):
            with self.assertRaises(preferences.Invalid):
                lf.request(self.state, self.sid, dict(kind="picture", scenes=self.ids()[:1], spot=spot))

    def test_sharing_again_describes_only_what_changed_and_can_be_undone(self):
        with lf.editing(self.state, self.sid) as story:
            for item in story["scenes"][3:]:
                item["chapter"] = "Two"
            story["scenes"][4]["hold"] = False
        prompts = []

        def ask(name, prompt, schema, *rest):
            prompts.append(prompt)
            if set(schema["required"]) != {"pictures"}:
                return test_longform.fake_ask(name, prompt, schema)
            self.assertIn("looks", schema["properties"]["pictures"]["items"]["required"])
            return dict(pictures=[dict(number=1, shot="The merchant waits.", who=["merchant"], label="", looks=["merchant", "Left", "nonsense"])])
        with patch.object(writer, "ask", ask):
            story = self.do("share")
        self.assertEqual((self.shape(story), story["scenes"][0]["shot"], story["scenes"][3]["shot"]), ([3, 3], "The merchant stands in the snow.", "The merchant waits."))
        self.assertEqual([s["focus"] for s in story["scenes"][3:]], ["c1", "left", ""])
        with lf.editing(self.state, self.sid) as story:
            lf.save(story, dict(restore=True))
        self.assertEqual(self.shape(), [3, 1, 2])


class Camera(test_longform.Base):
    def test_views_meet_and_stay_inside(self):
        story = self.story("One.\n\nTwo.\n\nThree.\n\nFour.")
        folder = lf.folder(self.state, self.sid)
        Image.new("RGB", (1664, 928)).save(folder/"picture-a-00000000.jpg")
        story = self.now()
        take = dict(file="picture-a-00000000.jpg", faces=[dict(id="c1", score=.6, box=[1300, 100, 200, 260], turned=False)])
        for n, focus in enumerate(("", "c1", "c1", "at:0.01,0.99")):
            story["scenes"][n].update(hold=n > 0, focus=focus)
        story["scenes"][0]["takes"] = [take]
        ids = [s["id"] for s in story["scenes"]]
        story["settings"]["motion"] = "slow"
        path = [video.moves(story, set(ids), folder)[x] for x in ids]
        for a, b in zip(path, path[1:]):
            self.assertEqual(a[1], b[0])
        for zoom, x, y in (v for p in path for v in p):
            self.assertTrue(.5/zoom-1e-9 <= x <= 1-.5/zoom+1e-9 and .5/zoom-1e-9 <= y <= 1-.5/zoom+1e-9)
        self.assertGreater(path[1][1][1], .6)
        self.assertGreater(path[2][1][0], path[2][0][0])
        story["settings"]["motion"] = "off"
        self.assertTrue(all(a == b for a, b in video.moves(story, set(ids), folder).values()))

    def test_the_camera_really_moves_to_the_right_place(self):
        folder = self.state
        still = Image.new("RGB", video.SIZE, (200, 0, 0))
        still.paste((0, 0, 200), (1300, 0, 1920, 1080))
        still.save(folder/"still.png")
        label = Image.new("RGBA", video.SIZE)
        label.paste((0, 255, 0, 255), (0, 0, 200, 200))
        label.save(folder/"label.png")
        video.encode(folder/"still.png", 30, 0, folder/"cut.mp4", ((1, .5, .5), video.inside((1.5, .9, .5))), folder/"label.png")
        video.run(["-i", folder/"cut.mp4", folder/"f%02d.png"])
        edge = []
        for name in ("f01.png", "f30.png"):
            with Image.open(folder/name) as im:
                row = [im.getpixel((x, 900))[2] > 100 for x in range(1920)]
                self.assertGreater(im.getpixel((100, 100))[1], 180)
            edge.append(row.index(True))
        self.assertAlmostEqual(edge[0], 1300, delta=6)
        self.assertAlmostEqual(edge[1], (1300/1920-1/3)*1.5*1920, delta=12)
        self.assertFalse((folder/"f31.png").exists())


class Care(test_faces.Base):
    def test_a_scar_is_finished_from_the_portrait_in_every_picture(self):
        self.drama()
        with lf.editing(self.state, self.sid) as story:
            story["cast"][0]["marks"] = "a pale scar through the left eyebrow"
        story = self.do("picture")
        take = lf.chosen(story["scenes"][0])
        self.assertEqual((story["problem"], take["mended"], len(story["scenes"][0]["takes"])), (None, [story["cast"][0]["id"]], 2))
        asked = [b["prompt"] for k, b in self.asked if k == "draw"]
        self.assertEqual(sum("Always clearly visible on Clara: a pale scar" in p for p in asked), 3)
        self.assertEqual(self.drawings("A new photograph"), 1)

    def test_a_finish_that_harms_the_face_is_thrown_away(self):
        self.drama()
        with lf.editing(self.state, self.sid) as story:
            story["cast"][0]["marks"] = "a scar"
        story = self.do("picture")
        before = lf.chosen(story["scenes"][0])
        with patch.object(run.Run, "compare", side_effect=[before["faces"], [dict(before["faces"][0], score=.1)]]):
            story = self.do("picture", scenes=self.ids())
        self.assertNotIn("mended", lf.chosen(story["scenes"][0]))
        self.assertEqual(self.files(), {n for s in story["scenes"] for t in s["takes"] for n in (t["file"], t["file"].replace(".jpg", "-small.jpg"))})

    def test_two_people_are_told_to_notice_each_other(self):
        self.drama((("Clara", "Jonas"), ("Clara",)))
        self.do("picture")
        two, one = [b["prompt"] for k, b in self.asked if k == "draw" and b["prompt"].startswith("A new photograph")]
        self.assertIn("Clara and Jonas are together in one moment", two)
        self.assertNotIn("together", one)

    def test_only_the_tapped_spot_is_drawn_again(self):
        self.drama()
        story = self.do("picture")
        folder, old = lf.folder(self.state, self.sid), lf.chosen(story["scenes"][0])["file"]
        make = self.studio.make
        self.studio.make = lambda kind, body, note, check: (test_faces.png(Image.new("RGB", (1024, 1024), (250, 250, 0))), {}) if "a detail of" in body["prompt"] else make(kind, body, note, check)
        story = self.do("change", scenes=self.ids(), note="the hand holds the menu", spot=[.9, .8])
        take = lf.chosen(story["scenes"][0])
        self.assertEqual((story["problem"], take["change"], len(take["faces"])), (None, "the hand holds the menu", 1))
        with Image.open(folder/old) as a, Image.open(folder/take["file"]) as b:
            self.assertGreater(b.getpixel((1497, 742))[0], 200)
            for at in ((300, 300), (900, 700), (1497, 300)):
                self.assertLess(max(abs(x-y) for x, y in zip(a.getpixel(at), b.getpixel(at))), 12)
