"""Scene shortlist, final comparison, speaker following and keep/delete feedback."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import close
from close import Face
import feedback
import focus
import resources
import worker


def finalist(n, score=80):
    return dict(title=f"Scene {n}", score=score, pace=4, start=n*100, end=n*100+40,
                edit=dict(tone="neutral"), words=[[n*100, n*100+1, f"line{n}."]])


class Ranking(unittest.TestCase):
    def test_six_gb_card_picks_qwen3_30b_with_enough_ram(self):
        self.assertEqual(resources.choose(24, 26000, 5400)["llm"], "qwen3:30b-a3b")
        self.assertEqual(resources.choose(24, 26000, 9000)["llm"], "qwen3:30b-a3b")
        self.assertEqual(resources.choose(24, 16000, 5400)["llm"], "qwen3:4b")
        self.assertEqual(resources.choose(24, 16000, 9000)["llm"], "qwen3:8b")
        self.assertEqual(resources.choose(4, 26000, 0)["llm"], "qwen3:1.7b")
        self.assertEqual(resources.choose(2, 4000, 0)["llm"], "qwen3:1.7b")

    def test_shortlist_keeps_strong_openings_and_spread(self):
        block = []
        for i in range(120):
            block.append((i*2, i*2+1.5, "Why did you lie to me?" if i % 10 == 0 else "fine"))
        choices = [(i, i+2) for i in range(100)]
        intervals = {(i, j): (block[i][0], block[j][1]) for i, j in choices}
        kept = worker.shortlist(block, choices, intervals)
        openings = {i for i, _ in kept}
        self.assertEqual(len(openings), worker.OPENINGS)
        # Every question-led opening outranks the flat ones.
        self.assertTrue({0, 10, 20, 30, 40, 50, 60, 70, 80, 90} <= openings)
        self.assertEqual(kept, sorted(kept))

    def test_head_to_head_reorders_and_drops_weak(self):
        pool = [finalist(n) for n in range(4)]
        with patch.object(worker.story_arc, "request", return_value=dict(ranking=[2, 0], weak=[3])) as ask:
            ranked = worker.head_to_head(pool)
        self.assertEqual([p["title"] for p in ranked], ["Scene 2", "Scene 0", "Scene 1"])
        self.assertEqual(ranked[0]["edit"]["final_rank"], 1)
        self.assertIn("finalists", ask.call_args[0][1])

    def test_head_to_head_never_drops_everything_and_survives_errors(self):
        pool = [finalist(n) for n in range(2)]
        with patch.object(worker.story_arc, "request", return_value=dict(ranking=[1, 0], weak=[0, 1])):
            self.assertEqual(len(worker.head_to_head(pool)), 2)
        with patch.object(worker.story_arc, "request", side_effect=OSError):
            self.assertIs(worker.head_to_head(pool), pool)

    def test_owner_taste_reaches_the_final_round(self):
        pool = [finalist(n) for n in range(2)]
        taste = dict(score=70, kept=["Kept one"], deleted=[dict(title="Dull", reason="Not interesting")])
        with patch.dict(worker.SETTINGS, taste=taste), \
                patch.object(worker.story_arc, "request", return_value=dict(ranking=[0, 1], weak=[])) as ask:
            worker.head_to_head(pool)
            self.assertEqual(worker.minimum_score(), 70)
        self.assertEqual(ask.call_args[0][1]["owner_kept"], ["Kept one"])

    def test_select_runs_final_round_over_eligible_scenes(self):
        from test_pipeline import dialogue, judge
        calls = []
        def final(pool):
            calls.append(len(pool))
            return pool
        worker.select(dialogue(), 42, judge, final=final)
        self.assertEqual(calls, [])  # A single scene needs no comparison.


class Following(unittest.TestCase):
    def samples(self, groups):
        return [(6*i, g) for i, g in enumerate(groups)]

    def test_follows_each_speaker_and_eases_between_them(self):
        talking_left = [Face(.3, .1, 100, 12), Face(.7, .1, 100, 1)]
        talking_right = [Face(.3, .1, 100, 1), Face(.7, .1, 100, 12)]
        part = self.samples([talking_left]*10 + [talking_right]*10)
        spans = close.follow(part, 6*20, 2.4)
        self.assertEqual(len(spans), 2)
        (a0, b0, h0, x0), (a1, b1, h1, x1) = spans
        # Each speaker fills the screen. A change of speaker is a straight cut.
        self.assertEqual((h0, h1), (1920, 1920))
        self.assertAlmostEqual(x0, .3, places=2)
        self.assertAlmostEqual(x1, .7, places=2)
        self.assertEqual(b0, a1)

    def test_small_reframe_eases(self):
        talking_left = [Face(.40, .08, 100, 12), Face(.56, .08, 100, 1)]
        talking_right = [Face(.40, .08, 100, 1), Face(.56, .08, 100, 12)]
        spans = close.follow(self.samples([talking_left]*10 + [talking_right]*10), 120, 2.4)
        self.assertIsInstance(spans[1][3], tuple)

    def test_ignores_short_replies_and_close_pairs(self):
        left = [Face(.3, .1, 100, 12), Face(.7, .1, 100, 1)]
        right = [Face(.3, .1, 100, 1), Face(.7, .1, 100, 12)]
        self.assertIsNone(close.turns(self.samples([left]*12 + [right]*3 + [left]*5), 2.4))
        near = [Face(.45, .1, 100, 12), Face(.55, .1, 100, 1)]
        self.assertIsNone(close.turns(self.samples([near]*20), 2.4))

    def test_graph_eases_crop_position(self):
        expr = focus.position(2, (.3, .7, .6))
        self.assertIn("clip((t-2.000)/0.600,0,1)", expr)
        self.assertEqual(focus.position(0, .5), "0.50000")
        graph = focus.graph(16/9, [(0, 2, .3), (2, 5, (.3, .7, .6))])
        self.assertIn("(0.30000+0.40000*", graph)

    def test_rhythm_moves_only_once(self):
        clip = dict(start=0, end=20, edit=dict(turn=6, payoff=12),
                    words=[[i*.5, i*.5+.4, "word."] for i in range(40)])
        tight, medium, _ = focus.rhythm(clip, 16/9, [(0, 20, (.3, .7, .6))], [])
        moving = [c[2] for c in tight+medium if isinstance(c[2], tuple)]
        self.assertEqual(len(moving), 1)


class Editing(unittest.TestCase):
    def clip(self, length=30):
        return dict(start=0, end=length, edit=dict(turn=8, payoff=20),
                    words=[[i*.5, i*.5+.4, "word."] for i in range(int(length*2))])

    def test_fill_crop_for_single_face(self):
        self.assertEqual(close.fit([Face(.5, .08, 100)], 16/9)[0], 1920)
        self.assertEqual(close.fit([Face(.2, .1, 100), Face(.8, .1, 100)], 16/9)[0], 720)

    def zooms(self, tight, medium):
        views = sorted(tight+medium, key=lambda v: v[0])
        return [b[0] for a, b in zip(views, views[1:]) if a[3] != b[3]]

    def test_zooms_land_on_cuts_near_the_turn_and_payoff(self):
        clip = dict(self.clip(), framing="large")
        cuts = [0, 3, 7.2, 12, 16, 21, 26, 30]
        shots = [(a, b, .4+.02*i, 1920) for i, (a, b) in enumerate(zip(cuts, cuts[1:]))]
        tight, medium, changes = focus.rhythm(clip, 16/9, shots, [])
        self.assertEqual(self.zooms(tight, medium), [7.2, 21])  # Turn 8 s, payoff 20 s.
        self.assertEqual(changes, focus.ZOOMS)
        self.assertEqual({v[3] for v in tight}, {1920, 1200})  # Full screen and a close-up.
        # Every shot keeps its own centre.
        self.assertEqual([v[:3] for v in sorted(tight+medium)], [s[:3] for s in shots])

    def test_a_running_shot_never_zooms(self):
        tight, medium, changes = focus.rhythm(self.clip(), 16/9, [(0, 30, .5, 1140)], [])
        self.assertEqual((tight, medium, changes), ([(0, 30, .5, 1140)], [], 0))
        # A long take may change size at a removed pause, where the picture jumps anyway.
        tight, medium, _ = focus.rhythm(self.clip(), 16/9, [(0, 30, .5, 1140)], [], cuts=[(255, 270), (400, 420)])
        self.assertEqual(self.zooms(tight, medium), [9])

    def test_longer_shorts_zoom_more(self):
        self.assertEqual([focus.zooms_for(t) for t in (20, 30, 45, 60, 90)], [2, 2, 4, 5, 5])
        clip = dict(self.clip(60), edit=dict(turn=20, payoff=50))
        shots = [(a, a+2.5, .5, 1140) for a in (i*2.5 for i in range(24))]
        tight, medium, _ = focus.rhythm(clip, 16/9, shots, [])
        zooms = self.zooms(tight, medium)
        self.assertEqual(len(zooms), 5)
        self.assertGreaterEqual(min(b-a for a, b in zip(zooms, zooms[1:])), 60/12.5-1e-6)
        self.assertTrue(20 in zooms and 50 in zooms, zooms)

    def test_removed_pauses_keep_people_centred(self):
        clip = self.clip(10)
        with patch.object(focus, "zooms_for", lambda length: 0):
            tight, medium, _ = focus.rhythm(clip, 16/9, [(0, 10, .4, 1140)], [], cuts=[(60, 75), (180, 195)])
        self.assertEqual(tight+medium, [(0, 10, .4, 1140)])

    def test_medium_size_is_the_default(self):
        self.assertEqual(close.levels({}), (1140, 960, 760))
        sizes = close.levels({})
        self.assertEqual(close.fit([Face(.5, .08, 100)], 16/9, sizes)[0], 1140)
        self.assertEqual(close.fit([Face(.2, .1, 100), Face(.7, .1, 100)], 16/9, sizes)[0], 960)
        tight, medium, _ = focus.rhythm(self.clip(), 16/9, [(0, 10, .5, 1140)], [(10, 20, .5, 760)])
        heights = {v[3] for v in tight+medium}
        self.assertTrue(heights <= {1140, 960, 760})
        self.assertIn(960, heights)
        graph = focus.graph(16/9, tight, medium)
        self.assertIn("scale=-2:960,crop=1080:960", graph)
        self.assertIn("overlay=0:480:", graph)

    def test_never_cuts_out_to_the_letterbox(self):
        clip = dict(self.clip(20), framing="large")
        tight, medium, _ = focus.rhythm(clip, 16/9, [(5, 12, .4, 1920)], [])
        covered = sorted((c[0], c[1]) for c in tight+medium)
        self.assertEqual(covered[0][0], 0)
        self.assertAlmostEqual(covered[-1][1], 20)
        self.assertTrue(all(b == c for (_, b), (c, _) in zip(covered, covered[1:])))
        self.assertEqual(medium, [])  # Full screen and close-ups only.

    def test_some_captions_are_scaled(self):
        clip = dict(start=0, end=12, captions=True, title="The key", edit=dict(turn=4, payoff=10, turn_word=6),
                    words=[[i*.6, i*.6+.5, w] for i, w in enumerate(
                        "I came back for the key you left. What? You heard me. It was never yours.".split())])
        windows = list(focus.caption_windows(clip))
        big = focus.scaled(clip, windows, set())
        self.assertTrue(big)
        self.assertLess(len(big), len(windows))
        self.assertIn(len(windows)-1, big)  # The payoff line.
        script = focus.overlay(clip, "", lambda t: f"{t:.2f}", lambda t: [t], (), 16/9)
        self.assertIn(r"\fscx110", script)
        sizes = [int(x) for x in __import__("re").findall(r"\\fs(\d+)\\fn", script)]
        self.assertTrue(sizes)
        self.assertLessEqual(max(sizes), round(58*focus.BIG))  # Text stays modest.

    def test_mirror_goes_back_and_forth(self):
        crops = [(i*2, i*2+2, .5, 1140) for i in range(15)]  # 14 framing cuts at 2, 4 ... 28 s.
        windows = focus.mirror_windows(crops, [], cuts=[(930, 945)], length=30)  # A pause cut past the end is ignored.
        self.assertEqual(windows, [(6, 14), (20, 28)])  # Flip at the 3rd, 7th, 10th and 14th cut.
        graph = focus.graph(16/9, crops, [], windows)
        self.assertIn("hflip=enable='between(round(t*30),180,419)+between(round(t*30),600,839)'", graph)
        self.assertEqual(focus.mirror_windows([(0, 4, .5), (4, 10, .5)], [], length=10), [(4, 10)])
        self.assertEqual(focus.mirror_windows([(0, 10, .5)], [], length=10), [])
        self.assertIn("hflip,", focus.graph(16/9, crops, [], True))

    def test_graph_fill_layer_and_mirror(self):
        graph = focus.graph(16/9, [(0, 2, .5, 1920), (2, 4, .4)], [(4, 6, .5)], mirror=True)
        self.assertIn("scale=-2:1920,crop=1080:1920", graph)
        self.assertIn("overlay=0:0:", graph)
        self.assertTrue(graph.endswith(",hflip,ass=cue.ass,"))
        self.assertNotIn("hflip", focus.graph(16/9, [(0, 2, .5)]))


class Feedback(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.state, self.out = self.root/"state", self.root/"out"
        (self.state/"uploads").mkdir(parents=True)
        self.out.mkdir()

    def kept(self, key, score):
        (self.out/key).mkdir()
        (self.out/key/"episode.json").write_text(json.dumps(dict(clips=[dict(
            title=f"Kept {score}", score=score, start=0, end=40, kind="tv")])))
        (self.state/"uploads"/f"{key}-1.sent").write_text(json.dumps(dict(automatic=False, destination="main")))

    def deleted(self, key, score, reason="boring"):
        marker = self.state/f"deleted-{key}-1.json"
        marker.write_text(json.dumps(dict(file="x.mp4", version=[1, 1],
                                          **feedback.snapshot(dict(title="Gone", score=score, start=0, end=40), reason))))

    def test_threshold_waits_for_enough_decisions(self):
        for n in range(3):
            self.kept(f"{n:020x}", 90)
            self.deleted(f"{n+50:020x}", 70)
        self.assertEqual(feedback.summary(self.state, self.out, 65)["score"], 65)

    def test_threshold_moves_within_bounds(self):
        for n in range(6):
            self.kept(f"{n:020x}", 88+n)
            self.deleted(f"{n+50:020x}", 66+n)
        taste = feedback.summary(self.state, self.out, 65)
        self.assertGreater(taste["score"], 71)
        self.assertLessEqual(taste["score"], 75)
        self.assertEqual(taste["counts"], dict(kept=6, deleted=6))
        self.assertEqual(taste["deleted"][0]["reason"], "Not interesting")

    def test_uploads_read_each_manifest_once(self):
        self.kept("a"*20, 80)
        clips = json.loads((self.out/("a"*20)/"episode.json").read_text())["clips"]
        (self.out/("a"*20)/"episode.json").write_text(json.dumps(dict(clips=clips*3)))
        for n in (2, 3):
            (self.state/"uploads"/f"{'a'*20}-{n}.sent").write_text(json.dumps(dict(automatic=False)))
        with patch.object(feedback, "_load", wraps=feedback._load) as load:
            uploads = feedback.kept(self.state, self.out)
        self.assertEqual(len(uploads), 3)
        self.assertEqual(sum(c.args[0].name == "episode.json" for c in load.call_args_list), 1)
        self.deleted("b"*20, 60)
        self.assertEqual(feedback.summary(self.state, self.out, 65, uploads)["counts"], dict(kept=3, deleted=1))

    def test_render_reasons_and_autopilot_are_not_taste(self):
        for n in range(6):
            self.deleted(f"{n+50:020x}", 95, "framing")
        (self.out/("f"*20)).mkdir()
        (self.out/("f"*20)/"episode.json").write_text(json.dumps(dict(clips=[dict(title="Auto", score=40, start=0, end=40)])))
        (self.state/"uploads"/f"{'f'*20}-1.sent").write_text(json.dumps(dict(automatic=True)))
        taste = feedback.summary(self.state, self.out, 65)
        self.assertEqual(taste["score"], 65)
        self.assertEqual(taste["deleted"], [])
        self.assertEqual(taste["kept"], [])
        self.assertEqual(taste["reasons"], dict(framing=6))


if __name__ == "__main__":
    unittest.main()
