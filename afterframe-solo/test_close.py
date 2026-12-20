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
        for x, y, expected in ((.42,.58,1200),(.3,.7,720),(.1,.9,None)):
            both = [Face(x,.1,80), Face(y,.1,110)]
            result = close.framing([both]*5, 2.4)
            self.assertEqual(result, (expected,.5) if expected else None)
        self.assertIsNone(close.framing([[], [], [Face(.1,.1,90)]], 2))
        self.assertIsNone(close.framing([[Face(.24,.14,90,profile=True)]]*5, 2.4))
        self.assertEqual(close.framing([[]]*5, 2.4), (720,.5))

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
            self.assertEqual(close.analyze(src,clip,2), ([],[(0,2,.5)]))
            with patch.dict(os.environ, EDIT_STYLE="close"), patch("close.plan",
                    return_value=([(0,17/30,.25)],[(17/30,39/30,.625)])):
                render.render(src,out,clip,"Test",1)
            raw=subprocess.check_output(render.FF+["-i",str(out),"-vf",
                "crop=8:8:416:944,scale=1:1,format=rgb24","-f","rawvideo","pipe:1"])
            self.assertEqual(len(raw),180)
            blue = [i for i in range(60) if raw[3*i+2]>180]
            self.assertEqual(blue,list(range(17,39)))


if __name__=="__main__":
    unittest.main()
