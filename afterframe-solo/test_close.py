import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import close
from close import Face
import focus
import render


class Close(unittest.TestCase):
    def test_group_sizes_and_movement(self):
        for x, y, expected in ((.42,.58,1200),(.3,.7,720)):
            both = [Face(x,.1,80), Face(y,.1,110)]
            result = close.framing([both]*5, 2.4)
            self.assertEqual(result, (expected,.5))
        # Too far apart for any crop: the widest crop holds one of them whole, not neither.
        self.assertEqual(close.framing([[Face(.1,.1,80), Face(.9,.1,110)]]*5, 2.4), (720,.3125))
        self.assertIsNone(close.framing([[], [], [], [Face(.1,.1,90)]], 2))
        # A side-on face near the edge stays whole in the widest crop, leaning to the middle.
        self.assertEqual(close.framing([[Face(.24,.14,90,profile=True)]]*5, 2.4), (720,.4825))
        self.assertEqual(close.framing([[]]*5, 2.4), (720,.5))

    def test_wide_group_keeps_the_most_faces(self):
        sizes = close.levels({})
        group = [Face(x, .06, 100) for x in (.1, .35, .6, .9)]
        height, x = close.framing([group]*8, 16/9, sizes)
        self.assertEqual(height, 760)  # The widest crop.
        half = 1080/height/(16/9)/2
        inside = [f for f in group if f.x-f.width/2 >= x-half and f.x+f.width/2 <= x+half]
        self.assertEqual(len(inside), 3)  # Three of four whole faces, none cut in half.
        self.assertTrue(all(abs(f.x-x) > half+f.width/2 for f in group if f not in inside))
        # A tie keeps the person who is talking.
        pair = [Face(.15, .06, 100), Face(.85, .06, 100, 12)]
        height, x = close.cover(pair, 2.39, sizes)
        self.assertGreater(x, .5)
        # Faces found in only a third of a wide shot's samples still frame it.
        sparse = [[Face(.2, .05, 100), Face(.8, .05, 100)]]*3 + [[]]*6
        self.assertEqual(close.framing(sparse, 16/9, sizes), (760, .5))

    def test_side_on_faces_are_found(self):
        import numpy as np
        class NoFaces:
            def detect(self, frame):
                return 1, None
        class Profiles:
            # The cascade sees one face each way: left in the picture, and right in the mirror.
            def detectMultiScale(self, image, *args, **kwargs):
                return [(100, 120, 40, 40)]
        gray = np.random.default_rng(1).integers(0, 255, (432, 768), dtype=np.uint8)
        frame = np.dstack([gray]*3)
        faces, _ = close.detect(NoFaces(), frame, gray, [], False, Profiles())
        self.assertEqual([round(f.x, 3) for f in faces], [.156, .844])
        self.assertTrue(all(f.profile for f in faces))
        self.assertEqual(close.detect(NoFaces(), frame, gray, [], False)[0], [])
        # Two diners facing each other across a table: both kept, never the empty middle.
        sizes = close.levels({})
        diners = [[Face(.3, .07, 100, profile=True), Face(.7, .07, 100, profile=True)]]*6
        height, x = close.framing(diners, 16/9, sizes)
        half = 1080/height/(16/9)/2
        self.assertTrue(all(abs(f.x-x)+f.width/2 <= half for f in diners[0]))

    def test_zoom_never_cuts_a_group(self):
        sizes = close.levels({})
        samples = lambda xs: [(n, [Face(x, .06, 100) for x in xs]) for n in range(0, 90, 6)]
        # Two people who need the usual size zoom out, not in to the tight size.
        self.assertEqual(close.zoom_to(samples((.22, .78)), 0, 3, .5, 960, 16/9, sizes), 760)
        # A group that needs the widest crop stays at it.
        self.assertEqual(close.zoom_to(samples((.15, .5, .85)), 0, 3, .5, 760, 16/9, sizes), 760)
        # A single face keeps the usual swap.
        self.assertEqual(close.zoom_to(samples((.5,)), 0, 3, .5, 1140, 16/9, sizes), 960)
        self.assertEqual(close.zoom_to(samples((.5,)), 0, 3, .5, 960, 16/9, sizes), 1140)
        self.assertEqual(close.zoom_to([], 0, 3, .5, 760, 16/9, sizes), 960)
        # The rhythm honours it: the group is never shown tighter than it needs.
        clip = dict(start=0, end=30, edit=dict(turn=8, payoff=20),
                    words=[[i*.5, i*.5+.4, "word."] for i in range(60)])
        tight, medium, _ = focus.rhythm(clip, 16/9, [], [(0, 30, .5, 760, 760)], cuts=[(120, 135)])
        self.assertEqual({v[3] for v in tight+medium}, {760})
        self.assertEqual({focus.settled(v[2]) for v in tight+medium}, {.5})  # No sideways nudge.
        tight, medium, _ = focus.rhythm(clip, 16/9, [(0, 30, .5, 960, 760)], [])
        self.assertEqual({v[3] for v in tight+medium}, {960, 760})

    def test_track_keeps_a_moving_face_centred(self):
        # A face walks from 0.35 to 0.6 across three seconds, sampled five times a second.
        samples = [(n, [Face(.35+.25*n/90, .1, 100)]) for n in range(0, 90, 6)]
        x = close.track(samples, 0, 90, .35, 1140, 16/9)
        self.assertIsInstance(x, close.Track)
        self.assertLessEqual(len(x.keys), close.MAX_KEYS)
        for n, faces in samples[2:-2]:
            self.assertAlmostEqual(x.at(n/30), faces[0].x, delta=.04)
        expr = focus.position(0, x)
        self.assertIn("clip((t-", expr)
        self.assertEqual(focus.settled(x), x)  # Splits keep following the face.
        # A face that holds still keeps a fixed crop.
        still = [(n, [Face(.42+(.004 if n % 12 else 0), .1, 100)]) for n in range(0, 90, 6)]
        self.assertEqual(close.track(still, 0, 90, .42, 1140, 16/9), .42)
        # Faces outside the crop (someone else in the background) are not followed.
        other = [(n, [Face(.42, .1, 100), Face(.9, .1, 100)]) for n in range(0, 90, 6)]
        self.assertEqual(close.track(other, 0, 90, .42, 1140, 16/9), .42)

    def test_requires_consistent_speaker_evidence(self):
        left = Face(.3,.1,100,10)
        right = Face(.7,.1,100)
        self.assertEqual(close.framing([[left,right]]*6,2.4), (1920,.3))
        self.assertEqual(close.framing([[left,Face(.7,.1,100,6)]]*6,2.4), (720,.5))
        self.assertEqual(close.framing([[left,right]]*3,2.4), (720,.5))

    def test_focus_pull_and_transient_jump(self):
        a,b = Face(.72,.1,100), Face(.16,.18,100)
        def sections(groups):
            return close.sections([(6*i,g) for i,g in enumerate(groups)], 6*len(groups))
        parts = sections([[a]]*4 + [[a,b],[b],[b]])
        self.assertEqual([stop for _,stop in parts], [24,42])
        self.assertEqual(parts[1][0][0][1],[b])
        self.assertEqual(len(sections([[a]]*4+[[b]]+[[a]]*4)),1)

    def test_detection_fallback_and_portrait(self):
        with patch("close.analyze",side_effect=RuntimeError):
            self.assertEqual(close.plan(None,{},2), ([],[]))
        with patch("close.analyze",side_effect=AssertionError):
            self.assertEqual(close.plan(None,{},.5625), ([],[]))

    def test_caption_position(self):
        clip=dict(title="What?", start=8, end=45, words=[[8,9,"What?"]])
        cue = focus.overlay(clip,render.HEADER,render.stamp,render.headline,lower=True)
        self.assertIn(r"\move(510,1355,510,1345,0,140)",cue)
        self.assertIn("0:00:00.00,0:00:37.00,Head",cue)  # Stays for the whole Short.
        self.assertIn(r"\pos(535,263)",cue)

    @unittest.skipUnless(os.getenv("SMOKE"), "set SMOKE=1 to run FFmpeg")
    def test_real_detector_and_frame_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp)/"bands.mp4", Path(tmp)/"result.mp4"
            subprocess.run(render.FF+["-f","lavfi","-i","color=red:s=640x320:r=30:d=2,"
                            "drawbox=x=320:y=0:w=320:h=320:c=blue:t=fill",
                            "-f","lavfi","-i","sine=duration=2","-c:v","libx264","-c:a","aac",str(src)],
                           check=True)
            clip=dict(start=0,end=2,words=[],title="Cut",fade="off")
            # No faces: the widest centred crop, which no zoom punches in on.
            self.assertEqual(close.analyze(src,clip,2), ([],[(0,2,.5,760,760)]))
            with patch.dict(os.environ, EDIT_STYLE="close"), patch("close.plan",
                    return_value=([(0,17/30,.25)],[(17/30,39/30,.625)])):
                render.render(src,out,clip,"Test",1)
            raw=subprocess.check_output(render.FF+["-i",str(out),"-vf",
                "crop=8:8:416:944,scale=1:1,format=rgb24","-f","rawvideo","pipe:1"])
            self.assertEqual(len(raw),180)
            blue = [i for i in range(60) if raw[3*i+2]>180]
            self.assertEqual(blue,list(range(17,39)))

    @unittest.skipUnless(os.getenv("SMOKE"),"set SMOKE=1 to run FFmpeg")
    def test_track_moves_the_crop(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp)/"walk.mp4", Path(tmp)/"result.mp4"
            # A blue square walks from left to right on a red background.
            subprocess.run(render.FF+["-f","lavfi","-i","color=red:s=1280x720:r=30:d=3",
                            "-f","lavfi","-i","color=blue:s=200x200:r=30:d=3",
                            "-f","lavfi","-i","sine=duration=3","-filter_complex",
                            "[0][1]overlay=x='200+600*t/3':y=260[v]","-map","[v]","-map","2:a",
                            "-c:v","libx264","-c:a","aac",str(src)],check=True)
            clip=dict(start=0,end=3,words=[],title="Walk",fade="off")
            centre = lambda t: (300+600*t/3)/1280
            path = close.Track(tuple((t/2, round(centre(t/2), 4)) for t in range(7)))
            with patch.dict(os.environ, EDIT_STYLE="close"), patch("close.plan",
                    return_value=([(0,3,path,1140)],[])):
                render.render(src,out,clip,"Test",1)
            raw=subprocess.check_output(render.FF+["-i",str(out),"-vf",
                "crop=8:8:536:956,scale=1:1,format=rgb24","-f","rawvideo","pipe:1"])
            blue = sum(raw[3*i+2]>180 for i in range(len(raw)//3))
            self.assertGreater(blue, len(raw)//3*.9)  # The square stays in the middle.


if __name__=="__main__":
    unittest.main()
