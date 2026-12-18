"""Offline checks for episode edits, source separation and length repair."""
from pathlib import Path
import tempfile
import subprocess
import os
import unittest
from unittest.mock import patch

import controller
import media
import worker
import story_arc
import render
import caption_sync
import pulse_news as news
from test_pulse import PAIR,writer_output


class EpisodeStory(unittest.TestCase):
    def events(self):
        words=[]
        for at,line in [(0,"This hungry cat has nowhere to go. I will share my lunch with you."),
                        (250,"The other kids laughed at Tom. He walked home alone and cried."),
                        (515,"Tom sat alone on the balcony. The cat he fed came back.")]:
            words.extend([at+i,at+i+.8,w] for i,w in enumerate(line.split()))
        return words

    def build(self,faithful=True):
        guesses=[dict(events=[dict(first=0,last=1,event=e)]) for e in ("Tom feeds cat","Tom bullied","Cat returns")]
        guesses+=[dict(connected=True,setup=0,setback=1,payoff=2,score=96),
                  dict(same_subject=True,setup_returns=True,clear_setback=True,faithful=faithful,
                       title="Who stayed with Tom?",description="Tom shares his lunch.",tone="quiet")]
        words=self.events()
        with patch.object(story_arc,"request",side_effect=guesses):
            return story_arc.build(worker.sentences(words),words,600,{})

    def test_visual_payoff_keeps_silent_footage_without_inventing_captions(self):
        words=self.events()[:-12]
        rows=worker.sentences(words)
        observed=[(0,16,"[Frame] Tom feeds a cat."),(250,266,"[Frame] Tom walks home crying."),
                  (515,531,"[Frame] The same cat sits beside Tom.")]
        guesses=[dict(events=[dict(first=0,last=0,event=e)]) for _,_,e in observed]
        guesses+=[dict(connected=True,setup=0,setback=1,payoff=2,score=96),
                  dict(same_subject=True,setup_returns=True,clear_setback=True,faithful=True,
                       title="Who stayed with Tom?",description="Tom shares his lunch.",tone="quiet")]
        with patch.object(story_arc,"observe",return_value=observed),patch.object(
                story_arc,"request",side_effect=guesses) as call:
            clip=story_arc.build(rows,words,600,{},source=Path("demo"))
        controller.validate([clip],600)
        self.assertTrue(clip["edit"]["visual"])
        self.assertIn("same cat",call.call_args.args[1][-1])
        self.assertTrue(all("[Frame]" not in w[2] for w in clip["words"]))
        self.assertLess(clip["words"][-1][1],clip["edit"]["payoff"])

    def test_visual_boundary_respects_speech(self):
        spans=story_arc.visual_rows([(6,11,"Complete line.")],[(4,"cat"),(12,"balcony")],16)
        self.assertEqual(spans[0][1],11)
        self.assertEqual(spans[1][0],11)
        self.assertIn("Complete line.",spans[0][2])

    def test_return_is_required(self):
        self.assertIsNone(self.build(False))

    def test_three_separate_ranges_share_one_timeline(self):
        clip=self.build()
        controller.validate([clip],600)
        self.assertEqual(len(clip["segments"]),3)
        self.assertLess(clip["end"],45)
        self.assertLess(clip["edit"]["turn"],clip["edit"]["payoff"])
        self.assertLess(clip["words"][-1][1],clip["end"])
        self.assertTrue(all(y[0]-x[1]<2 for x,y in zip(clip["words"],clip["words"][1:])))
        clip["segments"].reverse()
        with self.assertRaises(ValueError):
            controller.validate([clip],600)

    def test_extended_scene_only_if_supported(self):
        words=[[i*.5,i*.5+.4,"answer." if i%10==9 else "dialogue"] for i in range(160)]
        def choose(rows,choices):
            idx=next(n for n,(i,j) in enumerate(choices) if i==0 and j>=12)
            return [dict(id=idx,score=90,turn=5,title="Test",description="Test",context=context)]
        # Choose a late reply rather than simply filling the duration.
        words[119][2]="Why?"
        with patch.dict(worker.SETTINGS,clear=True):
            context="none"
            with self.assertRaises(ValueError):
                worker.select(words,80,choose)
            context="answer"
            clip=worker.select(words,80,choose)[0]
            self.assertTrue(60<clip["end"]<=90)
            controller.validate([clip],80)
            worker.SETTINGS["contextMax"]=59
            def reject_long(rows,choices):
                self.assertTrue(all((j-i+1)*5<=59 for i,j in choices))
                return []
            with self.assertRaises(ValueError):
                worker.select(words,80,reject_long)

    def test_series_identity(self):
        def show(path):
            return media.series(dict(kind="tv",relative=path,origin="tv"))
        self.assertEqual(show("Harbor/Season 01/S01E01.mp4"),show("Harbor/Season 15/S15E04.mp4"))
        self.assertEqual(show("Harbor.S01E02.mp4"),show("Harbor.S02E01.mp4"))
        self.assertNotEqual(show("Harbor (2024)/S01E01.mp4"),show("Harbor (2010)/S01E01.mp4"))
        self.assertIsNone(media.series(dict(kind="movie",relative="film.mp4")))

    @unittest.skipUnless(os.getenv("SMOKE"),"set SMOKE=1 to run FFmpeg")
    def test_join_and_audio_past_one_minute(self):
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/"source.mkv"
            cut=Path(tmp)/"cut.mkv"
            subprocess.run(render.FF+["-f","lavfi","-i","color=red:s=160x90:r=30:d=100,"
                "drawbox=color=green:t=fill:enable='gte(t,30)',drawbox=color=blue:t=fill:enable='gte(t,70)'",
                "-f","lavfi","-i","sine=frequency=400:duration=100","-c:a","flac","-c:v","libx264",str(src)],check=True)
            with patch.object(story_arc,"vision_model",return_value="test"),patch.object(
                    story_arc,"describe",return_value="a test frame") as describe,patch.object(
                    story_arc.urllib.request,"urlopen"):
                frames=story_arc.observe(src,[],100,{},None)
            self.assertGreaterEqual(describe.call_count,12)
            self.assertIn("a test frame",frames[0][2])
            story_arc.assemble(src,[[0,22],[34,56],[75,97]],cut)
            self.assertAlmostEqual(len(caption_sync.samples(cut))/16000,66,places=1)
            for i,at in enumerate([20,23,65]):
                pixel=subprocess.check_output(render.FF+["-ss",str(at),"-i",str(cut),"-vf","scale=1:1,format=rgb24",
                    "-frames:v","1","-f","rawvideo","pipe:1"])
                self.assertEqual(max(range(3),key=lambda j:pixel[j]),i)


class PulseLength(unittest.TestCase):
    def test_short_script_expands_without_changing_citations(self):
        short=writer_output()
        for row in short["beats"].values():
            row["line"]="Acme introduced a computer for students."
        lines={name:dict(point="Acme launched a new portable computer for students travelling between classrooms.",
                         detail="It runs software locally and includes a detachable keyboard.") for name in news.SCENES}
        with patch.object(news,"ask",side_effect=[short,lines,dict.fromkeys(news.REVIEW["required"],True)]) as ask:
            result=news.write_story("local",PAIR)
        self.assertEqual(ask.call_count,3)
        self.assertEqual(sum(len(x["line"].split()) for x in result["beats"]),120)
        self.assertEqual([x["source"] for x in result["beats"]],[1,2,1,2,1,2])

    def test_second_pass_adds_detail_to_an_undersized_rewrite(self):
        plan=writer_output()
        for row in plan["beats"].values():
            row["line"]="Acme introduced a computer for students."
        lines={name:dict(point="Acme launched a portable computer.",
                         detail="Students can take it between classrooms.") for name in news.SCENES}
        additions={name:"The keyboard detaches, and the software can run locally." for name in news.SCENES}
        with patch.object(news,"ask",side_effect=[plan,lines,additions,dict.fromkeys(news.REVIEW["required"],True)]):
            result=news.write_story("local",PAIR)
        self.assertGreaterEqual(sum(len(x["line"].split()) for x in result["beats"]),110)
        self.assertIn("keyboard detaches",result["beats"][0]["line"])

    def test_repair_does_not_bypass_number_check(self):
        short=writer_output()
        for row in short["beats"].values():
            row["line"]="Acme introduced a computer for students."
        lines={name:dict(point="Acme launched a new portable computer for students travelling between classrooms.",
                         detail="It costs 1234567 dollars and includes a detachable keyboard.") for name in news.SCENES}
        with patch.object(news,"ask",side_effect=[short,lines,short,lines]):
            with self.assertRaisesRegex(news.Skip,"absent from its source"):
                news.write_story("local",PAIR)
