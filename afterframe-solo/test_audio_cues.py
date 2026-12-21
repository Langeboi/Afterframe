"""Loudness hints: reactions after a line, raised voices and hushes."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import audio_cues
from audio_cues import Cues, RATE
import worker


def track(seconds, speech=(), level=-30.0, silence=-70.0):
    """Synthetic loudness frames: speech at `level` during the given spans, quiet elsewhere."""
    levels = [silence] * int(seconds * RATE)
    for a, b in speech:
        for f in range(int(a * RATE), int(b * RATE)):
            levels[f] = level
    return levels


def words(spans):
    return [[a, b, "word"] for a, b in spans]


SPEECH = [(n, n + .8) for n in range(0, 30)]


class Hints(unittest.TestCase):
    def test_reaction_after_the_last_line(self):
        levels = track(40, SPEECH)
        for f in range(int(30.2 * RATE), int(31.5 * RATE)):
            levels[f] = -28.0  # laughter right after the payoff
        cues = Cues(levels, words(SPEECH))
        self.assertIn("reaction", cues.hints(10, 29, 29.8))
        self.assertNotIn("reaction", cues.hints(5, 20, 20.8))

    def test_constant_music_bed_is_not_a_reaction(self):
        levels = track(40, SPEECH, silence=-31.0)
        cues = Cues(levels, words(SPEECH))
        self.assertNotIn("reaction", cues.hints(10, 29, 29.8))

    def test_raised_voice_and_hush(self):
        levels = track(40, SPEECH)
        for f in range(int(15 * RATE), int(15.6 * RATE)):
            levels[f] = -18.0
        spans = [s for s in SPEECH if not 16 < s[0] < 19]  # silence before the line at 19
        levels = [v if not (16.8 * RATE <= n < 19 * RATE) else -75.0 for n, v in enumerate(levels)]
        cues = Cues(levels, words(spans))
        self.assertEqual(cues.hints(10, 19, 19.8), ["raised", "hush"])
        self.assertEqual(audio_cues.bonus(["reaction", "raised", "hush"]), 10)

    def test_too_little_speech_gives_no_hints(self):
        cues = Cues(track(10, [(0, 1)]), words([(0, 1)]))
        self.assertIsNone(cues.baseline)
        self.assertEqual(cues.hints(0, 5, 6), [])


class Measuring(unittest.TestCase):
    def test_measures_a_tone_and_caches_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                            "-af", "volume=0.5", "-ac", "1", "-ar", "16000", str(job / "speech.flac")], check=True)
            levels = audio_cues.load(job, None)
            self.assertAlmostEqual(len(levels), 20, delta=1)
            self.assertTrue(all(-30 < v < -24 for v in levels[1:-1]))
            (job / "speech.flac").unlink()
            self.assertEqual(audio_cues.load(job, None), levels)

    def test_failure_leaves_selection_without_cues(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(worker.SETTINGS, audio=True):
                self.assertIsNone(worker.listen(Path(tmp), Path(tmp) / "missing.mkv", {"englishAudio": 0}, []))
            with patch.dict(worker.SETTINGS, audio=False), patch.object(audio_cues, "load") as load:
                self.assertIsNone(worker.listen(Path(tmp), Path(tmp) / "x.mkv", {}, []))
                load.assert_not_called()


class Ranking(unittest.TestCase):
    def test_rules_prefer_a_scene_that_gets_a_reaction(self):
        rows = ["Where were you?", "Out.", "Out where?", "Nowhere.", "Fine."]
        choices = [(0, 4), (0, 3)]
        plain = worker.lightweight(rows, choices)
        hinted = worker.lightweight(rows, choices, hints=[[], ["reaction"]])
        self.assertEqual({p["id"]: p["score"] for p in hinted}[1] - {p["id"]: p["score"] for p in plain}[1], 6)

    def test_hints_reach_the_model_and_the_edit(self):
        from test_pipeline import dialogue
        seen = {}

        class Fake:
            def hints(self, start, payoff_start, payoff_end):
                return ["reaction"]

        def ask(rows, choices, extended=(), hints=None, seconds=None):
            seen["hints"] = hints
            return [{"id": 0, "title": "The missing key", "description": "A clock holds a secret.", "score": 90, "turn": 2}]

        with patch.object(worker, "ask", ask):
            plan = worker.select(dialogue(), 42, cues=Fake())
        self.assertTrue(seen["hints"] and all(h == ["reaction"] for h in seen["hints"]))
        self.assertEqual(plan[0]["edit"]["audio"], ["reaction"])

    def test_opening_with_only_long_payoffs_does_not_crash(self):
        # Every payoff of the opening runs past the normal limit, so it has no ranked end.
        words = [[k * 5.0, k * 5.0 + 1, "Why?"] for k in range(13)] + [[65.0, 66.0, "Because."]]
        seen = {}

        class Fake:
            def hints(self, start, payoff_start, payoff_end):
                return []

        def ask(rows, choices, extended=(), hints=None, seconds=None):
            seen["choices"] = choices
            return []

        with patch.object(worker, "ask", ask), self.assertRaises(worker.NoClips):
            worker.select(words, 80, cues=Fake())
        self.assertTrue(seen["choices"])
        self.assertTrue(all(j is not None for _, j in seen["choices"]))

    def test_prompt_lists_only_hinted_ids(self):
        captured = {}

        class Response:
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
            def read(self):
                return b'{"response":"{\\"picks\\":[]}"}'

        def urlopen(req, timeout):
            captured["body"] = req.data.decode()
            return Response()

        with patch.object(worker.urllib.request, "urlopen", urlopen):
            worker.ask(["a", "b", "c"], [(0, 2), (1, 2)], (), [[], ["hush"]])
        import json
        prompt = json.loads(captured["body"])["prompt"]
        self.assertIn('"audio_hints":{"1":["hush"]}', prompt)


if __name__ == "__main__":
    unittest.main()
