"""Regression cases for editorial boundaries, final audio and progress."""
import os
from pathlib import Path
import tempfile
import subprocess
import unittest
from unittest.mock import patch

import caption_sync as sync
import render
import telemetry as t
import worker
from common import read
from test_pipeline import dialogue, judge


class EditTests(unittest.TestCase):
    def test_story_boundaries(self):
        words=dialogue()
        words[-1][2]="stranger?"
        clip=worker.select(words,42,judge)[0]
        self.assertTrue(clip["words"][-1][2].endswith("."))
        self.assertLess(clip["edit"]["turn"],clip["edit"]["payoff"])
        next_word=next(w for w in words if w[0]>clip["words"][-1][1])
        self.assertLessEqual(clip["end"],next_word[0])
        for token in ("unfinished","Really?","Wait...","But,"):
            self.assertIsNone(worker.resolution((1,2,token),None))

    def test_no_arbitrary_time_splits(self):
        words=[[i,i+.7,"and"] for i in range(40)]
        self.assertEqual(len(worker.sentences(words)),1)
        with self.assertRaises(ValueError):
            worker.select(words,40,judge)

    def test_reject_invalid_turn(self):
        def bad(rows,choices):
            return [dict(judge(rows,choices)[0],turn=choices[0][1])]
        with self.assertRaises(ValueError):
            worker.select(dialogue(),42,bad)

    def test_clockwork_keeps_the_reveal(self):
        from subtitles import reuse
        sample=Path(__file__).parent/"sample/Clockwork.S01E01.mp4"
        words,_=reuse(sample,{"streams":[]},42.75,"sample")
        with patch.dict(worker.SETTINGS,clear=True):
            clip=worker.select(words,42.75,worker.lightweight)[0]
        self.assertEqual(clip["words"][-1][2],"friend.")
        self.assertGreaterEqual(clip["edit"]["tail"],.5)
        self.assertEqual(clip["start"],0)

    def test_only_cut_measured_silence(self):
        clip=dict(start=5,end=38,words=[[5,6,"Wait."],[8,9,"Who?"],[36,37,"Me."]],
                  edit=dict(turn=3,payoff=31))
        with patch("render.subprocess.run") as run:
            run.return_value.stderr=b""
            render.tighten(None,clip,30)
            self.assertNotIn("cuts",clip)
            run.return_value.stderr=b"silence_start: 1.1\nsilence_end: 2.9"
            render.tighten(None,clip,30)
            self.assertLess(clip["end"],38)
            self.assertAlmostEqual(clip["words"][-1][1],clip["end"]-1)
            self.assertAlmostEqual(clip["edit"]["payoff"],clip["end"]-7,places=2)
            self.assertGreaterEqual(clip["end"]-clip["start"],30)

    def test_progress(self):
        with tempfile.TemporaryDirectory() as folder,patch.multiple(t,current={},role="controller",root=Path(folder)):
            t.stage("Inspecting media","first")
            t.stage("Ranking scenes","first")
            t.progress(43,window=3,windows=4)
            t.stage("Rendering","first",clip=2,total=3)
            t.clip_progress(50,"Encoding")
            pulse=read(Path(folder)/"controller.pulse")
            self.assertEqual(pulse["percent"],74)
            self.assertEqual(pulse["clipPercent"],50)
            self.assertNotIn("windows",pulse)
            t.stage("Inspecting media","second")
            self.assertEqual(t.current["percent"],2)
            t.stage("Reading Pulse feeds")
            t.stage("Animating Pulse")
            t.progress(100,frame=999,frames=1000)
            self.assertEqual(t.current["percent"],99)

    @unittest.skipUnless(os.getenv("SMOKE"),"set SMOKE=1 to run FFmpeg")
    def test_actual_frame_and_audio_cut(self):
        with tempfile.TemporaryDirectory() as folder,patch.dict(render.PROFILE,encoder="x264",threads=2):
            src=Path(folder)/"fixture.mp4"
            out=Path(folder)/"result.mp4"
            subprocess.run(render.FF+["-f","lavfi","-i","color=red:s=320x180:r=30:d=4,"
                "drawbox=color=blue:t=fill:enable='gte(t,2)'","-f","lavfi","-i",
                "sine=frequency=550:duration=4,volume=0:enable='lt(t,2)'",
                "-c:v","libx264","-c:a","aac",str(src)],check=True)
            clip=dict(start=0,end=3,cuts=[(30,60)],title="Cut",style="close",words=[],fade="off",soundtrack="off")
            with patch("close.plan",return_value=([],[])):
                render.render(src,out,clip,"Example",1)
            frames=subprocess.check_output(render.FF+["-i",str(out),"-vf",
                "crop=8:8:416:944,scale=1:1,format=rgb24","-f","rawvideo","pipe:1"])
            self.assertEqual([i for i in range(90) if frames[3*i+2]>180],list(range(30,90)))
            audio=sync.samples(out)
            self.assertLess(max(abs(audio[8000:15200])),.005)
            self.assertGreater(max(abs(audio[16800:24000])),.01)


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.words=[[12+i*.4,12+i*.4+.3,w] for i,w in enumerate("Ask an AI model to read.".split())]
        self.heard=[[a-12+.2,b-12+.2,w.lower(),.96] for a,b,w in self.words]

    def test_retime_without_rewriting(self):
        self.heard[2][2]="aye"
        result,report=sync.align(self.words,self.heard,12,15)
        self.assertEqual(report["status"],"aligned")
        self.assertEqual(report["matched"],5)
        self.assertEqual(result[2],[13,13.3,"AI"])
        self.assertTrue(all(x[1]<=y[0] for x,y in zip(result,result[1:])))

    def test_display_lead_is_frame_aligned_and_does_not_change_words(self):
        visible=sync.display_words(self.words,12,90)
        self.assertEqual(visible[0][0],12)
        self.assertAlmostEqual(visible[1][0],12.30)
        self.assertAlmostEqual(sync.display_words(self.words,12,0)[1][0],12.4)
        self.assertEqual(self.words[1][0],12.4)
        self.assertEqual([w[1:] for w in self.words],[w[1:] for w in visible])

    def test_missing_word_between_touching_anchors(self):
        self.heard.pop(2)
        self.heard[1][1]=self.heard[2][0]
        updated,report=sync.align(self.words,self.heard,12,15)
        self.assertEqual(report["status"],"aligned")
        self.assertEqual(updated[2][2],"AI")
        self.assertTrue(all(x[1]<=y[0] for x,y in zip(updated,updated[1:])))
        self.assertEqual(updated[3][0],13.4)

    def test_uncertain_input_retains_original(self):
        for heard in [[],self.heard[:3],[[a+2,b+2,w,p] for a,b,w,p in self.heard]]:
            result,report=sync.align(self.words,heard,12,15)
            self.assertIs(result,self.words)
            self.assertEqual(report["status"],"review")

    def test_recover_one_good_passage_without_moving_different_dialogue(self):
        words=[[12.45+i*.25,12.65+i*.25,w] for i,w in enumerate(
            "Meet me at the station. No that was never the plan.".split())]
        heard=[[a-12.32,b-12.32,t,.95] for a,b,t in words[:5]]
        unchanged,report=sync.align(words,heard,12,16)
        self.assertEqual(report["status"],"review")
        fixed,details=sync.repair_runs(unchanged,heard,12,16,report)
        self.assertEqual(details["partial"],5)
        self.assertEqual(details["status"],"aligned")
        self.assertAlmostEqual(fixed[0][0],12.13)
        self.assertEqual(fixed[5:],words[5:])
        heard[2][3]=.1
        self.assertIs(sync.repair_runs(words,heard,12,16,report)[0],words)

    def test_timeout_keeps_queue_moving(self):
        with patch("caption_sync.subprocess.run",side_effect=subprocess.TimeoutExpired("speech",105)):
            result,report=sync.review(None,self.words,12,15)
        self.assertEqual(report["status"],"unavailable")
        self.assertEqual(result,self.words)

    def test_detect_final_track_drift(self):
        import numpy as np
        a=np.repeat(np.random.default_rng(42).random(3500),160)
        with patch("caption_sync.samples",return_value=np.roll(a,1600)):
            report=dict(status="aligned")
            sync.verify(a,"out",report)
            self.assertEqual(report["status"],"review")
            self.assertFalse(report["audio_verified"])


class TypographyTests(unittest.TestCase):
    def test_questions_urgency_and_payoff(self):
        import focus
        self.assertEqual(focus.impact('Really?”'),"question")
        self.assertEqual(focus.impact("Run!"),"urgent")
        self.assertEqual(focus.impact("12 GB"),"figure")
        self.assertEqual(focus.impact("I miss him.","payoff","quiet"),"quiet")
        clip=dict(start=2,end=36,title="Why did he leave the door unlocked?",
                  words=[[2,2.4,"Who?"],[4,4.4,"You."],[7,7.4,"Fine."],[35,35.8,"Me."]],
                  edit=dict(turn_word=1,tone="reveal",payoff=33))
        self.assertEqual(focus.caption_face(clip,1,2)[0],"DejaVu Serif")
        self.assertEqual(focus.caption_face(clip,2,3)[0],"DejaVu Sans")
        for text in (render.overlay(clip,"TV",1),focus.overlay(clip,render.HEADER,render.stamp,render.headline)):
            self.assertIn(r"\fnDejaVu Serif",text)
            # Neither a question nor a closing pronoun warrants an accent.
            self.assertNotIn("FFEA20",text)
            self.assertNotIn("25CAFF",text)
            self.assertIn(r"\move(",text)

    def test_titles_are_contextual_and_can_stay_short(self):
        rows=["What happened?", "Why did you change the locks?", "I left."]
        self.assertEqual(worker.opening_title(rows,"The Truth"),rows[1])
        self.assertEqual(worker.opening_title(rows,"Locked Out"),"Locked Out")
        self.assertEqual(worker.opening_title(rows),"Why did you change the locks?")
        self.assertEqual(worker.opening_title(rows,"She comes home to a different lock."),
                         "She comes home to a different lock.")

    def test_pulse_heading_fit(self):
        import pulse_video
        for title in ("Hidden cost","Why does reading a book slow AI down?",
                      "Twice the text means four times the scores"):
            lines,face=pulse_video.heading(title)
            self.assertEqual(" ".join(lines),title.upper())
            self.assertEqual(len(lines),1 if len(title)<20 else 2)
            self.assertTrue(all(face.getlength(line)<=838 for line in lines))
