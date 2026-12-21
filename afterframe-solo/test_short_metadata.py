"""Scene-specific copy with simulated local model responses. No external services."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from common import write
import preferences
import short_metadata as meta
import worker


def scene():
    setup=("Why did Carmy change the recipe? Sydney wants to keep the original menu. "
           "The kitchen opens tonight and nobody has tested the new sauce.")
    tokens=setup.split()
    payoff=len(tokens)*.25
    tokens.extend("The secret was in the freezer.".split())
    return dict(words=[[30+i*.25,30+i*.25+.2,w] for i,w in enumerate(tokens)],
                title="What happens next?",description="A surprising turn.",genre="Drama",kind="tv",
                start=30,end=60,edit=dict(editor="model",payoff=payoff))


DRAFT=dict(title="Why did Carmy change the recipe?",
           description="Carmy has changed the recipe just before the kitchen opens. Sydney wants to keep "
           "the original menu, and with nobody having tested the new sauce, there is little time "
           "to decide which version to serve tonight.")


class Metadata(unittest.TestCase):
    def generate(self,clip,draft):
        with patch.object(worker.story_arc,"request",return_value=draft) as ask:
            worker.write_metadata([clip],clip["words"],None,dict(label="The Bear S01E01"),None,True)
        return ask.call_args.args[1]

    def test_selected_terms_reach_writer_and_upload(self):
        clip=scene()
        payload=self.generate(clip,DRAFT)
        self.assertIn(dict(term="Carmy",kind="person"),payload["details"])
        self.assertIn(dict(term="recipe",kind="object"),payload["details"])
        self.assertNotIn("freezer",str(payload))
        self.assertEqual(clip["title"],DRAFT["title"])
        self.assertEqual(clip["description"],DRAFT["description"])
        rendered=dict(meta.publication(clip,"The Bear S01E01"),series="The Bear S01E01",genre="Drama")
        with tempfile.TemporaryDirectory() as folder:
            state=Path(folder)
            data=preferences.draft(state,"test",1,rendered)
            self.assertEqual(data["title"],DRAFT["title"]+" | The Bear S01E01")
            self.assertIn("Carmy",data["tags"])
            for tag in ("#TheBear","#TVShorts","#Carmy","#Recipe","#Drama","#Shorts"):
                self.assertEqual(data["description"].split().count(tag),1)
            write(state/"youtube.json",dict(preferences.DEFAULTS,footer="More clips #thebear #Shorts"))
            custom=preferences.draft(state,"test",1,rendered)["description"]
            self.assertEqual(custom.lower().count("#thebear"),1)
            self.assertTrue(custom.endswith("More clips #thebear #Shorts"))
            self.assertNotIn("#Afterframe",custom)

    def test_generic_and_unrelated_copy_replaced_without_spoilers(self):
        for result in (dict(title="Everything changes!",description="Very dramatic."),
                       dict(title="Carmy finds a gun in London",description=DRAFT["description"]+" He calls Grissom."),
                       dict(title="Where is the freezer?",description="Watch until the end!"),None):
            clip=scene()
            self.generate(clip,result)
            self.assertIn("Carmy",clip["title"])
            self.assertGreaterEqual(clip["description"].count("“"),2)
            self.assertNotIn("freezer",str(meta.publication(clip,"The Bear S01E01")))
            self.assertNotIn("Grissom",clip["description"])

    def test_writer_failure_keeps_remaining_jobs_and_does_not_repeat_requests(self):
        clips=[scene(),scene()]
        with patch.object(worker.story_arc,"request",side_effect=TimeoutError) as ask:
            plan=worker.write_metadata(clips,clips[0]["words"],None,{},None,True)
        ask.assert_called_once()
        self.assertEqual(len(plan),2)
        self.assertNotEqual(plan[0]["title"],plan[1]["title"])
        self.assertTrue(all(c["topics"] for c in plan))

    def test_multiword_tags_and_limits(self):
        clip=dict(scene(),kind="movie",topics=["DNA sample","Las Vegas","las vegas","DNA sample"])
        tags=meta.hashtags(clip,"Black Box (2024)","movie")
        self.assertEqual(tags,["#BlackBox","#DNASample","#LasVegas","#Drama","#MovieClips"])
        clip.update(title="A"*60,description="🔑"*600)
        publication=meta.publication(clip,"B"*90)
        self.assertEqual(publication["title"],clip["title"])
        text=meta.description(publication["description"],"🍿"*375)
        self.assertLessEqual(len(text.encode()),5000)
        self.assertTrue(text.endswith("🍿"*375))

    def test_stronger_alternative_wins_in_one_pass_and_reaches_youtube(self):
        clip=scene()
        hook="Carmy changed the recipe… right before opening?"
        draft=dict(DRAFT,alternatives=["Sydney wants the original menu",hook])
        with patch.object(worker.story_arc,"request",return_value=draft) as ask:
            worker.write_metadata([clip],clip["words"],None,{},None,True)
        ask.assert_called_once()
        schema=ask.call_args.args[2]
        self.assertIn("alternatives",schema["required"])
        self.assertEqual(schema["properties"]["alternatives"]["minItems"],2)
        self.assertEqual(clip["title"],hook)
        self.assertEqual(meta.publication(clip,"The Bear S01E01")["title"],hook+" | The Bear S01E01")
        self.assertEqual(clip["description"],DRAFT["description"])

    def test_ignore_hype_spoilers_malformed_or_repeated_alternatives(self):
        for other in ("Why did Carmy hide the gun?", "Why did Carmy open the freezer?",
                      "You won't believe what Carmy did!", "Carmy "+"why "*20+"?", None, {}):
            clip=scene()
            self.generate(clip,dict(title="Sydney wants the original menu",alternatives=[other,True]))
            self.assertEqual(clip["title"],DRAFT["title"])
        clips=[scene(),scene()]
        draft=dict(DRAFT,alternatives=["WHY DID CARMY CHANGE THE RECIPE?!","Why keep the original menu?"])
        with patch.object(worker.story_arc,"request",return_value=draft):
            worker.write_metadata(clips,clips[0]["words"],None,{},None,True)
        self.assertEqual([c["title"] for c in clips],[DRAFT["title"],"Why keep the original menu?"])

    def test_statement_only_and_non_english_fallback(self):
        for dialogue,expected in (("The key is missing.", "Why is the key missing?"),
                                  ("Carmy changed the recipe right before service.",
                                   "Carmy changed the recipe… right before service?"),
                                  ("Nøglen ligger i skuffen.", "Nøglen ligger i skuffen?")):
            clip=dict(scene(),kind="movie",title="Another ordinary day")
            meta.polish(clip,[dialogue],[],set(),None)
            self.assertEqual(clip["title"],expected)

    def test_visual_setup_does_not_use_payoff_dialogue(self):
        clip=scene()
        clip["edit"]["payoff"]=0
        clip["title"]="The kitchen is empty."
        with patch.object(worker.story_arc,"request") as ask:
            worker.write_metadata([clip],clip["words"],None,{},None,True)
        ask.assert_not_called()
        self.assertEqual(clip["title"],"Why is the kitchen empty?")


class Headline(unittest.TestCase):
    def test_writer_headline_and_hashtags_reach_screen_and_upload(self):
        import focus
        clip=scene()
        draft=dict(DRAFT,headline="Nobody tested the new sauce",
                   hashtags=["Carmy","new sauce","#viral","Grissom","OpeningNight"])
        with patch.object(worker.story_arc,"request",return_value=draft) as ask:
            worker.write_metadata([clip],clip["words"],None,{},None,True)
        self.assertIn("headline",ask.call_args.args[2]["required"])
        self.assertEqual(clip["hook"],"Nobody tested the new sauce")
        self.assertEqual(focus.on_screen(clip),"Nobody tested the new sauce")
        # Generic and unsupported names are dropped. Theme words are fine.
        self.assertEqual(clip["hashtags"],["Carmy","NewSauce","OpeningNight"])
        tags=meta.hashtags(clip,"The Bear S01E01","tv")
        self.assertEqual(tags[:4],["#TheBear","#Carmy","#NewSauce","#OpeningNight"])
        self.assertNotIn("#viral",meta.publication(clip,"The Bear S01E01")["description"])

    def test_bad_headline_falls_back_to_title_on_screen(self):
        import focus
        for headline in ("Why did Carmy change the recipe?","Grissom has the key","Go",
                         "A headline that is far too long to fit the screen", None):
            clip=scene()
            with patch.object(worker.story_arc,"request",return_value=dict(DRAFT,headline=headline,hashtags=[])):
                worker.write_metadata([clip],clip["words"],None,{},None,True)
            self.assertNotIn("hook",clip)
            self.assertEqual(focus.on_screen(clip),clip["title"])
