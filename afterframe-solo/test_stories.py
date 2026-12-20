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
    SCENES=[(30,"Tom finds a hungry cat by the bins. I will share my lunch with you, little one."),
            (47,"The cat follows him to the door. Mum says we cannot keep a cat in this flat."),
            (700,"The other kids laughed at Tom. He walked home alone and cried all the way."),
            (1150,"Tom sat alone on the balcony that night. The cat he fed came back to him.")]

    def events(self):
        words=[]
        for at,line in self.SCENES:
            words.extend([at+i,at+i+.8,w] for i,w in enumerate(line.split()))
        return words

    def scout(self):
        # One reply per 180 s window with dialogue. Each event spans its whole scene.
        names={30:"Tom feeds a cat",47:"Mum forbids the cat",700:"Tom is bullied",1150:"The cat returns to Tom"}
        rows=worker.sentences(self.events())
        replies=[]
        for offset in range(0,1301,180):
            block=[r for r in rows if offset<=r[0]<offset+215]
            if not block:
                continue
            events=[]
            for n,(at,line) in enumerate(self.SCENES):
                ids=[i for i,r in enumerate(block) if at<=r[0]<at+len(line.split())]
                if ids and at<offset+180:
                    events.append(dict(first=ids[0],last=ids[-1],event=names[at]))
            replies.append(dict(events=events))
        return replies

    def build(self,faithful=True,pick=None,settings=None):
        guesses=self.scout()
        guesses+=[pick or dict(connected=True,thread="Tom and the stray cat",setup=[0,1],impact=[2],payoff=[3],score=92),
                  dict(same_subject=True,clear_impact=True,setup_returns=True,standalone=True,faithful=faithful,
                       title="Who stayed with Tom?",description="Tom shares his lunch.",tone="quiet")]
        words=self.events()
        with patch.object(story_arc,"request",side_effect=guesses):
            return story_arc.build(worker.sentences(words),words,1300,settings or {})

    def test_visual_payoff_keeps_silent_footage_without_inventing_captions(self):
        words=self.events()[:-len(self.SCENES[-1][1].split())]
        rows=worker.sentences(words)
        observed=[(30,50,"[Frame] Tom feeds a cat."),(700,720,"[Frame] Tom walks home crying."),
                  (1150,1170,"[Frame] The same cat sits beside Tom.")]
        guesses=[dict(events=[dict(first=0,last=0,event=e)]) for _,_,e in observed]
        guesses+=[dict(connected=True,thread="Tom and the cat",setup=[0],impact=[1],payoff=[2],score=96),
                  dict(same_subject=True,clear_impact=True,setup_returns=True,standalone=True,faithful=True,
                       title="Who stayed with Tom?",description="Tom shares his lunch.",tone="quiet")]
        with patch.object(story_arc,"observe",return_value=observed),patch.object(
                story_arc,"request",side_effect=guesses) as call:
            clip=story_arc.build(rows,words,1300,{},source=Path("demo"))
        controller.validate([clip],1300)
        self.assertTrue(clip["edit"]["visual"])
        self.assertIn("same cat",call.call_args.args[1][-1]["excerpt"])
        self.assertEqual(call.call_args.args[1][-1]["act"],"payoff")
        self.assertTrue(all("[Frame]" not in w[2] for w in clip["words"]))
        self.assertLess(clip["words"][-1][1],clip["edit"]["payoff"])

    def test_visual_boundary_respects_speech(self):
        spans=story_arc.visual_rows([(6,11,"Complete line.")],[(4,"cat"),(12,"balcony")],16)
        self.assertEqual(spans[0][1],11)
        self.assertEqual(spans[1][0],11)
        self.assertIn("Complete line.",spans[0][2])

    def test_return_is_required(self):
        self.assertIsNone(self.build(False))

    def test_storyline_spans_setup_impact_and_payoff(self):
        clip=self.build()
        controller.validate([clip],1300)
        # The two setup moments sit in one scene and play as one excerpt.
        self.assertEqual(len(clip["segments"]),3)
        self.assertEqual([label for label,_ in clip["edit"]["acts"]],["Setup","Setup","Impact","Payoff"])
        self.assertEqual(clip["edit"]["thread"],"Tom and the stray cat")
        self.assertLess(clip["edit"]["turn"],clip["edit"]["payoff"])
        self.assertLess(clip["words"][-1][1],clip["end"])
        self.assertTrue(all(y[0]-x[1]<2 for x,y in zip(clip["words"],clip["words"][1:])))
        clip["segments"].reverse()
        with self.assertRaises(ValueError):
            controller.validate([clip],1300)

    def test_beats_must_run_through_the_episode(self):
        # A payoff in the middle of the episode is not an ending.
        late=dict(connected=True,thread="Tom",setup=[0],impact=[1],payoff=[2],score=92)
        self.assertIsNone(self.build(pick=late))
        backwards=dict(connected=True,thread="Tom",setup=[2],impact=[0],payoff=[3],score=92)
        self.assertIsNone(self.build(pick=backwards))

    def test_small_model_slips_are_repaired_and_rejections_are_logged(self):
        # Three setup ids, one of them after the impact, still give a story.
        sloppy=dict(connected=True,thread="Tom and the cat",setup=[0,1,2],impact=[2],payoff=[3,3],score=70)
        audit=dict(same_subject=True,clear_impact=False,setup_returns=True,standalone=False,faithful=True,
                   title="Who stayed with Tom?",description="Tom shares his lunch.",tone="quiet")
        words=self.events()
        with patch.object(story_arc,"request",side_effect=self.scout()+[sloppy,audit]):
            clip=story_arc.build(worker.sentences(words),words,1300,{})
        controller.validate([clip],1300)
        self.assertEqual([label for label,_ in clip["edit"]["acts"]],["Setup","Setup","Impact","Payoff"])
        with patch.object(story_arc,"request",side_effect=self.scout()+[dict(sloppy,connected=False)]), \
                patch.object(story_arc.log,"event") as event:
            self.assertIsNone(story_arc.build(worker.sentences(words),words,1300,{}))
        event.assert_called_with("Episode story rejected",reason="Qwen found no connected storyline (score 70)",moments=4)
        # A confident score outweighs a cautious "not connected".
        with patch.object(story_arc,"request",side_effect=self.scout()+[dict(sloppy,connected=False,score=85),audit]):
            self.assertIsNotNone(story_arc.build(worker.sentences(words),words,1300,{}))

    def test_story_can_run_past_a_minute_but_respects_the_limit(self):
        long_scenes=[(30+i*14,f"Line {i} about the stolen ring and the promise Ana made to her brother today.")
                     for i in range(3)]+[(600+i*14,f"Line {i} where Ana pawns the ring and her brother finds the ticket now.")
                     for i in range(3)]+[(1100+i*14,f"Line {i} when Ana buys the ring back and keeps her promise at last.")
                     for i in range(3)]
        words=[]
        for at,line in long_scenes:
            words.extend([at+i*.9,at+i*.9+.7,w] for i,w in enumerate(line.split()))
        rows=worker.sentences(words)
        guesses=[]
        for offset in range(0,1201,180):
            found=[n for n,(a,_,_) in enumerate(r for r in rows if offset<=r[0]<offset+215) if a<offset+180]
            if any(offset<=r[0]<offset+215 for r in rows):
                guesses.append(dict(events=[dict(first=n,last=n,event="Ana and the ring") for n in found]))
        guesses+=[dict(connected=True,thread="Ana's ring",setup=[0,1],impact=[3,4,5],payoff=[6,7],score=90),
                  dict(same_subject=True,clear_impact=True,setup_returns=True,standalone=True,faithful=True,
                       title="Why did Ana sell it?",description="Ana promises to protect a ring.",tone="reveal")]
        with patch.object(story_arc,"request",side_effect=list(guesses)):
            clip=story_arc.build(rows,words,1300,{})
        controller.validate([clip],1300)
        self.assertGreater(clip["end"],60)
        with patch.object(story_arc,"request",side_effect=list(guesses)):
            short=story_arc.build(rows,words,1300,{"storyMax":60})
        self.assertLessEqual(short["end"],75)
        self.assertEqual({label for label,_ in short["edit"]["acts"]},{"Setup","Impact","Payoff"})

    def scenes(self):
        # Five ranked standalone scenes spread over a 1300 s episode.
        lines=[(40,"Ana promises her brother she will never sell the family ring."),
               (300,"A stranger at the market asks Ana about an old song."),
               (640,"Ana pawns the ring to pay the rent and hides the ticket."),
               (900,"The neighbours argue about the broken lift again."),
               (1150,"Ana buys the ring back and gives it to her brother.")]
        scenes=[]
        for n,(at,line) in enumerate(lines):
            words=[[at+i*2.5,at+i*2.5+2,w] for i,w in enumerate(line.split())]
            scenes.append(dict(start=at-.1,end=words[-1][1]+.4,words=words,score=90-n,title=f"Scene {n}",
                               description=line,edit=dict(editor="model",turn=1,payoff=5)))
        return scenes

    def test_best_scenes_can_be_stitched_into_one_story(self):
        guesses=[dict(connected=True,thread="Ana and the ring",setup=[0],impact=[2],payoff=[4],score=88),
                 dict(same_subject=True,clear_impact=True,setup_returns=True,standalone=True,faithful=True,
                      title="Why did Ana break her promise?",description="Ana makes a promise.",tone="quiet")]
        with patch.object(story_arc,"request",side_effect=guesses) as ask:
            story=story_arc.stitch(self.scenes(),1300,{})
        controller.validate([story],1300)
        self.assertTrue(story["edit"]["stitched"])
        self.assertEqual(len(story["segments"]),3)
        self.assertGreater(story["end"],60)
        self.assertIn("pawns the ring",ask.call_args_list[0].args[1][2][2])

    def test_a_story_replaces_most_separate_shorts(self):
        from test_pipeline import dialogue
        words=[[a+at,b+at,w] for at in range(0,1200,120) for a,b,w in dialogue()]
        def judge(rows,choices,extended=(),hints=None):
            # Offer the scene that starts at each copy of the dialogue.
            firsts=[n for n,(i,j) in enumerate(choices) if rows[i].startswith("I left") and j-i>=6]
            return [dict(id=n,score=90,title="The missing key",description="A clock holds a secret.") for n in firsts[:2]]
        pools=[]
        def stitch(pool):
            pools.append(len(pool))
            a,b=pool[0]["start"],pool[0]["end"]
            return dict(start=0,end=b-a,segments=[[a,b]],words=[[w[0]-a,w[1]-a,w[2]] for w in pool[0]["words"]],
                        edit=dict(arc=True,stitched=True),title="Story",description="A story.",score=88)
        with patch.dict(worker.SETTINGS,clear=True):
            plain=worker.select(words,1300,judge)
            stitched=worker.select(words,1300,judge,stitch=stitch)
            worker.SETTINGS["storyClips"]=0
            alone=worker.select(words,1300,judge,stitch=stitch)
        self.assertGreaterEqual(len(plain),3)
        self.assertGreaterEqual(pools[0],len(plain))
        # Scenes below the Shorts threshold still reach the stitcher.
        pools.clear()
        with patch.dict(worker.SETTINGS,dict(score=100),clear=True):
            with self.assertRaises(worker.NoClips):
                worker.select(words,1300,judge)
            weak=worker.select(words,1300,judge,stitch=stitch)
        self.assertGreaterEqual(pools[0],3)
        self.assertEqual(weak[0]["title"],"Story")
        self.assertEqual(stitched[0]["title"],"Story")
        self.assertEqual(len(stitched),2)
        self.assertEqual(len(alone),1)
        story=stitched[0]["segments"][0]
        self.assertTrue(all(p["end"]<=story[0] or p["start"]>=story[1] for p in stitched[1:]))

    def test_story_shorts_are_off_even_with_the_old_saved_switch(self):
        import preferences,json
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp,"processing.json").write_text(json.dumps(dict(stories=True,limit=5)))
            settings=preferences.pipeline(Path(tmp))
        self.assertFalse(settings["storyShorts"])
        self.assertNotIn("stories",settings)
        self.assertEqual(settings["limit"],5)
        preferences.validate_pipeline(settings)
        with patch.dict(worker.SETTINGS,dict(ranking="ollama"),clear=True), \
                patch.object(worker,"ollama_ready",return_value=True), \
                patch.object(worker.story_arc,"build") as build, \
                patch.object(worker,"select",return_value=[]) as select, \
                patch.object(worker,"write_metadata",side_effect=lambda plan,*a:plan), \
                patch.object(worker.urllib.request,"urlopen"), \
                patch.dict(worker.PROFILE,llm="qwen3:4b"):
            worker.rank([[0,1,"Hi."]],1300,"tv")
        build.assert_not_called()
        self.assertIsNone(select.call_args.kwargs["stitch"])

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
            four=Path(tmp)/"four.mkv"
            story_arc.assemble(src,[[0,10],[20,30],[40,50],[80,90]],four)
            self.assertAlmostEqual(len(caption_sync.samples(four))/16000,40,places=1)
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
