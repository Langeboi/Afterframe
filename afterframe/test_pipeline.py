import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import controller
import worker
import youtube
from common import read, write
from render import FF, probe


def dialogue():
    line = "I left the key inside the clock but someone moved it last night.".split()
    return [[i*.5, i*.5+.43, line[i % len(line)]] for i in range(82)]


def judge(rows, choices):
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

    def test_publish(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,
                UPLOAD_MODE="private", CHANNEL_ID="channel", MADE_FOR_KIDS="false",
                ALL_SOURCES_CLEARED="no"), patch.object(youtube, "service"), patch.object(
                    youtube, "upload", return_value="abc") as send:
            state = Path(tmp)
            folder = state/"episode"
            folder.mkdir()
            (folder/"1.mp4").touch()
            write(folder/"episode.json", {"clips": [{"file": "1.mp4"}]})
            youtube.publish_next(state, state)
            send.assert_not_called()
            (state/"episode.cleared").touch()
            youtube.publish_next(state, state)
            youtube.publish_next(state, state)
            send.assert_called_once()
            self.assertEqual(read(state/"uploads/episode-1.sent")["id"], "abc")

    @unittest.skipUnless(os.getenv("SMOKE"), "set SMOKE=1 to run FFmpeg")
    def test_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(os.getenv("DEMO_DIR", tmp)).resolve()
            root.mkdir(exist_ok=True)
            with patch.multiple(controller, STATE=root, OUT=root, EXCHANGE=root/"jobs"):
                controller.EXCHANGE.mkdir(exist_ok=True)
                source = root/"The.Clock.S01E02.mp4"
                subprocess.run(FF + ["-f", "lavfi", "-i", "testsrc2=s=640x360:r=24",
                                     "-f", "lavfi", "-i", "sine=frequency=350",
                                     "-t", "42", "-c:v", "libx264", "-preset", "ultrafast",
                                     "-c:a", "aac", str(source)], check=True)
                key = controller.identity(source)
                controller.process(source, key)
                job = controller.EXCHANGE/key
                self.assertEqual(probe(job/"speech.flac")["streams"][0]["sample_rate"], "16000")
                with patch.object(worker, "transcribe", return_value=dialogue()), patch.object(
                        worker, "ask", side_effect=judge):
                    worker.scan("speech", controller.EXCHANGE)
                    self.assertFalse((job/"plan.json").exists())
                    worker.scan("ranker", controller.EXCHANGE)
                controller.process(source, key)
                controller.process(source, key)
                self.assertEqual(len(list((root/key).glob("*.mp4"))), 1)
                self.assertTrue((job/"done.json").exists())
                for index in (0, 1):
                    self.assertTrue((root/"thumbnails"/f"{key}-{index}.jpg").is_file())


    def test_interrupted_upload(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,
                UPLOAD_MODE="private", CHANNEL_ID="channel", MADE_FOR_KIDS="false",
                ALL_SOURCES_CLEARED="yes"), patch.object(youtube, "service"), patch.object(
                    youtube, "upload", side_effect=TimeoutError) as send:
            state = Path(tmp)
            folder = state/"episode"
            folder.mkdir()
            (folder/"1.mp4").touch()
            write(folder/"episode.json", {"clips": [{"file": "1.mp4"}]})
            with self.assertRaises(TimeoutError):
                youtube.publish_next(state, state)
            youtube.publish_next(state, state)
            send.assert_called_once()
            self.assertTrue((state/"uploads/episode-1.pending").exists())
