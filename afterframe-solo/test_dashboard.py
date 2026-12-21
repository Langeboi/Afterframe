"""HTTP tests use a temporary NAS and never connect to the real services."""
from contextlib import ExitStack
import json
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch
from tempfile import TemporaryDirectory
import time

from common import write
import telemetry as t
try:
    from starlette.testclient import TestClient
    import dashboard as d
except (ImportError,RuntimeError):
    TestClient = None


@skipUnless(TestClient, "Install Starlette and httpx for dashboard tests")
class Dashboard(TestCase):
    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        root=Path(stack.enter_context(TemporaryDirectory()))
        for name in ("STATE","EXCHANGE","INBOX","OUT"):
            path=root/name
            path.mkdir()
            stack.enter_context(patch.object(d,name,path))
        stack.enter_context(patch.object(d,"PASSWORD",root/"password"))
        stack.enter_context(patch.object(d,"PAUSES",{
            "processing":d.EXCHANGE/"processing.pause"}))
        self.client=TestClient(d.app)
        self.addCleanup(self.client.close)
        self.password="only-for-testing-123456"
        d.PASSWORD.write_text(self.password)
        stack.enter_context(patch.object(d.youtube,"DIRECTORY",root/"credentials"))
        d.youtube.DIRECTORY.mkdir()
        self.client.auth=("admin",self.password)
        self.client.headers["X-Afterframe"]="console"
        self.key="a"*20

    @patch.dict("os.environ",SETTLE_SECONDS="0",LIBRARY_SCAN_SECONDS="0")
    def test_overview_queue_and_metrics(self):
        self.assertEqual(self.client.get("/overview.js").status_code,200)
        for name in ("coast","city","lake","skyline","chip"):
            self.assertEqual(self.client.get(f"/cover-{name}.webp").headers["content-type"],"image/webp")
        for n in (3,1,6,2,4,5):
            (d.INBOX/f"Harbor.S01E{n:02}.mkv").touch()
        keys=[key for _,key,_ in d.media.queue(d.INBOX,d.STATE,{},d.EXCHANGE)]
        self.assertEqual(len(keys),6)
        self.assertEqual(self.state()["upcoming"],keys[:3])
        now=time.time()
        write(d.STATE/"controller.pulse",dict(ts=now,since=now,stage="Rendering",job=keys[0],
              cpu=42,loadHistory=[[42,86]]))
        write(d.STATE/"queue-skips.json",dict(videos=[keys[1]],series=[]))
        write(d.STATE/f"{keys[2]}.error.json",dict(detail="Test failure"))
        write(d.STATE/"queue-first.json",dict(keys=[keys[5]]))
        state=self.state()
        self.assertEqual(state["upcoming"],[keys[5],keys[3],keys[4]])
        self.assertEqual(state["nodes"]["controller"]["loadHistory"],[[42,86]])
        with patch.dict("os.environ",SETTLE_SECONDS="90"):
            self.assertEqual(self.state()["upcoming"],[])

    def test_voice_samples(self):
        for voice in d.pulse.video.VOICES:
            response=self.client.get(f"/{voice}.mp3")
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.headers["content-type"],"audio/mpeg")
            self.assertGreater(len(response.content),10000)
        self.assertEqual(self.client.get("/other.mp3").status_code,404)
        self.client.auth=None
        self.assertEqual(self.client.get("/am_michael.mp3").status_code,401)

    def test_auth(self):
        d.PASSWORD.unlink()
        self.assertEqual(self.client.get("/").status_code,503)
        d.PASSWORD.write_text(self.password)
        self.client.auth=None
        for path in ("/","/api/logs","/api/state","/diagnostics",f"/video/{self.key}/1"):
            self.assertEqual(self.client.get(path).status_code,401)
        self.assertEqual(self.client.post("/api/publishing/resume").status_code,401)

    def test_password_change(self):
        path="/api/settings/password"
        new="A new påssword with spaces!"
        data=dict(new=new,confirm=new,current=self.password)
        for override in (dict(current="wrong"),dict(current=None,reset=True),dict(confirm="oops"),
                         dict(new="short",confirm="short"),dict(new=self.password,confirm=self.password)):
            self.assertEqual(self.client.post(path,json={**data,**override}).status_code,400)
        self.assertEqual(self.client.post(path,json=data,headers={"Sec-Fetch-Site":"cross-site"}).status_code,403)
        self.assertEqual(d.PASSWORD.read_text(),self.password)
        with patch.object(d.auth.os,"replace",side_effect=PermissionError()):
            self.assertEqual(self.client.post(path,json=data).status_code,503)
        self.assertEqual(d.PASSWORD.read_text(),self.password)
        self.assertEqual(self.client.post(path,json=data).json(),{"changed":True})
        stored=d.PASSWORD.read_text().strip()
        self.assertNotIn(new,stored)
        self.assertEqual(d.PASSWORD.stat().st_mode & 0o777,0o600)
        self.assertEqual(self.client.get("/api/state").status_code,401)
        self.client.auth=("admin",stored)
        self.assertEqual(self.client.get("/").status_code,401)
        self.client.auth=("admin",new)
        for url in ("/api/state","/api/logs","/diagnostics"):
            response=self.client.get(url)
            self.assertEqual(response.status_code,200)
            for value in (stored,new,self.password):
                self.assertNotIn(value.encode(),response.content)
        # A later change works from a hash, and a terminal reset invalidates the cache.
        data=dict(current=new,new=self.password,confirm=self.password)
        self.assertEqual(self.client.post(path,json=data).status_code,200)
        self.client.auth=("admin",self.password)
        self.assertEqual(self.client.get("/").status_code,200)
        with patch.object(d.auth,"PASSWORD",d.PASSWORD), patch("sys.stdin.isatty",return_value=True), \
                patch("getpass.getpass",side_effect=[new,new]), patch("builtins.print"):
            d.auth.main()
        self.assertNotEqual(d.PASSWORD.read_text().strip(),stored)
        self.assertEqual(self.client.get("/").status_code,401)
        self.client.auth=("admin",new)
        self.assertEqual(self.client.get("/").status_code,200)

    def test_pause(self):
        for name,path in d.PAUSES.items():
            url=f"/api/{name}/pause"
            self.assertEqual(self.client.post(url,headers={"Sec-Fetch-Site":"cross-site"}).status_code,403)
            self.assertEqual(self.client.post(url).status_code,204)
            self.assertTrue(path.exists())
            self.assertTrue(self.client.get("/api/state").json()["paused"][name])
            self.assertEqual(self.client.post(f"/api/{name}/resume").status_code,204)
            self.assertFalse(path.exists())

    def test_retry(self):
        source=d.INBOX/"show.s01e02.mkv"
        source.touch()
        key=d.identity(source)
        job=d.EXCHANGE/key
        job.mkdir()
        write(job/"analysis-error.json","failure")
        write(job/"words.json",["transcript"])
        write(d.STATE/"controller.pulse",{"ts":time.time()-80})
        state=self.client.get("/api/state").json()
        self.assertEqual(state["jobs"][0]["stage"],"Failed")
        self.assertFalse(state["nodes"]["controller"]["online"])
        self.assertEqual(self.client.post("/api/retry/"+key).status_code,204)
        self.assertTrue((job/"words.json").exists())
        self.assertFalse((job/"analysis-error.json").exists())
        self.assertEqual(self.client.post("/api/retry/"+key).status_code,409)

    def test_log_export(self):
        row={"message":"Episode failed","ts":1,"job":self.key,"level":"error","detail":"secret /folder",
             "description":"example dialogue","token":"private"}
        (d.STATE/"dashboard.jsonl").write_text(json.dumps(row)+"\n{partial")
        (d.STATE/"controller.jsonl.1").write_text(json.dumps(dict(row,ts=2)))
        self.assertEqual([x["role"] for x in self.client.get("/api/logs").json()],["controller","dashboard"])
        export=self.client.get("/diagnostics")
        self.assertIn(self.key,export.text)
        for word in ("secret","dialogue","private"):
            self.assertNotIn(word,export.text)
        self.assertNotIn("sensitive",str(t.describe(ValueError("sensitive"))))

    def test_video_range(self):
        folder=d.OUT/self.key
        folder.mkdir()
        write(folder/"episode.json",{"clips":[{"file":"sample.mp4"},{"file":"../outside.mp4"}]})
        (folder/"sample.mp4").write_bytes(b"0123456789")
        (d.OUT/"outside.mp4").touch()
        url=f"/video/{self.key}/"
        part=self.client.get(url+"1",headers={"Range":"bytes=2-5"})
        self.assertEqual(part.status_code,206)
        self.assertEqual(part.content,b"2345")
        self.assertEqual(self.client.get(url+"2").status_code,404)

    def test_preview(self):
        folder=d.STATE/"thumbnails"
        folder.mkdir()
        (folder/f"{self.key}-1.jpg").write_bytes(b"jpeg")
        (folder/f"{self.key}-2.jpg").symlink_to(d.PASSWORD)
        url=f"/preview/{self.key}/"
        self.assertEqual(self.client.get(url+"1").content,b"jpeg")
        self.assertEqual(self.client.get(url+"2").status_code,404)
        self.client.auth=None
        self.assertEqual(self.client.get(url+"1").status_code,401)


    def finished(self):
        folder=d.OUT/self.key
        folder.mkdir()
        (folder/"test.mp4").write_bytes(b"mp4 content")
        write(folder/"episode.json",dict(source="Test.mkv",clips=[dict(file="test.mp4",
              title="One clip",description="Testing",start=1,end=41)]))
        self.base=f"/api/clip/{self.key}/1/"
        self.post=self.client.post
        return self.state()["jobs"][0]["clips"][0]

    def state(self):
        return self.client.get("/api/state").json()

    def draft(self):
        clip=self.finished()
        return {k:v for k,v in clip.items() if k in set(d.prefs.DEFAULTS)|{"title","description"}}

    def test_topic_hashtags_export_and_footer(self):
        import io,zipfile,short_metadata
        self.finished()
        path=d.OUT/self.key/"episode.json"
        report=d.read(path)
        fields=short_metadata.publication(dict(title="Who took the DNA sample?",
            description="Grissom checks the lab.",topics=["Grissom","DNA sample"],kind="tv"),"CSI S03E02")
        report["clips"][0].update(fields)
        write(path,report)
        current=self.state()["jobs"][0]["clips"][0]
        self.assertIn("#CSI #Grissom #DNASample #TVShorts",current["description"])
        with zipfile.ZipFile(io.BytesIO(self.client.get(f"/export/{self.key}/1").content)) as z:
            self.assertEqual(z.read("title.txt").decode(),current["title"])
            self.assertEqual(z.read("description.txt").decode(),current["description"])
            self.assertEqual(json.loads(z.read("youtube.json"))["description"],current["description"])

    def test_draft_export(self):
        import io,zipfile
        data=self.draft()
        data.update(title="Revised short",description="New text",tags="TV, series",audience="general")
        self.assertEqual(self.post(self.base+"draft",json=dict(data,privacy="unknown")).status_code,400)
        self.assertEqual(self.post(self.base+"draft",json=data).status_code,200)
        prefs=self.state()["settings"]["youtube"]
        self.assertEqual(self.post("/api/settings/youtube",json=dict(prefs,footer="#custom")).status_code,200)
        self.assertEqual(self.state()["jobs"][0]["clips"][0]["title"],data["title"])
        plan=d.EXCHANGE/self.key
        plan.mkdir()
        write(plan/"plan.json",[dict(start=1,words=[[1,1.5,"Hello"]])])
        with zipfile.ZipFile(io.BytesIO(self.client.get(f"/export/{self.key}/1").content)) as z:
            self.assertEqual(z.read("short.mp4"),b"mp4 content")
            self.assertEqual(z.read("title.txt"),b"Revised short")
            self.assertIn(b"00:00:00,500",z.read("captions.srt"))
            self.assertEqual(json.loads(z.read("youtube.json"))["tags"],"TV, series")
        self.assertEqual(self.client.get("/export/invalid/1").status_code,404)

    def test_export_uses_corrected_timing(self):
        import io,zipfile
        self.finished()
        job=d.EXCHANGE/self.key
        job.mkdir()
        write(job/"plan.json",[dict(start=1,words=[[1,1.5,"Hello"]])])
        write(job/"caption-plan.json",[dict(start=1,words=[[1.2,1.8,"Hello"]])])
        with zipfile.ZipFile(io.BytesIO(self.client.get(f"/export/{self.key}/1").content)) as z:
            self.assertIn(b"00:00:00,200 --> 00:00:00,800",z.read("captions.srt"))
        self.assertEqual(self.state()["jobs"][0]["percent"],100)

    def test_series_clock_and_removed_failure_history(self):
        import media
        for n in (1,2,3):
            source=d.INBOX/f"Harbor.S01E0{n}.mp4"
            source.touch()
            key=d.identity(source)
            if n==1:
                folder=d.OUT/key
                folder.mkdir()
                clip=dict(file="test.mp4",title="One clip",description="Testing",start=1,end=41,elapsed_s=40)
                write(folder/"episode.json",dict(source=source.name,clips=[clip,dict(clip,elapsed_s=67)],elapsed_s=70))
            elif n==2:
                (d.EXCHANGE/key).mkdir()
                write(d.EXCHANGE/key/"runtime.json",dict(seconds=15))
                write(d.STATE/"controller.pulse",dict(job=key,ts=time.time(),since=time.time(),
                      stage="Rendering",clip=1,total=3,percent=51))
            else:
                write(d.STATE/f"{key}.error.json",dict(source=source.name,progress=dict(stage="Rendering",clip=2),
                      reason=json.dumps(dict(error="PermissionError",errno=13,detail="private path"))))
                write(d.STATE/"queue-skips.json",dict(videos=[key],series=[]))
        state=self.state()
        self.assertEqual(len(state["removed"]),1)
        self.assertAlmostEqual(next(iter(state["seriesElapsed"].values())),85,delta=1)
        self.assertEqual(state["jobs"][-1]["clips"][1]["elapsed_s"],67)
        error=self.client.get("/api/logs").json()[0]
        self.assertEqual((error["label"],error["clip"],error["errno"]),(source.name,2,13))
        # A pre-upgrade journal entry has no label or clip. Merge its marker without duplicating.
        row=dict(job=key,ts=time.time(),level="error",message="Media processing failed")
        (d.STATE/"controller.jsonl").write_text(json.dumps(row)+"\n")
        records=self.client.get("/api/logs").json()
        self.assertEqual(len(records),1)
        self.assertEqual((records[0]["label"],records[0]["clip"]),(source.name,2))
        diagnostics=self.client.get("/diagnostics").text
        self.assertNotIn("private path",diagnostics)
        self.assertNotIn("Harbor",diagnostics)
        self.assertIn("PermissionError",diagnostics)

    def test_media_progress_checkpoint_and_failure(self):
        job=d.EXCHANGE/self.key
        job.mkdir()
        write(job/"plan.json",[])
        write(job/"render-progress.json",dict(total=4,clips=[{}]))
        def lookup(nodes):
            return d.episode(self.key,"example.mp4",nodes)
        self.assertEqual(lookup({})["percent"],62)
        active=dict(stage="Rendering",job=self.key,since=time.time(),online=True,clip=2,total=4,
                    percent=68,phase="Encoding",clipPercent=50)
        self.assertEqual(lookup({"controller":active})["clipPercent"],50)
        write(d.STATE/(self.key+".error.json"),dict(reason="failed",progress=active))
        stopped=lookup({})
        self.assertEqual(stopped["percent"],68)
        self.assertEqual(stopped["stopped"],"Rendering")
        # Work the controller is doing now wins over an older failure marker.
        running=lookup({"controller":dict(active,stage="Ranking scenes",percent=33)})
        self.assertTrue(running["active"])
        self.assertEqual((running["stage"],running["percent"]),("Ranking scenes",33))
        self.assertNotIn("reason",running)

    def test_title_being_processed_is_always_listed(self):
        now=time.time()
        write(d.STATE/"controller.pulse",dict(ts=now,since=now,stage="Ranking scenes",job=self.key,percent=33))
        jobs=[j for j in self.state()["jobs"] if j.get("active")]
        self.assertEqual([j["key"] for j in jobs],[self.key])
        self.assertEqual(jobs[0]["percent"],33)

    def test_series_restart(self):
        import media
        self.assertEqual(self.client.get("/series.js").status_code,200)
        names=["Harbor.S02E03","Harbor.S01E02","Harbor.S01E01","Elsewhere.S01E01"]
        for name in names:
            (d.INBOX/(name+".mp4")).touch()
        write(d.STATE/"processing.json",dict(episodeOrder="newest"))
        with patch.dict("os.environ",SETTLE_SECONDS="0",LIBRARY_SCAN_SECONDS="0"):
            def queue():
                return list(media.queue(d.INBOX,d.STATE,{},d.EXCHANGE))
            keys={p.stem:k for p,k,_ in queue()}
            first=keys[names[0]]
            def restart(n):
                return self.client.post("/api/settings/redo",json=dict(
                    scope="series",key=first,confirm=f"series/{first}/{n}"))
            def skip(key):
                self.assertEqual(self.client.post("/api/settings/skip",json=dict(
                    scope="video",key=key)).status_code,200)
            skip(keys[names[1]])
            self.assertEqual(restart(3).status_code,400)
            result=restart(2)
            self.assertEqual(result.status_code,202)
            self.assertEqual(restart(2).status_code,400)
            self.assertEqual(len(media.revisions(d.STATE)),2)
            tasks=queue()
            self.assertEqual([p.stem for p,_,_ in tasks],[names[2],names[0],names[3]])
            self.assertEqual(tasks[0][1],result.json()["key"])
            self.assertEqual(tasks[-1][1],keys[names[3]])
            self.assertEqual(len(self.state()["jobs"]),3)
            self.client.post("/api/processing/pause")
            self.assertEqual(queue(),[])
            self.client.post("/api/processing/resume")
            skip(tasks[0][1])
            write(d.STATE/(tasks[1][1]+".error.json"),dict(reason="failed"))
            self.assertEqual(restart(1).status_code,202)
            self.assertEqual([p.stem for p,_,_ in queue()],[names[0],names[3]])

    def test_run_first_scope_and_undo(self):
        import media
        for name in ("Harbor.S02E01.mp4","Harbor.S01E01.mp4","Escape (2010).mp4","Top (2025).mp4"):
            (d.INBOX/name).touch()
        with patch.dict("os.environ",SETTLE_SECONDS="0",LIBRARY_SCAN_SECONDS="0"):
            def queue(first=""):
                return [p.stem for p,_,_ in media.queue(d.INBOX,d.STATE,{},d.EXCHANGE,first)]
            def select(key,clear=False):
                return self.client.post("/api/settings/run-first",json=dict(key=key,clear=clear)).status_code
            normal=queue()
            keys={Path(j["source"]).stem:j["key"] for j in self.state()["jobs"]}
            series=keys["Harbor.S02E01"]
            film=keys["Escape (2010)"]
            self.assertEqual(select("../outside"),400)
            self.assertEqual(select(series),200)
            self.assertEqual(queue()[:2],["Harbor.S01E01","Harbor.S02E01"])
            self.assertEqual(queue(film)[0],"Escape (2010)")
            self.assertEqual(sum(bool(x.get("runFirst")) for x in self.state()["jobs"]),2)
            self.assertFalse((d.STATE/"media-release.json").exists())
            self.assertEqual(select(film),200)
            # The earlier Run first title stays in the lane, right behind the new one.
            self.assertEqual(queue()[:3],["Escape (2010)","Harbor.S01E01","Harbor.S02E01"])
            self.assertEqual(self.state()["jobs"][0]["key"],film)
            self.assertEqual(select(series,True),200)
            self.assertEqual(select(series,True),400)
            self.assertEqual(queue()[0],"Escape (2010)")
            self.assertEqual(select(film,True),200)
            self.assertEqual(queue(),normal)
            self.assertEqual(select(series),200)
            self.client.post("/api/settings/skip",json=dict(key=series,scope="series"))
            self.assertFalse(media.run_first(d.STATE))
            self.assertEqual(select(series),400)
            write(d.STATE/f"{film}.error.json",{})
            self.assertEqual(select(film),400)

    def test_up_next_lane_keeps_its_order(self):
        import media
        for name in ("Harbor.S02E01.mp4","Harbor.S01E01.mp4","Escape (2010).mp4","Top (2025).mp4","Zed (2001).mp4"):
            (d.INBOX/name).touch()
        with patch.dict("os.environ",SETTLE_SECONDS="0",LIBRARY_SCAN_SECONDS="0"):
            def queue():
                return [p.stem for p,_,_ in media.queue(d.INBOX,d.STATE,{},d.EXCHANGE)]
            def post(key,mode="first",clear=False):
                return self.client.post("/api/settings/run-first",json=dict(key=key,clear=clear,mode=mode)).status_code
            keys={Path(j["source"]).stem:j["key"] for j in self.state()["jobs"]}
            series,film,top,zed=keys["Harbor.S02E01"],keys["Escape (2010)"],keys["Top (2025)"],keys["Zed (2001)"]
            self.assertEqual(post(film),200)
            jump=media.priority(d.STATE)["jump"]
            self.assertEqual(post(zed,"next"),200)
            self.assertEqual(post(series,"next"),200)
            # Adding to Up next never takes over from the active job.
            self.assertEqual(media.priority(d.STATE)["jump"],jump)
            self.assertEqual(post(zed,"next"),400)
            self.assertEqual(post(top,"later"),400)
            self.assertEqual(queue()[:4],["Escape (2010)","Zed (2001)","Harbor.S01E01","Harbor.S02E01"])
            jobs={Path(j["source"]).stem:j for j in self.state()["jobs"]}
            self.assertTrue(jobs["Escape (2010)"]["runFirst"])
            self.assertEqual([jobs[n].get("upNext") for n in ("Escape (2010)","Zed (2001)","Harbor.S01E01","Top (2025)")],[1,2,3,None])
            self.assertNotIn("runFirst",jobs["Zed (2001)"])
            self.assertEqual(self.state()["upcoming"],[film,zed,keys["Harbor.S01E01"]])
            # Run first on a lane title moves it to the front and marks a takeover.
            self.assertEqual(post(series),200)
            self.assertGreater(media.priority(d.STATE)["jump"],jump)
            self.assertEqual(queue()[:4],["Harbor.S01E01","Harbor.S02E01","Escape (2010)","Zed (2001)"])
            self.assertEqual(post(film,clear=True),200)
            self.assertEqual(queue()[:3],["Harbor.S01E01","Harbor.S02E01","Zed (2001)"])
            # A finished title drops out of the lane the next time it changes.
            (d.EXCHANGE/zed).mkdir()
            write(d.EXCHANGE/zed/"done.json",{})
            self.assertEqual(post(top,"next"),200)
            self.assertNotIn(zed,media.priority(d.STATE)["keys"])

    def test_skip_rescan_restore_and_individual_override(self):
        import media
        tv=d.INBOX.parent/"TV-share"
        for season in (1,15):
            folder=tv/"Harbor"/f"Season {season}"
            folder.mkdir(parents=True)
            (folder/f"Harbor.S{season:02d}E01.mp4").touch()
        other=d.INBOX/"Separate.S01E01.mp4"
        other.touch()
        with patch.dict("os.environ",TV_ROOT=str(tv),SETTLE_SECONDS="0",LIBRARY_SCAN_SECONDS="0"):
            def queue():
                return list(media.queue(d.INBOX,d.STATE,{},d.EXCHANGE))
            self.assertEqual(len(queue()),3)
            key=next(j["key"] for j in self.state()["jobs"] if j["series"]["label"]=="Harbor")
            def change(op,scope):
                self.assertEqual(self.client.post("/api/settings/"+op,json=dict(scope=scope,key=key)).status_code,200)
            change("skip","video")
            self.assertEqual(len(queue()),2)
            change("skip","series")
            (tv/"Harbor"/"Season 15"/"Harbor.S15E02.mp4").touch()
            self.assertEqual([x[0] for x in queue()],[other])
            self.assertEqual(len(self.state()["removed"]),3)
            self.assertEqual(self.client.post("/api/settings/media-run",json={"target":key}).status_code,400)
            change("restore","series")
            self.assertEqual(len(queue()),3)
            change("restore","video")
            self.assertEqual(len(queue()),4)

    def test_delete_is_local_and_preserves_numbers(self):
        import controller,media
        self.finished()
        folder=d.OUT/self.key
        data=d.read(folder/"episode.json")
        data["clips"].append(dict(data["clips"][0],file="next.mp4"))
        write(folder/"episode.json",data)
        (folder/"next.mp4").write_bytes(b"second")
        (d.STATE/"uploads").mkdir()
        sent=d.STATE/"uploads"/f"{self.key}-1.sent"
        sent.touch()
        payload=dict(confirm=self.key+"/1")
        self.assertEqual(self.post(self.base+"delete",json={}).status_code,400)
        self.assertEqual(self.post(self.base+"delete",json=payload).status_code,202)
        self.assertIsNone(d.clip_file(self.key,1))
        self.assertEqual([c["index"] for c in self.state()["jobs"][0]["clips"]],[2])
        controller.purge_short(d.STATE,d.OUT,next(d.STATE.glob("purge-*.json")))
        self.assertFalse((folder/"test.mp4").exists())
        self.assertTrue(sent.exists())
        self.assertTrue(media.deleted(d.STATE,self.key,1).is_file())
        self.assertEqual(self.client.get("/video/"+self.key+"/2").content,b"second")
        self.assertEqual(self.client.get("/export/"+self.key+"/1").status_code,404)

    def test_uploaded_shorts_lose_only_their_local_copy(self):
        import controller,media
        self.finished()
        folder=d.OUT/self.key
        data=d.read(folder/"episode.json")
        for name in ("two.mp4","three.mp4","four.mp4"):
            data["clips"].append(dict(data["clips"][0],file=name))
            (folder/name).write_bytes(name.encode())
        write(folder/"episode.json",data)
        ledger=d.STATE/"uploads"
        ledger.mkdir()
        write(ledger/f"{self.key}-1.sent",dict(file="test.mp4",destination="media",automatic=False))
        write(ledger/f"{self.key}-2.pending",dict(file="two.mp4",destination="media"))
        write(ledger/f"{self.key}-3.sent",dict(file="other.mp4",destination="media"))  # Replaced since upload.
        write(ledger/f"{'f'*20}-1.sent",dict(file="x.mp4",destination="pulse"))
        d.TASTE["root"]=None
        self.assertEqual(self.state()["settings"]["taste"]["counts"],dict(kept=2,deleted=0))
        self.assertEqual(controller.remove_uploaded(d.STATE,d.OUT),1)
        self.assertEqual(controller.remove_uploaded(d.STATE,d.OUT),0)
        for request in d.STATE.glob("purge-*.json"):
            controller.purge_short(d.STATE,d.OUT,request)
        self.assertFalse((folder/"test.mp4").exists())
        self.assertTrue(all((folder/n).exists() for n in ("two.mp4","three.mp4","four.mp4")))
        self.assertTrue((ledger/f"{self.key}-1.sent").exists())
        self.assertEqual([c["index"] for c in self.state()["jobs"][0]["clips"]],[2,3,4])
        # An uploaded Short is still a kept Short, never a deleted one.
        self.assertEqual(self.state()["settings"]["taste"]["counts"],dict(kept=2,deleted=0))

    def test_processing_settings_accept_delete_uploaded(self):
        options=d.prefs.options()
        self.assertFalse(options["deleteUploaded"])
        self.assertTrue(d.prefs.validate_pipeline(dict(options,deleteUploaded=True))["deleteUploaded"])
        with self.assertRaises(d.prefs.Invalid):
            d.prefs.validate_pipeline(dict(options,deleteUploaded="yes"))

    def test_selected_shorts_download_as_one_zip(self):
        import io,zipfile
        self.finished()
        folder=d.OUT/self.key
        data=d.read(folder/"episode.json")
        data["source"]="Show.S01E02.mkv"
        data["clips"].append(dict(data["clips"][0],file="two.mp4",title="Second | Show"))
        data["clips"].append(dict(data["clips"][0],file="three.mp4",title='Bad/name: "x"'))
        write(folder/"episode.json",data)
        (folder/"two.mp4").write_bytes(b"second"*1000)
        (folder/"three.mp4").write_bytes(b"third")
        endpoint="/api/settings/download-shorts"
        self.assertEqual(self.post(endpoint,json=dict(shorts=[])).status_code,400)
        self.assertEqual(self.post(endpoint,json=dict(shorts=["../x/1"])).status_code,400)
        self.assertEqual(self.post(endpoint,json=dict(shorts=[self.key+"/9"])).status_code,400)
        shorts=[self.key+"/1",self.key+"/2",self.key+"/3",self.key+"/9",self.key+"/2"]
        # Downloads need no upload lock, so they work while a transfer runs.
        with d.youtube.LOCK:
            prepared=self.post(endpoint,json=dict(shorts=shorts))
        self.assertEqual(prepared.status_code,200,prepared.text)
        self.assertEqual((prepared.json()["count"],prepared.json()["skipped"]),(3,1))
        response=self.client.get(prepared.json()["url"])
        self.assertEqual(response.status_code,200)
        self.assertIn("attachment",response.headers["content-disposition"])
        archive=zipfile.ZipFile(io.BytesIO(response.content))
        self.assertIsNone(archive.testzip())
        names=archive.namelist()
        self.assertEqual(names,["Show S01E02 - 1 One clip.mp4","Show S01E02 - 2 Second.mp4","Show S01E02 - 3 Bad name x.mp4"])
        self.assertEqual(archive.read(names[1]),b"second"*1000)
        self.assertEqual(self.client.get("/download/unknown").status_code,404)

    def test_bulk_delete_records_reason(self):
        import controller,media
        self.finished()
        folder=d.OUT/self.key
        data=d.read(folder/"episode.json")
        data["clips"][0].update(score=71,edit=dict(tone="quiet",editor="model"))
        data["clips"].append(dict(data["clips"][0],file="next.mp4"))
        write(folder/"episode.json",data)
        (folder/"next.mp4").write_bytes(b"second")
        endpoint="/api/settings/delete-shorts"
        shorts=[self.key+"/1",self.key+"/2"]
        self.assertEqual(self.post(endpoint,json=dict(shorts=[])).status_code,400)
        self.assertEqual(self.post(endpoint,json=dict(shorts=shorts,reason="nope")).status_code,400)
        self.assertEqual(self.post(endpoint,json=dict(shorts=["../x/1"])).status_code,400)
        self.assertEqual(self.post(endpoint,json=dict(shorts=[self.key+"/3"])).status_code,400)
        response=self.post(endpoint,json=dict(shorts=shorts,reason="boring"))
        self.assertEqual(response.status_code,202)
        self.assertEqual(response.json(),{"queued":2,"skipped":0})
        marker=d.read(media.deleted(d.STATE,self.key,1))
        self.assertEqual((marker["reason"],marker["score"],marker["tone"],marker["title"]),("boring",71,"quiet","One clip"))
        self.assertEqual(self.state()["jobs"][0]["clips"],[])
        self.assertEqual(self.state()["settings"]["taste"]["counts"],dict(kept=0,deleted=2))
        self.assertIn("boring",self.state()["settings"]["reasons"])
        for request in sorted(d.STATE.glob("purge-*.json")):
            controller.purge_short(d.STATE,d.OUT,request)
        self.assertFalse((folder/"next.mp4").exists())

    def test_bulk_delete_takes_hundreds_and_skips_unavailable(self):
        import media
        self.finished()
        folder=d.OUT/self.key
        data=d.read(folder/"episode.json")
        for i in range(2,11):
            data["clips"].append(dict(data["clips"][0],file=f"{i}.mp4"))
            (folder/f"{i}.mp4").write_bytes(b"x")
        write(folder/"episode.json",data)
        keys=[f"{n:020x}" for n in range(1,40)]
        for key in keys:
            (d.OUT/key).mkdir()
            write(d.OUT/key/"episode.json",dict(data,source=f"Show.S01E{len(key)}.mkv"))
            for clip in data["clips"]:
                (d.OUT/key/clip["file"]).write_bytes(b"x")
        shorts=[f"{k}/{n}" for k in [self.key,*keys] for n in range(1,11)]
        self.assertEqual(len(shorts),400)
        (d.STATE/"uploads").mkdir()
        write(d.STATE/"uploads"/f"{self.key}-2.pending",{})
        write(media.deleted(d.STATE,self.key,3),dict(file="3.mp4"))
        endpoint="/api/settings/delete-shorts"
        response=self.post(endpoint,json=dict(shorts=shorts+[self.key+"/1"]*200))
        self.assertEqual(response.status_code,202,response.text)
        self.assertEqual(response.json(),{"queued":398,"skipped":2})
        self.assertFalse(media.deleted(d.STATE,self.key,2).exists())
        self.assertEqual(len(list(d.STATE.glob("purge-*.json"))),398)
        too_many=self.post(endpoint,json=dict(shorts=[f"{n:020x}/1" for n in range(d.DELETE_BATCH+1)]))
        self.assertEqual(too_many.status_code,400)
        self.assertIn(str(d.DELETE_BATCH),too_many.json()["error"])
        self.assertEqual(self.post(endpoint,json=dict(shorts=[self.key+"/2",self.key+"/3"])).status_code,400)

    def test_delete_reads_each_manifest_once_and_keeps_upload_cache(self):
        self.finished()
        folder=d.OUT/self.key
        data=d.read(folder/"episode.json")
        for name in ("two.mp4","three.mp4"):
            data["clips"].append(dict(data["clips"][0],file=name))
            (folder/name).write_bytes(name.encode())
        write(folder/"episode.json",data)
        (d.STATE/"uploads").mkdir()
        write(d.STATE/"uploads"/f"{self.key}-1.sent",dict(automatic=False))
        d.TASTE["root"]=None  # Uploads are otherwise picked up within a minute.
        self.assertEqual(self.state()["settings"]["taste"]["counts"],dict(kept=1,deleted=0))
        reads=[]
        original=Path.read_text
        def counted(path,*args,**kwargs):
            if path.name=="episode.json":
                reads.append(path)
            return original(path,*args,**kwargs)
        with patch.object(Path,"read_text",counted), patch.object(d.feedback,"kept",wraps=d.feedback.kept) as kept:
            response=self.post("/api/settings/delete-shorts",json=dict(shorts=[self.key+"/2",self.key+"/3"]))
            self.assertEqual(response.status_code,202)
            self.assertLessEqual(len(reads),1)
            # The refresh after a deletion re-reads local markers, not every upload's manifest.
            self.assertEqual(self.state()["settings"]["taste"]["counts"],dict(kept=1,deleted=2))
            kept.assert_not_called()
        self.assertEqual([c["index"] for c in self.state()["jobs"][0]["clips"]],[1])

    def test_manifest_cache_follows_changes(self):
        self.finished()
        path=d.OUT/self.key/"episode.json"
        self.assertEqual(d.manifest(path)["source"],"Test.mkv")
        data=d.read(path)
        data["source"]="Changed.mkv"
        write(path,data)
        self.assertEqual(d.manifest(path)["source"],"Changed.mkv")
        path.unlink()
        self.assertEqual(d.manifest(path,{}),{})
        path.symlink_to(d.PASSWORD)
        self.assertIsNone(d.manifest(path))

    def test_single_delete_accepts_reason(self):
        import media
        self.finished()
        payload=dict(confirm=self.key+"/1",reason="cut")
        self.assertEqual(self.post(self.base+"delete",json=dict(payload,extra=1)).status_code,400)
        self.assertEqual(self.post(self.base+"delete",json=payload).status_code,202)
        self.assertEqual(d.read(media.deleted(d.STATE,self.key,1))["reason"],"cut")

    def test_delete_rechecks_output_identity(self):
        import controller
        self.finished()
        payload=dict(confirm=self.key+"/1")
        (d.STATE/"uploads").mkdir()
        pending=d.STATE/"uploads"/f"{self.key}-1.pending"
        pending.touch()
        self.assertEqual(self.post(self.base+"delete",json=payload).status_code,400)
        pending.unlink()
        self.assertEqual(self.post(self.base+"delete",json=payload).status_code,202)
        path=d.OUT/self.key/"test.mp4"
        path.unlink()
        path.symlink_to(d.PASSWORD)
        with self.assertRaises(ValueError):
            controller.purge_short(d.STATE,d.OUT,next(d.STATE.glob("purge-*.json")))
        self.assertTrue(d.PASSWORD.exists())

    def test_start_media_controls(self):
        write(d.STATE/"pulse-settings.json",dict(d.pulse.defaults(),pulseFirst=True))
        endpoint="/api/settings/media-run"
        def send(target):
            return self.client.post(endpoint,json=dict(target=target))
        with patch.object(d.pulse,"EXCHANGE",d.EXCHANGE):
            for bad in ("../outside",self.key,True,None):
                self.assertEqual(send(bad).status_code,400)
            (d.INBOX/"Example.S02E01.mp4").touch()
            key=self.state()["jobs"][0]["key"]
            self.assertEqual(send(key).json()["pulse"]["release"],key)
            self.assertEqual(send("all").json()["pulse"]["release"],"all")
            self.assertFalse(send("").json()["pulse"]["release"])
            (d.EXCHANGE/"processing.pause").touch()
            self.assertEqual(send("all").status_code,400)
            (d.EXCHANGE/"processing.pause").unlink()
            with patch.dict(d.os.environ,PULSE_ONLY="1"):
                self.assertEqual(send(key).status_code,400)
            self.assertEqual(self.state()["mode"],"manual")

    def test_pulse_controls(self):
        info = self.state()["settings"]["pulse"]
        self.assertTrue(info["config"]["enabled"])
        self.assertEqual(info["config"]["hour"],1)
        endpoint = "/api/settings/pulse"
        data = dict(info["config"], enabled=True, hour=18)
        self.assertEqual(self.client.post(endpoint,json=dict(data,hour=24)).status_code,400)
        self.assertEqual(self.client.post(endpoint,json=data).status_code,200)
        self.assertEqual(self.state()["settings"]["pulse"]["config"],data)
        self.assertEqual(self.client.post(endpoint+"-run",json={}).status_code,200)
        self.assertEqual(self.client.post(endpoint+"-run",json={}).status_code,400)
        self.assertTrue(self.state()["settings"]["pulse"]["queued"])
        self.assertEqual(self.state()["mode"],"manual")

    def test_style_upgrade_and_selection(self):
        old = self.state()["settings"]["processing"]
        old.pop("style")
        old["limit"]=4
        write(d.STATE/"processing.json",old)
        data = self.state()["settings"]["processing"]
        self.assertEqual(data,dict(old,style="close"))
        self.assertEqual(self.client.post("/api/settings/processing",json=dict(data,style="bad")).status_code,400)
        for style in ("poster", "focus", "close"):
            self.assertEqual(self.client.post("/api/settings/processing",json=dict(data,style=style)).status_code,200)
            self.assertEqual(self.state()["settings"]["processing"]["style"],style)

    def test_processing_options(self):
        data=self.state()["settings"]["processing"]
        self.assertEqual(self.client.post("/api/settings/processing",json=dict(data,minimum=59)).status_code,400)
        data.update(limit=3,brand="Solo TV",ranking="lightweight",captions=False)
        self.assertEqual(self.client.post("/api/settings/processing",json=data).status_code,200)
        self.assertEqual(self.state()["settings"]["processing"],data)
        self.assertEqual(self.client.post("/api/settings/processing",json=data,
                         headers={"Sec-Fetch-Site":"cross-site"}).status_code,403)
        self.assertEqual(self.client.post("/api/publishing/resume").status_code,404)

    @patch.dict("os.environ",UPLOAD_MODE="public",ALL_SOURCES_CLEARED="yes")
    @patch("youtube.upload",side_effect=AssertionError)
    def test_no_background_upload(self,send):
        import controller
        self.finished()
        with patch.multiple(controller,OUT=d.OUT,EXCHANGE=d.EXCHANGE,STATE=d.STATE,INBOX=d.INBOX):
            controller.tick({})
        self.assertEqual(self.state()["mode"],"manual")
        self.assertNotIn("publishing",self.state()["paused"])
        send.assert_not_called()

    def setup_send(self):
        data=self.draft()
        data["audience"]="general"
        write(d.youtube.DIRECTORY/"token.json",{"token":"very-private"})
        write(d.youtube.DIRECTORY/"verified.json",{"name":"Sample","id":"abc"})
        self.assertEqual(self.post(self.base+"draft",json=data).status_code,200)
        self.assertNotIn("very-private",str(self.state()))
        return {"draft":data,"channel":"abc","confirm":True}

    @patch("youtube.verify")
    @patch("youtube.upload",return_value="videoid")
    def test_one_manual_upload(self,send,verify):
        body=self.setup_send()
        for bad in ({},dict(body,confirm=False),dict(body,channel="wrong"),
                    dict(body,draft=dict(body["draft"],privacy="public"))):
            self.assertEqual(self.post(self.base+"upload",json=bad).status_code,400)
        send.assert_not_called()
        self.assertEqual(self.post(self.base+"upload",json=body).json(),{"id":"videoid"})
        self.assertEqual(self.post(self.base+"upload",json=body).status_code,400)
        self.assertEqual(self.state()["jobs"][0]["clips"][0]["status"],"Uploaded")
        send.assert_called_once()

    @patch("youtube.verify")
    @patch("youtube.upload",return_value="newsid")
    def test_pulse_manual_upload_isolated(self,send,verify):
        body=self.setup_send()
        path=d.OUT/self.key/"episode.json"
        write(path,dict(d.read(path),media=dict(origin="pulse",kind="news")))
        self.assertEqual(self.post(self.base+"upload",json=body).status_code,400)
        write(d.youtube.DIRECTORY/"pulse-token.json",{})
        write(d.youtube.DIRECTORY/"pulse-verified.json",dict(id="news",name="News"))
        self.assertEqual(self.post(self.base+"upload",json=dict(body,destination="media")).status_code,400)
        self.assertEqual(self.post(self.base+"upload",json=dict(body,channel="news")).status_code,200)
        verify.assert_called_once_with(d.STATE,"news","pulse")
        send.assert_called_once()

    @patch("youtube.verify")
    @patch("youtube.upload",side_effect=TimeoutError)
    def test_interrupted_upload(self,send,verify):
        body=self.setup_send()
        self.assertEqual(self.post(self.base+"upload",json=body).status_code,502)
        self.assertEqual(self.post(self.base+"upload",json=body).status_code,400)
        self.assertEqual(self.state()["jobs"][0]["clips"][0]["status"],"Check Studio")
        send.assert_called_once()

    def test_api_metadata(self):
        from unittest.mock import Mock
        data=self.draft()
        data.update(audience="kids",tags="Some TV, Comedy",language="da",privacy="unlisted")
        api=Mock()
        insert=api.videos.return_value.insert
        insert.return_value.next_chunk.return_value=(None,{"id":"abc"})
        path=d.OUT/self.key/"test.mp4"
        self.assertEqual(d.youtube.upload(api,path,data,self.key,1),"abc")
        kwargs=insert.call_args.kwargs
        self.assertFalse(kwargs["notifySubscribers"])
        self.assertEqual(kwargs["body"]["snippet"]["tags"],["Some TV","Comedy"])
        self.assertEqual(kwargs["body"]["snippet"]["defaultLanguage"],"da")
        self.assertEqual(kwargs["body"]["status"],dict(privacyStatus="unlisted",selfDeclaredMadeForKids=True,license="youtube"))
        kwargs["media_body"].stream().close()

    @patch("youtube.identify",return_value=(None,dict(id="abc",name="Sample",checked=123)))
    @patch("youtube.urlopen")
    def test_oauth(self,fetch,identify):
        import io
        from urllib.parse import parse_qs,urlsplit
        write(d.youtube.DIRECTORY/"client_secret.json",dict(web=dict(client_id="abc",client_secret="private-key",
              redirect_uris=[d.youtube.CALLBACK])))
        link=self.client.post("/api/settings/connect",json={}).json()["url"]
        self.assertNotIn("private-key",link)
        query=parse_qs(urlsplit(link).query)
        self.assertIn("code_challenge",query)
        self.assertIn("failed",self.client.get("/youtube/callback?state=bad&code=x",follow_redirects=False).headers["location"])
        fetch.assert_not_called()
        token=dict(access_token="secret-access",refresh_token="secret-refresh",scope=" ".join(d.youtube.SCOPES))
        fetch.return_value=io.BytesIO(json.dumps(token).encode())
        path="/youtube/callback?state="+query["state"][0]+"&code=sample"
        self.assertIn("connected",self.client.get(path,follow_redirects=False).headers["location"])
        self.assertIn("failed",self.client.get(path,follow_redirects=False).headers["location"])
        self.assertEqual(self.state()["settings"]["connection"]["channel"]["id"],"abc")
        self.assertEqual(self.client.post("/api/settings/connect",json=dict(destination="../")).status_code,400)
        url=self.client.post("/api/settings/connect",json=dict(destination="pulse")).json()["url"]
        nonce=parse_qs(urlsplit(url).query)["state"][0]
        identify.return_value=(None,dict(id="news",name="Tech"))
        fetch.return_value=io.BytesIO(json.dumps(token).encode())
        path="/youtube/callback?state="+nonce+"&code=sample&destination=media"
        self.assertIn("connected",self.client.get(path,follow_redirects=False).headers["location"])
        self.assertEqual(self.state()["settings"]["pulseConnection"]["channel"]["id"],"news")
        self.assertEqual(self.state()["settings"]["connection"]["channel"]["id"],"abc")
        self.assertNotIn("secret-access",str(self.state()))
        self.client.post("/api/settings/disconnect",json=dict(destination="pulse"))
        self.assertFalse(self.state()["settings"]["pulseConnection"]["token"])
        self.assertTrue(self.state()["settings"]["connection"]["token"])
        self.assertFalse(self.client.post("/api/settings/disconnect",json={}).json()["connection"]["token"])


    @patch("youtube.identify",return_value=(None,dict(id="abc",name="Sample",checked=123)))
    @patch("youtube.urlopen")
    def test_desktop_client_setup(self,fetch,identify):
        import io
        from urllib.parse import parse_qs,urlsplit
        self.assertFalse(self.state()["settings"]["connection"]["configured"])
        self.assertEqual(self.client.post("/api/settings/connect",json={}).status_code,400)
        for bad in ("not json","[]",json.dumps(dict(installed=dict(client_id="x",client_secret="y")))):
            self.assertEqual(self.client.post("/api/settings/client",json=dict(json=bad)).status_code,400)
        web=dict(web=dict(client_id="1.apps.googleusercontent.com",client_secret="s",redirect_uris=["https://elsewhere/cb"]))
        self.assertIn("redirect URI",self.client.post("/api/settings/client",json=dict(json=json.dumps(web))).json()["error"])
        desktop=dict(installed=dict(client_id="1.apps.googleusercontent.com",client_secret="private-key",
                                   project_id="p",redirect_uris=["http://localhost"]))
        con=self.client.post("/api/settings/client",json=dict(json=json.dumps(desktop))).json()["connection"]
        self.assertEqual((con["configured"],con["client"]),(True,"installed"))
        self.assertNotIn("private-key",json.dumps(con))
        saved=d.youtube.DIRECTORY/"client_secret.json"
        self.assertEqual(saved.stat().st_mode&0o777,0o600)
        self.assertNotIn("project_id",saved.read_text())
        # Desktop clients follow whichever loopback address the browser uses.
        url=self.client.post("/api/settings/connect",json=dict(origin="http://localhost:9000")).json()["url"]
        query=parse_qs(urlsplit(url).query)
        self.assertEqual(query["redirect_uri"],["http://localhost:9000/youtube/callback"])
        error=self.client.post("/api/settings/connect",json=dict(origin="http://192.168.1.5:8787")).json()["error"]
        self.assertIn("SSH tunnel",error)
        url=self.client.post("/api/settings/connect",json=dict(origin="http://localhost:9000")).json()["url"]
        state=parse_qs(urlsplit(url).query)["state"][0]
        token=dict(access_token="a",refresh_token="r",scope=" ".join(d.youtube.SCOPES))
        fetch.return_value=io.BytesIO(json.dumps(token).encode())
        self.assertIn("connected",self.client.get("/youtube/callback?state="+state+"&code=c",follow_redirects=False).headers["location"])
        self.assertIn(b"redirect_uri=http%3A%2F%2Flocalhost%3A9000%2Fyoutube%2Fcallback",fetch.call_args[0][1])
        self.assertTrue(self.state()["settings"]["connection"]["token"])
        # The same client keeps the channel; a different client drops tokens it did not issue.
        self.client.post("/api/settings/client",json=dict(json=json.dumps(desktop)))
        self.assertTrue(self.state()["settings"]["connection"]["token"])
        desktop["installed"]["client_id"]="2.apps.googleusercontent.com"
        self.assertFalse(self.client.post("/api/settings/client",json=dict(json=json.dumps(desktop))).json()["connection"]["token"])


class CpuMetrics(TestCase):
    def test_cpu_load(self):
        from unittest.mock import mock_open
        with patch.object(Path,"open",mock_open(read_data="cpu  20 1 4 60 10 2 2 1 12 1\n")):
            self.assertEqual(t.cpu_sample(),(100,70))
        self.assertEqual(t.cpu_load((100,70),(150,80)),80)
        for previous in (None,(150,80),(175,90),(140,81)):
            self.assertIsNone(t.cpu_load(previous,(150,80)))
