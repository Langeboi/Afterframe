"""Role boundaries and recovery without GPUs, NFS, network or credentials."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from common import read, write
from test_pipeline import dialogue, judge
import preflight
import worker


class Cluster(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.share = Path(tmp.name)
        self.job = self.request(1)

    def request(self, i):
        folder = self.share/f"{i:020x}"
        folder.mkdir()
        (folder/"speech.flac").touch()
        write(folder/"request.json", {"duration": 42})
        return folder

    @patch.object(worker, "ask", side_effect=judge)
    @patch.object(worker, "transcribe", side_effect=lambda _: dialogue())
    def test_two_independent_passes(self, transcribe, ask):
        # The ranker cannot consume an incomplete transcript.
        (self.job/"words.tmp").touch()
        worker.scan("ranker", self.share)
        ask.assert_not_called()
        transcribe.assert_not_called()
        self.assertFalse((self.job/"analysis-error.json").exists())
        worker.scan("speech", self.share)
        self.assertTrue((self.job/"words.json").is_file())
        ask.assert_not_called()
        # The 3080 doesn't need the audio. The 2060 can start the next job.
        (self.job/"speech.flac").unlink()
        second = self.request(2)
        worker.scan("speech", self.share)
        self.assertTrue((second/"words.json").is_file())
        worker.scan("ranker", self.share)
        worker.scan("speech", self.share)
        worker.scan("ranker", self.share)
        self.assertEqual(transcribe.call_count, 2)
        self.assertEqual(ask.call_count, 2)
        for folder in (self.job,second):
            self.assertEqual(read(folder/"plan.json")[0]["title"],"The missing key")

    @patch.object(worker, "transcribe", return_value=dialogue())
    def test_retry_reuses_completed_transcription(self, transcribe):
        error = self.job/"analysis-error.json"
        worker.scan("speech", self.share)
        with patch.object(worker, "ask", side_effect=TimeoutError) as ask:
            worker.scan("ranker", self.share)
            self.assertIn("TimeoutError", read(error))
            worker.scan("ranker", self.share)
            ask.assert_called_once()
        error.unlink()  # Dashboard retry action
        worker.scan("speech", self.share)
        with patch.object(worker, "ask", side_effect=judge):
            worker.scan("ranker", self.share)
        transcribe.assert_called_once()
        self.assertTrue((self.job/"plan.json").is_file())

    def test_pause_blocks_both(self):
        write(self.share/"processing.pause", True)
        with patch.object(worker, "analyze") as analyze:
            worker.scan("speech", self.share)
            write(self.job/"words.json",dialogue())
            worker.scan("ranker", self.share)
            analyze.assert_not_called()

    def test_preflight_is_local_to_each_host(self):
        with patch.object(preflight, "speech") as speech, patch.object(preflight, "ranking") as rank:
            with patch.dict("os.environ", AF_ROLE="speech"):
                preflight.analyzer()
            speech.assert_called_once()
            rank.assert_not_called()
            with patch.dict("os.environ", AF_ROLE="ranker"):
                preflight.analyzer()
            speech.assert_called_once()
            rank.assert_called_once()

    @patch.object(worker, "transcribe", return_value=[])
    def test_no_dialogue_stops_before_ranking(self, transcribe):
        worker.scan("speech", self.share)
        self.assertFalse((self.job/"words.json").exists())
        self.assertIn("No speech",read(self.job/"analysis-error.json"))
        self.assertFalse(worker.ready(self.job,"ranker"))

    def test_worker_prefers_recent_request(self):
        newest=self.request(2)
        write(self.job/"request.json",dict(duration=42,priority=[100,0,0,0]))
        write(newest/"request.json",dict(duration=42,priority=[300,0,0,0]))
        for role in ("speech","ranker"):
            if role=="ranker":
                for job in (newest,self.job):
                    write(job/"words.json",dialogue())
            with patch.object(worker,"analyze") as analyze:
                worker.scan(role,self.share)
                analyze.assert_called_once_with(newest,role)
