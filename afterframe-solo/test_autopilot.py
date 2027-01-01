"""Both editions use temporary media, mocked credentials and a fake YouTube client."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import autopilot as ap
import dashboard as d
import edition
import preferences as prefs
import worker
import youtube
from common import write, read
from test_pipeline import dialogue


class Publishing(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.state=root/"state"
        self.out=root/"finished"
        self.inbox=root/"inbox"
        for path in (self.state,self.out,self.inbox,root/"credentials"):
            path.mkdir()
        self.enterContext(patch.multiple(d,STATE=self.state,OUT=self.out,INBOX=self.inbox))
        self.enterContext(patch.object(youtube,"DIRECTORY",root/"credentials"))
        self.enterContext(patch.object(edition,"RELEASE",True))
        self.verify=self.enterContext(patch.object(youtube,"verify"))
        self.send=self.enterContext(patch.object(youtube,"upload",return_value="test-video"))
        write(youtube.DIRECTORY/"token.json",{})
        write(youtube.DIRECTORY/"verified.json",dict(id="channel",name="A"))
        defaults=dict(prefs.DEFAULTS,privacy="public",audience="general")
        write(self.state/"youtube.json",defaults)
        self.policy=dict(enabled=True,confirm=True,rights=True,perDay=25,channel="channel",defaults=defaults)

    def enable(self):
        ap.enable(self.state,self.inbox,self.policy)

    def finish(self,key="b"*20,count=1):
        path=self.out/key
        path.mkdir()
        session=ap.configuration(self.state).get("session")
        write(self.state/f"{key}.json",dict(session=session))
        clips=[]
        for i in range(count):
            name=f"{i}.mp4"
            (path/name).write_bytes(b"synthetic")
            clips.append(dict(title="A scene",description="Test",file=name,start=0,end=42,
                              genre="Comedy",series="Series S01E02",tags=["One tag"]))
        write(path/"episode.json",dict(session=session,source="Show.mp4",clips=clips))

    def run_scheduler(self):
        ap.run_once(self.state,self.out,d.clip_file)

    def test_test_build_locked_with_saved_release_state(self):
        self.enable()
        self.finish()
        with patch.object(edition,"RELEASE",False),patch.dict("os.environ",UPLOAD_MODE="public"):
            self.assertFalse(ap.status(self.state)["enabled"])
            self.assertFalse(ap.status(self.state)["available"])
            with self.assertRaises(prefs.Invalid):
                self.enable()
            self.run_scheduler()
            self.assertEqual(d.mutate({"op":"autopilot"},self.policy).status_code,400)
            self.send.assert_not_called()

    def old_short(self,key="a"*20,count=2):
        """A Short finished before auto-upload was switched on, so it has no session."""
        path=self.out/key
        path.mkdir()
        clips=[]
        for i in range(count):
            (path/f"{i}.mp4").write_bytes(b"synthetic")
            clips.append(dict(title="Old scene",description="Test",file=f"{i}.mp4",start=0,end=42,genre="Comedy"))
        write(path/"episode.json",dict(source="Old.mp4",clips=clips))

    def test_queued_old_shorts_upload_first_and_in_order(self):
        self.old_short()
        self.enable()
        self.finish()
        self.run_scheduler()
        self.send.assert_called_once()
        self.send.reset_mock()
        # Picked by hand: the second clip first, then the first.
        result=d.mutate({"op":"upload-queue"},dict(shorts=["a"*20+"/2","a"*20+"/1","a"*20+"/2"]))
        self.assertEqual(read(self.state/ap.QUEUE),["a"*20+"/2","a"*20+"/1"])
        self.assertEqual(result.status_code,200)
        self.assertEqual(d.episode("a"*20,"Old.mp4",{},manifests={"a"*20})["clips"][0]["status"],"Queued")
        for step in range(2):
            with patch("time.time",return_value=time.time()+ap.DAY*(step+1)):
                self.run_scheduler()
        self.assertEqual([c.args[4] for c in self.send.call_args_list],[2,1])
        sent=sorted(p.name for p in (self.state/"uploads").glob("a*.sent"))
        self.assertEqual(sent,["a"*20+"-1.sent","a"*20+"-2.sent"])
        self.assertEqual(read(self.state/ap.QUEUE),[])

    def test_series_order_decides_what_uploads_first(self):
        self.enable()
        names={"a"*20:"Alpha","b"*20:"Beta","c"*20:"Cedar","d"*20:"Beta"}
        for key,show in names.items():
            self.finish(key,2 if show=="Alpha" else 1)
            row=read(self.state/f"{key}.json")
            write(self.state/f"{key}.json",dict(row,kind="tv",origin="tv",relative=f"{show}/Season 1/{key[0]}.S01E01.mkv"))
        ap.enqueue(self.state,["a"*20+"/2"],d.clip_file)
        def titles():
            return json.loads(d.snapshot(None).body)["uploadOrder"]
        def send_next():
            """Run one upload in a free slot and name the series it came from."""
            done=set((self.state/"uploads").glob("*.sent"))
            write(self.state/"autopilot.json",dict(ap.configuration(self.state),slots=dict(media=0),next_at=0))
            with patch.object(ap,"recent_uploads",return_value={}):
                self.run_scheduler()
            new,=set((self.state/"uploads").glob("*.sent"))-done
            return names[new.name[:20]]
        before=titles()
        self.assertFalse(before["custom"])
        self.assertEqual(before["titles"][0]["label"],"Alpha")  # picked by hand
        self.assertEqual({t["label"]:t["count"] for t in before["titles"]},dict(Alpha=2,Beta=2,Cedar=1))
        ids={t["label"]:t["id"] for t in before["titles"]}
        ap.set_title_order(self.state,[ids["Cedar"],ids["Beta"],ids["Alpha"]])
        self.assertEqual([t["label"] for t in titles()["titles"]],["Cedar","Beta","Alpha"])
        sent=[send_next() for _ in range(5)]
        self.assertEqual(sent,["Cedar","Beta","Beta","Alpha","Alpha"])
        # Cedar has nothing waiting, but stays ahead of Beta when the others are moved.
        ap.set_title_order(self.state,[ids["Alpha"],ids["Beta"]])
        self.assertEqual(ap.title_order(self.state),[ids["Cedar"],ids["Alpha"],ids["Beta"]])
        ap.set_title_order(self.state,[])
        self.assertEqual(ap.title_order(self.state),[])
        for bad in (None,["x"],[ids["Beta"]]*2,[1]):
            with self.assertRaises(prefs.Invalid):
                ap.set_title_order(self.state,bad)

    def test_queue_skips_uploaded_and_mismatched_drafts(self):
        self.old_short(count=3)
        self.enable()
        key="a"*20
        (self.state/"uploads").mkdir(exist_ok=True)
        write(self.state/"uploads"/f"{key}-1.sent",{})
        clip=dict(title="Old scene",description="Test")
        prefs.save_draft(self.state,key,2,dict(prefs.draft(self.state,key,2,clip),privacy="private"))
        prefs.save_draft(self.state,key,3,dict(prefs.draft(self.state,key,3,clip),title="Kept draft"))
        r=ap.enqueue(self.state,[key+"/1",key+"/2",key+"/3"],d.clip_file)
        self.assertEqual(r["added"],1)
        self.assertEqual(sum(r["skipped"].values()),2)
        self.run_scheduler()
        self.assertEqual(self.send.call_args.args[2]["title"],"Kept draft")
        self.assertEqual(ap.enqueue(self.state,[key+"/3"],d.clip_file,add=False)["removed"],0)

    def test_queue_waits_while_auto_upload_is_off(self):
        self.old_short()
        ap.enqueue(self.state,["a"*20+"/1"],d.clip_file)
        self.run_scheduler()
        self.send.assert_not_called()
        self.assertEqual(ap.enqueue(self.state,["a"*20+"/1"],d.clip_file,add=False),dict(removed=1,queued=0))
        self.enable()
        self.run_scheduler()
        self.send.assert_not_called()

    def test_queue_request_validation(self):
        for body in [dict(shorts=[]),dict(shorts=["../x/1"]),dict(shorts=["a"*20+"/1"],add="yes"),dict(shorts=["a"*20+"/1"],extra=1)]:
            self.assertEqual(d.mutate({"op":"upload-queue"},body).status_code,400)

    def test_upload_limit_waits_instead_of_stopping(self):
        self.enable()
        self.finish(count=2)
        self.send.side_effect=youtube.Rejected(400,"uploadLimitExceeded","The user has exceeded the number of videos they may upload.")
        start=time.time()
        self.run_scheduler()
        self.assertTrue(ap.status(self.state)["enabled"])
        self.assertEqual(list((self.state/"uploads").glob("*.pending")),[])
        self.assertFalse(prefs.draft_path(self.state,"b"*20,1).exists())
        self.assertGreaterEqual(ap.status(self.state)["next_at"],start+ap.LIMIT_BACKOFF-5)
        self.send.side_effect=None
        self.send.reset_mock()
        with patch("time.time",return_value=start+ap.LIMIT_BACKOFF-60):
            self.run_scheduler()
        self.send.assert_not_called()
        with patch("time.time",return_value=start+ap.LIMIT_BACKOFF+60):
            self.run_scheduler()
        self.assertEqual(self.send.call_args.args[4],1)
        self.assertTrue((self.state/"uploads"/f"{'b'*20}-1.sent").exists())

    def test_refused_short_is_skipped(self):
        self.enable()
        self.finish(count=2)
        self.send.side_effect=youtube.Rejected(400,"invalidTitle","The request metadata specifies an invalid video title.")
        start=time.time()
        self.run_scheduler()
        self.assertTrue(ap.status(self.state)["enabled"])
        self.assertTrue((self.state/"uploads"/f"{'b'*20}-1.rejected").exists())
        self.send.side_effect=None
        self.send.reset_mock()
        with patch("time.time",return_value=start+ap.DAY):
            self.run_scheduler()
        self.assertEqual(self.send.call_args.args[4],2)
        self.assertIn("refused",ap.enqueue(self.state,["b"*20+"/1"],d.clip_file)["skipped"].popitem()[0])

    def test_rejection_reads_youtube_reason(self):
        class Resp: status=400
        class Exc(Exception):
            resp=Resp()
            content=b'{"error":{"code":400,"message":"The user has exceeded the number of videos they may upload.","errors":[{"reason":"uploadLimitExceeded"}]}}'
        r=youtube.rejection(Exc())
        self.assertEqual((r.http,r.reason,r.limit),(400,"uploadLimitExceeded",True))
        Exc.content=b"not json"
        self.assertEqual(youtube.rejection(Exc()).reason,"unknown")

    def test_studio_check_releases_or_confirms(self):
        self.finish(count=2)
        key="b"*20
        ledger=self.state/"uploads"
        ledger.mkdir()
        write(ledger/f"{key}-1.pending",dict(started=1))
        write(ledger/f"{key}-2.pending",dict(started=1))
        self.assertEqual(d.mutate({"op":"studio","key":key,"n":1},dict(found=False)).status_code,200)
        self.assertEqual(d.mutate({"op":"studio","key":key,"n":2},dict(found=True)).status_code,200)
        self.assertEqual(sorted(p.name for p in ledger.iterdir()),[f"{key}-2.sent"])
        self.assertEqual(d.mutate({"op":"studio","key":key,"n":1},dict(found=True)).status_code,400)
        self.assertEqual(d.mutate({"op":"studio","key":key,"n":2},dict(found="no")).status_code,400)

    def test_redo_holds_only_selected_originals(self):
        self.enable()
        self.finish(count=2)
        key="b"*20
        manifest=read(self.out/key/"episode.json")
        config=ap.configuration(self.state)
        write(self.state/"redo-jobs.json",{"c"*20:dict(source=key,parent=key,clip=1)})
        self.assertFalse(ap.eligible(self.state,config,key,manifest,1))
        self.assertTrue(ap.eligible(self.state,config,key,manifest,2))
        write(self.state/"redo-jobs.json",{"d"*20:dict(source=key,scope="series")})
        self.run_scheduler()
        self.send.assert_not_called()

    def test_only_the_newest_restart_uploads(self):
        self.enable()
        original,short,first,second=(x*20 for x in "abcd")
        for key in (original,short,first,second):
            self.finish(key)
        history={short:dict(source=original,parent=original,clip=1),first:dict(source=original),second:dict(source=original)}
        write(self.state/"redo-jobs.json",history)
        for day in range(4):
            with patch("time.time",return_value=time.time()+ap.DAY*day):
                self.run_scheduler()
        self.assertEqual([p.name for p in (self.state/"uploads").glob("*.sent")],[second+"-1.sent"])
        # A scene redone from an older version after the restart was asked for on purpose.
        history["e"*20]=dict(source=original,parent=original,clip=1)
        self.assertNotIn(("e"*20,None),ap.redo_holds(history))

    def test_redos_join_auto_upload_unless_the_scene_was_sent(self):
        source=self.inbox/"Show.S01E01.mp4"
        source.write_bytes(b"synthetic")
        original,first="a"*20,"b"*20
        restart=dict(source=original)
        short=dict(source=original,parent=original,clip=2)
        again=dict(source=original,parent=first,clip=1)
        write(self.state/"redo-jobs.json",{first:short})
        def session(redo):
            return ap.redo_admission(self.state,source,self.inbox,redo)
        self.assertIsNone(session(restart))
        self.enable()
        running=ap.configuration(self.state)["session"]
        for redo in (restart,short,again):
            self.assertEqual(session(redo),running)
        (self.state/"uploads").mkdir(exist_ok=True)
        for suffix in (".pending",".sent"):
            ledger=self.state/"uploads"/f"{original}-2{suffix}"
            write(ledger,{})
            self.assertEqual(session(restart),running)
            self.assertIsNone(session(short))
            self.assertIsNone(session(again))
            ledger.unlink()

    def test_activation_checks(self):
        for changed in [dict(confirm=False),dict(rights=False),dict(channel="other"),dict(perDay=0),dict(perDay=101),
                        dict(defaults=dict(self.policy["defaults"],privacy="private"))]:
            with self.assertRaises(prefs.Invalid):
                ap.enable(self.state,self.inbox,dict(self.policy,**changed))
        self.assertFalse(ap.status(self.state)["enabled"])
        self.verify.assert_not_called()

    def test_every_new_job_publishes(self):
        old=self.inbox/"old.mp4"
        old.write_bytes(b"in the library before auto-upload")
        self.finish("a"*20)
        self.enable()
        config=ap.configuration(self.state)
        # A file that was already waiting is admitted when its job starts.
        self.assertEqual(ap.admission(self.state,old),config["session"])
        fresh=self.inbox/"new.mp4"
        fresh.touch()
        self.assertEqual(ap.admission(self.state,fresh),config["session"])
        # Bundled samples never publish automatically.
        test=self.inbox/"renamed.mp4"
        test.write_bytes(Path("sample/Test.S01E01.mp4").read_bytes())
        self.assertIsNone(ap.admission(self.state,test))
        # A job finished before auto-upload was switched on stays manual.
        self.run_scheduler()
        self.send.assert_not_called()
        ap.disable(self.state)
        self.assertIsNone(ap.admission(self.state,fresh))

    def test_public_interval_and_metadata(self):
        self.enable()
        self.finish(count=2)
        self.run_scheduler()
        self.run_scheduler()
        self.send.assert_called_once()
        data=self.send.call_args.args[2]
        self.assertEqual((data["privacy"],data["category"]),("public","23"))
        self.assertEqual(data["tags"],"Series, Comedy, One tag")
        config=ap.configuration(self.state)
        with patch("time.time",return_value=ap.status(self.state)["next_at"]+1):
            self.run_scheduler()
            self.run_scheduler()
        self.assertEqual(self.send.call_count,2)
        self.assertEqual(len(list((self.state/"uploads").glob("*.sent"))),2)

    def test_daily_limit_is_spread_evenly(self):
        self.policy["perDay"]=4
        self.enable()
        self.finish(count=6)
        start=time.time()
        self.run_scheduler()
        self.assertEqual(self.send.call_count,1)
        self.assertEqual(ap.status(self.state)["gapMinutes"],360)
        # Nothing more until a quarter of the day has passed.
        with patch("time.time",return_value=start+ap.DAY/4-60):
            self.run_scheduler()
        self.assertEqual(self.send.call_count,1)
        for i in range(1,4):
            with patch("time.time",return_value=start+i*ap.DAY/4+5):
                self.run_scheduler()
                self.run_scheduler()
        self.assertEqual(self.send.call_count,4)
        self.assertEqual(ap.status(self.state)["channels"]["media"]["today"],4)

    def test_daily_limit_changes_without_restarting(self):
        with self.assertRaises(prefs.Invalid):
            ap.set_limit(self.state,10)
        self.enable()
        session=ap.configuration(self.state)["session"]
        for bad in (0,101,"10",2.5,True):
            with self.assertRaises(prefs.Invalid):
                ap.set_limit(self.state,bad)
        ap.set_limit(self.state,48)
        config=ap.configuration(self.state)
        self.assertEqual(config["session"],session)
        self.assertEqual(ap.status(self.state)["perDay"],48)
        self.assertEqual(ap.status(self.state)["gapMinutes"],30)

    def test_off_and_on_again_cannot_burst(self):
        self.enable()
        self.finish(count=3)
        self.run_scheduler()
        self.assertEqual(self.send.call_count,1)
        ap.disable(self.state)
        self.enable()
        self.run_scheduler()
        self.assertEqual(self.send.call_count,1)
        self.assertGreater(ap.status(self.state)["next_at"],time.time()+ap.DAY/25-60)
        self.assertEqual(ap.status(self.state)["channels"]["media"]["today"],1)

    def test_daily_cap_counts_the_last_24_hours(self):
        self.policy["perDay"]=2
        self.enable()
        ledger=self.state/"uploads"
        ledger.mkdir(exist_ok=True)
        now=time.time()
        for i,ago in enumerate((ap.DAY-100,ap.DAY/2+100)):
            write(ledger/f"{'c'*20}-{i}.sent",dict(channel="channel",started=now-ago))
        config=ap.configuration(self.state)
        recent=ap.recent_uploads(self.state,now)
        # Two uploads in the window: the next waits until the older one is 24 hours old.
        self.assertAlmostEqual(ap.next_slot(config,"media",recent),now+100,delta=1)
        self.assertEqual(recent.get("other"),None)

    def test_second_media_channel_never_gets_the_same_short(self):
        write(youtube.DIRECTORY/"media2-token.json",{})
        write(youtube.DIRECTORY/"media2-verified.json",dict(id="second",name="B"))
        with self.assertRaises(prefs.Invalid):
            ap.enable(self.state,self.inbox,dict(self.policy,includeSecond=True,secondChannel="wrong"))
        ap.enable(self.state,self.inbox,dict(self.policy,includeSecond=True,secondChannel="second"))
        status=ap.status(self.state)
        self.assertTrue(status["includeSecond"])
        self.assertEqual(set(status["channels"]),{"media","media2"})
        self.finish(count=3)
        start=time.time()
        self.run_scheduler()
        self.verify.assert_called_with(self.state,"channel","media")
        # Both channels start right away, one transfer per scheduler run.
        self.run_scheduler()
        self.verify.assert_called_with(self.state,"second","media2")
        self.assertEqual(self.send.call_count,2)
        self.run_scheduler()
        self.assertEqual(self.send.call_count,2)
        with patch("time.time",return_value=start+ap.DAY/25+10):
            self.run_scheduler()
        self.assertEqual(self.send.call_count,3)
        receipts=[read(p) for p in sorted((self.state/"uploads").glob("*.sent"))]
        self.assertEqual(len(receipts),3)
        self.assertEqual(sorted(r["channel"] for r in receipts),["channel","channel","second"])
        self.assertEqual(len({p.name for p in (self.state/"uploads").glob("*.sent")}),3)
        with self.assertRaises(prefs.Invalid):
            youtube.check_binding(self.state,dict(id="second"),"media")

    def test_third_media_channel_gets_its_own_slot(self):
        for name,cid in (("media2","second"),("media3","third")):
            write(youtube.DIRECTORY/f"{name}-token.json",{})
            write(youtube.DIRECTORY/f"{name}-verified.json",dict(id=cid,name=cid))
        with self.assertRaises(prefs.Invalid):
            ap.enable(self.state,self.inbox,dict(self.policy,includeThird=True,thirdChannel="wrong"))
        ap.enable(self.state,self.inbox,dict(self.policy,includeSecond=True,secondChannel="second",
                                               includeThird=True,thirdChannel="third"))
        status=ap.status(self.state)
        self.assertTrue(status["includeThird"])
        self.assertEqual(set(status["channels"]),{"media","media2","media3"})
        self.finish(count=3)
        start=time.time()
        for _ in range(4):
            self.run_scheduler()
        # All three start at once; a fourth run waits for the next slot.
        self.assertEqual(self.send.call_count,3)
        receipts=[read(p) for p in sorted((self.state/"uploads").glob("*.sent"))]
        self.assertEqual(sorted(r["channel"] for r in receipts),["channel","second","third"])
        with self.assertRaises(prefs.Invalid):
            youtube.check_binding(self.state,dict(id="third"),"media2")

    def test_each_channel_can_have_its_own_daily_limit(self):
        for name,cid in (("media2","second"),("media3","third")):
            write(youtube.DIRECTORY/f"{name}-token.json",{})
            write(youtube.DIRECTORY/f"{name}-verified.json",dict(id=cid,name=cid))
        ap.enable(self.state,self.inbox,dict(self.policy,includeSecond=True,secondChannel="second",
                                               includeThird=True,thirdChannel="third"))
        for bad in (dict(media=70,media2=15),dict(media=70,media2=20,media3=15),
                    dict(media=70,media2=15,media3=0),dict(media=70,media2=15,media3=15,other=1)):
            with self.assertRaises(prefs.Invalid):
                ap.set_limits(self.state,bad)
        ap.set_limits(self.state,dict(media=70,media2=15,media3=15))
        channels=ap.status(self.state)["channels"]
        self.assertEqual({k:c["perDay"] for k,c in channels.items()},dict(media=70,media2=15,media3=15))
        config=ap.configuration(self.state)
        self.assertAlmostEqual(ap.gap(config,"media"),ap.DAY/70)
        self.assertAlmostEqual(ap.gap(config,"media3"),ap.DAY/15)
        now=time.time()
        ledger=self.state/"uploads"
        ledger.mkdir(exist_ok=True)
        for i in range(15):
            write(ledger/f"{'e'*20}-{i}.sent",dict(channel="third",started=now-3600-i))
        recent=ap.recent_uploads(self.state,now)
        # Fifteen in 24 hours fills the third channel; the first still has room.
        self.assertGreater(ap.next_slot(config,"media3",recent),now+ap.DAY-3700)
        self.assertLessEqual(ap.next_slot(config,"media",recent),now)
        # One shared number again clears the split.
        ap.set_limit(self.state,20)
        self.assertEqual({c["perDay"] for c in ap.status(self.state)["channels"].values()},{20})

    def test_third_channel_alone_is_allowed(self):
        write(youtube.DIRECTORY/"media3-token.json",{})
        write(youtube.DIRECTORY/"media3-verified.json",dict(id="third",name="C"))
        ap.enable(self.state,self.inbox,dict(self.policy,includeThird=True,thirdChannel="third"))
        self.assertEqual(set(ap.status(self.state)["channels"]),{"media","media3"})

    def test_manual_upload_can_pick_the_second_channel(self):
        write(youtube.DIRECTORY/"media2-token.json",{})
        write(youtube.DIRECTORY/"media2-verified.json",dict(id="second",name="B"))
        self.finish(count=2)
        key="b"*20
        video,clip=d.clip_file(key,1)
        draft=prefs.validate(prefs.draft(self.state,key,1,clip),clip=True)
        youtube.send_one(self.state,key,1,video,draft,dict(confirm=True,channel="second",draft=draft,destination="media2"))
        self.assertEqual(read(self.state/"uploads"/f"{key}-1.sent")["destination"],"media2")
        with self.assertRaises(prefs.Invalid):
            youtube.send_one(self.state,key,1,video,draft,dict(confirm=True,channel="channel",draft=draft))
        with self.assertRaises(prefs.Invalid):
            youtube.send_one(self.state,key,2,d.clip_file(key,2)[0],draft,dict(confirm=True,channel="clips",draft=draft,destination="other"))

    def test_individual_hold(self):
        self.enable()
        self.finish()
        key="b"*20
        clip=d.clip_file(key,1)[1]
        self.assertEqual(d.episode(key,None,{})["clips"][0]["status"],"Scheduled")
        prefs.save_draft(self.state,key,1,prefs.draft(self.state,key,1,clip))
        self.assertEqual(d.episode(key,None,{})["clips"][0]["status"],"Local")
        self.run_scheduler()
        self.send.assert_not_called()

    def test_unknown_completion(self):
        self.enable()
        self.finish(count=2)
        self.send.side_effect=TimeoutError
        self.run_scheduler()
        self.run_scheduler()
        self.send.assert_called_once()
        self.assertFalse(ap.status(self.state)["enabled"])
        with self.assertRaises(prefs.Invalid):
            self.enable()

    def test_channel_change(self):
        self.enable()
        self.finish()
        write(youtube.DIRECTORY/"verified.json",dict(id="another"))
        self.run_scheduler()
        self.send.assert_not_called()
        self.assertFalse(ap.status(self.state)["enabled"])

    def test_generated_metadata(self):
        def judge(rows,choices):
            return [dict(id=0,score=97,title="Hello",description="A joke",genre="Comedy",tags=["comedy","#fun"])]
        pick=worker.select(dialogue(),42,judge)[0]
        self.assertEqual(pick["genre"],"Comedy")
        self.assertEqual(pick["tags"],["comedy","fun"])

    def test_nested_network_library_files_publish(self):
        tv=self.state.parent/"tv"
        movies=self.state.parent/"films"
        movies.mkdir()
        (tv/"Show"/"Season 1").mkdir(parents=True)
        existing=tv/"Show"/"Season 1"/"S01E01.mp4"
        existing.touch()
        with patch.dict("os.environ",TV_ROOT=str(tv),MOVIE_ROOT=str(movies)):
            self.enable()
            existing.write_bytes(b"finished copying")
            cfg=ap.configuration(self.state)
            cfg["started"]=1
            write(self.state/"autopilot.json",cfg)
            # Files already in the library publish once their job starts.
            self.assertEqual(ap.admission(self.state,existing,self.inbox),cfg["session"])
            (movies/"New (2025).mp4").touch()
            self.assertEqual(ap.admission(self.state,movies/"New (2025).mp4",self.inbox),cfg["session"])

    def test_switch_and_existing_queue_opt_in(self):
        old=self.inbox/"existing.mp4"
        old.touch()
        self.finish("a"*20)
        policy=dict(self.policy,includeQueue=True)
        self.assertEqual(d.mutate({"op":"autopilot"},policy).status_code,200)
        self.assertTrue(ap.status(self.state)["includeQueue"])
        self.assertTrue(ap.admission(self.state,old))
        self.run_scheduler()
        self.send.assert_not_called()
        self.finish(count=2)
        self.run_scheduler()
        self.send.assert_called_once()
        self.assertEqual(d.mutate({"op":"autopilot"},{"enabled":False}).status_code,200)
        self.assertFalse(ap.status(self.state)["enabled"])
        self.run_scheduler()
        self.send.assert_called_once()

    def test_shorts_from_removed_features_never_upload(self):
        # A leftover sign-in for the old clips channel must not matter either.
        write(youtube.DIRECTORY/"twitch-token.json",{})
        write(youtube.DIRECTORY/"twitch-verified.json",dict(id="clips",name="Clips"))
        self.enable()
        key="b"*20
        self.finish()
        path=self.out/key/"episode.json"
        saved=read(path)
        for origin,kind in (("pulse","news"),("twitch","twitch")):
            write(path,dict(saved,media=dict(origin=origin,kind=kind),clips=[dict(c,kind=kind) for c in saved["clips"]]))
            self.assertEqual(youtube.destination(read(path)),"retired")
            self.assertEqual(ap.enqueue(self.state,[f"{key}/1"],d.clip_file)["skipped"],{"download only":1})
            # Picked by hand before the feature was removed.
            ap.save_queue(self.state,[(key,1)])
            self.run_scheduler()
            self.assertEqual(d.episode(key,None,{})["clips"][0]["status"],"Local")
            ap.save_queue(self.state,[])
        self.send.assert_not_called()

    def test_session_that_included_clips_keeps_uploading_media(self):
        self.enable()
        write(self.state/"autopilot.json",dict(ap.configuration(self.state),includeTwitch=True,twitchChannel="clips",
                                               limits=dict(media=30,twitch=5)))
        (self.state/"twitch"/"library").mkdir(parents=True)
        self.assertEqual(set(ap.status(self.state)["channels"]),{"media"})
        self.finish()
        self.run_scheduler()
        self.send.assert_called_once()
        self.assertFalse(ap.configuration(self.state).get("stopped"))

    def test_legacy_activation_stays_off(self):
        write(self.state/"autopilot.json",dict(session="old"))
        self.assertFalse(ap.status(self.state)["enabled"])
