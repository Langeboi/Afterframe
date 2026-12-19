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

    def test_phrase_and_title(self):
        clip=scene()
        def script():
            return focus.overlay(clip,render.HEADER,render.stamp,render.headline)
        text=script()
        self.assertIn("0:00:00.00,0:00:33.00,Head",text)
        rows = [line for line in text.splitlines() if ",Voice," in line]
        self.assertIn("WHO KNOWS",rows[0])
        self.assertIn("THE ANSWER?",rows[1])
        self.assertEqual(rows[0].split(",")[1:3],rows[1].split(",")[1:3])
        self.assertNotIn(r"\alpha&HFF&",text)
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


class FastDialogue(unittest.TestCase):
    def test_clause_boundaries_and_export_agree(self):
        import delivery
        text="who built the clock, are you sure that was his name?"
        words=[[i*.2,i*.2+.18,w] for i,w in enumerate(text.split())]
        spans=list(focus.phrases(words))
        lines=[" ".join(w[2] for w in words[i:j]) for i,j in spans]
        self.assertEqual(lines,["who built the clock,","are you sure","that was his name?"])
        exported=delivery.subtitles(dict(start=0,words=words))
        self.assertEqual(exported.splitlines()[2::4],lines)
        self.assertEqual(focus.row_split(["WHO","BUILT","THE","CLOCK,"]),2)

    def test_punctuation_and_titles(self):
        import worker
        text='Ask Dr. Bailey. “Where is it?” Check New York City.'
        words=[[i*.2,i*.2+.18,w] for i,w in enumerate(text.split())]
        self.assertEqual([x[2] for x in worker.sentences(words)],["Ask Dr. Bailey.","“Where is it?”","Check New York City."])
        self.assertEqual(list(focus.phrases(words)),[(0,3),(3,6),(6,10)])
        self.assertNotEqual(focus.row_split(["CHECK","NEW","YORK","CITY."]),2)
        self.assertNotEqual(focus.row_split(["INSIDE","THE","WHOLE","PLACE"]),2)

    def test_early_lead_does_not_hide_first_reply(self):
        clip=dict(start=3,end=4,words=[[3,3.10,"No!"],[3.12,3.35,"Go!"]])
        first,last=focus.caption_windows(clip)
        self.assertGreater(first[3],first[2])
        self.assertEqual(first[3],last[2])
        self.assertLessEqual(last[2],.121)

    def test_rapid_phrases_do_not_overlap_or_leave_single_word_tail(self):
        words=[[i*.14,i*.14+.12,w] for i,w in enumerate("we need to get out of here".split())]
        clip=dict(start=0,end=2,words=words)
        windows=list(focus.caption_windows(clip))
        self.assertEqual(len(windows),2)
        self.assertEqual(windows[0][3],windows[1][2])
        self.assertTrue(all(3<=j-i<=4 and a<b for i,j,a,b in windows))
        self.assertEqual(windows[-1][1],len(words))

    def test_large_consistent_offset_requires_evidence(self):
        from caption_sync import align
        text="We need to get out of here before the next train arrives".split()
        words=[[3+i*.2,3.18+i*.2,w] for i,w in enumerate(text)]
        heard=[[a-2,b-2,w,.94] for a,b,w in words]
        result,report=align(words,heard,0,9)
        self.assertEqual(report["status"],"aligned")
        self.assertEqual(report["offset_ms"],-2000)
        self.assertEqual(result[0][0],1)
        self.assertEqual([w[2] for w in result],text)
        self.assertEqual(align(words,heard[:8],0,9)[1]["status"],"review")
