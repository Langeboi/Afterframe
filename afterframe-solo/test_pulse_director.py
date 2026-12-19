"""Offline checks for the Pulse writing desk and portrait compositor."""
import unittest
from unittest.mock import patch

from PIL import Image,ImageChops

import pulse_news as news
import pulse_visuals as visuals
import pulse_video as video
from test_pulse import storyboard, PAIR


class Explainer(unittest.TestCase):
    def setUp(self):
        self.original=news.validate(storyboard(),PAIR)

    def test_best_revision_keeps_evidence_and_passes_review(self):
        hooks=["What if your keyboard could come off?", "Need a keyboard in every classroom?",
               "Who wants to carry a keyboard?"]
        def answer(model,task,payload,schema):
            fields=schema["required"]
            if "question" in fields:
                return dict.fromkeys(fields,"A student walking between classrooms.")
            if "opening" in fields:
                result=dict.fromkeys(fields,"The company introduced a portable computer for students who travel between classrooms. It runs software on the device.")
                result["opening"]=hooks.pop(0)+" Acme just launched a portable computer for students with a detachable keyboard."
                return result
            if "choice" in fields:
                return dict(choice=2)
            return dict.fromkeys(fields,True)
        with patch.object(news,"ask",side_effect=answer) as writer:
            revised=news.develop("local",PAIR,self.original,True)
        self.assertEqual(len([c for c in writer.call_args_list if "Audit independently" in c.args[1]]),3)
        self.assertEqual(revised["editing"]["selected"],"contrast")
        self.assertEqual(revised["editing"]["accepted"],3)
        self.assertTrue(revised["beats"][0]["line"].startswith("Need a keyboard"))
        for old,new in zip(self.original["beats"],revised["beats"]):
            self.assertEqual((old["quote"],old["source"]),(new["quote"],new["source"]))

    def test_no_unchecked_drafts_on_retry(self):
        with patch.object(news,"write_story",return_value=self.original),patch.object(
                news,"ask",side_effect=TimeoutError) as writer:
            result=news.editorial("local",PAIR,concise=True)
        self.assertIs(result,self.original)
        self.assertEqual(writer.call_count,4)
        self.assertEqual(result["editing"]["selected"],"original")

    def test_unsupported_hook_falls_back(self):
        def answer(model,task,payload,schema):
            if "opening" in schema["required"]:
                result=dict.fromkeys(news.SCENES,"Students can carry a portable computer from classroom to classroom. Its keyboard comes off when needed.")
                result["opening"]="Want a laptop for 99 dollars? Acme just announced its portable computer for students on the move."
                return result
            return dict.fromkeys(schema["required"],"Unused")
        with patch.object(news,"ask",side_effect=answer):
            result=news.develop("local",PAIR,self.original,False)
        self.assertEqual(result["editing"]["accepted"],0)
        self.assertNotIn("99",result["beats"][0]["line"])


class Direction(unittest.TestCase):
    def shots(self,lines,art="chip"):
        beats=[dict(start=6*i,end=6*i+6,line=line,art=art,label="Subject") for i,line in enumerate(lines)]
        words=[[6*i+6*n/len(line.split()),6*i+6*(n+1)/len(line.split()),word]
               for i,line in enumerate(lines) for n,word in enumerate(line.split())]
        return visuals.direct(beats,words),beats

    def test_same_subject_distinct_views(self):
        shots,beats=self.shots(["A computer chip can do this."]*6)
        self.assertEqual(len(set(shots)),6)
        self.assertTrue(all(b["art"]=="chip" for b in beats))
        before=video.frame(beats,[],0,"Brand",detail=False)
        after=video.frame(beats,[],6,"Brand",detail=False)
        self.assertTrue(ImageChops.difference(before,after).getbbox())
        # No persistent header, publisher footer or chapter rail.
        self.assertIsNone(ImageChops.difference(before,video.backdrop()).crop((0,0,1080,430)).getbbox())

    def test_postcard_story_and_cues(self):
        shots,beats=self.shots(["What if your photo went missing?","Small packets carry the data.",
                                "They can take different routes.","A packet is missing.",
                                "It sends the missing data again.","The pieces go back in order."],"network")
        self.assertEqual(shots,["postcard","packets","routes","gap","resend","reassemble"])
        self.assertGreater(beats[3]["action_at"],beats[1]["action_at"])
        self.assertNotIn("gap",self.shots(["A gap in company revenue."])[0])
        self.assertNotIn("patch",self.shots(["No patch is available."])[0])

    def test_every_example_moves(self):
        for kind in {"postcard"}|{k for k,_ in visuals.ACTIONS}:
            with self.subTest(kind=kind):
                frames=[]
                for u in (0,.26,.61,1):
                    image=Image.new("RGB",(1080,1920))
                    self.assertTrue(visuals.illustration(image,dict(visual=kind,missing=True,
                        line="A line with many different words"),u,video.fit))
                    frames.append(image.resize((108,192)))
                self.assertTrue(ImageChops.difference(frames[1],frames[2]).getbbox())

    def test_cold_open_and_phrases(self):
        words="Why does your internet slow down when everyone gets home? A quick example makes this easier to understand.".split()
        rows=[[i/4,(i+1)/4,w] for i,w in enumerate(words)]
        groups=list(video.groups(rows))
        self.assertEqual(groups[0][-1][2],"home?")
        self.assertEqual([w for g in groups for w in g],rows)
        for group in groups:
            lines,font=video.typeset(" ".join(w[2] for w in group),66)
            self.assertLessEqual(len(lines),2)
            self.assertTrue(all(font.getlength(line)<=834 for line in lines))
