import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import controller
import worker

from common import read, write
from render import FF, probe


def dialogue():
    line = ("I left the key inside the clock but someone moved it last night. "
            "Did anyone see who entered the room after dark? "
            "There was a stranger with a long coat outside. "
            "He told us he had come to visit his daughter. "
            "She moved out of this house three years ago. "
            "Then why is her photograph still hanging by the stairs? "
            "Look behind the picture and you will find the answer. "
            "It was a letter from the stranger.").split()
    return [[i*.5, i*.5+.43, word] for i,word in enumerate(line)]


def judge(rows, choices, *_):
    return [{"id": 0, "title": "The missing key", "description": "A clock holds a secret.", "score": 90},
            {"id": 1, "title": "A second take", "description": "Overlap.", "score": 71},
            {"id": -1}]


class Pipeline(unittest.TestCase):
    def test_select(self):
        plan = worker.select(dialogue(), 42, judge)
        self.assertEqual(len(plan), 1)
        controller.validate(plan, 42)
        with self.assertRaises(ValueError):
            controller.validate(plan*2, 42)
        plan[0]["end"] = float("nan")
        with self.assertRaises(ValueError):
            controller.validate(plan, 42)

    def test_batch(self):
        words = [[i*.5, i*.5+.4, "end." if i % 8 == 7 else "word"] for i in range(5400)]
        plan = worker.select(words, 2700, judge)
        self.assertEqual(len(controller.validate(plan, 2700)), 10)

    @unittest.skipUnless(os.getenv("SMOKE"), "set SMOKE=1 to run FFmpeg")
    def test_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(os.getenv("DEMO_DIR", tmp)).resolve()
            root.mkdir(exist_ok=True)
            with patch.multiple(controller, STATE=root, OUT=root, EXCHANGE=root/"jobs"), patch.dict(worker.SETTINGS,clear=True):
                controller.EXCHANGE.mkdir(exist_ok=True)
                source = root/"The.Clock.S01E02.mp4"
                subprocess.run(FF + ["-f", "lavfi", "-i", "testsrc2=s=640x360:r=24",
                                     "-f", "lavfi", "-i", "sine=frequency=350",
                                     "-f", "lavfi", "-i", "sine=frequency=600",
                                     "-map","0:v","-map","1:a","-map","2:a",
                                     "-t", "42", "-c:v", "libx264", "-preset", "ultrafast",
                                     "-metadata:s:a:0","language=dan","-metadata:s:a:1","language=eng",
                                     "-c:a", "aac", str(source)], check=True)
                key = controller.identity(source)
                job = controller.EXCHANGE/key
                def simulate_speech(path,model,device):
                    self.assertEqual(probe(path/"speech.flac")["streams"][0]["sample_rate"], "16000")
                    import numpy as np
                    import caption_sync
                    samples=caption_sync.samples(path/"speech.flac")
                    self.assertEqual(np.argmax(abs(np.fft.rfft(samples[:16000]))),600)
                    write(path/"words.json",dialogue())
                with patch.dict(worker.PROFILE,device="cpu",speech="tiny",encoder="x264"), patch.object(
                        worker,"run_speech",side_effect=simulate_speech),patch.dict(os.environ,RANKING="lightweight"):
                    controller.process(source, key)
                    controller.process(source, key)
                    if not os.getenv("DEMO_DIR"):
                        import media
                        index={key:media.metadata(source,"inbox",source.name,source.stat())}
                        redo=media.redo(root,controller.EXCHANGE,index,dict(
                            key=key,scope="short",clip=1,confirm=f"short/{key}/1"))["key"]
                        write(root/"processing.json",dict(captionLead=195))
                        controller.process(source,redo,media.jobs(index,media.revisions(root))[redo])
                        revised=read(root/redo/"episode.json")
                        self.assertEqual(revised["clips"][0]["sync"]["lead_ms"],195)
                        self.assertEqual(revised["media"]["englishAudio"],1)
                        self.assertTrue((root/redo/revised["clips"][0]["file"]).is_file())
                        self.assertEqual(read(controller.EXCHANGE/redo/"plan.json"),read(job/"plan.json"))
                self.assertEqual(len(list((root/key).glob("*.mp4"))),1)
                self.assertTrue((job/"done.json").exists())
                for index in (0, 1):
                    self.assertTrue((root/"thumbnails"/f"{key}-{index}.jpg").is_file())
