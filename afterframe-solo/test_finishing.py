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
            self.assertIn("5866ff&}gun?",head.casefold())
            self.assertNotIn("9FFFC2",head)
            self.assertIn(r"\move(",script)

    def test_multiword_and_repeated_mentions(self):
        clip=scene("take the red folder to new york. the red folder!")
        clip["accents"]=[dict(term="Red folder",kind="object"),dict(term="New York",kind="place")]
        self.assertEqual(accents.highlights(clip),{2:"object",3:"object",5:"place",6:"place"})
        self.assertEqual(accents.highlights(scene("WHO DO YOU THINK YOU ARE?")),{})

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
            # First readable gold letters should appear three frames before the 2s tone.
            letters=subprocess.check_output(render.FF+["-i",str(out),"-vf",
                "crop=600:150:210:1200,scale=150:38,format=rgb24","-f","rawvideo","pipe:1"])
            green=np.frombuffer(letters,np.uint8).reshape((-1,38,150,3))[:,:,:,1]
            first=np.flatnonzero((green>150).sum(axis=(1,2))>10)[0]
            samples=caption_sync.samples(out)
            onset=np.flatnonzero(abs(samples)>.07)[0]/16000
            self.assertAlmostEqual(onset-first/30,.09,delta=.035)
            self.assertGreater(np.std(samples[3*16000:4*16000]),.04)
            self.assertLess(np.std(samples[67000:72000]),.025)
            self.assertLess(np.std(samples[-1600:]),.002)
            # The low score occupies a different band from the 550 Hz source.
            def bed(start):
                block=samples[start:start+6400]
                return np.linalg.norm(np.fft.rfft(block*np.hanning(len(block)))[20:180])
            self.assertGreater(bed(16000),bed(48000)*1.5)
