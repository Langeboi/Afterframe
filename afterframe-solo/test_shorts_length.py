"""Regular Shorts favour running close to a minute over the 30 second minimum."""
import json
import unittest
from unittest.mock import patch

import worker


def scene(lines=24, gap=2.4):
    """A long exchange where every second line answers a question and could end a Short."""
    words, t = [], 0.0
    for n in range(lines):
        text = (f"Why did room {n} stay locked?" if n % 2 == 0 else f"Because key {n} was gone.").split()
        for w in text:
            words.append([round(t, 2), round(t + .3, 2), w])
            t += .35
        t += gap - .35 * len(text) + .6
    return words


class Length(unittest.TestCase):
    def test_fullness_rewards_the_last_stretch_before_a_minute(self):
        with patch.dict(worker.SETTINGS, minimum=30, maximum=59):
            self.assertEqual(worker.fullness(30), 0)
            self.assertLess(worker.fullness(38), worker.fullness(46))
            self.assertEqual(worker.fullness(51), worker.LENGTH_BONUS)
            self.assertEqual(worker.fullness(59), worker.LENGTH_BONUS)

    def test_rules_prefer_the_longer_cut_of_the_same_exchange(self):
        rows = ["Where were you?", "Out.", "Out where?", "Nowhere.", "Fine."]
        ranked = worker.lightweight(rows, [(0, 4), (0, 4)], lengths=[31, 56])
        self.assertEqual(ranked[0]["id"], 1)

    def test_each_opening_offers_its_longest_payoff(self):
        offered = []

        def judge(rows, choices, *_):
            offered.extend(choices)
            return []

        words = scene()
        with patch.dict(worker.SETTINGS, minimum=30, maximum=59, contextMax=59), self.assertRaises(worker.NoClips):
            worker.select(words, words[-1][1] + 1, judge)
        rows = worker.sentences(words)
        by_opening = {}
        for i, j in offered:
            by_opening.setdefault(i, []).append(rows[j][1] - rows[i][0])
        self.assertTrue(by_opening)
        self.assertTrue(any(max(v) > 50 for v in by_opening.values()))

    def test_model_sees_lengths_and_longer_scenes_sort_first(self):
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
            worker.ask(["a", "b", "c"], [(0, 2)], (), None, [47.6])
        prompt = json.loads(captured["body"])["prompt"]
        self.assertIn('"seconds":{"0":48}', prompt)
        self.assertIn("close to one minute", prompt)

        words = scene(40)

        def judge(rows, choices, extended=(), hints=None, seconds=None):
            short = min(range(len(choices)), key=lambda n: seconds[n])
            long = max(range(len(choices)), key=lambda n: seconds[n])
            return [dict(id=short, score=80, turn=choices[short][0] + 1, title="Short one", description="d"),
                    dict(id=long, score=80, turn=choices[long][0] + 1, title="Long one", description="d")]

        with patch.object(worker, "ask", judge), patch.dict(worker.SETTINGS, minimum=30, maximum=59, contextMax=59):
            plan = worker.select(words, words[-1][1] + 1)
        self.assertGreater(plan[0]["end"] - plan[0]["start"], plan[-1]["end"] - plan[-1]["start"])


if __name__ == "__main__":
    unittest.main()
