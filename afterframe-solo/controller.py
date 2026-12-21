"""Single-host Afterframe Solo processor."""
import caption_sync
import feedback
import resources
import worker
import media
import subtitles
import short_metadata
import screening
import os
import threading
import tempfile
import story_arc
import hashlib
from pathlib import Path
import re
import subprocess
import time
import telemetry as t

from common import EXCHANGE, clean, number, read, write
from render import FF, probe, render, tighten, verify_output
import preferences
import pulse
import autopilot

INBOX = Path(os.getenv("INBOX", "/inbox"))
OUT = Path(os.getenv("OUTPUT", "/finished"))
STATE = Path(os.getenv("STATE", "/state"))


def identity(path):
    return media.identity(path,INBOX)


def episode(path):
    name = re.sub(r"[._]+", " ", path.stem)
    match = re.search(r"(?i)\bS\d{1,3}E\d{1,4}\b", name)
    return clean(name[:match.end()] if match else name, 80)


def validate(plan, duration):
    if not isinstance(plan, list) or not 1 <= len(plan) <= 10:
        raise ValueError("Invalid clip count")
    intervals = []
    for c in plan:
        a, b = number(c["start"]), number(c["end"])
        story="segments" in c
        if not (0 <= a < b <= duration and 30 <= b-a <= (story_arc.STORY_LIMIT if story else 120)+.000001):
            raise ValueError("Invalid interval")
        spans=c.get("segments",[[a,b]])
        if story and (a!=0 or not isinstance(spans,list) or not 1<=len(spans)<=7):
            raise ValueError("Invalid story")
        previous=-1
        length=0
        for x,y in spans:
            if not (0<=number(x)<number(y)<=duration and previous<x):
                raise ValueError("Invalid story sequence")
            if any(x<end and y>start for start,end in intervals):
                raise ValueError("Overlapping scenes")
            previous=y
            length+=y-x
            intervals.append((x,y))
        if abs(length-(b-a))>.001:
            raise ValueError("Invalid story length")
        if not isinstance(c["words"], list) or not 1 <= len(c["words"]) <= (900 if story else 600):
            raise ValueError("Missing or excessive captions")
        last = a
        for word in c["words"]:
            start, end, text = word
            if not last <= number(start) < number(end) <= b:
                raise ValueError("Invalid word timing")
            last = start
            word[2] = clean(text, 60)
        c["title"] = clean(c["title"], 64)
        if "hook" in c:
            c["hook"] = clean(c["hook"], 40) if isinstance(c["hook"], str) else ""
        if "hashtags" in c:
            c["hashtags"] = [clean(x, 32) for x in c["hashtags"][:4] if isinstance(x, str)] if isinstance(c["hashtags"], list) else []
        c["description"] = clean(c["description"], 600)
        if not c["title"] or not c["description"]:
            raise ValueError("Empty metadata")
    return plan


def thumbnail(source, key, index, seconds):
    """Derive a small local still from the source. Never block a render on a poster."""
    folder = STATE/"thumbnails"
    name = folder/f"{key}-{index}.jpg"
    try:
        folder.mkdir(exist_ok=True)
        if not index and name.is_file():
            return
        temp = name.with_suffix(".part.jpg")
        subprocess.run(FF + ["-ss", str(seconds), "-i", str(source), "-map", "0:V:0", "-frames:v", "1",
                             "-vf", "scale=640:360:force_original_aspect_ratio=increase,crop=640:360,setsar=1",
                             "-q:v", "4", "-update", "1", str(temp)],
                       timeout=30, check=True, stderr=subprocess.PIPE)
        temp.replace(name)
    except (OSError, subprocess.SubprocessError) as exc:
        t.event("Preview unavailable", key, "warn", clip=index, **t.describe(exc))


def media_allowed(key=None):
    if (EXCHANGE/"processing.pause").exists():
        return False
    reason=pulse.hold_reason(STATE,OUT,key=key)
    if reason:
        if t.current.get("stage")!=reason:
            t.stage(reason,pulse_hold=True)
        return False
    if t.current.get("pulse_hold"):
        t.stage("Idle")
    return True


def encode_clip(source, destination, c, series, index):
    try:
        render(source, destination, c, series, index)
    except (subprocess.CalledProcessError, ValueError) as exc:
        if resources.PROFILE.get("encoder","x264")=="x264":
            raise
        t.event("Hardware render failed. Retrying in software",level="warn",**t.describe(exc))
        resources.PROFILE["encoder"]="x264"
        render(source, destination, c, series, index)


def process(source, key, item=None, admitted=None):
    job = EXCHANGE/key
    if job.is_symlink() or (job/"speech.flac").is_symlink():
        raise ValueError("Unexpected symlink in exchange")
    final = OUT/key
    if final.exists():
        if job.is_dir() and not (job/"done.json").exists():
            write(job/"done.json", {"clips": len(read(final/"episode.json")["clips"])})
        if job.is_dir():
            (job/"speech.flac").unlink(missing_ok=True)
        return
    job.mkdir(exist_ok=True)
    if (job/"done.json").exists():
        return  # the owner moved a completed folder
    # Keep one active-time clock per source. Carry work across holds and retries,
    # never the idle interval between attempts. Verified clips survive a hard restart.
    timer=job/"runtime.json"
    previous=read(timer)["seconds"] if timer.is_file() else 0
    checkpoint=job/"render-progress.json"
    if checkpoint.is_file():
        saved=read(checkpoint).get("clips",[])
        if saved:
            previous=max(previous,saved[-1].get("elapsed_s",0))
    write(timer,dict(seconds=previous,since=time.time()))
    started=time.monotonic()-previous
    try:
        produce(source,key,item,admitted,job,final,started)
    finally:
        if not (job/"done.json").exists():
            write(timer,dict(seconds=round(time.monotonic()-started,2)))


def apply_settings(key):
    settings=preferences.pipeline(STATE)
    # Queue order and storage housekeeping do not invalidate verified clips.
    settings.pop("episodeOrder",None)
    settings.pop("deleteUploaded",None)
    worker.SETTINGS.update(settings)
    for name in ("model","speech"):
        field="llm" if name=="model" else name
        chosen=settings[name]
        if chosen!="auto":
            resources.PROFILE[field]=chosen
        elif field in resources.AUTOMATIC:
            resources.PROFILE[field]=resources.AUTOMATIC[field]
    try:
        taste=feedback.summary(STATE,OUT,settings["score"])
    except OSError as exc:
        taste=dict(score=settings["score"],kept=[],deleted=[])
        t.event("Could not read Short feedback",level="warn",**t.describe(exc))
    worker.SETTINGS["taste"]=taste
    if taste["score"]!=settings["score"]:
        t.event("Minimum score adjusted from your feedback",key,configured=settings["score"],learned=taste["score"])
    t.event("Processing settings applied",key,style=settings["style"],ranking=settings["ranking"],limit=settings["limit"],
            minimum=settings["minimum"],maximum=settings["maximum"],contextMax=settings["contextMax"],storyMax=settings["storyMax"],storyClips=settings["storyClips"],score=settings["score"])
    return settings


def inspect_source(source,key,item,redo):
    """Record the source's duration and queue metadata once. Returns (info, probe data or None)."""
    local = STATE/f"{key}.json"
    probe_data=None
    if not local.exists():
        t.stage("Inspecting media", key)
        probe_data=probe(source)
        duration = number(float(probe_data["format"]["duration"]))
        if duration < 30:
            raise ValueError("Video too short")
        if item is None:
            item=media.metadata(source,*media.location(source,INBOX),source.stat())
        info=dict(item,file=source.name,duration=duration)
        info["session"]=None if redo else autopilot.admission(STATE,source,INBOX)
        write(local,info)
        thumbnail(source, key, 0, duration * .23)
    return read(local),probe_data


def choose_audio(source,key,job,info,probe_data,settings):
    """Pick the English dialogue track once and drop work made from another track."""
    if "englishAudio" not in info:
        t.stage("Inspecting media",key,phase="Selecting English audio")
        probe_data=probe_data or probe(source)
        audio,method=subtitles.english_audio(source,probe_data,info["duration"],settings["pull"])
        if audio is None:
            raise ValueError("No English dialogue track found. Check the audio language tags and commentary flags.")
        # A legacy plan may contain dialogue from a dub. Keep it only when the old
        # first track and the transcript are both known to match the new selection.
        if audio!=0 or info.get("transcript") not in ("Whisper","Embedded · en","Sidecar · en"):
            for stale in ("request.json","words.json","speech.flac","plan.json","audio.json"):
                (job/stale).unlink(missing_ok=True)
        info.update(englishAudio=audio,audioSelection=method)
        write(STATE/f"{key}.json",info)
    t.event("Selected English audio",key,track=info["englishAudio"]+1,language="en",method=info["audioSelection"])
    return probe_data


def reuse_scene(key,job,info,redo):
    # Copy the untrimmed selection. Caption timing and the mix are rebuilt later.
    parent=EXCHANGE/redo["parent"]/"plan.json"
    if parent.parent.is_symlink() or parent.is_symlink() or not parent.is_file():
        raise ValueError("Original edit plan unavailable. Restart this episode instead.")
    plan=validate(read(parent),info["duration"])
    write(job/"plan.json",[plan[redo["clip"]-1]])
    info["transcript"]="Saved scene"
    write(STATE/f"{key}.json",info)
    t.event("Reusing selected scene",key,clip=redo["clip"],original=redo["parent"])


def prepare_transcript(source,key,job,info,probe_data,original):
    """Reuse English subtitles or extract speech for Whisper, then publish the request marker."""
    t.stage("Checking subtitles",key)
    transcript,method=subtitles.reuse(source,probe_data or probe(source),info["duration"],key,english=True)
    if transcript:
        write(job/"words.json",transcript)
    else:
        # A crash before publishing a request may leave an uncommitted subtitle transcript.
        (job/"words.json").unlink(missing_ok=True)
        t.stage("Extracting audio", key, duration_s=info["duration"])
        subprocess.run(FF + ["-i", str(source), "-map", f"0:a:{info['englishAudio']}", "-ac", "1", "-ar", "16000",
                             "-af", "aresample=async=1:first_pts=0", "-sample_fmt", "s16", str(job/"speech.flac")],
                       check=True, stderr=subprocess.PIPE)
        t.finished("Audio ready", size_bytes=(job/"speech.flac").stat().st_size)
    if identity(source) != original:
        raise ValueError("File changed during extraction")
    info["transcript"]=method
    write(STATE/f"{key}.json",info)
    # Request is the ready marker. Never expose a partially written transcript.
    write(job/"request.json",{k:v for k,v in info.items() if k not in ("session","relative")})


def render_checkpoint(job,staging,settings):
    """Persist only verified clips. A changed plan or editing settings invalidates the checkpoint."""
    checkpoint=job/"render-progress.json"
    digest=hashlib.sha256((job/"plan.json").read_bytes()).hexdigest()
    progress=read(checkpoint) if checkpoint.is_file() else {}
    if progress and (progress.get("plan")!=digest or progress.get("settings")!=settings):
        # Remove only unpublished renders owned by this checkpoint. An older title
        # can otherwise leave a second unfiltered MP4 in the published episode folder.
        for old in progress.get("clips",[]):
            if re.fullmatch(r"(?:0[1-9]|10)-[\w-]*\.mp4",old.get("file","")):
                (staging/old["file"]).unlink(missing_ok=True)
        checkpoint.unlink(missing_ok=True)
        progress={}
    return checkpoint,digest,progress


def render_clip(source,key,c,index,total,settings,series,staging,name,started):
    """Render, caption-check and verify one clip. Returns (caption entry, metadata entry)."""
    rendering=time.monotonic()
    t.clip_progress(1,"Planning cuts")
    with tempfile.TemporaryDirectory(dir=staging) as tmp:
        working=source
        if c.get("segments"):
            t.clip_progress(2,f"Joining {len(c['segments'])} scenes")
            working=Path(tmp)/"story.mkv"
            story_arc.assemble(source,c["segments"],working,c["audio"])
            c["audio"]=0  # The assembled intermediate contains only English.
        c["_source"]=c.copy()
        tighten(working,c,settings["minimum"])
        t.clip_progress(4,"Framing shots")
        encode_clip(working,staging/name,c,series,index)
        t.clip_progress(62,"Checking speech")
        timed,sync=caption_sync.review(staging/name,c["words"],c["start"],c["end"],pull=settings["pull"])
        heard=sync.pop("heard_profanity",[])
        c["words"]=timed
        if sync["status"]=="aligned" and c["captions"]:
            t.clip_progress(74,"Correcting captions")
            reference=caption_sync.samples(staging/name)
            c["_correcting"]=True
            encode_clip(working,staging/name,c,series,index)
            t.clip_progress(98,"Verifying audio")
            caption_sync.verify(reference,staging/name,sync)
        if settings["profanity"]:
            spans=screening.windows(timed,c["start"],c["end"]-c["start"],heard)
            if spans:
                t.clip_progress(98,"Bleeping speech")
                screening.bleep(staging/name,spans)
                verify_output(probe(staging/name),c["_output_length"])
            timed=screening.masked_words(timed)
            t.event("Language filter complete",clip=index,bleeps=spans)
            if c.get("edit"):
                c["edit"]["bleeps"]=spans
    if c["captions"]:
        sync["lead_ms"]=c["captionLead"]
    t.event("Caption timing checked",clip=index,level="info" if sync["status"] in ("aligned","checked") and not sync.get("partial") else "warn",**sync)
    caption=dict(start=c["start"],words=timed,max_chars=20 if c["style"]=="poster" else 30)
    t.clip_progress(99,"Saving Short")
    render_s=round(time.monotonic()-rendering,2)
    thumbnail(staging/name, key, index, 3)
    elapsed=round(time.monotonic()-started,2)
    t.event("Clip verified",key,clip=index,total=total,render_s=render_s,
            elapsed_s=elapsed,size_bytes=(staging/name).stat().st_size)
    entry=dict(**short_metadata.publication(c,series),elapsed_s=elapsed,sync=sync,
               edit=c.get("edit"),style=settings["style"],kind=c["kind"],
               genre=c.get("genre","Entertainment"),series=series,file=name,render_s=render_s,
               score=c.get("score"),pace=c.get("pace"),
               start=c["start"], end=c["start"]+c["_output_length"] if "_output_length" in c else c["end"])
    return caption,entry


def produce(source,key,item,admitted,job,final,started):
    settings=apply_settings(key)
    redo=(item or {}).get("redo",{})
    original=redo.get("source",key)
    info,probe_data=inspect_source(source,key,item,redo)
    if admitted and not admitted():
        return
    probe_data=choose_audio(source,key,job,info,probe_data,settings)
    audio=info["englishAudio"]
    if redo.get("clip") and not (job/"plan.json").exists():
        reuse_scene(key,job,info,redo)
    if not redo.get("clip") and not (job/"request.json").exists():
        prepare_transcript(source,key,job,info,probe_data,original)
    if not (job/"plan.json").exists():
        if admitted and not admitted():
            return
        if worker.analyze(job,admitted,source) is False:
            return
    t.stage("Checking edit plan", key)
    plan = validate(read(job/"plan.json"), info["duration"])
    series = info.get("label") or episode(source)
    if settings["profanity"]:
        series=screening.mask(series)
    staging = OUT/f".{key}"
    if staging.is_symlink():
        raise ValueError("Unexpected link in render staging")
    staging.mkdir(exist_ok=True)
    checkpoint,digest,progress=render_checkpoint(job,staging,settings)
    previous=progress.get("clips",[])
    metadata,captions = [],[]
    for index, c in enumerate(plan, 1):
        if admitted and not admitted():
            t.event("Media held at clip boundary",key,completed=len(metadata))
            return
        c["kind"]=info.get("kind","tv")
        c["audio"]=audio
        c.update(style=settings["style"], brand=settings["brand"], captions=settings["captions"],
                 fade=settings["fade"],soundtrack=settings["soundtrack"],captionLead=settings["captionLead"])
        # Mirroring changes how a familiar scene looks. Close and Focus flip back and forth
        # every 3rd or 4th cut; "alternate" does that on every other Short.
        c["mirror"]=settings["mirror"]=="always" or (settings["mirror"]=="alternate" and index%2==1)
        c["framing"]=settings["framing"]
        c["profanity"]=settings["profanity"]
        if c["profanity"]:
            screening.clean_copy(c)
        t.stage("Rendering", key, clip=index, total=len(plan), start_s=c["start"], end_s=c["end"])
        slug = re.sub(r"[^\w]+", "-", c["title"]).strip("-")
        name = f"{index:02}-{slug}.mp4"
        if index<=len(previous) and previous[index-1]["file"]==name and (staging/name).is_file():
            saved=progress.get("captions",[])
            captions.append(saved[index-1] if index<=len(saved) else dict(start=c["start"],words=c["words"]))
            metadata.append(previous[index-1])
            t.event("Reusing verified clip",key,clip=index)
            continue
        caption,entry=render_clip(source,key,c,index,len(plan),settings,series,staging,name,started)
        captions.append(caption)
        metadata.append(entry)
        write(checkpoint,dict(plan=digest,settings=settings,total=len(plan),clips=metadata,captions=captions))
    if admitted and not admitted():
        return
    if identity(source) != original:
        raise ValueError("File changed during render")
    publish_episode(source,key,job,final,staging,checkpoint,info,plan,metadata,captions,started)


def publish_episode(source,key,job,final,staging,checkpoint,info,plan,metadata,captions,started):
    elapsed=round(time.monotonic()-started,2)
    t.progress(99,phase="Saving media",clipPercent=100)
    write(job/"caption-plan.json",captions)
    write(staging/"episode.json", dict(source=source.name, media={k:info[k] for k in ("kind","label","origin","priority","date","basis","transcript","englishAudio","audioSelection") if k in info}, session=info.get("session"), clips=metadata,elapsed_s=elapsed))
    staging.rename(final)
    checkpoint.unlink(missing_ok=True)
    write(job/"done.json", {"clips": len(plan), "elapsed_s":elapsed})
    (job/"speech.flac").unlink(missing_ok=True)
    t.event("Media complete", key, clips=len(plan),elapsed_s=elapsed)


def tick(seen):
    if (EXCHANGE/"processing.pause").exists():
        return
    target=pulse.media_release(STATE,pulse.local_time(pulse.config(STATE)))
    first=target if target!="all" else ""
    if not media_allowed(first):
        # Keep the library visible and observe file stability even during a Pulse hold.
        media.observe(INBOX,STATE,seen)
        return
    lane=media.priority(STATE)
    for path,key,item in media.queue(INBOX,STATE,seen,EXCHANGE,first):
        try:
            if not media_allowed(key):
                return
            # The queue order was taken when this pass began. If the priority lane
            # changed since then, start over so the new order applies right away.
            if media.priority(STATE)!=lane:
                return
            def admitted():
                return (not media.skipped(key,item,media.exclusions(STATE)) and media_allowed(key)
                        and not overtaken(key,lane))
            if not admitted():
                continue
            process(path,key,item,admitted)
            if not media_allowed(key):
                return
            if (OUT/key).exists():
                return True
            if media.priority(STATE)!=lane:
                return
        except Exception as exc:
            progress=t.current if t.current.get("job")==key else {}
            reason=t.failure("Media processing failed",exc,key,label=item.get("label",path.name))
            write(STATE/f"{key}.error.json",dict(source=path.name,progress=progress,reason=reason))
        finally:
            if t.current.get("job"):
                t.stage("Idle")


OVERTAKEN={}


def overtaken(key,lane):
    """Run first on another title takes over at the active job's next safe point.
    Verified clips, the transcript and the edit plan stay, so the job resumes later."""
    now=media.priority(STATE)
    if now["jump"]==lane["jump"] or key in now["front"]:
        return False
    if t.current.get("job")==key and OVERTAKEN.get(key)!=now["jump"]:
        OVERTAKEN[key]=now["jump"]
        t.event("Paused for Run first",key,next=now["front"][0] if now["front"] else "")
    return True


def dispatch(seen):
    if os.getenv("PULSE_ONLY")=="1":
        return pulse.tick(STATE,OUT)
    if pulse.config(STATE)["pulseFirst"]:
        pulse.tick(STATE,OUT)
        return tick(seen)
    # Share one GPU at episode boundaries. An explicit request takes the next
    # slot. A scheduled attempt gets a turn after media, even with a backlog.
    if (STATE/"pulse-request.json").is_file() and pulse.tick(STATE,OUT):
        return
    finished=tick(seen)
    if (EXCHANGE/"processing.pause").exists():
        return
    # During the initial scan the whole library may still be settling. Don't
    # let a catch-up edition seize the GPU before the first eligible episode.
    if not finished and seen and time.monotonic()-min(seen.values())<int(os.getenv("SETTLE_SECONDS","90")):
        return
    pulse.tick(STATE,OUT)


def purge_short(state,out,request):
    # The dashboard has read-only access to output. Only unlink the exact requested file.
    match=re.fullmatch(r"purge-([a-f0-9]{20})-([1-9]|10)\.json",request.name)
    if not match or request.is_symlink():
        raise ValueError("Invalid deletion request")
    key,n=match[1],int(match[2])
    marker=media.deleted(state,key,n)
    folder=out/key
    manifest=folder/"episode.json"
    if marker.is_symlink() or folder.is_symlink() or manifest.is_symlink():
        raise ValueError("Unexpected deletion link")
    if not marker.is_file():
        return
    record=read(marker)
    clips=read(manifest)["clips"]
    name=clips[n-1]["file"]
    path=folder/name
    if (path.parent!=folder or path.suffix!=".mp4" or path.is_symlink()
            or name!=record["file"] or sum(c["file"]==name for c in clips)!=1):
        raise ValueError("Unexpected output file")
    if path.exists():
        st=path.stat()
        if [st.st_size,st.st_mtime_ns]!=record["version"]:
            raise ValueError("Short changed after deletion request")
        path.unlink()
    for base,suffix in (("thumbnails","jpg"),("drafts","json")):
        if not (state/base).is_symlink():
            (state/base/f"{key}-{n}.{suffix}").unlink(missing_ok=True)
    request.unlink()
    t.event("Local Short deleted",key,clip=n)


def remove_uploaded(state,out):
    """Queue the local copy of every Short confirmed on YouTube for removal.

    Only the local video, preview and draft go. The YouTube upload, the upload receipt
    and the episode manifest stay, so status counts and learned taste are unchanged.
    The deletion marker has no title, so the scene picker never reads it as a dislike."""
    ledger=state/"uploads"
    if ledger.is_symlink() or not ledger.is_dir():
        return 0
    queued=0
    manifests={}
    for sent in ledger.glob("*.sent"):
        match=re.fullmatch(r"([a-f0-9]{20})-([1-9]|10)\.sent",sent.name)
        if not match or sent.is_symlink():
            continue
        key,n=match[1],int(match[2])
        marker=media.deleted(state,key,n)
        if marker.exists() or marker.is_symlink() or (ledger/f"{key}-{n}.pending").exists():
            continue
        try:
            receipt=read(sent)
            if not isinstance(receipt,dict) or receipt.get("destination")=="pulse":
                continue
            folder=out/key
            manifest=folder/"episode.json"
            if folder.is_symlink() or manifest.is_symlink() or not manifest.is_file():
                continue
            if key not in manifests:
                manifests[key]=read(manifest)["clips"]
            clips=manifests[key]
            if n>len(clips):
                continue
            name=clips[n-1]["file"]
            path=folder/name
            # Only the file that was uploaded, and only while no other Short shares it.
            if (name!=receipt.get("file") or path.parent!=folder or path.suffix!=".mp4" or path.is_symlink()
                    or not path.is_file() or sum(c["file"]==name for c in clips)!=1):
                continue
            st=path.stat()
        except (OSError,ValueError,KeyError,TypeError):
            continue
        write(marker,dict(file=name,version=[st.st_size,st.st_mtime_ns],uploaded=True))
        write(state/f"purge-{key}-{n}.json",True)
        queued+=1
    if queued:
        t.event("Uploaded Shorts queued for local removal",count=queued)
    return queued


def cleanup():
    swept=0
    while True:
        try:
            if time.monotonic()-swept>=300:
                swept=time.monotonic()
                if preferences.pipeline(STATE).get("deleteUploaded"):
                    remove_uploaded(STATE,OUT)
        except Exception as exc:
            t.failure("Could not remove uploaded Shorts",exc)
        try:
            for request in STATE.glob("purge-*.json"):
                try:
                    purge_short(STATE,OUT,request)
                except Exception as exc:
                    t.failure("Short deletion failed",exc)
                    request.replace(request.with_suffix(".failed"))
        except OSError as exc:
            t.failure("Could not check pending deletions",exc)
        time.sleep(3)


if __name__ == "__main__":
    profile=resources.configure()
    t.start("controller")
    threading.Thread(target=cleanup,daemon=True).start()
    t.event("Resource probe complete",**profile)
    t.event("Inbox watcher ready", settle_s=os.getenv("SETTLE_SECONDS","90"))
    seen = {}
    while True:
        try:
            dispatch(seen)
        except Exception as exc:
            t.failure("Controller scan failed", exc)
        time.sleep(10)
