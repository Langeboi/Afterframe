"""A single daily production slot shared with the Solo controller. No publishing calls."""
from contextlib import contextmanager
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import signal
import re
import hashlib
import os
from pathlib import Path
import shutil
import tempfile
import time

from common import read, write, EXCHANGE
import preferences
import autopilot
import pulse_news as news
import pulse_images
import pulse_video as video
import resources
import telemetry as log


# The larger writers run partly from system RAM. Pulse writes once a day, so even 32B fits its budget.
WRITERS=("auto","qwen2.5:3b","qwen2.5:7b","qwen3:4b","qwen3:8b","qwen3:14b","qwen3:30b-a3b","qwen3:32b")


def automatic_writer(gpu_free):
    """The writer "Automatic" picks: the 7B model with 8 GB of free GPU memory, else 3B."""
    return "qwen2.5:7b" if (gpu_free or 0)>=8000 else "qwen2.5:3b"


def defaults():
    return dict(enabled=True,pulseFirst=False,autoRetry=True,briefs=True,hour=1,zone="Europe/Copenhagen",quality=True,cinematic=True,pace=108,voice=video.DEFAULT_VOICE,brand="Afterframe Pulse",music=True,detail=True,backgrounds=True,backgroundMotion=True,
                model="auto",feeds=list(news.FEEDS))


def validate(data):
    if (not isinstance(data,dict) or data.keys()!=defaults().keys()
            or type(data["hour"])!=int or not 0<=data["hour"]<=23
            or any(type(data[k])!=bool for k in ("enabled","pulseFirst","autoRetry","briefs","music","detail","quality","cinematic","backgrounds","backgroundMotion"))
            or type(data["pace"])!=int or not 90<=data["pace"]<=120
            or not isinstance(data["voice"],str) or data["voice"] not in video.VOICES
            or data["model"] not in WRITERS
            or not isinstance(data["brand"],str) or not 1<=len(data["brand"].strip())<=24
            or any(c in data["brand"] for c in "<>\n\r")
            or not isinstance(data["feeds"],list) or not 2<=len(data["feeds"])<=len(news.FEEDS)
            or not all(isinstance(k,str) and k in news.FEEDS for k in data["feeds"])
            or len(set(data["feeds"]))!=len(data["feeds"])
            or len({news.publisher(name) for name in data["feeds"]})<2):
        raise preferences.Invalid("Choose at least two publishers and valid Pulse settings.")
    try:
        if not isinstance(data["zone"],str) or not 1<=len(data["zone"])<=64:
            raise ValueError
        ZoneInfo(data["zone"])
    except (ValueError,ZoneInfoNotFoundError):
        raise preferences.Invalid("Choose a valid IANA time zone such as Europe/Copenhagen.")
    return data


def config(state):
    saved=preferences.stored(state/"pulse-settings.json",defaults())
    if isinstance(saved,dict):
        if ("briefs" not in saved and isinstance(saved.get("feeds"),list)
                and all(isinstance(x,str) for x in saved["feeds"]) and set(saved["feeds"])==news.ORIGINAL_FEEDS):
            saved["feeds"]=list(news.FEEDS)
        for key in ("pulseFirst","detail","zone","quality","cinematic","pace","briefs","autoRetry","backgrounds","backgroundMotion"):
            saved.setdefault(key,defaults()[key])
    return validate(saved)


def today():
    return datetime.now(timezone.utc)


def key_for(date,extra=0):
    """The daily edition keeps its date key. Extra drafts on the same day get their own."""
    name="pulse/"+date+(f"/extra/{extra}" if extra else "")
    return hashlib.sha256(name.encode()).hexdigest()[:20]


# Each extra draft holds the GPU for up to the full budget, so keep a daily ceiling.
EXTRA_LIMIT=5


def extras(state,date):
    record=preferences.stored(state/"pulse-extras.json",{})
    return record.get("count",0) if record.get("date")==date else 0


def local_time(settings,now=None):
    return (now or today()).astimezone(ZoneInfo(settings["zone"]))


def completed(state,out,date):
    # The final directory appears atomically. Keep a successful day open even if
    # the operator later archives its rendered files.
    if (out/key_for(date)/"episode.json").is_file():
        return True
    last=preferences.stored(state/"pulse-status.json",{})
    return last.get("date")==date and last.get("stage")=="Ready"


def media_release(state,when):
    # Expire the exception at local midnight without altering the daily schedule.
    release=preferences.stored(state/"media-release.json",{})
    target=release.get("target","")
    if release.get("date")!=when.date().isoformat():
        return ""
    if target=="all":
        return target
    if (re.fullmatch("[a-f0-9]{20}",target) and not (state/f"{target}.error.json").exists()
            and not (EXCHANGE/target/"done.json").exists()
            and not (EXCHANGE/target/"analysis-error.json").exists()):
        return target
    return ""


def release_media(state,out,target):
    if os.getenv("PULSE_ONLY")=="1":
        raise preferences.Invalid("This station only produces Pulse.")
    when=local_time(config(state))
    if target and (EXCHANGE/"processing.pause").exists():
        raise preferences.Invalid("Resume processing first.")
    if target and target!="all" and not re.fullmatch("[a-f0-9]{20}",target):
        raise preferences.Invalid("Choose a video from the queue.")
    if target=="all" and not hold_reason(state,out,when,include_release=False):
        raise preferences.Invalid("The media queue is already open.")
    write(state/"media-release.json",dict(date=when.date().isoformat(),target=target))
    log.event("Media queue override changed",target=target or "schedule",date=when.date().isoformat())


def next_search(settings,last,when):
    if (settings["enabled"] and settings["autoRetry"] and last.get("date")==when.date().isoformat()
            and last.get("stage") in ("Skipped","Failed") and last.get("searchMiss",last["stage"]=="Skipped")):
        # Legacy skipped editions have no retry timestamp and can start on the next scan.
        return last.get("nextSearch",0)


def hold_reason(state,out,now=None,*,include_release=True,key=None):
    settings=config(state)
    when=local_time(settings,now)
    date=when.date().isoformat()
    if not settings["pulseFirst"] or not settings["enabled"] or completed(state,out,date):
        return ""
    if include_release:
        target=media_release(state,when)
        if target and target in ("all",key):
            return ""
    if (state/"pulse-request.json").is_file():
        return "Waiting for the requested Pulse draft"
    last=preferences.stored(state/"pulse-status.json",{})
    if last.get("date")==date and last.get("stage") in ("Skipped","Failed"):
        if next_search(settings,last,when) is not None:
            return "Waiting for the next Pulse search"
        return "Pulse needs a retry"
    if when.hour<settings["hour"]:
        return f'Waiting for Pulse at {settings["hour"]:02d}:00 {settings["zone"]}'
    return "Waiting for today’s Pulse draft"


def status(state,out):
    settings=config(state)
    when=local_time(settings)
    date=when.date().isoformat()
    last=preferences.stored(state/"pulse-status.json",{})
    queued=(state/"pulse-request.json").is_file()
    return dict(today=date,nextSearch=next_search(settings,last,when),release=media_release(state,when),config=settings,publishers=list(news.FEEDS),voices=video.VOICES,
                queued=queued,last=last,done=completed(state,out,date),hold=hold_reason(state,out,when),
                extras=extras(state,date),extraLimit=EXTRA_LIMIT,pulseOnly=os.getenv("PULSE_ONLY")=="1")


def request(state,out,extra=False):
    info=status(state,out)
    if info["queued"] or info["last"].get("stage")=="Running":
        raise preferences.Invalid("A Pulse draft is already queued or running.")
    if extra:
        # The daily edition comes first. Extra drafts never replace or retry it.
        if not info["done"]:
            raise preferences.Invalid("Create today’s draft first.")
        if info["extras"]>=EXTRA_LIMIT:
            raise preferences.Invalid(f"Pulse already made {EXTRA_LIMIT} extra drafts today.")
    elif info["done"]:
        raise preferences.Invalid("Today’s edition is already complete. Use Create another draft.")
    write(state/"pulse-request.json",{"requested":time.time(),"extra":bool(extra)})
    log.event("Pulse edition requested",extra=bool(extra))


# Linux controller runs the daily job on the main thread. A budget expiry must
# escape broad feed/image retry handlers and still unwind temporary files.
class BudgetExpired(BaseException):
    pass


@contextmanager
def production_window(seconds):
    def expire(*_):
        raise BudgetExpired
    if not seconds:
        yield
        return
    previous=signal.signal(signal.SIGALRM,expire)
    try:
        signal.setitimer(signal.ITIMER_REAL,seconds)
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL,0)
        signal.signal(signal.SIGALRM,previous)


def history(out):
    prior=[]
    for manifest in sorted(out.glob("*/pulse.json"),reverse=True):
        if manifest.is_symlink() or manifest.parent.is_symlink():
            continue
        data=read(manifest)
        if time.time()-data["made"] < 30*86400:
            prior.extend(data["references"])
    return prior


def publish_local(out,state,key,date,settings,story,sources,started,session=None):
    model_root=Path(os.getenv("HF_HOME","/models"))/"pulse"
    references=[{k:s[k] for k in ("name","title","url","ts")} for s in sources]
    with tempfile.TemporaryDirectory(dir=out,prefix=".pulse-") as tmp:
        folder=Path(tmp)/"ready"
        folder.mkdir()
        editing=story.get("editing",{})
        timings={"research":round(max(0,time.monotonic()-started-editing.get("seconds",0)),2)}
        if editing:
            timings["rewriting"]=editing["seconds"]
        before=time.monotonic()
        stills=pulse_images.illustrate(story["title"],story["beats"])
        timings["illustrations"]=round(time.monotonic()-before,2)
        render_settings=dict(settings,edition=key,deadline=started+14400 if settings["quality"] else None,
                             story_model=story.get("model3d"))
        duration,words=video.render(folder,story["beats"],render_settings,model_root,stills,timings)
        elapsed=round(time.monotonic()-started,2)
        credit=("Official source · "+sources[0]["name"]+"\n\n") if len(sources)==1 else ""
        description=credit+story["description"]+"\n\nSources\n"+"\n".join(
            s["name"]+" · "+s["url"] for s in references)+"\n\nAI narration and illustrative graphics. #TechNews #Shorts"
        clip=dict(title=story["title"],description=description,file="pulse.mp4",start=0,end=duration,
                  kind="news",style="pulse",genre="Science & Technology",series=settings["brand"],
                  tags=["Tech News"],elapsed_s=elapsed,sync=timings.get("sync"),render_s=timings.get("render",elapsed))
        info=dict(kind="news",origin="pulse",label=story["title"],date=date,basis="Edition",
                  transcript="Kokoro",duration=duration,file=story["title"])
        write(folder/"pulse.json",dict(made=time.time(),references=references,model=settings["model"],
              voice=settings["voice"],quality=settings["quality"],pace=settings["pace"],cinematic=settings["cinematic"],
              detail=settings["detail"],backgrounds=settings["backgrounds"],
              backgroundMotion=settings["backgroundMotion"],editing=editing,scenes=story["beats"],timings=timings,illustrated=list(stills),
              story_model=story.get("model3d")))
        write(folder/"episode.json",dict(media=info,source=story["title"],elapsed_s=elapsed,clips=[clip],session=session))
        job=EXCHANGE/key
        job.mkdir(exist_ok=True)
        write(job/"plan.json",[dict(clip,words=words)])
        thumbs=state/"thumbnails"
        thumbs.mkdir(exist_ok=True)
        for i in (0,1):
            shutil.copyfile(folder/"cover.jpg",thumbs/f"{key}-{i}.jpg")
        folder.rename(out/key)
        return references,timings


def tick(state,out,now=None):
    if (EXCHANGE/"processing.pause").exists():
        return False
    settings=config(state)
    fixed_time=now is not None
    now=local_time(settings,now)
    date=now.date().isoformat()
    key=key_for(date)
    pending=state/"pulse-request.json"
    last=preferences.stored(state/"pulse-status.json",{})
    manual=pending.is_file()
    extra=0
    if manual and preferences.stored(pending,{}).get("extra"):
        extra=extras(state,date)+1
    if last.get("stage")=="Running" and last.get("extra"):
        # A restart interrupted an extra draft. Do not resume it as the daily edition.
        done=(out/last.get("key","-")/"episode.json").is_file()
        write(state/"pulse-status.json",dict(last,stage="Ready" if done else "Failed",
              note=last.get("note") if done else "A restart interrupted the extra draft. Create another draft to try again."))
        last=preferences.stored(state/"pulse-status.json",{})
    if extra and (not completed(state,out,date) or extra>EXTRA_LIMIT):
        pending.unlink(missing_ok=True)
        extra=0
        manual=False
    if completed(state,out,date) and not extra:
        if last.get("stage")=="Running":
            write(state/"pulse-status.json",dict(last,date=date,stage="Ready",note="Draft recovered.",key=key))
        pending.unlink(missing_ok=True)
        return False
    if extra:
        key=key_for(date,extra)
        write(state/"pulse-extras.json",dict(date=date,count=extra))
    recovering=last.get("stage")=="Running" and last.get("date")==date and not extra
    due=next_search(settings,last,now)
    if not manual and not recovering:
        if not settings["enabled"] or now.hour<settings["hour"]:
            return False
        if last.get("date")==date and (due is None or now.timestamp()<due):
            return False
    if settings["model"]=="auto":
        settings["model"]=automatic_writer(resources.live().get("gpu_free",0))
    retry=last.get("retry",0)+int(not recovering) if last.get("date")==date else 0
    def record(stage,note,**fields):
        if extra:
            fields["extra"]=extra
        write(state/"pulse-status.json",dict(date=date,stage=stage,note=note,key=key,ts=time.time(),
                                              model=settings["model"],retry=retry,**fields))
    def missed(stage,note):
        if extra:
            # Extra drafts are on request only. They never schedule their own retries.
            record(stage,note,searchMiss=False)
            return
        delay=(5,15,30,60)[min(retry,3)]
        finished=now if fixed_time else local_time(settings)
        next_at=finished.timestamp()+delay*60
        record(stage,note,searchMiss=True,nextSearch=next_at)
        if settings["autoRetry"] and settings["enabled"]:
            log.event("Pulse will search again",key,attempt=retry+1,delay_min=delay,nextSearch=next_at)
    started=time.monotonic()
    publishing=autopilot.configuration(state)
    # Auto-upload covers the daily edition only. Extra drafts wait for manual review.
    session=publishing.get("session") if publishing.get("includePulse") and not extra else None
    record("Running","Preparing another story." if extra else "Preparing today’s story.",quality=settings["quality"])
    log.event("Pulse production started",key,date=date,zone=settings["zone"],manual=manual,extra=extra,
              quality=settings["quality"],budget_s=14400 if settings["quality"] else None)
    searching=True
    try:
        with production_window(14400 if settings["quality"] else 0):
            story,pair=news.research(dict(settings,retry=retry),history(out))
            searching=False
            sources,timings=publish_local(out,state,key,date,settings,story,pair,started,session)
        check=[]
        for i,b in enumerate(story["beats"],1):
            reading=b.get("reading",{})
            if (reading.get("final_missing",reading.get("missing")) or
                    reading.get("final_match",reading.get("match",1))<.8):
                check.append(i)
        record("Ready",story["title"],sources=sources,timings=timings,check=check,
               editing=story.get("editing"),visuals=[b.get("visual",b["art"]) for b in story["beats"]])
        log.event("Pulse edition ready for manual review",key,elapsed_s=round(time.monotonic()-started,2))
    except BudgetExpired:
        log.event("Pulse production budget exhausted",key,level="warn")
        record("Failed","The four-hour budget expired. Review Activity and retry.")
    except news.Skip as exc:
        missed("Skipped",str(exc))
        log.event("Pulse edition skipped",level="warn",reason=str(exc))
    except Exception as exc:
        details=log.describe(exc)
        stage=log.current.get("stage","Pulse")
        # Show a sanitized reason. Do not copy raw HTTP bodies or subprocess logs.
        reason=details["error"]
        if "http" in details:
            reason+=f" · HTTP {details['http']}"
        if details.get("detail") and "exit" not in details:
            reason+=" · "+details["detail"][:160]
        note=f"{stage} · {reason}"
        log.failure("Pulse production failed",exc,key)
        if searching and isinstance(exc,(OSError,ValueError,TypeError,KeyError)):
            missed("Failed",note+". Check feeds and the local writer in Activity.")
        elif not searching and isinstance(exc,ValueError) and str(exc).startswith((
                "No complete Pulse reading","No intelligible Pulse take","Pulse narration outside")):
            missed("Failed",note+". The next attempt will try a different story when available.")
        else:
            record("Failed",note+". Check Activity and retry.")
    finally:
        pending.unlink(missing_ok=True)
        log.stage("Idle")
    return True
