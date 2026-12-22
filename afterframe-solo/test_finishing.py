"""Film and TV colour emphasis, motion, music and tail timing."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import accents
import ambience
import caption_sync
import focus
import preferences
import render
import telemetry


def scene(text):
    return dict(start=0,end=3,title="Where did they go?",
                words=[[i*.25,i*.25+.24,w] for i,w in enumerate(text.split())])


class Finishing(unittest.TestCase):
    def test_only_matching_entities_get_color(self):
        clip=scene("I told Maya to hide the gun in London.")
        clip["title"]="Where is the gun?"
        clip["accents"]=[dict(term="Maya",kind="person"),dict(term="the",kind="object"),
                         dict(term="hide",kind="bad"),dict(term="pistol",kind="object"),None]
        expected={2:"person",6:"object",8:"place"}
        self.assertEqual(accents.highlights(clip),expected)
        del clip["accents"]
        self.assertEqual(accents.highlights(clip),expected)
        for script in [focus.overlay(clip,render.HEADER,render.stamp,render.headline),
                       render.overlay(clip,"Series",1)]:
            for index,kind in expected.items():
                tag=r"{\c&H"+accents.COLORS[kind]+"&}"+clip["words"][index][2]
                self.assertIn(tag.casefold(),script.casefold())
            head=" ".join(line for line in script.splitlines() if ",Head," in line)
            self.assertIn(accents.DETAIL_COLOR.casefold()+"&}gun?",head.casefold())
            self.assertNotIn("9FFFC2",head)
            self.assertIn(r"\move(",script)

    def test_multiword_and_repeated_mentions(self):
        clip=scene("take the red folder to new york. the red folder!")
        clip["accents"]=[dict(term="Red folder",kind="object"),dict(term="New York",kind="place")]
        # Every mention of a chosen term keeps its colour.
        self.assertEqual(accents.highlights(clip),{2:"object",3:"object",5:"place",6:"place",8:"object",9:"object"})
        self.assertEqual(accents.highlights(scene("WHO DO YOU THINK YOU ARE?")),{})

    def test_output_mismatch_reports_both_tracks(self):
        video=dict(codec_type="video",codec_name="h264",width=1080,height=1920,duration="34.700")
        audio=dict(codec_type="audio",codec_name="aac",duration="34.700")
        render.verify_output(dict(streams=[video,audio]),34.7)
        for tracks in ([dict(video,duration="34.033"),audio],[video,dict(audio,duration="33")],
                       [video],[audio],[dict(video,width=720),audio],[video,dict(audio,codec_name="ac3")],
                       [video,dict(audio,duration="N/A")],[video,dict(audio,duration="nan")]):
            with self.subTest(tracks=tracks),self.assertRaises(render.OutputCheckError) as raised:
                render.verify_output(dict(streams=tracks),34.7)
            report=telemetry.describe(raised.exception)
            self.assertEqual(report["expected_s"],34.7)
            self.assertIn("34.700s",report["detail"])
            if report["video_s"]==34.033:
                self.assertIn("34.033s",report["detail"])
                self.assertEqual(report["audio_s"],34.7)

    def test_show_and_location_context(self):
        clip=scene("Sydney needs the recipe in Sydney.")
        accents.enrich([clip],clip["words"],None,dict(label="The Bear S01E01"))
        self.assertEqual(accents.highlights(clip),{0:"person",3:"object",5:"place"})
        self.assertEqual(accents.highlights(scene("We flew to Sydney.")),{3:"place"})
        self.assertEqual(accents.highlights(scene("GRISSOM FOUND A DNA SAMPLE IN LAS VEGAS.")),
                         {0:"person",3:"object",4:"object",6:"place",7:"place"})
        self.assertEqual(accents.highlights(scene("I will watch you drive.")),{})

    def test_episode_metadata_and_recurring_props(self):
        import worker
        from common import read,write
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            season=root/"Season 2"
            season.mkdir()
            source=season/"Show.S02E03.mkv"
            (root/"tvshow.nfo").write_text("<tvshow><actor><name>Performer</name>"
                "<role>Detective Zora Vale</role></actor></tvshow>")
            source.with_suffix(".nfo").write_text("<episodedetails><title>The Pendulum</title>"
                "<tag>Firefly</tag></episodedetails>")
            clip=scene("ZORA checked the pendulum. The firefly was gone.")
            prop=scene("Never touch the metronome again.")
            transcript=scene("The metronome broke. Fix my metronome.")["words"]+prop["words"]+clip["words"]
            write(root/"request.json",dict(kind="tv",duration=120))
            write(root/"words.json",transcript)
            with patch.object(worker,"select",return_value=[clip,prop]),patch.dict(worker.SETTINGS,ranking="lightweight"):
                worker.analyze(root,source=source)
            clip,prop=read(root/"plan.json")
            self.assertEqual(clip["episodeAccents"],{"zora":"person","pendulum":"story","firefly":"story"})
            self.assertEqual(accents.highlights(clip),{0:"person",3:"story",5:"story"})
            self.assertEqual(accents.highlights(prop),{})  # A merely recurring noun is not highlighted.
            self.assertNotIn("Performer",(root/"plan.json").read_text())

    def test_invalid_sidecar_and_unspoken_terms(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"movie.nfo").write_text('<!DOCTYPE movie [<!ENTITY x "untrusted">]><movie>&x;</movie>')
            clip=scene("We checked the heliostat.")
            clip["tags"]=["heliostat","not spoken","the"]
            accents.enrich([clip],clip["words"],root/"film.mkv",dict(kind="movie"))
            self.assertEqual(clip["episodeAccents"],{"heliostat":"story"})
            self.assertEqual(accents.highlights(clip),{3:"story"})

    def test_model_callback_and_density(self):
        clip=scene("The lights go out twice.")
        clip["title"]="Why do the lights go out twice?"
        clip["accents"]=[dict(term="absent",kind="object")]*7+[dict(term="lights go out twice",kind="story")]
        marks=accents.highlights(clip)
        self.assertEqual(marks,{i:"story" for i in range(1,5)})
        for script in [focus.overlay(clip,render.HEADER,render.stamp,render.headline),render.overlay(clip,"TV",1)]:
            for style in ("Head","Voice"):
                lines=[line for line in script.splitlines() if ","+style+"," in line]
                self.assertIn(accents.COLORS["story"]," ".join(lines))
        dense=scene("gun passport knife letter envelope badge pistol")
        dense["accents"]=[dict(term="badge",kind="object")]
        self.assertEqual(len(accents.highlights(dense)),accents.MAX_TERMS)
        self.assertIn(5,accents.highlights(dense))

    def test_names_keep_their_colour_in_every_sentence(self):
        clip=scene("Where is Maya? Maya left. I asked Maya twice. Maya said no.")
        marks=accents.highlights(clip)
        mentions=[i for i,w in enumerate(clip["words"]) if accents.token(w[2])=="maya"]
        self.assertEqual({i:marks.get(i) for i in mentions},{i:"person" for i in mentions})
        self.assertEqual(set(accents.COLORS.values()),{accents.NAME_COLOR,accents.DETAIL_COLOR})

    def test_end_does_not_move_with_caption_correction(self):
        clip=scene("Last word.")
        clip["words"][-1][1]=2.9
        length,fade,dry=render.ending(clip)
        self.assertAlmostEqual(length,4.15)
        self.assertEqual(fade,1.25)
        self.assertAlmostEqual(dry,.1)
        clip["words"][-1][1]=2.4
        self.assertEqual(render.ending(clip),(length,fade,dry))
        self.assertEqual(render.ending(dict(scene("Hi."),fade="off"))[:2],(3,0))

    def test_settings_and_repeatable_music(self):
        options=preferences.options()
        self.assertEqual(preferences.validate_pipeline(options)["fade"],"1.25")
        for changes in (dict(fade="4"),dict(soundtrack="url")):
            with self.assertRaises(preferences.Invalid):
                preferences.validate_pipeline(dict(options,**changes))
        clip=dict(scene("Look!"),edit=dict(tone="urgent"))
        self.assertEqual(ambience.mood(clip),"tension")
        self.assertEqual(ambience.mood(dict(clip,soundtrack="off")),"off")
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)/"score.wav"
            ambience.compose(target,clip,3,"tension")
            track=target.read_bytes()
            clip["words"][0][0]+=.1
            ambience.compose(target,clip,3,"tension")
            self.assertEqual(track,target.read_bytes())
            ambience.compose(target,clip,3,"ambient")
            self.assertNotEqual(track,target.read_bytes())

    @unittest.skipUnless(os.getenv("SMOKE"),"set SMOKE=1 to run FFmpeg")
    def test_pause_cuts_keep_fade_in_sync_with_music(self):
        # A non-zero seek into a TV-rate source, two pause cuts and a final line
        # ending 50 ms before the source out-point require 36 extra picture frames.
        with tempfile.TemporaryDirectory() as folder,patch.dict(render.PROFILE,encoder="x264",threads=2):
            src=Path(folder)/"episode.mkv"
            out=Path(folder)/"result.mp4"
            subprocess.run(render.FF+["-f","lavfi","-i","color=red:s=320x180:r=24000/1001:d=8,"
                "drawbox=color=blue:t=fill:enable='gte(t,5.6)'","-f","lavfi","-i",
                "sine=frequency=550:duration=8:sample_rate=48000","-ac","6",
                "-c:v","libx264","-c:a","eac3",str(src)],check=True)
            clip=dict(start=1.5,end=4.5,cuts=[(15,30),(60,75)],title="Last line",style="close",
                      words=[[3.54,3.7,"Who"],[3.7,3.93,"knows"],[3.93,4.1,"the"],[4.1,4.45,"answer?"]],
                      fade="1.25",soundtrack="ambient")
            with patch("close.plan",return_value=([],[])):
                render.render(src,out,clip,"Example",1)
            for stream in render.probe(out)["streams"]:
                self.assertAlmostEqual(float(stream["duration"]),4.2,delta=1/30)
            frames=subprocess.check_output(render.FF+["-i",str(out),"-vf",
                "crop=8:8:416:944,scale=1:1,format=rgb24","-f","rawvideo","pipe:1"])
            # Both rows are readable together near the first spoken word at 2.04 s.
            import numpy as np
            letters=subprocess.check_output(render.FF+["-i",str(out),"-vf",
                f"crop=600:132:210:{focus.CAPTION_Y-66},scale=150:32,format=rgb24","-f","rawvideo","pipe:1"])
            green=np.frombuffer(letters,np.uint8).reshape((-1,32,150,3))[:,:,:,1]
            for row in (green[:,:16],green[:,16:]):
                first=np.flatnonzero((row>150).sum(axis=(1,2))>20)[0]
                self.assertEqual(first,round((2.04-.16)*30))
            self.assertEqual(len(frames),126*3)
            self.assertTrue(65<frames[107*3]<180)
            self.assertLess(max(frames[90*3+2::3]),30)
            self.assertLess(max(frames[-3:]),15)

    @unittest.skipUnless(os.getenv("SMOKE"),"set SMOKE=1 to run FFmpeg")
    def test_source_stops_before_fade_and_mix_ducks(self):
        import numpy as np
        with tempfile.TemporaryDirectory() as folder,patch.dict(render.PROFILE,encoder="x264",threads=2):
            src=Path(folder)/"fixture.mp4"
            out=Path(folder)/"finished.mp4"
            subprocess.run(render.FF+["-f","lavfi","-i","color=red:s=320x180:r=30:d=6,"
                "drawbox=color=blue:t=fill:enable='gte(t,4)'","-f","lavfi","-i",
                "sine=frequency=550:duration=6,volume=0:enable='lt(t,2)'",
                "-c:v","libx264","-c:a","aac",str(src)],check=True)
            clip=dict(start=0,end=4,title="Example",style="close",soundtrack="ambient",
                      words=[[2,2.4,"Maya,"],[3.3,4,"look!"]])
            with patch("close.plan",return_value=([],[])):
                render.render(src,out,clip,"Example",1)
            frames=subprocess.check_output(render.FF+["-i",str(out),"-vf",
                "crop=8:8:416:944,scale=1:1,format=rgb24","-f","rawvideo","pipe:1"])
            rgb=np.frombuffer(frames,np.uint8).reshape((-1,3))
            self.assertLessEqual(abs(len(rgb)-5.25*30),1)
            self.assertGreater(rgb[119,0],200)
            self.assertTrue(65<rgb[139,0]<180)
            self.assertLess(rgb[-1].max(),12)
            self.assertLess(rgb[120:,2].max(),30)
            # First readable gold letters should appear five frames before the 2s tone.
            letters=subprocess.check_output(render.FF+["-i",str(out),"-vf",
                "crop=600:150:210:1200,scale=150:38,format=rgb24","-f","rawvideo","pipe:1"])
            green=np.frombuffer(letters,np.uint8).reshape((-1,38,150,3))[:,:,:,1]
            first=np.flatnonzero((green>150).sum(axis=(1,2))>10)[0]
            samples=caption_sync.samples(out)
            onset=np.flatnonzero(abs(samples)>.3)[0]/16000  # Above the music bed.
            self.assertAlmostEqual(onset-first/30,.16,delta=.035)
            self.assertGreater(np.std(samples[3*16000:4*16000]),.04)
            # The 550 Hz source has stopped by 4.2 s even though the music bed is still audible.
            def tone(start):
                block=samples[start:start+5000]
                spectrum=abs(np.fft.rfft(block*np.hanning(len(block))))
                return spectrum[165:180].max()
            self.assertLess(tone(67000),tone(48000)*.05)
            self.assertLess(np.std(samples[67000:72000]),.06)
            self.assertLess(np.std(samples[-1600:]),.002)
            # The low score occupies a different band from the 550 Hz source.
            def bed(start):
                block=samples[start:start+6400]
                return np.linalg.norm(np.fft.rfft(block*np.hanning(len(block)))[20:180])
            self.assertGreater(bed(16000),bed(48000)*1.5)
