"""Language selection and finished media checks with synthetic dialogue and video."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import caption_sync
import delivery
import preferences
import render
import screening
import story_arc
import subtitles


class Filters(unittest.TestCase):
    def test_select_english_audio(self):
        def track(lang,title="",default=0,**flags):
            return dict(codec_type="audio",tags=dict(language=lang,title=title),
                        disposition=dict(default=default,**flags))
        def select(*tracks):
            data=dict(streams=[dict(codec_type="video"),*tracks])
            return subtitles.english_audio(None,data,60,False)[0]
        self.assertEqual(select(track("dan",default=1),track("eng","Commentary"),
                         track("en-US"),track("eng",default=1)),3)
        self.assertEqual(select(track("spa"),track("und","English DTS")),1)
        self.assertIsNone(select(track("dan"),track("eng",comment=1),track("eng","Audio Description")))
        self.assertIsNone(select(track("fra","English subtitles")))

    def test_untagged_only_when_confident(self):
        stream=dict(codec_type="audio",tags=dict(language="und"))
        with patch("faster_whisper.WhisperModel") as factory,patch("subprocess.check_output",return_value=bytes(400)):
            detect=factory.return_value.detect_language
            detect.side_effect=[("da",.99,[]),("en",.7,[]),("en",.94,[])]
            self.assertEqual(subtitles.english_audio("a",dict(streams=[stream]*3),300,False),(2,"Whisper"))
            self.assertTrue(factory.call_args.kwargs["local_files_only"])

    def test_text_metadata_and_timing(self):
        words=[[42,42.25,"Class,"],[42.4,42.68,"SHIT!"],[42.73,43,"fuck."]]
        self.assertEqual(screening.windows(words,42,1,[[.42,.65]]),[[.345,1]])
        self.assertEqual(screening.windows([],10,2,[[.1,.4]]),[[.045,.475]])
        self.assertEqual(screening.mask("Class hello Scunthorpe shell"),"Class hello Scunthorpe shell")
        clip=dict(title="What the hell?",description="Fucking ridiculous!",topics=["crap","Dad"],
                  tags=["bullshit"],words=screening.masked_words(words),start=42)
        screening.clean_copy(clip)
        self.assertEqual(clip["title"],"What the ****?")
        self.assertEqual(clip["topics"],["Dad"])
        self.assertEqual(clip["tags"],[])
        self.assertNotIn("Fucking",clip["description"])
        self.assertIn("Class, ****! ****.",delivery.subtitles(clip))
        self.assertEqual(words[1][2],"SHIT!")

    def test_ranges_and_defaults(self):
        self.assertEqual(screening.intervals([.125,.375,.875,3.875],4),[[0,1.335],[3.515,4]])
        self.assertEqual(screening.edited_ranges([[.6,.9],[1.2,2],[3,4]],[(15,30),(90,105)]),
                         [[.7,1.5],[2.5,3]])
        with tempfile.TemporaryDirectory() as tmp:
            settings=preferences.pipeline(Path(tmp))
            self.assertTrue(settings["blood"] and settings["profanity"])
            preferences.validate_pipeline(dict(settings,blood=False,profanity=False))
            with self.assertRaises(preferences.Invalid):
                preferences.validate_pipeline(dict(settings,blood="yes"))

    @unittest.skipUnless(os.getenv("TEST_CLIP"),"requires local pinned CLIP files")
    def test_local_classifier(self):
        import numpy as np
        import cv2
        predict=screening.classifier(False)
        for color in [(255,0,0),(110,8,7),(92,0,0)]:
            canvas=np.full((224,224,3),224,dtype=np.uint8)
            canvas[65:155,48:175]=color
            self.assertFalse(predict(canvas))
            canvas.fill(224)
            cv2.circle(canvas,(100,110),40,color,-1)
            self.assertFalse(predict(canvas))
            canvas.fill(224)
            rng=np.random.default_rng(42)
            for _ in range(48):
                x,y=rng.normal(110,31,2).astype(int)
                cv2.circle(canvas,(x,y),int(rng.integers(1,10)),color,-1)
            self.assertTrue(predict(canvas))

    @unittest.skipUnless(os.getenv("SMOKE"),"set SMOKE=1 to run FFmpeg")
    def test_dual_audio_grayscale_bleep_and_stitch(self):
        import numpy as np
        with tempfile.TemporaryDirectory() as tmp,patch.dict(render.PROFILE,encoder="x264",threads=2):
            path=Path(tmp)/"source.mkv"
            out=Path(tmp)/"result.mp4"
            joined=Path(tmp)/"joined.mkv"
            subprocess.run(render.FF+["-f","lavfi","-i","color=blue:s=320x180:r=30:d=5,"
                "drawbox=color=red:t=fill:enable='between(t,2,3)'",
                "-f","lavfi","-i","sine=frequency=300:duration=5",
                "-f","lavfi","-i","sine=frequency=600:duration=5",
                "-map","0:v","-map","1:a","-map","2:a","-metadata:s:a:0","language=dan",
                "-metadata:s:a:1","language=eng","-c:a","flac","-c:v","libx264",str(path)],check=True)
            index,_=subtitles.english_audio(path,render.probe(path),5,False)
            self.assertEqual(index,1)
            clip=dict(start=1,end=4,title="Example",style="close",soundtrack="off",fade="off",
                      audio=index,words=[[1.5,1.7,"Wait."],[2.4,2.6,"Shit!"]],profanity=True)
            with patch("screening.classifier",return_value=lambda f:True):
                clip["monochrome"]=screening.scan(path,clip,False)
            self.assertEqual(len(clip["monochrome"]),1)
            with patch("close.plan",return_value=([],[])),patch("focus.overlay",wraps=render.focus.overlay) as burn:
                render.render(path,out,clip,"Example",1)
                self.assertEqual(burn.call_args.args[0]["words"][-1][2],"****!")
            screening.bleep(out,screening.windows(clip["words"],1,3))
            data=render.probe(out)
            render.verify_output(data,3)
            self.assertEqual(data["streams"][1]["tags"]["language"],"eng")
            pixels=subprocess.check_output(render.FF+["-i",str(out),"-vf",
                "crop=8:8:416:944,scale=1:1,format=rgb24","-f","rawvideo","pipe:1"])
            rgb=np.frombuffer(pixels,np.uint8).reshape(-1,3)
            self.assertLess(np.ptp(rgb[45]),5)
            self.assertGreater(rgb[10,2],200)
            self.assertGreater(rgb[80,2],200)
            def hz(samples,second):
                chunk=samples[round(second*16000):round(second*16000)+1600]
                return np.argmax(abs(np.fft.rfft(chunk)))*10
            samples=caption_sync.samples(out)
            self.assertEqual([hz(samples,t) for t in (.5,1.45,2.5)],[600,960,600])
            story_arc.assemble(path,[(0,1),(1.2,2.2),(3,4)],joined,index)
            joined_audio=caption_sync.samples(joined)
            self.assertEqual([hz(joined_audio,t) for t in (.5,1.5,2.5)],[600]*3)
