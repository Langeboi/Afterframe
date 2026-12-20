"""No network or model calls. Synthetic tracks exercise the actual FFmpeg path."""
from pathlib import Path
import tempfile
import os
import unittest
from unittest.mock import patch
import subprocess

from common import read,write
from render import FF,probe
import controller as c
import dashboard as d
import media
import subtitles
import worker
from test_pipeline import dialogue,judge


def lines():
    text=dialogue()
    blocks=[]
    for i in range(0,len(text),8):
        chunk=text[i:i+8]
        blocks.append(f"{i//8+1}\n00:00:{int(chunk[0][0]):02},000 --> 00:00:{int(chunk[0][0])+3:02},990\n"+
                      " ".join(w[2] for w in chunk)+"\n")
    return "\n".join(blocks)


class Media(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.tv=root/"tv"
        self.movies=root/"movies"
        self.tv.mkdir()
        self.movies.mkdir()
        env=dict(TV_ROOT=str(self.tv),MOVIE_ROOT=str(self.movies),LIBRARY_SCAN_SECONDS="0",
                 SETTLE_SECONDS="0",SUBTITLE_LANGUAGE="auto",UPLOAD_MODE="off")
        self.enterContext(patch.dict(os.environ,env))
        paths={}
        for name in ["INBOX","STATE","EXCHANGE","OUT"]:
            paths[name]=root/name
            paths[name].mkdir()
        for module in (c,d):
            self.enterContext(patch.multiple(module,**paths))
        if hasattr(c,"pulse"):
            write(c.STATE/"pulse-settings.json",dict(c.pulse.defaults(),enabled=False))
        self.enterContext(patch.object(d,"PAUSES",{}))
        if hasattr(worker,"SETTINGS"):
            self.enterContext(patch.dict(worker.SETTINGS,clear=True))

    def test_run_first_takes_over_from_active_job(self):
        names=["Alpha (2001).mp4","Bravo (2002).mp4","Charlie (2003).mp4"]
        for name in names:
            (self.movies/name).touch()
        keys=[c.identity(self.movies/n) for n in names]
        seen={}
        media.observe(c.INBOX,c.STATE,seen)
        order=[p.name for p,_,_ in media.queue(c.INBOX,c.STATE,seen,c.EXCHANGE)]
        running,target=order[0],order[-1]
        started=[]
        held=[]
        def process(path,key,item,admitted):
            started.append(path.name)
            if len(started)==1:
                # The owner presses Run first while this job is working.
                index=media.jobs(media.catalog(c.INBOX,c.STATE)["items"],media.revisions(c.STATE))
                target_key=next(k for k in keys if index[k]["relative"].endswith(target))
                media.prioritize(c.STATE,c.EXCHANGE,c.OUT,index,key=target_key,clear=False)
                held.append(admitted())
        with patch.object(c,"process",side_effect=process):
            c.tick(seen)
            self.assertEqual(started,[running])
            self.assertEqual(held,[False])
            c.tick(seen)
        self.assertEqual(started[:3],[running,target,running])

    def test_one_manual_title_during_pulse_hold(self):
        write(c.STATE/"pulse-settings.json",dict(c.pulse.defaults(),pulseFirst=True))
        self.enterContext(patch.object(c.pulse,"EXCHANGE",c.EXCHANGE))
        movie=self.movies/"Latest (2025).mp4"
        episode=self.tv/"Show.S01E01.mp4"
        for path in (movie,episode):
            path.touch()
        seen={}
        with patch.object(c,"process") as process:
            c.tick(seen)
            process.assert_not_called()
            self.assertEqual(len(seen),2)
            chosen=c.identity(episode)
            c.pulse.release_media(c.STATE,c.OUT,chosen)
            (c.EXCHANGE/"processing.pause").touch()
            c.tick(seen)
            process.assert_not_called()
            (c.EXCHANGE/"processing.pause").unlink()
            c.tick(seen)
            process.assert_called_once()
            self.assertEqual(process.call_args.args[1],chosen)
            (c.EXCHANGE/chosen).mkdir()
            write(c.EXCHANGE/chosen/"done.json",{})
            c.tick(seen)
            process.assert_called_once()
            self.assertFalse(c.pulse.status(c.STATE,c.OUT)["release"])
            c.pulse.release_media(c.STATE,c.OUT,"all")
            c.tick(seen)
            self.assertEqual(process.call_args.args[0],movie)

    def test_priority_and_identity(self):
        for folder in ["A/Season 1","B/Season 1"]:
            base=self.tv/folder
            base.mkdir(parents=True)
            file=base/"S01E02.mkv"
            file.touch()
            os.utime(file,(10000,10000))
        (self.tv/"A/Season 1/S01E02.nfo").write_text("<aired>2026-03-20</aired>")
        for y in (2014,2025):
            (self.movies/f"Film ({y}).1080p.mkv").touch()
        (self.movies/"extras").mkdir()
        (self.movies/"extras"/"Trailer.mp4").touch()
        (self.movies/"link.mp4").symlink_to(self.movies/"Film (2014).1080p.mkv")
        (self.movies/"Outside").symlink_to(self.tv,target_is_directory=True)
        result=list(media.queue(c.INBOX,c.STATE,{},c.EXCHANGE))
        self.assertEqual(len(result),4)
        self.assertEqual([x[2]["label"] for x in result],["A S01E02","Film (2025)","Film (2014)","B S01E02"])
        self.assertEqual(len({x[1] for x in result}),4)
        import json
        self.assertEqual([j["key"] for j in json.loads(d.snapshot(None).body)["jobs"]],[x[1] for x in result])

    def test_restart_reuses_stable_sources_only(self):
        src=self.tv/"Show.S01E01.mkv"
        src.touch()
        with patch.dict(os.environ,SETTLE_SECONDS="90"):
            self.assertFalse(list(media.queue(c.INBOX,c.STATE,{},c.EXCHANGE)))
            path=c.STATE/"media-index.json"
            index=read(path)
            index["items"][c.identity(src)]["observed"]-=100
            write(path,index)
            self.assertEqual(len(list(media.queue(c.INBOX,c.STATE,{},c.EXCHANGE))),1)
            src.write_bytes(b"still copying")
            self.assertFalse(list(media.queue(c.INBOX,c.STATE,{},c.EXCHANGE)))

    def test_settle_and_outage(self):
        self.movies.rmdir()
        source=self.tv/"Show.S03E12.mkv"
        source.touch()
        seen={}
        with patch.dict(os.environ,SETTLE_SECONDS="90"):
            self.assertFalse(list(media.queue(c.INBOX,c.STATE,seen,c.EXCHANGE)))
            seen[c.identity(source)]-=95
            self.assertEqual(len(list(media.queue(c.INBOX,c.STATE,seen,c.EXCHANGE))),1)
            source.write_bytes(b"file changed")
            self.assertFalse(list(media.queue(c.INBOX,c.STATE,seen,c.EXCHANGE)))
            self.assertEqual(read(c.STATE/"media-index.json")["roots"][-1]["errors"],1)
            with self.assertRaises(OSError):
                media.discover(c.INBOX,strict=True)

    def test_subtitle_speaker_breaks_survive_reuse(self):
        import focus
        srt="1\n00:00:00,000 --> 00:00:01,100\n- Look here\n- It's gone\n\n"+lines()
        # The sample starts at zero as well, so move the exchange into its own slot.
        srt=srt.replace("00:00:00,000 --> 00:00:03,990","00:00:01,200 --> 00:00:03,990")
        words=subtitles.words(srt,45)[:4]
        self.assertEqual([w[2] for w in words],["—Look","here","—It's","gone"])
        self.assertEqual(list(focus.phrases(words)),[(0,2),(2,4)])

    def test_filter_and_language(self):
        source=self.tv/"Example.S01E01.mp4"
        source.touch()
        for suffix in ("en.forced","en.commentary","da","en","en.sdh"):
            source.with_suffix("."+suffix+".srt").write_text(lines() if suffix!="en" else "invalid")
        tracks=subtitles.candidates(source,[],"eng")
        self.assertEqual(len(tracks),2)
        with patch.dict(os.environ,SUBTITLE_LANGUAGE="en"):
            words,kind=subtitles.reuse(source,{},45,"test")
            self.assertTrue(words)
            self.assertEqual(kind,"Sidecar · en")
        with patch.dict(os.environ,SUBTITLE_LANGUAGE="off"):
            self.assertEqual(subtitles.reuse(source,{},45,"test"),(None,"Whisper"))
        self.assertEqual(subtitles.reuse(source,{},2700,"test"),(None,"Whisper"))

    def test_english_subtitles_follow_selected_audio_even_if_first_track_is_danish(self):
        src=self.movies/"Clock.mkv"
        src.touch()
        for code in ("da","en"):
            src.with_suffix("."+code+".srt").write_text(lines())
        data=dict(streams=[dict(codec_type="audio",tags=dict(language="dan")),
                           dict(codec_type="audio",tags=dict(language="eng"))])
        with patch.dict(os.environ,SUBTITLE_LANGUAGE="da"):
            _,method=subtitles.reuse(src,data,45,"test",english=True)
            self.assertEqual(method,"Sidecar · en")
        with patch.dict(os.environ,SUBTITLE_LANGUAGE="off"):
            self.assertEqual(subtitles.reuse(src,data,45,"test",english=True),(None,"Whisper"))

    def test_embedded(self):
        sub=self.tv/"unrelated.srt"
        sub.write_text(lines())
        src=self.movies/"Clock (2025).mkv"
        subprocess.run(FF+["-f","lavfi","-i","color=size=64x64:rate=1:duration=45","-i",str(sub),
            "-map","0:v","-map","1:s","-metadata:s:s:0","language=eng","-c:s","srt",str(src)],check=True)
        words,method=subtitles.reuse(src,probe(src),45,"test")
        self.assertEqual(method,"Embedded · en")
        self.assertEqual(words[0][2],"I")
        self.assertTrue(all(x[1]<=y[0] for x,y in zip(words,words[1:])))

    @unittest.skipUnless(os.getenv("SMOKE"),"set SMOKE=1 to run FFmpeg")
    def test_movie_subtitle_render(self):
        source=self.movies/"Clock (2025).mp4"
        subprocess.run(FF+["-f","lavfi","-i","color=size=480x270:rate=24:duration=45",
             "-f","lavfi","-i","sine=frequency=300:duration=45","-c:v","libx264","-c:a","aac","-metadata:s:a:0","language=eng",str(source)],check=True)
        source.with_suffix(".en.srt").write_text(lines())
        key=c.identity(source)
        job=c.EXCHANGE/key
        if hasattr(worker,"run_speech"):
            self.enterContext(patch.dict(worker.PROFILE,encoder="x264",speech="tiny",device="cpu"))
            self.enterContext(patch.object(worker,"run_speech",side_effect=AssertionError))
            self.enterContext(patch.dict(os.environ,RANKING="lightweight"))
        else:
            self.enterContext(patch.object(worker,"transcribe",side_effect=AssertionError))
            self.enterContext(patch.object(worker,"ask",side_effect=judge))
        c.tick({})
        self.assertFalse((job/"speech.flac").exists())
        self.assertEqual(read(job/"request.json")["transcript"],"Sidecar · en")
        if hasattr(worker,"scan"):
            self.assertFalse(worker.ready(job,"speech"))
            self.assertTrue(worker.ready(job,"ranker"))
            worker.scan("ranker",c.EXCHANGE)
            c.tick({})
        manifest=read(c.OUT/key/"episode.json")
        self.assertEqual(manifest["media"]["kind"],"movie")
        self.assertIn("Clock (2025)",manifest["clips"][0]["title"])
        self.assertIn("#MovieClips",manifest["clips"][0]["description"])
        self.assertTrue((job/"done.json").is_file())

    def test_legacy_dub_replanned_and_partial_render_not_published(self):
        src=self.movies/"Clock (2025).mkv"
        src.touch()
        key=c.identity(src)
        job=c.EXCHANGE/key
        job.mkdir()
        staging=c.OUT/("."+key)
        staging.mkdir()
        old="01-Danish.mp4"
        (staging/old).write_bytes(b"unfinished dub")
        write(c.STATE/f"{key}.json",dict(duration=60,kind="movie",transcript="Sidecar · da"))
        write(job/"render-progress.json",dict(clips=[dict(file=old)]))
        write(job/"request.json",{})
        write(job/"words.json",[[0,.5,"Danish"]])
        write(job/"plan.json",[])
        src.with_suffix(".en.srt").write_text(lines())
        data=dict(streams=[dict(codec_type="audio",tags=dict(language="dan")),
                           dict(codec_type="audio",tags=dict(language="eng"))])
        def new_plan(folder,*args):
            self.assertEqual(read(folder/"words.json")[0][2],"I")
            write(folder/"plan.json",[dict(start=0,end=35,title="English",description="Test",
                                            words=[[0,.25,"Hello"]])])
        def encode(source,path,clip,*args):
            self.assertEqual(clip["audio"],1)
            path.write_bytes(b"english")
        with patch.object(c,"probe",return_value=data),patch.object(worker,"analyze",side_effect=new_plan), \
             patch.object(c,"render",side_effect=encode), \
             patch.object(c,"thumbnail"),patch.object(c.caption_sync,"review",return_value=([[0,.25,"Hello"]],dict(status="checked"))):
            c.process(src,key)
        self.assertEqual([x.name for x in (c.OUT/key).glob("*.mp4")],["01-English.mp4"])

    def test_redo_selected_short_keeps_siblings_and_ledger(self):
        src=self.tv/"Harbor.S01E01.mkv"
        src.touch()
        key=c.identity(src)
        job=c.EXCHANGE/key
        job.mkdir()
        write(job/"done.json",dict(clips=2))
        original=c.OUT/key
        original.mkdir()
        clips=[dict(start=i,end=i+35,title="Moment",description="Test",file=f"{i}.mp4",
                    words=[[i+.1,i+.4,"Hello"]]) for i in (0,45)]
        for clip in clips:
            (original/clip["file"]).write_bytes(b"old")
        write(original/"episode.json",dict(source=src.name,clips=clips))
        ledger=c.STATE/"uploads"/f"{key}-2.sent"
        draft=c.STATE/"drafts"/f"{key}-2.json"
        for path in (ledger,draft):
            path.parent.mkdir()
            write(path,dict(title="Saved"))
        write(c.STATE/"processing.json",dict(captionLead=190))
        media.catalog(c.INBOX,c.STATE,refresh=True)
        def redo():
            return d.mutate(dict(op="redo"),dict(scope="short",key=key,clip=2,confirm=f"short/{key}/2"))
        self.assertEqual(redo().status_code,400)
        write(job/"plan.json",clips)
        self.assertEqual(redo().status_code,202)
        self.assertEqual(redo().status_code,400)
        [(path,new,item)]=list(media.queue(c.INBOX,c.STATE,{},c.EXCHANGE))
        self.assertNotEqual(key,new)
        data=dict(format=dict(duration=100),streams=[dict(codec_type="audio",tags=dict(language="eng"))])
        def encode(source,path,clip,*args):
            self.assertEqual(clip["captionLead"],190)
            path.write_bytes(b"new")
        with patch.object(c,"probe",return_value=data),patch.object(worker,"analyze",side_effect=AssertionError), \
             patch.object(c,"render",side_effect=encode) as render,patch.object(c,"thumbnail"), \
             patch.object(c.autopilot,"admission",side_effect=AssertionError), \
             patch.object(c.caption_sync,"review",return_value=(clips[1]["words"],dict(status="checked"))):
            c.process(path,new,item)
        render.assert_called_once()
        manifest=read(c.OUT/new/"episode.json")
        self.assertIsNone(manifest["session"])
        self.assertEqual(len(manifest["clips"]),1)
        self.assertEqual(read(c.EXCHANGE/new/"plan.json"),clips[1:])
        self.assertEqual(read(job/"plan.json"),clips)
        self.assertEqual([p.read_bytes() for p in original.glob("*.mp4")],[b"old",b"old"])
        for path in (ledger,draft):
            self.assertEqual(read(path),dict(title="Saved"))
        self.assertFalse(list(media.queue(c.INBOX,c.STATE,{},c.EXCHANGE)))
        # A removed single-clip request must not lock the entire episode.
        self.assertEqual(redo().status_code,202)
        [(_,removed,_)]=list(media.queue(c.INBOX,c.STATE,{},c.EXCHANGE))
        self.assertEqual(d.mutate(dict(op="skip"),dict(scope="video",key=removed)).status_code,200)
        restart=dict(scope="episode",key=key,confirm=f"episode/{key}/1")
        self.assertEqual(d.mutate(dict(op="redo"),restart).status_code,202)
        [(path,fresh,item)]=list(media.queue(c.INBOX,c.STATE,{},c.EXCHANGE))
        self.enterContext(patch.object(subtitles,"reuse",return_value=(dialogue(),"Sidecar · en")))
        def analyze(folder,*args):
            self.assertTrue((folder/"words.json").exists())
            write(folder/"plan.json",clips[:1])
        with patch.object(c,"probe",return_value=data),patch.object(worker,"analyze",side_effect=analyze) as rank, \
             patch.object(c,"render",side_effect=encode),patch.object(c,"thumbnail"), \
             patch.object(c.caption_sync,"review",return_value=(clips[0]["words"],dict(status="checked"))):
            c.process(path,fresh,item)
        rank.assert_called_once()
        self.assertEqual(read(c.EXCHANGE/fresh/"plan.json"),clips[:1])
        self.assertIsNone(read(c.OUT/fresh/"episode.json")["session"])
        self.assertTrue((c.OUT/new/"episode.json").exists())
        self.assertFalse(list(media.queue(c.INBOX,c.STATE,{},c.EXCHANGE)))

    def test_bad_input_records_error_and_moves_on(self):
        bad=self.movies/"Broken (2026).mp4"
        bad.touch()
        with patch.object(c,"process",side_effect=ValueError("test")) as process:
            c.tick({})
            c.tick({})
        self.assertEqual(process.call_count,1)
        self.assertTrue((c.STATE/f"{c.identity(bad)}.error.json").is_file())

    def test_undated_episode_order(self):
        latest=self.tv/"Show.S02E10.mkv"
        latest.touch()
        os.utime(latest,(1234,1234))
        (self.tv/"Show.S01E03.mkv").touch()
        queued=list(media.queue(c.INBOX,c.STATE,{},c.EXCHANGE))
        self.assertEqual(queued[0][0].name,"Show.S01E03.mkv")
        write(c.STATE/"processing.json",dict(episodeOrder="newest"))
        self.assertEqual(next(media.queue(c.INBOX,c.STATE,{},c.EXCHANGE))[0],latest)

    def test_pilot_before_recent_episode_and_specials(self):
        for season,episode in [(1,10),(0,1),(2,1),(1,1),(1,2)]:
            folder=self.tv/"Show"/f"Season {season}"
            folder.mkdir(parents=True,exist_ok=True)
            file=folder/f"S{season:02d}E{episode:02d}.mp4"
            file.touch()
            file.with_suffix(".nfo").write_text(f"<aired>202{season}-01-01</aired>")
        def order(first=""):
            return list(media.queue(c.INBOX,c.STATE,{},c.EXCHANGE,first))
        jobs=order()
        self.assertEqual([p.stem for p,_,_ in jobs],["S01E01","S01E02","S01E10","S02E01","S00E01"])
        self.assertEqual(order(jobs[2][1])[0][0],jobs[2][0])
        (c.EXCHANGE/jobs[0][1]).mkdir()
        write(c.EXCHANGE/jobs[0][1]/"done.json",dict(clips=2))
        self.assertEqual(order()[0][0],jobs[1][0])

    def test_pacing_rules(self):
        dense=dialogue()
        self.assertIsNotNone(worker.pacing(dense))
        paused=[[a+(2 if a>1 else 0),b+(2 if a>1 else 0),word] for a,b,word in dense]
        self.assertIsNone(worker.pacing(paused))
        paused=[[a+(4 if a>12 else 0),b+(4 if a>12 else 0),word] for a,b,word in dense]
        self.assertIsNone(worker.pacing(paused))
