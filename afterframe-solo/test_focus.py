import os
from pathlib import Path
import tempfile
import subprocess
import unittest
from unittest.mock import patch

import focus
import render


def scene():
    return dict(start=12, end=45, title="Who knows the answer?",
                words=[[12+i*.26,12.25+i*.26,w] for i,w in enumerate("Who knows the answer? I do.".split())])


class Focus(unittest.TestCase):
    def test_confidence_and_groups(self):
        self.assertIsNone(focus.center([[],[],[(.3,.16)]],.5))
        self.assertIsNone(focus.center([[ (.25,.1),(.75,.1) ]]*3,.5))
        self.assertAlmostEqual(focus.center([[(.68,.12)],[(.65,.12)],[(.70,.12)]],.5),.68)
        self.assertAlmostEqual(focus.center([[(.90,.12)]]*3,.5),.75)

    def test_frame_fallback(self):
        with patch("focus.shots",side_effect=subprocess.TimeoutExpired("ffmpeg",100)):
            self.assertEqual(focus.plan(None,scene(),16/9),[])
        with patch("focus.shots",side_effect=AssertionError):
            self.assertEqual(focus.plan(None,scene(),.5625),[])
        self.assertIn("crop=1080:1920",focus.graph(.5625,[]))

    def test_orientation(self):
        data = {"streams":[{"codec_type":"video","display_aspect_ratio":"16:9",
                            "side_data_list":[{"rotation":-90}]}]}
        self.assertAlmostEqual(focus.aspect(data),9/16)

    def test_pause_and_punctuation(self):
        words=scene()["words"]
        words.append([18,18.3,"Really?"])
        self.assertEqual(list(focus.phrases(words)),[(0,4),(4,6),(6,7)])

    def test_reveal_and_title(self):
        clip=scene()
        def script():
            return focus.overlay(clip,render.HEADER,render.stamp,render.headline)
        text=script()
        self.assertIn("0:00:05.20,Head",text)
        self.assertIn(r"WHO{\alpha&HFF&} KNOWS",text)
        self.assertIn("0:00:00.16",text)
        self.assertIn("ANSWER?",text)
        clip.update(captions=False,brand=r"Studio{\pos(0,0)}")
        self.assertNotIn(",Voice,",script())
        self.assertNotIn(r"\pos(0,0)",script())

    @unittest.skipUnless(os.getenv("SMOKE"),"set SMOKE=1 to run FFmpeg")
    def test_crop_and_restore(self):
        # A red left half and blue right half verify pixel placement on each side of the cut.
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)/"bands.mp4"
            out = Path(tmp)/"result.mp4"
            subprocess.run(render.FF+["-f","lavfi","-i","color=red:s=640x320:r=30:d=3,"
                            "drawbox=x=320:y=0:w=320:h=320:c=blue:t=fill",
                            "-f","lavfi","-i","sine=duration=3","-c:v","libx264","-c:a","aac",str(src)],
                           check=True)
            clip=dict(scene(),start=0,end=3,words=[],style="focus",fade="off")
            with patch("focus.plan",return_value=[(0,1,.25),(1,2,.75)]):
                render.render(src,out,clip,"Test",1)
            pixels=subprocess.check_output(render.FF+["-i",str(out),"-vf",
                "fps=1,crop=8:8:142:944,scale=1:1,format=rgb24","-f","rawvideo","pipe:1"])
            self.assertEqual(len(pixels),9)
            self.assertTrue(pixels[0]>180 and pixels[5]>180 and pixels[6]>180,pixels)


if __name__=="__main__":
    unittest.main()
