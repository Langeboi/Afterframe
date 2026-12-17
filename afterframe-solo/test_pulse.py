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
        for i,art in enumerate(video.ART)])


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
        with patch.object(news,"ask",side_effect=[storyboard(),{"same_event":False}]),self.assertRaises(news.Skip):
            news.write_story("local",PAIR)

    def test_manual_schedule_and_storage(self):
        s,o=self.state,self.out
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
        self.assertFalse(pulse.tick(s,o,NOW.replace(hour=13)))
        with patch.object(news,"research",side_effect=news.Skip("No matches")):
            self.assertTrue(pulse.tick(s,o))
            self.assertFalse(pulse.tick(s,o))
            pulse.request(s,o)
            self.assertTrue(pulse.tick(s,o))
        self.assertEqual(pulse.status(s,o)["last"]["stage"],"Skipped")
        self.assertFalse(list(o.iterdir()))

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
    def test_writer_and_review_protocol(self):
        feeds=list(news.FEEDS)[:2]
        pair=[dict(x,text=x["text"]*8) for x in PAIR]
        import json
        replies=[{"models":[{"name":"qwen2.5:3b"}]},
                 {"message":{"content":json.dumps(storyboard())}},
                 {"message":{"content":json.dumps(dict.fromkeys(news.REVIEW["required"],True))}},{}]
        with patch.object(news,"collect",return_value=[pair]),patch.object(news,"ollama",side_effect=replies) as api:
            draft,references=news.research(dict(feeds=feeds,model="qwen2.5:3b"),[])
            self.assertEqual(len(draft["beats"]),6)
            self.assertEqual(len(references),2)
            self.assertEqual(api.call_args.args[1]["keep_alive"],0)
