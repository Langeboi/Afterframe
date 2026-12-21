"""Cut and caption check and the final round's reasons, with simulated model replies."""
import unittest
from unittest.mock import patch

import short_review
import worker

SETTINGS=dict(minimum=10,maximum=59,contextMax=90)


def transcript():
    """Sixteen sentences of seven words, 0.35 s per word and a 0.6 s pause between sentences."""
    words=[]
    at=0.0
    for k in range(16):
        tokens=[f"w{k}x{n}" for n in range(7)]
        if k==6:
            tokens[2]="Shirley's"
            tokens[3]="hat"
        tokens[-1]+="?" if k%4==1 else "."
        for token in tokens:
            words.append([round(at,3),round(at+.3,3),token])
            at+=.35
        at+=.6
    return words


def clip_for(words,i,j,turn):
    rows=worker.sentences(words)
    bounds=short_review.Bounds(rows,words[-1][1]+1,10,59,59,worker.resolution)
    a,b=bounds.interval(i,j)
    clip_words=[list(w) for w in words if rows[i][0]<=w[0] and w[1]<=rows[j][1]]
    edit=dict(turn=round(rows[turn][0]-a,3),payoff=round(rows[j][0]-a,3),tail=round(b-rows[j][1],3),
              editor="model",audio=["reaction"])
    return dict(start=a,end=b,score=80,pace=4,title="T",description="D",words=clip_words,edit=edit),rows


def check(plan,words,reply,request=None,names=("sherlock",)):
    rules=dict(resolution=worker.resolution,pacing=worker.pacing)
    with patch.object(short_review.story_arc,"request",side_effect=[reply] if isinstance(reply,dict) else reply) as ask:
        short_review.review(plan,words,worker.sentences(words),words[-1][1]+1,SETTINGS,
                            request or dict(transcript="Whisper",label="Elementary S01E02"),set(names),rules)
    return ask


class CutCheck(unittest.TestCase):
    def test_moves_cut_to_offered_boundaries_and_keeps_word_timings(self):
        words=transcript()
        clip,rows=clip_for(words,5,12,8)
        ask=check([clip],words,dict(start=4,end=14,complete=True,reason="Line 4 asks the question.",
                                    fixes=[dict(line=6,heard="Shirley",correct="Sherlock")]))
        data=ask.call_args.args[1]
        self.assertIn(4,data["start_options"])
        self.assertIn(14,data["end_options"])
        self.assertNotIn(13,data["end_options"])  # A question never closes a Short.
        self.assertNotIn(8,data["end_options"])  # The turn always stays inside.
        self.assertEqual(clip["words"][0][0],rows[4][0])
        self.assertEqual(clip["words"][-1][1],rows[14][1])
        self.assertLess(clip["edit"]["cut"]["start_s"],0)
        self.assertEqual(clip["edit"]["cut"]["reason"],"Line 4 asks the question.")
        self.assertNotIn("audio",clip["edit"])  # The last line changed.
        self.assertAlmostEqual(clip["start"]+clip["edit"]["turn"],rows[8][0],places=2)
        self.assertAlmostEqual(clip["start"]+clip["edit"]["payoff"],rows[14][0],places=2)
        self.assertEqual(clip["words"][clip["edit"]["turn_word"]][0],rows[8][0])
        # The misheard name is respelled with its possessive. Every timing is unchanged.
        self.assertEqual(clip["edit"]["captions_fixed"],[["Shirley's","Sherlock's"]])
        original={(w[0],w[1]) for w in words}
        self.assertTrue(all((w[0],w[1]) in original for w in clip["words"]))
        self.assertIn("Sherlock's",[w[2] for w in clip["words"]])
        self.assertEqual(sum(w[2]=="Shirley's" for w in words),1)  # The episode transcript is untouched.

    def test_ignores_invalid_choices_rewrites_and_swearing(self):
        words=transcript()
        clip,rows=clip_for(words,5,12,8)
        before=[list(w) for w in clip["words"]]
        check([clip],words,dict(start=0,end=15,complete=True,reason="",
                                fixes=[dict(line=6,heard="Shirley",correct="Banana"),
                                       dict(line=6,heard="hat",correct="shit"),
                                       dict(line=6,heard="hat",correct="hats are 1"),
                                       dict(line=2,heard="w2x1",correct="w2x2")]))
        self.assertEqual(clip["words"],before)
        self.assertNotIn("cut",clip["edit"])
        self.assertNotIn("captions_fixed",clip["edit"])
        self.assertEqual(clip["edit"]["audio"],["reaction"])

    def test_phrase_with_different_word_count_becomes_one_timed_caption(self):
        words=transcript()
        clip,rows=clip_for(words,5,12,8)
        check([clip],words,dict(start=5,end=12,complete=True,reason="",
                                fixes=[dict(line=6,heard="Shirley's hat",correct="Sherlock's hat")]))
        self.assertEqual(clip["edit"]["captions_fixed"],[["Shirley's hat","Sherlock's hat"]])
        words2=transcript()
        clip2,_=clip_for(words2,5,12,8)
        check([clip2],words2,dict(start=5,end=12,complete=True,reason="",
                                  fixes=[dict(line=6,heard="Shirley's",correct="Shirley Holmes")]),names=("shirley","holmes"))
        merged=[w for w in clip2["words"] if "Holmes" in w[2]]
        self.assertEqual(len(clip2["words"]),len(clip["words"]))
        self.assertEqual(merged[0][2],"Shirley Holmes's")

    def test_subtitle_transcripts_are_never_respelled(self):
        words=transcript()
        clip,_=clip_for(words,5,12,8)
        ask=check([clip],words,dict(start=5,end=12,complete=False,reason="No payoff."),
                  request=dict(transcript="Embedded · en"))
        self.assertNotIn("fixes",ask.call_args.args[2]["properties"])
        self.assertNotIn("names",ask.call_args.args[1])
        self.assertIs(clip["edit"]["complete"],False)

    def test_failure_stops_requests_and_keeps_plan(self):
        words=transcript()
        a,_=clip_for(words,1,6,3)
        b,_=clip_for(words,9,14,11)
        before=(a["start"],b["start"])
        ask=check([a,b],words,TimeoutError())
        ask.assert_called_once()
        self.assertEqual((a["start"],b["start"]),before)

    def test_never_moves_into_a_neighbouring_short(self):
        words=transcript()
        a,_=clip_for(words,1,6,3)
        b,rows=clip_for(words,9,14,11)
        ask=check([a,b],words,[dict(start=1,end=6,complete=True,reason=""),dict(start=9,end=14,complete=True,reason="")])
        self.assertNotIn(7,ask.call_args_list[0].args[1]["end_options"])
        self.assertNotIn(7,ask.call_args_list[1].args[1]["start_options"])

    def test_story_shorts_are_skipped(self):
        words=transcript()
        clip,_=clip_for(words,5,12,8)
        clip["segments"]=[[clip["start"],clip["end"]]]
        check([clip],words,[]).assert_not_called()


class FinalReasons(unittest.TestCase):
    def test_scores_follow_ranking_and_keep_reasons(self):
        pool=[dict(title=f"Scene {n}",score=s,pace=4,start=n*100,end=n*100+40,edit=dict(tone="neutral"),
                   words=[[n*100,n*100+1,f"line{n}."]]) for n,s in enumerate((95,70,88))]
        reply=dict(ranking=[1,2,0],weak=[],reasons=[dict(id=1,score=90,reason="A clean reversal."),
                                                     dict(id=2,score=93,reason="Strong hook."),
                                                     dict(id=0,score=40,reason="Slow start."),
                                                     dict(id=7,score=99,reason="Unknown.")])
        with patch.object(worker.story_arc,"request",return_value=reply) as ask:
            ranked=worker.head_to_head(pool)
        self.assertIn("reasons",ask.call_args.args[2]["required"])
        self.assertEqual([p["title"] for p in ranked],["Scene 1","Scene 2","Scene 0"])
        self.assertEqual([p["score"] for p in ranked],[90,90,40])
        self.assertEqual(ranked[0]["edit"]["window_score"],70)
        self.assertEqual(ranked[0]["edit"]["final_reason"],"A clean reversal.")

    def test_missing_reasons_keep_window_scores(self):
        pool=[dict(title=f"Scene {n}",score=80-n,pace=4,start=n*100,end=n*100+40,edit={},
                   words=[[n*100,n*100+1,"x."]]) for n in range(2)]
        with patch.object(worker.story_arc,"request",return_value=dict(ranking=[1,0],weak=[])):
            ranked=worker.head_to_head(pool)
        self.assertEqual([p["score"] for p in ranked],[79,80])
        self.assertNotIn("final_reason",ranked[0]["edit"])


if __name__=="__main__":
    unittest.main()


class Wiring(unittest.TestCase):
    def test_model_ranking_runs_the_check_before_titles(self):
        calls=[]
        plan=[dict(title="T",words=[[0,1,"a."]],edit={})]
        with patch.object(worker,"ollama_ready",return_value=True), \
                patch.dict(worker.PROFILE,llm="qwen3:30b-a3b"), \
                patch.object(worker,"select",return_value=plan), \
                patch.object(short_review,"review",side_effect=lambda p,*a:calls.append("review") or p), \
                patch.object(worker,"write_metadata",side_effect=lambda p,*a:calls.append("titles") or p), \
                patch.object(worker.urllib.request,"urlopen"):
            self.assertIs(worker.rank([[0,1,"a."]],60,"tv"),plan)
        self.assertEqual(calls,["review","titles"])


class Learning(unittest.TestCase):
    def test_taste_learns_from_the_window_score(self):
        import feedback
        clip=dict(title="T",score=55,start=0,end=40,edit=dict(window_score=82,final_rank=4))
        self.assertEqual(feedback.snapshot(clip)["score"],82)
        self.assertEqual(feedback.snapshot(dict(clip,edit={}))["score"],55)


class Download(unittest.TestCase):
    def test_pull_streams_progress_and_reports_success(self):
        import io, json as j
        lines=[{"status":"pulling manifest"},{"status":"pulling a1","total":200,"completed":50},
               {"status":"pulling a1","total":200,"completed":200},{"status":"success"}]
        body=io.BytesIO(b"\n".join(j.dumps(x).encode() for x in lines))
        events=[]
        with patch.object(worker.urllib.request,"urlopen",return_value=body), \
                patch.object(worker.t,"event",side_effect=lambda *a,**k:events.append((a,k))), \
                patch.dict(worker.t.current,stage="Ranking scenes",percent=32), \
                patch.object(worker.t,"beat"):
            self.assertTrue(worker.pull("qwen3:30b-a3b"))
            self.assertIn("100% of 0.0 GB",worker.t.current["phase"])
        self.assertEqual(events[-1][0][0],"Local ranking model downloaded")

    def test_pull_error_is_raised(self):
        import io
        body=io.BytesIO(b'{"error":"no space left on device"}\n')
        with patch.object(worker.urllib.request,"urlopen",return_value=body):
            with self.assertRaises(worker.OllamaError) as caught:
                worker.pull("qwen3:30b-a3b")
        self.assertEqual(caught.exception.detail,"no space left on device")


class ModelErrors(unittest.TestCase):
    def test_ollama_error_message_reaches_activity(self):
        import io, urllib.error, common, telemetry
        body=io.BytesIO(b'{"error":"model requires more system memory (19.2 GiB) than is available (8.1 GiB)"}')
        failure=urllib.error.HTTPError("http://ollama/api/generate",500,"Server Error",{},body)
        with patch.object(worker.urllib.request,"urlopen",side_effect=failure), patch.dict(worker.PROFILE,llm="qwen3:30b-a3b"):
            with self.assertRaises(common.OllamaError) as caught:
                worker.story_arc.request("task",{},{})
        info=telemetry.describe(caught.exception)
        self.assertIn("more system memory",info["detail"])
        self.assertEqual(info["http"],500)

    def test_missing_model_with_downloads_off_is_explained(self):
        import io, json as j
        events=[]
        with patch.dict(worker.PROFILE,llm="qwen3:30b-a3b"), patch.dict(worker.SETTINGS,pull=False), \
                patch.object(worker.urllib.request,"urlopen",return_value=io.BytesIO(j.dumps({"models":[]}).encode())), \
                patch.object(worker.t,"event",side_effect=lambda *a,**k:events.append(a[0])):
            self.assertFalse(worker.ollama_ready())
        self.assertEqual(events,["Ranking model is not downloaded"])
