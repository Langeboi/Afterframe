from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pulse
import pulse_news as news
import pulse_video as video
from common import read, write
import preferences


NOW=datetime(2026,1,1,15,tzinfo=timezone.utc)
ARTICLE="Acme launched a new portable computer for students who travel between classrooms. It runs software locally and includes a keyboard that can be detached."
STORY="Acme introduces portable student computer"
PAIR=[dict(name=name,ts=NOW.timestamp(),url=name_url+"story",text=ARTICLE,title=STORY)
      for name,name_url in list(news.FEEDS.items())[:2]]


def storyboard():
    return dict(title="Portable computing",description="Acme unveiled a computer for students.",beats=[
        dict(kicker="Software",label="Acme",art=art,source=1+i%2,quote="new portable computer for students",
             line="Acme introduced a portable computer for students with a detachable keyboard and software that runs locally.")
        for i,art in enumerate(video.ART[:6])])


def writer_output(pair=PAIR):
    draft=storyboard()
    _,options=news.evidence_options(pair)
    for beat in draft["beats"]:
        source=beat.pop("source")
        beat.pop("quote")
        beat["passage"]=next(n for n,(index,_) in options.items() if index==source)
    draft["beats"]=dict(zip(news.SCENES,draft["beats"]))
    return draft


class Pulse(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.state,self.out,self.jobs=[root/name for name in ("state","out","jobs")]
        for d in (self.state,self.out,self.jobs):
            d.mkdir()
        for name,value in (("EXCHANGE",self.jobs),("today",lambda:NOW)):
            p=patch.object(pulse,name,value)
            p.start()
            self.addCleanup(p.stop)

    def test_feeds_and_dates(self):
        url="https://arstechnica.com/article"
        xml=f"""<rss><channel><item><title>{STORY}</title><link>{url}</link>
            <pubDate>Thu, 01 Jan 2026 10:00:00 GMT</pubDate>
            <description><![CDATA[<p>{ARTICLE}</p><script>noise</script>]]></description></item></channel></rss>"""
        now=NOW.timestamp()
        self.assertEqual(list(news.stories("Ars Technica",xml,now))[0]["text"],ARTICLE)
        self.assertEqual(list(news.stories("Ars Technica",xml,now+4*86400)),[])
        self.assertEqual(list(news.stories("Ars Technica",xml.replace(url,"https://arstechnica.com@127.0.0.1/"),now)),[])
        atom=f"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>{STORY}</title>
            <link href="{url}"/><published>2026-01-01T10:00:00Z</published></entry></feed>"""
        self.assertEqual(len(list(news.stories("Ars Technica",atom,now))),1)

    def test_independent_publishers_and_duplicates(self):
        self.assertEqual(news.candidates(PAIR,[],NOW.timestamp()),[PAIR])
        self.assertEqual(news.candidates(PAIR,[PAIR[0]],NOW.timestamp()),[])
        self.assertEqual(news.candidates([PAIR[0]]*3,[],NOW.timestamp()),[])
        self.assertFalse(news.related(dict(PAIR[0],title="OpenAI thinks AI agents need to get simpler"),
            dict(PAIR[1],title="State AGs say they don’t need new laws to rein in frontier AI")))

    def test_grounding(self):
        news.validate(storyboard(),PAIR)
        for field,value in (("line","The model costs $300 today."),("quote","No actual passage in this source"),
                            ("source",9),("art","file:///etc/passwd")):
            plan=storyboard()
            plan["beats"][0][field]=value
            with self.assertRaises(news.Skip):
                news.validate(plan,PAIR)
        with patch.object(news,"ask",side_effect=[writer_output(),{"same_event":False}]),self.assertRaises(news.Skip):
            news.write_story("local",PAIR)

    def test_manual_schedule_and_storage(self):
        s,o=self.state,self.out
        write(s/"pulse-settings.json",dict(pulse.defaults(),enabled=False))
        self.assertFalse(pulse.tick(s,o))
        with self.assertRaises(preferences.Invalid):
            pulse.validate(dict(pulse.defaults(),feeds=["https://localhost"]))
        pulse.request(s,o)
        with self.assertRaises(preferences.Invalid):
            pulse.request(s,o)
        def mock(folder,*args):
            (folder/"cover.jpg").write_bytes(b"jpg")
            (folder/"pulse.mp4").write_bytes(b"video")
            return 42,[[0,1,"Hello"]]
        with patch.object(news,"research",return_value=(storyboard(),PAIR)),patch.object(video,"render",side_effect=mock):
            self.assertTrue(pulse.tick(s,o))
        status=pulse.status(s,o)
        self.assertTrue(status["done"])
        self.assertFalse(status["queued"])
        key=status["last"]["key"]
        clip=read(o/key/"episode.json")["clips"][0]
        self.assertEqual(preferences.draft(s,key,1,clip)["category"],"28")
        self.assertIn(PAIR[0]["url"],clip["description"])
        self.assertTrue((self.jobs/key/"plan.json").exists())
        self.assertEqual(len(pulse.history(o)),2)
        with self.assertRaises(preferences.Invalid):
            pulse.request(s,o)
        write(s/"pulse-settings.json",dict(pulse.defaults(),enabled=True))
        self.assertFalse(pulse.tick(s,o))

    def test_skip_and_retry(self):
        s,o=self.state,self.out
        write(s/"pulse-settings.json",dict(pulse.defaults(),enabled=True))
        self.assertFalse(pulse.tick(s,o,NOW.replace(day=1,hour=23)))
        with patch.object(news,"research",side_effect=news.Skip("No matches")):
            self.assertTrue(pulse.tick(s,o))
            self.assertFalse(pulse.tick(s,o))
            pulse.request(s,o)
            self.assertTrue(pulse.tick(s,o))
        self.assertEqual(pulse.status(s,o)["last"]["stage"],"Skipped")
        self.assertFalse(list(o.iterdir()))

    def test_speech_miss_retries_with_details(self):
        with patch.object(news,"research",return_value=(storyboard(),PAIR)),patch.object(
                video,"render",side_effect=ValueError("No complete Pulse reading passed speech and duration checks")):
            pulse.tick(self.state,self.out,NOW)
        status=pulse.status(self.state,self.out)
        self.assertIn("ValueError",status["last"]["note"])
        self.assertEqual(status["nextSearch"],NOW.timestamp()+300)
        self.assertFalse(status["hold"])

    def test_timing_and_artwork(self):
        import numpy as np
        plan=news.validate(storyboard(),PAIR)
        audio,words=video.score([np.ones(video.RATE*6)*.1]*6,plan["beats"],True)
        self.assertLess(words[-1][1],len(audio)/(2*video.RATE))
        self.assertTrue(all(b<=c for (_,b,_),(c,_,_) in zip(words,words[1:])))
        for beat in plan["beats"]:
            image=video.frame(plan["beats"],list(video.groups(words)),beat["start"]+1,"Studio")
            self.assertEqual(image.size,(1080,1920))

class Illustrations(unittest.TestCase):
    def test_comfy_preview_and_fallback(self):
        import pulse_images as images
        from io import BytesIO
        from PIL import Image
        f=BytesIO()
        Image.new("RGB",(640,480)).save(f,format="PNG")
        plan=storyboard()
        graph=images.workflow("local.safetensors",plan["title"],plan["beats"][0],1024)
        self.assertEqual(graph["4"]["inputs"]["height"],768)
        data=[{"prompt_id":"task"},{"task":{"outputs":{"7":{"images":[{"filename":"x","subfolder":"","type":"temp"}]}}}},f.getvalue()]
        with patch.object(images,"call",side_effect=data):
            self.assertEqual(images.generate(graph).size,(824,618))
        with patch.dict("os.environ",PULSE_COMFY_URL="http://local",PULSE_CHECKPOINT="local.safetensors"),patch.object(
                images,"generate",side_effect=TimeoutError):
            self.assertEqual(images.illustrate("Title",plan["beats"]),{})

class Research(unittest.TestCase):
    def test_official_brief_requires_evidence_and_attribution(self):
        text=" ".join(f"Google has released the new Acme computer for {subject}. "+ARTICLE
                      for subject in ("students","teachers","schools","colleges","researchers","visitors"))
        item=dict(name="Google",title="Google releases an Acme computer for students",
                  text=text,url="https://blog.google/story",ts=NOW.timestamp(),brief=True)
        self.assertTrue(news.brief([item]))
        self.assertFalse(news.brief([dict(item,name="The Verge")]))
        self.assertFalse(news.brief([dict(item,title="Google faces a lawsuit over the new release")]))
        self.assertFalse(news.brief([dict(item,url="https://example.com/")]))
        with self.assertRaises(news.Skip):
            news.evidence_options([dict(item,brief=False)])
        def answer(model,prompt,payload,schema):
            if "beats" not in schema["required"]:
                self.assertNotIn("same_event",schema["required"])
                self.assertNotIn("explains_mechanism",schema["required"])
                return dict.fromkeys(schema["required"],True)
            plan=storyboard()
            scenes={}
            ids=schema["properties"]["beats"]["properties"]
            for i,(name,beat) in enumerate(zip(news.SCENES,plan["beats"])):
                beat.pop("source")
                beat.pop("quote")
                beat["line"]="Google says "+beat["line"]
                choices=ids[name]["properties"]["passage"]["enum"]
                beat["passage"]=choices[(i*3)%len(choices)]
                scenes[name]=beat
            return dict(plan,beats=scenes)
        settings=dict(pulse.defaults(),model="local",quality=False)
        with patch.object(news,"collect",return_value=[[item]]),patch.object(news,"load_model"),patch.object(
                news,"ollama"),patch.object(news,"ask",side_effect=answer):
            plan,selected=news.research(settings,[])
            self.assertEqual(len(selected),1)
            plan["beats"][0]["line"]=plan["beats"][0]["line"].replace("Google says ","")
            # A missing attribution is added to the opening instead of discarding the script.
            self.assertTrue(news.validate(plan,selected)["beats"][0]["line"].startswith("From Google: "))
            plan["beats"][0]["line"]=("Acme introduced a portable computer for students. "*4)[:200].strip()
            with self.assertRaisesRegex(news.Skip,"official publisher"):
                news.validate(plan,selected)
            with self.assertRaises(news.Skip):
                news.research(dict(settings,briefs=False),[])

    def test_best_reports_rank_every_fresh_story(self):
        now=NOW.timestamp()
        def item(title,name="The Verge",hours=1,text=ARTICLE):
            return dict(name=name,title=title,text=text,url=f"https://example.com/{len(title)}",ts=now-hours*3600)
        fresh=item("New GPU memory compression doubles inference bandwidth",
                   text="Researchers measured inference latency and memory bandwidth. "+ARTICLE*3)
        older=item("Acme chip cache speeds up databases",hours=20)
        disputed=item("Acme security chip faces a lawsuit over patents")
        seen=item("Old processor architecture story repeated")
        reports=news.best_reports([older,disputed,seen,fresh],[seen],now)
        self.assertEqual([r[0]["title"] for r in reports],[fresh["title"],older["title"]])
        self.assertTrue(all(news.brief(r) and news.fallback(r) for r in reports))

    def test_always_writes_the_best_report_when_every_pair_is_declined(self):
        pair=[dict(x,text=ARTICLE*30,title=f"Acme student computer story {i}") for i,x in enumerate(PAIR)]
        text=" ".join(f"Acme built the portable computer for {who}, and its keyboard can be detached." for who in
                      ("students","teachers","schools","colleges","researchers","visitors","families","travellers"))
        best=[dict(PAIR[0],title="Acme student computer runs software locally",text=text*3,fallback=True)]
        second=[dict(best[0],title="Another story",url="https://example.com/second")]
        def answer(model,prompt,payload,schema):
            if "same_event" in schema["required"] and "all_supported" not in schema["required"]:
                return dict(same_event=False)
            if "beats" in schema["required"]:
                plan=storyboard()
                for name,beat in zip(news.SCENES,plan["beats"]):
                    beat.pop("source")
                    beat.pop("quote")
                    beat["passage"]=schema["properties"]["beats"]["properties"][name]["properties"]["passage"]["enum"][0]
                return dict(plan,beats=dict(zip(news.SCENES,plan["beats"])))
            self.assertNotIn("same_event",schema["required"])
            return dict.fromkeys(schema["required"],True)
        settings=dict(pulse.defaults(),model="local",quality=False,briefs=False)
        with patch.object(news,"collect",return_value=[pair,best,second]),patch.object(news,"load_model"),\
                patch.object(news,"ollama"),patch.object(news,"ask",side_effect=answer),\
                patch.object(news,"with_model",side_effect=lambda model,draft,settings:draft),\
                patch.object(news.log,"event") as events:
            plan,selected=news.research(settings,[])
        self.assertEqual(selected[0]["title"],best[0]["title"])
        self.assertIn(news.publisher(best[0]["name"]),plan["beats"][0]["line"])
        self.assertTrue(any(c.args[0]=="Pulse is using the best available report" for c in events.call_args_list))

    def test_brief_has_three_distinct_citations_even_with_first_choice(self):
        item=dict(name="Google",title="Google released a computer",text=ARTICLE,
                  url="https://blog.google/story",ts=NOW.timestamp(),brief=True)
        choices=news.citation_choices([item],{n:(1,text) for n,text in enumerate("AAABCDDA")})
        self.assertEqual(len({"AAABCDDA"[ids[0]] for ids in choices.values()}),3)

    def test_concise_retry_still_requires_audit(self):
        items=[dict(x,text=x["text"]*8) for x in PAIR]
        settings=dict(pulse.defaults(),model="local",retry=2)
        with patch.object(news,"collect",return_value=[items]),patch.object(news,"load_model"),patch.object(
                news,"ollama"),patch.object(news,"ask",side_effect=[writer_output(items),dict(
                    same_event=True,all_supported=False,no_contradictions=True)]) as writer:
            with self.assertRaisesRegex(news.Skip,"lacks support"):
                news.research(settings,[])
            self.assertEqual(writer.call_count,2)

    def test_matching_product_and_cve_go_to_full_audit(self):
        for titles in [("Try the new Google Finance app on iOS","Google Finance lands on iPhone with a dedicated iOS app"),
                       ("Vendor fixes CVE-2026-12345","New update for CVE-2026-12345")]:
            pair=[dict(x,title=name) for x,name in zip(PAIR,titles)]
            self.assertTrue(news.related(*pair))
            with patch.object(news,"ask",side_effect=AssertionError):
                news.check_event("local",pair)
            with patch.object(news,"ask",return_value=dict(same_event=False)),self.assertRaises(news.EventMismatch):
                news.audit("local",news.review_material(pair),storyboard(),False)
        self.assertFalse(news.related(dict(PAIR[0],title="Update for CVE-2026-12345"),
                                      dict(PAIR[1],title="Update for CVE-2026-12346")))
        self.assertFalse(news.related(dict(PAIR[0],title="2026 year in review"),dict(PAIR[1],title="2026 laptop review")))

    def test_industry_and_security_do_not_require_engineering_breakthrough(self):
        for headline in ["Acme faces antitrust lawsuit","Acme issues a security patch for a vulnerability"]:
            pair=[dict(x,title=headline) for x in PAIR]
            with patch.object(news,"ask",side_effect=[writer_output(),dict.fromkeys(news.REVIEW["required"],True)]) as ask:
                news.write_story("local",pair,"Report the change.")
                self.assertNotIn("explains_mechanism",ask.call_args.args[-1]["required"])

    def test_publisher_constraints_before_generation(self):
        # Reproduce a writer that always picks the first permitted ID.
        pair=[dict(PAIR[0],name=name) for name in
              ("Empty","Google","Google Research","NVIDIA Developer","Ars Technica")]
        pair[0]["text"]="No excerpts."
        def generate(model,prompt,payload,schema):
            if "beats" not in schema["required"]:
                return dict.fromkeys(schema["required"],True)
            plan=storyboard()
            scenes=schema["properties"]["beats"]["properties"]
            rows={}
            for name,b in zip(scenes,plan["beats"]):
                b.pop("source")
                b.pop("quote")
                ids=scenes[name]["properties"]["passage"]["enum"]
                rows[name]=dict(b,passage=ids[0])
            return dict(plan,beats=dict(reversed(list(rows.items()))))
        with patch.object(news,"ask",side_effect=generate) as writer:
            plan=news.write_story("local",pair,"Trace the mechanism.")
        self.assertEqual(writer.call_count,2)
        self.assertEqual(plan["beats"][0]["publishers"],["Google"])
        self.assertEqual(plan["beats"][3]["publishers"],["NVIDIA Developer"])
        self.assertEqual(plan["beats"][3]["source"],4)
        self.assertIn(plan["beats"][3]["quote"],pair[3]["text"])
        with self.assertRaisesRegex(news.Skip,"distinct publishers"):
            news.evidence_options(pair[:3])

    def test_single_publisher_is_never_relabelled(self):
        draft=writer_output()
        for b in draft["beats"].values():
            b["passage"]=1
        with patch.object(news,"ask",return_value=draft) as ask:
            with self.assertRaisesRegex(news.Skip,"Scene 4"):
                news.write_story("local",PAIR)
        self.assertEqual(ask.call_count,2)
        self.assertEqual(draft["beats"]["evidence"]["passage"],1)
        plan=storyboard()
        for b in plan["beats"]:
            b["source"]=1
        with self.assertRaisesRegex(news.Skip,"two different publishers"):
            news.validate(plan,PAIR)

    def test_retry_uses_passage_ids_and_preserves_grounding(self):
        broken=writer_output()
        broken["beats"]["opening"]["passage"]=123456
        def respond(model,prompt,payload,schema):
            if "beats" in schema["required"]:
                self.assertIn("passage",schema["properties"]["beats"]["properties"]["opening"]["required"])
                if "Revise carefully" in prompt:
                    self.assertIn("Scene 1 needs a valid passage",prompt)
                    return writer_output()
                return broken
            return dict.fromkeys(schema["required"],True)
        with patch.object(news,"ask",side_effect=respond) as ask:
            result=news.write_story("local",PAIR,"Explain how it works.")
            self.assertEqual(ask.call_count,3)
            for beat in result["beats"]:
                self.assertIn(beat["quote"],PAIR[beat["source"]-1]["text"])
        bad=writer_output()
        bad["beats"]["opening"]["line"]+=" Save 98%."
        with patch.object(news,"ask",side_effect=[bad,writer_output() | {"title":"Only 45 dollars"}]):
            with self.assertRaisesRegex(news.Skip,"Title includes a number"):
                news.write_story("local",PAIR,"Explain how it works.")

    def test_activity_explains_rejection_and_retry_changes_candidates(self):
        pairs=[[dict(x,title=f"Development {i}",text=("Memory bandwidth improved. "+x["text"])*30) for x in PAIR] for i in range(5)]
        def answer(model,prompt,payload,schema):
            if "beats" in schema["required"]:
                return writer_output([dict(x,text=x["text"]*30) for x in PAIR])
            return dict(dict.fromkeys(schema["required"],True),explains_mechanism=False)
        settings=dict(pulse.defaults(),model="local",retry=1)
        with patch.object(news,"collect",return_value=pairs),patch.object(news,"load_model"),patch.object(
                news,"ollama"),patch.object(news,"ask",side_effect=answer) as writer,patch.object(news.log,"event") as events:
            with self.assertRaisesRegex(news.Skip,"did not explain how"):
                news.research(settings,[])
            self.assertEqual(writer.call_args_list[0].args[2][0]["headline"],"Development 3")
            self.assertTrue(any("did not explain" in call.kwargs.get("reason","") for call in events.call_args_list))

    def test_mixed_reports_repair_before_writing(self):
        group=[dict(x,text=ARTICLE*30) for x in PAIR]
        group[0]["title"]="Acme student laptop recalled after battery fires"
        group[1]["title"]="Acme student laptop recalled over battery fault"
        group.append(dict(group[1],name="The Verge",url="other",title="Acme student laptop gets a new keyboard"))
        with patch.object(news,"collect",return_value=[group]),patch.object(news,"load_model"),patch.object(
                news,"ollama"),patch.object(news,"ask",side_effect=[dict(same_event=False),dict(same_event=True)]) as check,\
                patch.object(news,"editorial",return_value=storyboard()) as writer:
            _,selected=news.research(dict(pulse.defaults(),model="local",quality=True),[])
            self.assertEqual(check.call_count,2)
            self.assertEqual(writer.call_count,1)
            self.assertEqual(len(selected),2)
            self.assertEqual([s["title"] for s in selected],[s["headline"] for s in check.call_args.args[2]])

    def test_source_misses_do_not_exhaust_writing_budget(self):
        groups=[[dict(x,title=f"Acme laptop recall report {i} {x['name']}",text=ARTICLE*30,url=x["url"]+str(i))
                 for x in PAIR] for i in range(4)]
        with patch.object(news,"collect",return_value=groups),patch.object(news,"load_model"),patch.object(
                news,"ollama"),patch.object(news,"ask",side_effect=[dict(same_event=False)]*3+[dict(same_event=True)]),\
                patch.object(news,"editorial",return_value=storyboard()) as writer:
            _,selected=news.research(dict(pulse.defaults(),model="local",quality=True),[])
            self.assertEqual(writer.call_count,1)
            self.assertEqual(selected,groups[3])

    def test_event_mismatch_does_not_repeat_draft(self):
        with patch.object(news,"ask",side_effect=[writer_output(),dict(same_event=False)]) as ask:
            with self.assertRaises(news.EventMismatch):
                news.editorial("local",PAIR)
            self.assertEqual(ask.call_count,2)

    def test_writer_and_review_protocol(self):
        feeds=list(news.FEEDS)[:2]
        pair=[dict(x,text=x["text"]*8) for x in PAIR]
        import json
        replies=[{"models":[{"name":"qwen2.5:3b"}]},
                 {"message":{"content":json.dumps(writer_output(pair))}},
                 {"message":{"content":json.dumps(dict.fromkeys(news.REVIEW["required"],True))}},{}]
        with patch.object(news,"collect",return_value=[pair]),patch.object(news,"ollama",side_effect=replies) as api:
            draft,references=news.research(dict(feeds=feeds,model="qwen2.5:3b"),[])
            self.assertEqual(len(draft["beats"]),6)
            self.assertEqual(len(references),2)
            self.assertEqual(api.call_args.args[1]["keep_alive"],0)


class PulseGraphics(unittest.TestCase):
    def test_existing_settings_and_detail_switch(self):
        with tempfile.TemporaryDirectory() as tmp:
            state=Path(tmp)
            settings=dict(pulse.defaults(),brand="Saved name")
            del settings["detail"],settings["quality"],settings["zone"],settings["cinematic"],settings["pace"]
            write(state/"pulse-settings.json",settings)
            self.assertEqual(pulse.config(state),dict(settings,detail=True,zone="Europe/Copenhagen",quality=True,cinematic=True,pace=108))
            self.assertFalse(pulse.validate(dict(pulse.config(state),detail=False))["detail"])
            with self.assertRaises(preferences.Invalid):
                pulse.validate(dict(pulse.config(state),detail="false"))

    def test_assemblies(self):
        import pulse_parts as parts
        from PIL import Image,ImageChops
        self.assertEqual(set(parts.DRAW),set(video.ART))
        for art,draw in parts.DRAW.items():
            for n in (0,1):
                for u in (0,.25,.5,.75,1):
                    view=parts.View(None,7*u,u,n,False)
                    draw(view)
                    x,y,r,b=view.image.getbbox()
                    self.assertTrue(x>0 and y>0 and r<900 and b<700,(art,u,n,x,y,r,b))
        beat=dict(art="gpu",start=0,end=7,label="Cooler",line="Fans in motion")
        def shot(age,detail):
            image=Image.new("RGB",(1080,1920))
            parts.draw(image,beat,age,detail)
            return image
        still=shot(1,True)
        self.assertTrue(ImageChops.difference(still,shot(1,False)).getbbox())
        self.assertTrue(ImageChops.difference(still,shot(2,True)).getbbox())
        self.assertFalse(ImageChops.difference(still,shot(1,True)).getbbox())

    def test_direct_and_steps(self):
        import pulse_explain as explain
        import pulse_parts as parts
        beats=[dict(art="chip",label=s,kicker="News",line="What changed?") for s in
               ["Video memory","New cameras","Ethernet","NVMe storage"]]
        parts.direct(beats)
        self.assertEqual([b["art"] for b in beats],["vram","camera","network","ssd"])
        line="Light passes through the lens to a sensor, then becomes a picture file."
        steps=["lens","sensor","picture file"]
        self.assertEqual(explain.ordered_steps(line,steps),steps)
        for invalid in [steps[::-1],["lens","send"],["len","sensor"],["lens","sensor","sensor"],
                        ["sensor"],"lens",None,[1,2]]:
            self.assertFalse(explain.ordered_steps(line,invalid))
        story=storyboard()
        story["beats"][0].update(steps=["portable computer","keyboard"])
        story["beats"][1].update(steps=["unrelated","claim"])
        one,two=news.validate(story,PAIR)["beats"][:2]
        self.assertEqual(one["explanation"]["kind"],"steps")
        self.assertIsNone(two["explanation"])

    def test_concepts_and_transitions(self):
        import pulse_explain as explain
        from PIL import Image
        beat=storyboard()["beats"][0]
        beat.update(start=0,end=7,publishers=["Lab"])
        for label in ["RTX 2060 vs 3080","6 GB vs 10 TB","2 vs 8 Gb","2 to 128 GB","8 vs 16","0 vs 2 cores"]:
            self.assertIsNone(explain.plan(dict(beat,label=label)))
        self.assertIsNone(explain.plan(dict(beat,line="A larger model won't fit on the GPU.")))
        for kind,label,line in [
            ("compare","6 GB → 10 GB","The cards have different amounts of memory."),
            ("compare","12 vs 8 cores","The two processors have different core counts."),
            ("fit","More room","A larger model may fit in GPU memory."),
            ("packets","Photo","The network sends the photo in packets."),
            ("routes","Routes","Routers can send packets down different routes."),
            ("reassemble","Delivery","Packets arrive and are put back in order.")]:
            beat.update(label=label,line=line)
            board=beat["explanation"]=explain.plan(beat)
            self.assertEqual(board["kind"],kind)
            for t in (2.76,3.8,5.2,6.9):
                frame=video.frame([beat],[],t,"Lab",{0:Image.new("RGB",(824,618))},False)
                self.assertEqual(frame.size,(1080,1920))


class DailyQueue(unittest.TestCase):
    def setUp(self):
        import controller
        import os
        self.c=controller
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.s,self.o,self.jobs=[self.root/x for x in ("state","out","jobs")]
        for d in (self.s,self.o,self.jobs):
            d.mkdir()
        write(self.s/"pulse-settings.json",dict(pulse.defaults(),pulseFirst=True))
        self.now=NOW.replace(day=2,hour=23,minute=59)
        self.enterContext(patch.dict(os.environ,PULSE_ONLY="0"))
        self.enterContext(patch.multiple(controller,STATE=self.s,OUT=self.o,EXCHANGE=self.jobs))
        self.enterContext(patch.multiple(pulse,EXCHANGE=self.jobs,today=lambda:self.now))
        self.enterContext(patch.object(pulse.resources,"live",return_value={}))
        self.queue=self.enterContext(patch.object(controller.media,"queue",return_value=[]))
        self.research=self.enterContext(patch.object(news,"research",return_value=(storyboard(),PAIR)))
        def mock(folder,*args):
            self.queue.assert_not_called()
            (folder/"cover.jpg").write_bytes(b"jpg")
            (folder/"pulse.mp4").write_bytes(b"video")
            return 42,[[0,1,"Hello"]]
        self.enterContext(patch.object(video,"render",side_effect=mock))

    def test_media_first_on_upgrade_and_after_missed_edition(self):
        import time
        old=pulse.defaults()
        del old["pulseFirst"]
        write(self.s/"pulse-settings.json",old)
        self.now=NOW
        self.assertFalse(pulse.config(self.s)["pulseFirst"])
        self.assertFalse(pulse.hold_reason(self.s,self.o))
        self.research.side_effect=news.Skip("Missing evidence")
        calls=[]
        self.queue.side_effect=lambda *a: calls.append("media") or []
        seen={"source":time.monotonic()}
        with patch.dict("os.environ",SETTLE_SECONDS="90"):
            self.c.dispatch(seen)
            self.research.assert_not_called()
            seen["source"]-=100
            self.c.dispatch(seen)
            self.research.assert_called_once()
            self.assertFalse(pulse.hold_reason(self.s,self.o))
            self.c.dispatch(seen)
            self.assertEqual(len(calls),3)
            pulse.request(self.s,self.o)
            self.c.dispatch(seen)
            self.assertEqual(len(calls),3)
            self.assertEqual(self.research.call_count,2)

    def test_daily_gate_and_restart(self):
        self.c.dispatch({})
        self.queue.assert_not_called()
        self.research.assert_not_called()
        self.now=NOW.replace(day=3,hour=0)
        self.c.dispatch({})
        self.assertTrue(pulse.status(self.s,self.o)["done"])
        self.assertEqual(self.queue.call_count,1)
        draft=self.o/pulse.key_for("2026-01-03")
        draft.rename(self.root/"archived")
        self.c.dispatch({})
        self.assertEqual(self.queue.call_count,2)
        self.research.assert_called_once()
        self.now=NOW.replace(day=3,hour=23)
        self.c.dispatch({})
        self.assertEqual(self.queue.call_count,2)
        self.assertTrue(pulse.hold_reason(self.s,self.o))
        self.queue.reset_mock()
        self.now=NOW.replace(day=4,hour=17)
        self.c.dispatch({})
        self.assertEqual(self.research.call_count,2)
        self.queue.assert_called_once()

    def test_retry_backoff_until_success(self):
        from datetime import timedelta
        self.now=NOW
        self.research.side_effect=news.Skip("Reports differ")
        for i,delay in enumerate((5,15,30,60,60)):
            self.assertTrue(pulse.tick(self.s,self.o))
            info=pulse.status(self.s,self.o)
            self.assertEqual(info["nextSearch"],self.now.timestamp()+delay*60)
            self.assertEqual(self.research.call_args.args[0]["retry"],i)
            self.now+=timedelta(minutes=delay,seconds=-1)
            self.assertFalse(pulse.tick(self.s,self.o))
            self.now+=timedelta(seconds=1)
        pause=self.jobs/"processing.pause"
        pause.touch()
        self.assertFalse(pulse.tick(self.s,self.o))
        pause.unlink()
        self.research.side_effect=None
        self.assertTrue(pulse.tick(self.s,self.o))
        self.now+=timedelta(hours=1)
        self.assertFalse(pulse.tick(self.s,self.o))
        self.assertTrue(pulse.status(self.s,self.o)["done"])
        self.assertIsNone(pulse.status(self.s,self.o)["nextSearch"])

    def test_upgrade_retries_existing_skip_and_respects_custom_feeds(self):
        self.now=NOW
        old=pulse.defaults()
        del old["briefs"],old["autoRetry"]
        old["feeds"]=list(news.ORIGINAL_FEEDS)
        write(self.s/"pulse-settings.json",old)
        self.assertIn("SecurityWeek",pulse.config(self.s)["feeds"])
        old["feeds"]=["Google","TechCrunch"]
        write(self.s/"pulse-settings.json",old)
        self.assertEqual(pulse.config(self.s)["feeds"],old["feeds"])
        write(self.s/"pulse-status.json",dict(date=pulse.local_time(old).date().isoformat(),stage="Skipped"))
        write(self.s/"pulse-settings.json",dict(old,autoRetry=False))
        self.assertFalse(pulse.tick(self.s,self.o))
        write(self.s/"pulse-settings.json",old)
        self.assertTrue(pulse.tick(self.s,self.o))
        self.assertEqual(self.research.call_count,1)

    def test_pause_skip_failure_and_manual_recovery(self):
        self.now=NOW
        pause=self.jobs/"processing.pause"
        pause.touch()
        self.c.dispatch({})
        self.research.assert_not_called()
        pause.unlink()
        for error,stage in [(news.Skip("No matches"),"Skipped"),(RuntimeError(),"Failed"),
                            (pulse.BudgetExpired(),"Failed")]:
            self.research.side_effect=error
            self.c.dispatch({})
            self.c.dispatch({})
            self.queue.assert_not_called()
            self.assertEqual(pulse.status(self.s,self.o)["last"]["stage"],stage)
            pulse.request(self.s,self.o)
        self.research.side_effect=None
        self.c.dispatch({})
        self.assertEqual(self.research.call_count,4)
        self.queue.assert_called_once()

    def test_extra_drafts_on_request_after_the_daily_edition(self):
        self.now=NOW.replace(day=3,hour=2)
        with self.assertRaises(pulse.preferences.Invalid):
            pulse.request(self.s,self.o,extra=True)
        self.c.dispatch({})
        daily=pulse.key_for("2026-01-03")
        self.assertTrue((self.o/daily/"episode.json").is_file())
        info=pulse.status(self.s,self.o)
        self.assertTrue(info["done"])
        self.assertEqual(info["extras"],0)
        with self.assertRaises(pulse.preferences.Invalid):
            pulse.request(self.s,self.o)
        # Without a request, a finished day stays finished.
        self.c.dispatch({})
        self.assertEqual(self.research.call_count,1)
        pulse.request(self.s,self.o,extra=True)
        with self.assertRaises(pulse.preferences.Invalid):
            pulse.request(self.s,self.o,extra=True)
        # The render mock checks that media waits for Pulse within one dispatch.
        self.queue.reset_mock()
        with patch.object(pulse.autopilot,"configuration",return_value=dict(includePulse=True,session="s1")):
            self.c.dispatch({})
        self.assertEqual(self.research.call_count,2)
        first=pulse.key_for("2026-01-03",1)
        self.assertNotEqual(first,daily)
        self.assertTrue((self.o/first/"episode.json").is_file())
        self.assertIsNone(read(self.o/first/"episode.json").get("session"))
        last=pulse.status(self.s,self.o)["last"]
        self.assertEqual((last["stage"],last["key"],last["extra"]),("Ready",first,1))
        # The daily draft is untouched and still counts as today's edition.
        self.assertTrue((self.o/daily/"episode.json").is_file())
        # A skipped extra does not schedule its own retries or replace the daily draft.
        self.research.side_effect=news.Skip("No new story")
        pulse.request(self.s,self.o,extra=True)
        self.c.dispatch({})
        last=pulse.status(self.s,self.o)["last"]
        self.assertEqual((last["stage"],last["extra"],last["searchMiss"]),("Skipped",2,False))
        self.assertIsNone(pulse.status(self.s,self.o)["nextSearch"])
        self.c.dispatch({})
        self.assertEqual(self.research.call_count,3)
        self.assertTrue(pulse.status(self.s,self.o)["done"])
        self.research.side_effect=None
        for n in range(3,pulse.EXTRA_LIMIT+1):
            pulse.request(self.s,self.o,extra=True)
            self.queue.reset_mock()
            self.c.dispatch({})
            self.assertEqual(pulse.status(self.s,self.o)["last"]["stage"],"Ready")
        self.assertEqual(pulse.status(self.s,self.o)["extras"],pulse.EXTRA_LIMIT)
        with self.assertRaises(pulse.preferences.Invalid):
            pulse.request(self.s,self.o,extra=True)
        # The count resets on the next local day.
        self.now=NOW.replace(day=4,hour=2)
        self.assertEqual(pulse.status(self.s,self.o)["extras"],0)

    def test_restart_during_an_extra_draft(self):
        self.now=NOW.replace(day=3,hour=2)
        self.c.dispatch({})
        status=read(self.s/"pulse-status.json")
        write(self.s/"pulse-status.json",dict(status,stage="Running",extra=1,key=pulse.key_for("2026-01-03",1)))
        self.c.dispatch({})
        last=pulse.status(self.s,self.o)["last"]
        self.assertEqual(last["stage"],"Failed")
        self.assertTrue(pulse.status(self.s,self.o)["done"])
        self.assertEqual(self.research.call_count,1)

    def test_manual_release_expires_without_marking_pulse_complete(self):
        self.now=NOW
        self.research.side_effect=news.Skip("Missing evidence")
        self.c.dispatch({})
        self.queue.assert_not_called()
        pulse.release_media(self.s,self.o,"all")
        self.c.dispatch({})
        self.queue.assert_called_once()
        info=pulse.status(self.s,self.o)
        self.assertFalse(info["hold"])
        self.assertFalse(info["done"])
        self.assertEqual(info["last"]["stage"],"Skipped")
        self.assertTrue(info["config"]["enabled"])
        pulse.request(self.s,self.o)
        self.c.dispatch({})
        self.assertEqual(self.research.call_args.args[0]["retry"],1)
        self.now=NOW.replace(hour=23)
        self.assertTrue(pulse.hold_reason(self.s,self.o))
        self.assertFalse(pulse.status(self.s,self.o)["release"])
        self.now=NOW.replace(day=2,hour=1)
        self.c.dispatch({})
        self.assertEqual(self.research.call_args.args[0]["retry"],0)

    def test_time_zones(self):
        with self.assertRaises(preferences.Invalid):
            pulse.validate(dict(pulse.defaults(),zone="../UTC"))
        cfg=dict(pulse.defaults(),zone="America/New_York",pulseFirst=True)
        write(self.s/"pulse-settings.json",cfg)
        # 01:00 occurs twice on November 1, 2026.
        for hour in (5,6):
            self.now=NOW.replace(month=11,day=1,hour=hour)
            self.c.dispatch({})
        self.research.assert_called_once()
        self.assertEqual(self.queue.call_count,2)
        self.assertEqual(pulse.status(self.s,self.o)["last"]["date"],"2026-11-01")

    def test_copenhagen_summer_and_winter(self):
        self.assertEqual(pulse.defaults()["zone"],"Europe/Copenhagen")
        for month,utc_hour in [(1,0),(7,23)]:
            self.now=NOW.replace(month=month,day=10,hour=utc_hour)
            self.assertEqual(pulse.local_time(pulse.defaults()).hour,1)
            self.queue.reset_mock()
            self.c.dispatch({})
            self.c.dispatch({})
            self.assertEqual(self.queue.call_count,2)
        self.assertEqual(self.research.call_count,2)
        self.assertEqual(pulse.status(self.s,self.o)["last"]["date"],"2026-07-11")

    def test_budget_interrupts_a_slow_operation(self):
        import time
        with self.assertRaises(pulse.BudgetExpired),pulse.production_window(.01):
            time.sleep(.5)

    def test_resume_at_clip_boundary(self):
        c=self.c
        key="a"*20
        job=self.jobs/key
        job.mkdir()
        source=self.root/"Example.mp4"
        write(self.s/(key+".json"),dict(duration=100,kind="tv",englishAudio=0,audioSelection="metadata"))
        write(job/"request.json",{})
        write(job/"plan.json",[dict(start=i,end=i+35,title=str(i),description="A scene",
              words=[[i,i+1,"Example"]]) for i in [0,45]])
        calls=[]
        def draw(source,path,clip,series,index):
            calls.append(index)
            path.write_bytes(b"video")
        with patch.object(c,"render",side_effect=draw),patch.object(c,"identity",return_value=key),patch.object(
                c,"thumbnail"),patch.dict(c.worker.SETTINGS,clear=True):
            write(job/"runtime.json",dict(seconds=127,since=1))
            checks=iter([True,True,False])
            c.process(source,key,admitted=lambda:next(checks))
            self.assertFalse((job/"done.json").exists())
            self.assertEqual(calls,[1])
            c.process(source,key,admitted=lambda:True)
        self.assertEqual(calls,[1,2])
        manifest=read(self.o/key/"episode.json")
        a,b=manifest["clips"]
        self.assertGreaterEqual(a["elapsed_s"],127)
        self.assertLessEqual(a["elapsed_s"],b["elapsed_s"])
        self.assertLessEqual(b["elapsed_s"],manifest["elapsed_s"])
        self.assertLess(manifest["elapsed_s"],150)


class QualityMode(unittest.TestCase):
    def test_more_sources_and_review(self):
        batch=[dict(PAIR[0],name=n,url=u+"acme",title="Acme launches AI student laptop") for n,u in news.FEEDS.items()]
        ranked=news.candidates(batch,[],NOW.timestamp(),True)
        self.assertEqual(len(ranked[0]),7)
        self.assertIn(ranked[0][0]["name"],news.PRIMARY)
        draft=storyboard()
        draft["beats"][0]["source"]=7
        news.validate(draft,ranked[0])
        alternate=storyboard()
        with patch.object(news,"write_story",side_effect=[draft,news.Skip(),alternate]),patch.object(
                news,"ask",return_value={"choice":2}):
            self.assertIs(news.editorial("local",ranked[0]),alternate)

    def test_take_selection(self):
        import pulse_voice as voice
        def take(t,score):
            return dict(duration=t,score=score,speed=1)
        rows=[[take(12,5),take(7,4)] for _ in range(6)]
        self.assertLessEqual(sum(t["duration"] for t in voice.select(rows)),57.86)
        with self.assertRaises(ValueError):
            voice.select([[take(11,5)]]*6)
        self.assertGreater(voice.similarity("Tests run well.","Tests run well"),voice.similarity(
            "Tests run well.","Tests run run run."))
        with patch.object(voice,"reviewer"),patch.object(voice,"assess",side_effect=lambda *a:take(7,4)),patch.object(
                voice,"select",side_effect=voice.select) as picker:
            chunks=voice.direct(storyboard()["beats"],lambda line,speed:speed,str,24000,2)
            self.assertEqual(len(chunks),6)
            self.assertEqual([len(x) for x in picker.call_args.args[0]],[5]*6)


class Cinematic(unittest.TestCase):
    def test_pace_range_and_new_defaults(self):
        self.assertEqual(pulse.defaults()["pace"],108)
        self.assertTrue(pulse.defaults()["cinematic"])
        for bad in (89,121,"108",False,1.08):
            with self.assertRaises(preferences.Invalid):
                pulse.validate(dict(pulse.defaults(),pace=bad))

    def test_timing_and_pitch(self):
        import numpy as np
        tone=np.sin(2*np.pi*440*np.arange(6*video.RATE)/video.RATE).astype("float32")
        beats=storyboard()["beats"]
        chunks=video.adjust_pace([tone]*6,beats,108)
        seconds=len(chunks[0])/video.RATE
        self.assertAlmostEqual(6/seconds,1.08,places=2)
        self.assertAlmostEqual(np.argmax(abs(np.fft.rfft(chunks[0])))/seconds,440,delta=2)
        audio,words=video.score(chunks,beats,False)
        self.assertLess(words[-1][1],len(audio)/(2*video.RATE))
        near_min=[tone[:int(4.7*video.RATE)]]*6
        slowed=video.adjust_pace(near_min,beats,120)
        self.assertGreaterEqual(sum(map(len,slowed))/video.RATE+2.04,30)

    def test_short_reading_can_be_retimed_before_rejection(self):
        import pulse_voice as voice
        import numpy as np
        rows=[[dict(duration=4.4,score=4,speed=1)]]*6
        with self.assertRaises(ValueError):
            voice.select(rows)
        self.assertEqual(len(voice.select(rows,allow_adjust=True)),6)
        chunk=np.sin(np.arange(int(4.4*video.RATE))*.12).astype("float32")
        clips=video.adjust_pace([chunk]*6,storyboard()["beats"],108)
        self.assertGreaterEqual(sum(map(len,clips))/video.RATE+2.04,30)
        with self.assertRaises(ValueError):
            voice.select([[dict(duration=2,score=4,speed=1)]]*6,allow_adjust=True)

    def test_shot_choices(self):
        import pulse_motion as motion
        lines=["A graphics card","See its cooling fans","Look at video memory",
               "Think of warehouse shelves","Data traffic in lanes","Now the graphics card"]
        beats=[dict(line=line,art="gpu") for line in lines]
        motion.plan(beats)
        self.assertEqual([b["shot"] for b in beats],
                         ["gpu","cooling","vram","warehouse","traffic","rebuild"])
        self.assertEqual(motion.shot(dict(art="chip",line="The cores handle parallel tasks.")),"workers")

    def test_illustrated_fallback(self):
        import pulse_gl
        with pulse_gl.renderer(False,True) as stage:
            self.assertIsNone(stage)
        with patch.dict("sys.modules",moderngl=None),pulse_gl.renderer(True,True) as stage:
            self.assertIsNone(stage)

    def test_prefer_hardware_egl_device(self):
        import pulse_gl
        from unittest.mock import MagicMock
        def context(name):
            ctx=MagicMock()
            ctx.info={"GL_RENDERER":name}
            return ctx
        devices=[context("llvmpipe (LLVM 20.1.2, 256 bits)"),context("NVIDIA GeForce RTX 2060/PCIe/SSE2")]
        def create(backend,device_index=None):
            if device_index is None or device_index>=len(devices):
                raise RuntimeError("no device")
            return devices[device_index]
        fake=MagicMock(create_standalone_context=MagicMock(side_effect=create))
        with patch.dict("sys.modules",moderngl=fake),patch.dict("os.environ",{"PULSE_GL_DEVICE":""}):
            self.assertIs(pulse_gl.open_context(),devices[1])
            devices[0].release.assert_called_once()
            devices.pop()
            with patch.object(pulse_gl.Path,"exists",return_value=True),patch.object(pulse_gl.log,"event") as event:
                self.assertIs(pulse_gl.open_context(),devices[0])
            self.assertIn("graphics",event.call_args.kwargs["fix"])
        with patch.dict("sys.modules",moderngl=fake),patch.dict("os.environ",{"PULSE_GL_DEVICE":"0"}):
            self.assertIs(pulse_gl.open_context(),devices[0])

    def test_material_finishes(self):
        import pulse_gl
        from pulse_materials import GOLD,PCB
        self.assertEqual(pulse_gl.finish(GOLD)[0],.85)
        self.assertEqual(pulse_gl.finish(PCB)[0],0)
        self.assertEqual(pulse_gl.finish((.3,.3,.3,0)),pulse_gl.DEFAULT_FINISH)
        self.assertEqual(pulse_gl.finish((.3,.3,.3,0,1,.2)),(1,.2))

    @unittest.skipUnless(__import__("os").getenv("SMOKE"),"set SMOKE=1 to run EGL")
    def test_gpu_exposure_matches_single_sample(self):
        import pulse_gl
        import pulse_motion as motion
        import pulse_scenes as scenes
        from PIL import ImageChops
        with pulse_gl.renderer(True,False) as stage:
            single=motion.capture(stage,"chip",1,.5)
            # Identical samples must average back to the single exposure.
            blended=scenes.shutter(stage,3,30,lambda dt:motion.capture(stage,"chip",1,.5))
            self.assertEqual(blended.size,(1080,824))
            delta=ImageChops.difference(single,blended).convert("L")
            self.assertLess(sum(delta.histogram()[12:]),1080*824*.01)
            moving=scenes.shutter(stage,3,30,lambda dt:motion.capture(stage,"cooling",2+dt*20,.5))
            self.assertTrue(moving.getchannel("A").getbbox())
            self.assertIsNone(scenes.shutter(stage,3,30,lambda dt:None))

    @unittest.skipUnless(__import__("os").getenv("SMOKE"),"set SMOKE=1 to run EGL")
    def test_animated_kit(self):
        import pulse_motion as motion
        import pulse_gl
        from PIL import ImageChops
        for detail in (True,False):
            with pulse_gl.renderer(True,detail) as stage:
                self.assertIsNotNone(stage)
                for kind in set(video.ART)|set(motion.SCENES)|{"rebuild","cooling"}:
                    start=motion.capture(stage,kind,.36,.06)
                    mid=motion.capture(stage,kind,3,.50)
                    self.assertTrue(start.getbbox(),kind)
                    self.assertTrue(mid.getbbox(),kind)
                    self.assertTrue(ImageChops.difference(start.convert("RGB"),mid.convert("RGB")).getbbox(),kind)


class TechnicalReporting(unittest.TestCase):
    def test_exclude_unrelated_headlines_and_navigation(self):
        headlines=["Scientists use AI to study proteins","Google lets schools use AI to search"]
        items=[dict(x,title=title) for x,title in zip(PAIR,headlines)]
        self.assertFalse(news.candidates(items,[],NOW.timestamp(),quality=True))
        html=f"<p>Menu and newsletter</p><article><p>{ARTICLE}</p></article><p>More news</p>"
        self.assertEqual(news.plain(html,True),ARTICLE)
        self.assertEqual(news.plain(f"<p>Latest</p><p>Topics</p><p>{ARTICLE}</p>",True),ARTICLE)

    def test_select_technical_evidence(self):
        story="A lab measured latency and memory bandwidth. The design requires new processors."
        article="A product arrived today. "*27+story
        excerpt=news.passage(article,125)
        self.assertIn("measured latency",excerpt)
        self.assertIn(excerpt,article)
        basic=[dict(x,title="Lumen launches AI assistant for students") for x in PAIR]
        detailed=[dict(x,title="Kite AI chip improves memory bandwidth",text=article,url=x["url"]+"2") for x in PAIR]
        ranked=news.candidates(basic+detailed,[],NOW.timestamp(),quality=True)
        self.assertEqual(ranked[0][0]["title"],detailed[0]["title"])

    def test_independent_publisher_groups(self):
        google=[dict(x,name=name) for x,name in zip(PAIR,["Google","Google Research"])]
        self.assertFalse(news.candidates(google,[],NOW.timestamp(),quality=True))
        with self.assertRaises(preferences.Invalid):
            pulse.validate(dict(pulse.defaults(),feeds=["NVIDIA","NVIDIA Developer"]))
        unrelated=[dict(x,title=title) for x,title in zip(PAIR,["Google AI model ships","Google AI model lawsuit"])]
        self.assertFalse(news.candidates(unrelated,[],NOW.timestamp(),quality=True))

    def test_editor_rejects_generic_pitches(self):
        shallow=dict.fromkeys(news.REVIEW["required"],True)
        pair=[dict(x,title="Acme changes the memory architecture") for x in PAIR]
        with patch.object(news,"ask",side_effect=[writer_output(),shallow]) as writer,self.assertRaises(news.Skip):
            news.write_story("local",pair,"Lead with the result.")
        self.assertIn("explains_mechanism",writer.call_args.args[-1]["required"])

    def test_math_examples(self):
        import pulse_motion as motion
        self.assertEqual(motion.shot(dict(art="gpu",line="Double the token count in full attention.")),"pairs")
        self.assertEqual(motion.shot(dict(art="gpu",line="FlashAttention uses tiles.")),"tiles")
        self.assertEqual(motion.shot(dict(art="gpu",line="The wall is made of tiles.")),"gpu")


    def test_attention_needs_story_context(self):
        import pulse_motion as motion
        step=dict(art="chip",line="The chip updates a running result for each tile.")
        self.assertEqual(motion.shot(step),"chip")
        beats=[dict(art="gpu",line="FlashAttention moves less data."),step]
        motion.plan(beats)
        self.assertEqual(step["shot"],"accumulate")
        self.assertEqual(motion.shot(dict(art="chip",line="The processor uses on-chip tiles.")),"chip")


class Pronunciation(unittest.TestCase):
    def test_ai_keeps_its_vowels(self):
        from kokoro_onnx.tokenizer import Tokenizer
        tokenizer=Tokenizer()
        for text in ["an AI model","an A.I. model","OpenAI announced","an AI-powered tool"]:
            sound=video.pronunciation(tokenizer,video.spoken(text))
            self.assertIn("ˈeɪ ˈaɪ",sound)
            self.assertNotIn("ɐ aɪ",sound)
        self.assertIn("ˈeɪ",video.pronunciation(tokenizer,video.spoken("an API")))
        self.assertEqual(video.spoken("RTX 3080 with 10GB"),"RTX 30 80 with 10 gigabytes")

    def test_individual_technical_terms(self):
        import pulse_voice as voice
        self.assertEqual(voice.terms("AI on a GPU"),voice.terms("A.I. on a G.P.U."))
        self.assertNotEqual(voice.terms("an AI model"),voice.terms("an eye model"))
        self.assertEqual(voice.terms("Two APIs and AI"),{"api":1,"ai":1})
        self.assertEqual(voice.terms(video.spoken("VRAM")),voice.terms("VRAM"))

    def test_critical_word_wins_and_speed_can_revert(self):
        import pulse_voice as voice
        beats=[dict(line="An AI model")]+[dict(line="Other scenes") for _ in range(5)]
        good=dict(score=4,missing=[],match=1.,duration=6)
        miss=dict(good,score=5,missing=["ai"])
        with patch.object(voice,"reviewer"),patch.object(voice,"assess",
                side_effect=[miss.copy() for _ in range(4)]+[good.copy() for _ in range(26)]+[miss.copy()]):
            final=voice.direct(beats,lambda text,speed:[speed]*600,str,100,2,
                               adjust=lambda chunks:[c[:550] for c in chunks])
        self.assertEqual(beats[0]["reading"]["take"],5)
        self.assertEqual(len(final[0]),600)
        self.assertEqual(len(final[1]),550)


class SpokenStyle(unittest.TestCase):
    def setUp(self):
        self.draft=news.validate(storyboard(),PAIR)
        self.lines=[
            "Acme has unveiled a computer designed for students who travel between classrooms throughout the school day.",
            "How do you carry it from one lesson to the next? The design is built around portability.",
            "Take the keyboard, for example. It detaches from the rest of the machine when you leave class.",
            "Once you arrive, you can put the two pieces back together and start typing again.",
            "As for the software, those programs run locally on the device you brought with you.",
            "For students moving between rooms, that means taking their computer along and choosing when to attach the keys."
        ]

    def test_voice_defaults_and_saved_choice(self):
        self.assertEqual(pulse.defaults()["voice"],"am_michael")
        for voice in ["am_michael","am_puck","am_onyx","am_fenrir","af_heart","af_bella"]:
            with tempfile.TemporaryDirectory() as tmp:
                state=Path(tmp)
                write(state/"pulse-settings.json",dict(pulse.defaults(),voice=voice))
                self.assertEqual(pulse.config(state)["voice"],voice)

    def test_repetition_hints(self):
        hints=news.repetitions(["This means fewer delays. This means lower power.",
                                "It moves data and moves heat. That moves the limit.",
                                "We can see how it works. Now see how it works."])
        self.assertEqual(hints["this means"],2)
        self.assertEqual(hints["moves"],3)
        self.assertEqual(hints["see how it works"],2)
        self.assertFalse(news.repetitions(["A GPU does arithmetic.","One GPU fits.","That GPU runs locally."]))
        with patch.object(news,"ask") as writer:
            varied=dict(beats=[dict(line="A single sentence.")])
            self.assertIs(news.polish("local",PAIR,varied),varied)
            writer.assert_not_called()

    def test_copy_edit_is_audited(self):
        def answer(model,prompt,payload,schema):
            if "lines" in schema["required"]:
                return dict(lines=self.lines)
            self.assertIn("meaning_preserved",schema["required"])
            self.assertIn("more_natural",schema["required"])
            self.assertEqual(payload["original_lines"],[b["line"] for b in self.draft["beats"]])
            return dict.fromkeys(schema["required"],True)
        with patch.object(news,"ask",side_effect=answer) as writer:
            result=news.polish("local",PAIR,self.draft)
            self.assertEqual(writer.call_count,2)
        self.assertEqual([b["line"] for b in result["beats"]],self.lines)
        for old,new in zip(self.draft["beats"],result["beats"]):
            self.assertNotEqual(old["line"],new["line"])
            self.assertEqual((old["quote"],old["source"]),(new["quote"],new["source"]))

    def test_failed_edit_preserves_original(self):
        import copy
        original=copy.deepcopy(self.draft)
        for replies in [[dict(lines=self.lines),dict(meaning_preserved=False)],
                        [dict(lines=self.lines[:-1])],[TimeoutError()],
                        [dict(lines=[self.lines[0]+" GPU"]+self.lines[1:])],
                        [dict(lines=[self.lines[0]+" 45 watts"]+self.lines[1:])]]:
            with patch.object(news,"ask",side_effect=replies):
                self.assertIs(news.polish("local",PAIR,self.draft),self.draft)
                self.assertEqual(self.draft,original)
