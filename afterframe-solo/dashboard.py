"""Authenticated Solo dashboard and optional release-only scheduler."""
import threading
import edition
import autopilot
import preferences as prefs
import youtube
import delivery
from starlette.concurrency import run_in_threadpool
from starlette.responses import RedirectResponse
import media
import feedback
import longform
import dashboard_password as auth
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import re
import secrets
import stat
import time
import zipfile

from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from common import EXCHANGE, read, write
from controller import INBOX, OUT, STATE, identity
import telemetry as t

PASSWORD = auth.PASSWORD
KEY = re.compile("[0-9a-f]{20}")
ASSETS = Path(__file__).with_name("web")
PAUSES = {"processing": EXCHANGE/"processing.pause"}


@asynccontextmanager
async def startup(app):
    t.start("dashboard")
    if not PASSWORD.is_file():
        t.event("Set dashboard password to enable access", level="warn")
    stop=threading.Event()
    thread=None
    if edition.RELEASE:
        thread=threading.Thread(target=autopilot.monitor,args=(stop,STATE,OUT,clip_file),daemon=True)
        thread.start()
    elif (STATE/"autopilot.json").exists():
        autopilot.disable(STATE)
    try:
        yield
    finally:
        stop.set()
        if thread:
            thread.join(timeout=2)


def load(path, default=None):
    try:
        if path.is_symlink() or path.stat().st_size > 1_000_000:
            return default
        return read(path)
    except (OSError, ValueError):
        return default


MANIFESTS={}


def manifest(path, default=None):
    """Read an episode manifest from the output share, reusing the last read while the
    file is unchanged. One lstat replaces an open and read on every dashboard refresh."""
    try:
        st=path.lstat()
        if stat.S_ISLNK(st.st_mode) or st.st_size > 1_000_000:
            return default
        version=(st.st_ino,st.st_size,st.st_mtime_ns)
        cached=MANIFESTS.get(path)
        if not cached or cached[0]!=version:
            cached=(version,path.read_text())
            MANIFESTS[path]=cached
        return json.loads(cached[1])
    except (OSError, ValueError):
        MANIFESTS.pop(path,None)
        return default


def modified(path):
    try:
        return path.stat().st_mtime
    except OSError:
        return 0


def hosts():
    beat=load(STATE/"controller.pulse") or {}
    beat["online"]=abs(time.time()-beat.get("ts",0))<45
    return {"controller":beat}


PROGRESS_FIELDS="percent started clip total clipPercent phase window windows frame frames speechPercent start_s end_s".split()


def failure_details(value):
    reason=value.get("reason") if isinstance(value,dict) else value
    if isinstance(reason,str):
        try:
            reason=json.loads(reason)
        except ValueError:
            pass
    return reason if isinstance(reason,dict) else {"detail":str(reason)[:800]}


def episode(key, source, nodes, indexed=None, config=None, manifests=None, holds=None, picked=None):
    job = EXCHANGE/key
    local = STATE/f"{key}.json"
    failure = STATE/f"{key}.error.json"
    manifest_path = OUT/key/"episode.json"
    info = load(local, {})
    heading = source or info.get("file", key)
    item = dict(key=key, percent=0, source=heading, poster=(STATE/"thumbnails"/f"{key}-0.jpg").is_file(), duration=info.get("duration"), clips=[],
                ts=modified(local) or 0)
    fields=("kind","label","origin","date","basis","priority","transcript")
    item.update({k:v for k,v in {**(indexed or {}),**info}.items() if k in fields})
    if indexed and not info:
        item["ts"]=indexed["modified"]
    active = next((h for h in nodes.values() if h["online"] and h.get("job")==key), None)
    # Avoid a network stat for every waiting title when output lives on a NAS.
    if (key in manifests if manifests is not None else manifest_path.is_file()):
        details = manifest(manifest_path)
        if not details:
            return dict(item, stage="Failed", reason="Unreadable episode manifest")
        item.update({k:v for k,v in details.get("media",{}).items() if k in fields})
        item["destination"]=youtube.destination(details)
        item.update(stage="Complete", percent=100, elapsed_s=details.get("elapsed_s"), ts=modified(manifest_path), source=details["source"])
        if config is None:
            config=autopilot.configuration(STATE)
        for i, clip in enumerate(details["clips"], 1):
            if media.deleted(STATE,key,i).is_file():
                continue
            ledger = STATE/"uploads"/f"{key}-{i}"
            status = "Uploaded" if ledger.with_suffix(".sent").exists() else (
                "Check Studio" if ledger.with_suffix(".pending").exists() else "Local")
            if picked is None:
                picked=set(autopilot.queue(STATE))
            if status=="Local" and (key,i) in picked and item["destination"]!="retired":
                status="Queued"
            elif status=="Local" and autopilot.eligible(STATE,config,key,details,i,holds,picked):
                status="Scheduled"
            item["clips"].append(dict(index=i,sync=clip.get("sync"),edit=clip.get("edit"),genre=clip.get("genre"), poster=(STATE/"thumbnails"/f"{key}-{i}.jpg").is_file(), **prefs.draft(STATE,key,i,clip),
                                      render_s=clip.get("render_s"),elapsed_s=clip.get("elapsed_s"),score=clip.get("score"),seconds=clip["end"]-clip["start"], status=status))
    elif failure.exists() or (job/"analysis-error.json").exists():
        issue = failure if failure.exists() else job/"analysis-error.json"
        value = load(issue, "See service logs")
        fields=failure_details(value)
        reason=" · ".join(str(fields[k]) for k in ("error","detail","hint") if fields.get(k))
        item.update(stage="Failed", reason=reason[:1200] or "See Activity logs",
                    ts=modified(issue), retry=bool(source))
        if isinstance(value,dict) and value.get("progress"):
            stopped=value["progress"]
            item.update({k:stopped[k] for k in PROGRESS_FIELDS if k in stopped})
            item["stopped"]=stopped.get("stage")
    elif active:
        item.update(stage=active["stage"], ts=active["since"], active=True)
        item.update({k:active[k] for k in PROGRESS_FIELDS if k in active})
    elif (job/"done.json").exists():
        item.update(stage="Archived",percent=100,elapsed_s=load(job/"done.json",{}).get("elapsed_s"))
    elif not source:
        item.update(stage="Source missing")
    else:
        item.update(stage="Waiting")
        for marker, label in (("plan", "Render queued"), ("words", "Ranking queued"), ("request","Analysis queued")):
            path = job/f"{marker}.json"
            if path.exists():
                item.update(stage=label, ts=modified(path),percent={"request":8,"words":32,"plan":50}[marker])
                if marker=="plan":
                    saved=load(job/"render-progress.json",{})
                    if saved.get("total"):
                        count=len(saved.get("clips",[]))
                        item.update(percent=50+int(48*count/saved["total"]),saved=count,total=saved["total"])
                break
    if active and not item.get("active"):
        # The controller is working on this title now. That wins over an older failure
        # marker or a finished manifest, so Now processing never says it is waiting.
        item.update(stage=active["stage"], ts=active["since"], active=True)
        item.update({k:active[k] for k in PROGRESS_FIELDS if k in active})
        item.pop("reason",None)
    if item.get("active") or item["stage"] not in ("Waiting","Complete","Archived","Source missing"):
        runtime=load(job/"runtime.json",{})
        elapsed=runtime.get("seconds",0)
        if active and item.get("active"):
            elapsed+=max(0,time.time()-runtime.get("since",active.get("started",active["since"])))
        item["elapsed_s"]=round(elapsed,2)
    return item


def snapshot(request):
    nodes = hosts()
    keys = {p.name[:20]:None for p in STATE.glob("*.json") if KEY.fullmatch(p.name.split(".")[0])}
    manifests={p.parent.name for p in OUT.glob("*/episode.json") if KEY.fullmatch(p.parent.name)}
    keys.update(dict.fromkeys(manifests))
    catalog=media.catalog(INBOX,STATE)
    history=media.revisions(STATE)
    holds=autopilot.redo_holds(history)
    active={h.get("job") for h in nodes.values() if h.get("online")}
    # Always list the title being processed, even before its state file or catalog entry exists.
    keys.update({k:None for k in active if isinstance(k,str) and KEY.fullmatch(k) and k not in keys})
    entries=media.jobs(catalog["items"],history)
    keys.update({key:Path(row["relative"]).name for key,row in entries.items() if KEY.fullmatch(key)})
    config=autopilot.configuration(STATE)
    queued=autopilot.queue(STATE)
    picked=set(queued)
    rules=media.exclusions(STATE)
    lane=media.priority(STATE)
    selected=lane["keys"]
    front=set(lane["front"])
    ranks=media.lane_positions(selected,entries)
    jobs=[]
    removed=[]
    for k,v in keys.items():
        info=entries.get(k)
        # A fresh episode run takes the place of unfinished older work. Published
        # versions remain viewable, with their own upload records and drafts.
        if info and info.get("superseded") and k not in manifests and k not in active:
            continue
        item=episode(k,v,nodes,info,config,manifests,holds,picked)
        if item.get("origin")=="twitch" and not item["clips"]:
            continue  # The online clips feature was removed. Only its finished Shorts are still listed.
        if k in history:
            item["redo"]=history[k]
        if k in manifests and info and item.get("destination")!="retired":
            item["canRedo"]=(EXCHANGE/k/"plan.json").is_file()
        if info and info.get("superseded"):
            item["previous"]=True
        if not info:
            item["offline"]=True
        # Keep finished episodes in the series total during a source-share outage.
        known=info or load(STATE/f"{k}.json",{})
        show=media.series(known) if known.get("relative") and known.get("origin") else None
        if show:
            item["series"]=dict(show,skipped=show["id"] in rules["series"])
        if info and item["stage"] not in ("Complete","Archived"):
            item["skipped"]=media.skipped(k,info,rules)
            if item["skipped"] and not item.get("active"):
                removed.append(item)
                continue
            if k in ranks and item["stage"] not in ("Failed","Source missing"):
                # Up next keeps a numbered spot; the latest Run first title leads it.
                item["upNext"]=ranks[k]
                if k in front:
                    item["runFirst"]=True
        jobs.append(item)
    # Count each episode once, including paused and removed work, before UI filtering.
    totals={}
    for item in jobs+removed:
        if item.get("series") and item.get("elapsed_s"):
            sid=item["series"]["id"]
            totals[sid]=round(totals.get(sid,0)+item["elapsed_s"],2)
    jobs.sort(key=media.dashboard_order)
    current=settings()
    # Use the same priority rules as the worker without walking the NAS again.
    waiting={j["key"] for j in jobs if j["key"] in entries and not j.get("active")
             and j["stage"] in ("Waiting","Render queued","Analysis queued","Ranking queued")}
    upcoming=[]
    if waiting:
        first=current["next"]
        order=media.queue_order(entries,first,current["processing"]["episodeOrder"],selected)
        settled=time.time()-int(os.getenv("SETTLE_SECONDS","90"))
        for k in order:
            if k in waiting and entries[k].get("observed",catalog["scanned"])<=settled:
                upcoming.append(k)
                if len(upcoming)==5:
                    break
    return JSONResponse(dict(nodes=nodes, jobs=jobs, upcoming=upcoming, uploadOrder=dict(titles=autopilot.waiting_titles(STATE,jobs,queued),custom=bool(autopilot.title_order(STATE))), seriesElapsed=totals, removed=removed, sources=catalog["roots"], scanned=catalog["scanned"], paused={k:v.exists() for k,v in PAUSES.items()},
                             pending=any((STATE/"uploads").glob("*.pending")),
                             mode="autopilot" if current["autopilot"]["enabled"] else "manual", settings=current, now=time.time()))


def entries():
    # Keep reads bounded even with a long-running installation.
    rows = []
    for role, base in (("controller",STATE), ("dashboard",STATE)):
        recent = []
        for suffix in ("",".1"):
            path = base/(role+".jsonl"+suffix)
            if path.is_symlink():
                continue
            try:
                with path.open("rb") as f:
                    f.seek(max(0, os.fstat(f.fileno()).st_size-512_000))
                    lines = f.readlines()
            except FileNotFoundError:
                continue
            for line in reversed(lines):
                try:
                    row = json.loads(line)
                    if isinstance(row,dict) and isinstance(row.get("ts"), (float,int)):
                        row["role"] = role
                        recent.append(row)
                except ValueError:
                    continue
                if len(recent)>=1000:
                    break
            if len(recent)>=1000:
                break
        rows.extend(recent)
    # Queue removal only hides an episode. Keep unresolved failures searchable after rotation.
    logged={row.get("job"):row for row in reversed(rows) if row.get("message")=="Media processing failed"}
    markers=sorted(STATE.glob("*.error.json"),key=modified,reverse=True)
    for path in markers[:500]:
        key=path.name.split(".")[0]
        if not KEY.fullmatch(key):
            continue
        value=load(path)
        if not isinstance(value,dict) or load(STATE/f"{key}.json",{}).get("origin")=="twitch":
            continue  # Nobody can retry a failed clip now that online clips are removed.
        progress=value.get("progress",{})
        fields={k:progress[k] for k in ("stage",*PROGRESS_FIELDS) if k in progress}
        fields.update(failure_details(value))
        fields.setdefault("label",value.get("source",""))
        if key in logged and abs(logged[key]["ts"]-modified(path))<5:
            # Older versions logged the job ID alone. Recover the episode name and last phase.
            for field,value in fields.items():
                logged[key].setdefault(field,value)
            continue
        rows.append(dict(fields,job=key,ts=modified(path),role="controller",level="error",
                         message="Media processing failed"))
    return sorted(rows, key=lambda e:-e["ts"])


def logs(request):
    return JSONResponse(entries())


def diagnostics(request):
    # Explicit allow list. In particular omit ffmpeg stderr, paths and free-form details.
    allowed = set("ts role level message job stage elapsed_s render_s best_score trace error errno http exit duration_s expected_s video_s audio_s size_bytes clip total clips words candidates suggestions unpaced rejected pacing_rejected offset_s attempt percent phase clipPercent window windows matched count coverage shift_ms audio_verified cuts trim_s threshold version visibility gpu_metrics_unavailable ollama_offline".split())
    events = [{k:v for k,v in row.items() if k in allowed} for row in entries()]
    return JSONResponse({"version":"0.8", "generated":time.time(), "events":events,
                         "nodes":{k:{a:b for a,b in v.items() if a in allowed or a in
                                   ("online","since","free","disk_total","encoder","device","threads","speech","ranking","memory","available","gpu_name","gpu_free","gpu_total","utilization","temperature","cpu")}
                                   for k,v in hosts().items()}},
                        headers={"Content-Disposition":"attachment; filename=afterframe-diagnostics.json"})


def preview(request):
    key, n = request.path_params["key"], request.path_params["n"]
    root = STATE/"thumbnails"
    if not KEY.fullmatch(key) or not 0 <= n <= 10 or root.is_symlink():
        return Response(status_code=404)
    if n and media.deleted(STATE,key,n).exists():
        return Response(status_code=404)
    path = root/f"{key}-{n}.jpg"
    if not path.is_file() or path.is_symlink():
        return Response(status_code=404)
    return FileResponse(path,media_type="image/jpeg")


def clip_file(key,n,manifests=None):
    """The file and manifest entry of an available Short. Pass a dict as manifests to
    read each episode manifest once across several calls; it then holds the clip lists."""
    if not KEY.fullmatch(key) or not 1<=n<=10:
        return None
    folder=OUT/key
    if folder.is_symlink() or (folder/"episode.json").is_symlink() or media.deleted(STATE,key,n).exists():
        return None
    if manifests is not None and key in manifests:
        clips=manifests[key]
    else:
        clips=manifest(folder/"episode.json",{}).get("clips",[])
        if manifests is not None:
            manifests[key]=clips
    if n>len(clips):
        return None
    clip=clips[n-1]
    path=folder/clip["file"]
    if path.is_symlink() or path.parent!=folder or path.suffix!=".mp4" or not path.is_file():
        return None
    return path,clip


def video(request):
    key,n=request.path_params["key"],request.path_params["n"]
    item=clip_file(key,n)
    if not item:
        return Response(status_code=404)
    path,clip=item
    if request.url.path.startswith("/export/"):
        plan=EXCHANGE/key/"caption-plan.json"
        response=delivery.bundle(path,prefs.draft(STATE,key,n,clip),STATE/"thumbnails"/f"{key}-{n}.jpg",
                                 plan if plan.is_file() else EXCHANGE/key/"plan.json",key,n)
        t.event("Studio package prepared",key,clip=n)
        return response
    return FileResponse(path,media_type="video/mp4")


# Selections waiting to be fetched as one zip: token -> (expiry, [(key, n)]). The browser
# downloads a GET link itself, so a big selection streams to disk instead of into memory.
DOWNLOADS={}
DOWNLOAD_LIMIT=1000


class Chunks:
    """A write-only stream that zipfile fills and the response drains."""
    def __init__(self):
        self.parts=[]
        self.size=0
        self.pending=0
    def write(self,data):
        self.parts.append(bytes(data))
        self.size+=len(data)
        self.pending+=len(data)
        return len(data)
    def tell(self):
        return self.size
    def flush(self):
        pass
    def take(self):
        data=b"".join(self.parts)
        self.parts.clear()
        self.pending=0
        return data


def download_name(clip,source,n,used):
    """A readable, unique file name such as "Show S01E02 - 3 Title.mp4"."""
    stem=re.sub(r"\.[^.]+$","",Path(source or "").name).replace("_"," ").replace("."," ")
    title=str(clip.get("title") or "").split(" | ")[0]
    name=re.sub(r'[\x00-\x1f<>:"/\\|?*]+'," "," - ".join(x for x in (stem.strip(),f"{n} {title}".strip()) if x))
    name=re.sub(r"\s+"," ",name).strip(" .")[:120] or f"Short {n}"
    candidate,i=name,2
    while candidate.lower() in used:
        candidate=f"{name} ({i})"
        i+=1
    used.add(candidate.lower())
    return candidate+".mp4"


def prepare_download(data):
    shorts=data.get("shorts")
    if isinstance(shorts,list) and all(isinstance(x,str) for x in shorts):
        shorts=list(dict.fromkeys(shorts))
    if (not isinstance(shorts,list) or not 1<=len(shorts)<=DOWNLOAD_LIMIT or set(data)-{"shorts"}
            or not all(re.fullmatch(r"[a-f0-9]{20}/([1-9]|10)",x) for x in shorts)):
        raise prefs.Invalid(f"Select between 1 and {DOWNLOAD_LIMIT} Shorts to download.")
    manifests={}
    picked=[(k,int(n)) for k,n in (x.split("/") for x in shorts) if clip_file(k,int(n),manifests)]
    if not picked:
        raise prefs.Invalid("None of the selected Shorts are on the server any more. Refresh and try again.")
    now=time.monotonic()
    for token,(expiry,_) in list(DOWNLOADS.items()):
        if expiry<now:
            DOWNLOADS.pop(token,None)
    while len(DOWNLOADS)>=20:
        DOWNLOADS.pop(next(iter(DOWNLOADS)))
    token=secrets.token_urlsafe(24)
    DOWNLOADS[token]=(now+900,picked)
    return dict(url="/download/"+token,count=len(picked),skipped=len(shorts)-len(picked))


def zip_shorts(picked):
    """Yield a stored (uncompressed) zip of the Shorts, a file at a time. MP4 does not compress."""
    out=Chunks()
    used=set()
    manifests={}
    with zipfile.ZipFile(out,"w",zipfile.ZIP_STORED) as archive:
        for key,n in picked:
            item=clip_file(key,n,manifests)
            if not item:
                continue
            path,clip=item
            source=(manifest(OUT/key/"episode.json",{}) or {}).get("source")
            info=zipfile.ZipInfo.from_file(path,download_name(clip,source,n,used))
            with path.open("rb") as src, archive.open(info,"w") as dst:
                while chunk:=src.read(1<<20):
                    dst.write(chunk)
                    if out.pending>=1<<20:
                        yield out.take()
            yield out.take()
    yield out.take()


def download(request):
    entry=DOWNLOADS.get(request.path_params["token"])
    if not entry or entry[0]<time.monotonic():
        return Response("This download link has expired. Select the Shorts and download them again.",404)
    picked=entry[1]
    t.event("Shorts download started",count=len(picked))
    stamp=time.strftime("%Y%m%d-%H%M")
    return StreamingResponse(zip_shorts(picked),media_type="application/zip",
                             headers={"Content-Disposition":f'attachment; filename="afterframe-shorts-{stamp}.zip"'})


TASTE={"at":0,"value":None}


def taste(base):
    """What the ranker has learned from kept and deleted Shorts.

    Manual uploads are read from the output share once a minute. A deletion only
    re-reads the local deletion markers, so the refresh after it stays quick."""
    now=time.monotonic()
    if TASTE.get("root")!=(STATE,OUT) or now-TASTE["at"]>60:
        TASTE.update(root=(STATE,OUT),at=now,uploads=None,score=None)
    if TASTE.get("score")!=base:
        try:
            if TASTE["uploads"] is None:
                TASTE["uploads"]=feedback.kept(STATE,OUT)
            value=feedback.summary(STATE,OUT,base,TASTE["uploads"])
        except OSError:
            value=None
        TASTE.update(value=value,score=base)
    return TASTE["value"]


def settings():
    processing=prefs.pipeline(STATE)
    return dict(reasons=feedback.REASONS,taste=taste(processing["score"]),finishedDir=os.getenv("AF_FINISHED_DIR",str(OUT)),next=media.next_video(STATE,EXCHANGE),autopilot=autopilot.status(STATE),processing=processing,youtube=prefs.defaults(STATE),
                connection=youtube.connection(),
                secondConnection=youtube.connection("media2"),
                thirdConnection=youtube.connection("media3"),categories=prefs.CATEGORIES,
                models=prefs.MODELS,speech=prefs.SPEECH)


def delete_reason(data):
    value=data.get("reason")
    if value is not None and value not in feedback.REASONS:
        raise prefs.Invalid("Choose a listed reason or none.")
    return value


# Shorts per bulk delete request. The dashboard sends larger selections in parts.
DELETE_BATCH=500


def check_delete(key,n,path,clips=None):
    if (STATE/"uploads"/f"{key}-{n}.pending").exists():
        raise prefs.Invalid("Check the pending transfer in YouTube Studio first.")
    if clips is None:
        clips=read(OUT/key/"episode.json")["clips"]
    if sum(c["file"]==path.name for c in clips)!=1:
        raise prefs.Invalid("A different Short uses the same file.")


def delete_short(key,n,path,clip,why=None,clips=None,checked=False):
    """Queue one local Short for removal and keep what it teaches about scene choice.

    clips is the episode's clip list when the caller has already read it. checked
    skips check_delete when the caller has just run it."""
    if not checked:
        check_delete(key,n,path,clips)
    st=path.stat()
    write(STATE/f"purge-{key}-{n}.json",True)
    write(media.deleted(STATE,key,n),dict(file=path.name,version=[st.st_size,st.st_mtime_ns],**feedback.snapshot(clip,why)))
    # Only the local deletion markers changed. Keep the cached manual uploads.
    TASTE["score"]=None
    t.event("Local Short deletion requested",key,clip=n,reason=why)


def mutate(params,data):
    op=params["op"]
    # A stop waits for a transfer already in flight, then disarms the next slot.
    stopping=op=="autopilot" and data.get("enabled") is False
    if not youtube.LOCK.acquire(blocking=stopping):
        return JSONResponse({"error":"A save or transfer is in progress."},409)
    try:
        if op=="studio" and "key" in params:
            key,n=params["key"],params["n"]
            found=data.get("found")
            pending=STATE/"uploads"/f"{key}-{n}.pending"
            if not KEY.fullmatch(key) or not 1<=n<=10:
                return Response(status_code=404)
            if type(found) is not bool or set(data)-{"found"}:
                raise prefs.Invalid("Say whether the Short is on YouTube.")
            if not pending.is_file() or pending.is_symlink():
                raise prefs.Invalid("This Short has no unfinished upload.")
            if found:
                pending.replace(pending.with_suffix(".sent"))
            else:
                pending.unlink()
            t.event("Studio check recorded",key,clip=n,found=found)
            return JSONResponse({"found":found})
        if op in ("draft","upload","delete") and "key" in params:
            key,n=params["key"],params["n"]
            manifests={}
            item=clip_file(key,n,manifests)
            if not item:
                return Response(status_code=404)
            path,clip=item
            if op=="delete":
                if data.get("confirm")!=f"{key}/{n}" or set(data)-{"confirm","reason"}:
                    raise prefs.Invalid("Confirm the selected Short.")
                delete_short(key,n,path,clip,delete_reason(data),manifests[key])
                return JSONResponse({"queued":True},202)
            if op=="upload":
                return JSONResponse(youtube.send_one(STATE,key,n,path,prefs.draft(STATE,key,n,clip),data))
            if any((STATE/"uploads"/f"{key}-{n}.{ext}").exists() for ext in ("pending","sent")):
                raise prefs.Invalid("This clip was already sent or needs checking in Studio.")
            prefs.save_draft(STATE,key,n,data)
            t.event("YouTube draft saved",key,clip=n)
            return JSONResponse(prefs.draft(STATE,key,n,clip))
        if "key" in params:
            return Response(status_code=404)
        if op=="delete-shorts":
            shorts=data.get("shorts")
            if isinstance(shorts,list) and all(isinstance(x,str) for x in shorts):
                shorts=list(dict.fromkeys(shorts))
            if (not isinstance(shorts,list) or not 1<=len(shorts)<=DELETE_BATCH or set(data)-{"shorts","reason"}
                    or not all(isinstance(x,str) and re.fullmatch(r"[a-f0-9]{20}/([1-9]|10)",x) for x in shorts)):
                raise prefs.Invalid(f"Select between 1 and {DELETE_BATCH} Shorts to delete." if isinstance(shorts,list) and len(shorts)>DELETE_BATCH
                                    else "Select the Shorts to delete.")
            why=delete_reason(data)
            targets=[]
            skipped=0
            # Read each episode manifest once, however many of its Shorts are selected.
            manifests={}
            for x in shorts:
                key,n=x.split("/")
                item=clip_file(key,int(n),manifests)
                # A large selection often holds a Short that was already deleted or
                # replaced since the page loaded. Skip it instead of refusing the batch.
                if not item:
                    skipped+=1
                    continue
                path,clip=item
                try:
                    check_delete(key,int(n),path,manifests[key])
                except prefs.Invalid:
                    skipped+=1
                    continue
                targets.append((key,int(n),path,clip))
            if not targets:
                raise prefs.Invalid("None of the selected Shorts can be deleted. Refresh and try again.")
            for key,n,path,clip in targets:
                delete_short(key,n,path,clip,why,manifests[key],checked=True)
            return JSONResponse({"queued":len(targets),"skipped":skipped},202)
        if op=="upload-queue":
            shorts=data.get("shorts")
            add=data.get("add",True)
            if (not isinstance(shorts,list) or not 1<=len(shorts)<=1000 or set(data)-{"shorts","add"} or type(add) is not bool
                    or not all(isinstance(x,str) and re.fullmatch(r"[a-f0-9]{20}/([1-9]|10)",x) for x in shorts)):
                raise prefs.Invalid("Select the Shorts to queue.")
            return JSONResponse(autopilot.enqueue(STATE,shorts,clip_file,add))
        elif op=="redo":
            if data.get("scope")=="short":
                key,n=data.get("key"),data.get("clip")
                if not isinstance(key,str) or type(n) is not int or not clip_file(key,n):
                    raise prefs.Invalid("Choose an available Short.")
            result=media.redo(STATE,EXCHANGE,media.catalog(INBOX,STATE)["items"],data)
            return JSONResponse(result,202)
        elif op=="run-first":
            key=data.get("key")
            clear=data.get("clear",False)
            mode=data.get("mode","first")
            if (not isinstance(key,str) or not KEY.fullmatch(key) or type(clear) is not bool
                    or mode not in ("first","next")):
                raise prefs.Invalid("Choose a movie or series from the media queue.")
            media.prioritize(STATE,EXCHANGE,OUT,media.jobs(media.catalog(INBOX,STATE)["items"],media.revisions(STATE)),key,clear,mode)
        elif op in ("skip","restore"):
            key,scope=data.get("key"),data.get("scope")
            if not isinstance(key,str) or not KEY.fullmatch(key) or scope not in ("video","series"):
                raise prefs.Invalid("Select a video or series.")
            entries=media.jobs(media.catalog(INBOX,STATE)["items"],media.revisions(STATE))
            row=entries.get(key)
            if not row:
                raise prefs.Invalid("Video no longer in the library.")
            show=media.series(row)
            if scope=="series" and not show:
                raise prefs.Invalid("Choose a TV series.")
            if scope=="video" and ((OUT/key).exists() or (EXCHANGE/key/"done.json").exists()):
                raise prefs.Invalid("This video is already finished.")
            rules=media.exclusions(STATE)
            selection=rules["series" if scope=="series" else "videos"]
            value=show["id"] if scope=="series" else key
            if op=="skip" and value not in selection:
                selection.append(value)
            if op=="restore" and value in selection:
                selection.remove(value)
            write(STATE/"queue-skips.json",rules)
            if op=="skip":
                lane=media.priority(STATE)
                remaining=[k for k in lane["keys"] if k in entries and not media.skipped(k,entries[k],rules)]
                if len(remaining)!=len(lane["keys"]):
                    media.write_priority(STATE,remaining,lane["front"])
            target=media.next_video(STATE,EXCHANGE)
            if target in entries and media.skipped(target,entries[target],rules):
                media.choose_next(STATE,EXCHANGE,"")
            t.event("Queue selection removed" if op=="skip" else "Queue selection restored",key,scope=scope)
        elif op=="media-run":
            target=data.get("target")
            if target!="":
                if not isinstance(target,str) or not KEY.fullmatch(target):
                    raise prefs.Invalid("Choose a video from the media queue.")
                row=media.jobs(media.catalog(INBOX,STATE)["items"],media.revisions(STATE)).get(target)
                if (not row or row.get("superseded") or media.skipped(target,row,media.exclusions(STATE)) or (OUT/target).exists()
                        or (EXCHANGE/target/"done.json").exists() or (STATE/f"{target}.error.json").exists()
                        or (EXCHANGE/target/"analysis-error.json").exists()):
                    raise prefs.Invalid("Choose an available, unfinished video. Retry failed videos first.")
            media.choose_next(STATE,EXCHANGE,target)
        elif op=="autopilot":
            if data.get("enabled") is False:
                autopilot.disable(STATE)
            elif data.get("enabled") is True:
                autopilot.enable(STATE,INBOX,data)
            elif "limits" in data:
                autopilot.set_limits(STATE,data["limits"])
            elif "perDay" in data:
                autopilot.set_limit(STATE,data["perDay"])
            else:
                raise prefs.Invalid("Choose a publishing mode.")
        elif op=="processing":
            write(STATE/"processing.json",prefs.validate_pipeline(data))
            t.event("Processing settings saved")
        elif op=="youtube":
            if autopilot.status(STATE)["enabled"]:
                raise prefs.Invalid("Stop Autopilot before changing publishing defaults.")
            write(STATE/"youtube.json",prefs.validate(data))
            t.event("YouTube defaults saved")
        elif op=="client":
            if youtube.save_client(data.get("json")):
                autopilot.disable(STATE)
        elif op=="connect":
            origin=data.get("origin")
            url,nonce,redirect=youtube.begin(data.get("destination","media"),
                                             origin if isinstance(origin,str) else None)
            result=JSONResponse({"url":url})
            result.set_cookie("af_oauth",nonce,httponly=True,samesite="lax",max_age=600,
                              secure=redirect.startswith("https:"),path=youtube.PATH)
            return result
        elif op=="verify":
            youtube.verify(STATE,destination=data.get("destination","media"))
        elif op=="disconnect":
            youtube.disconnect(data.get("destination","media"))
            autopilot.disable(STATE)
        else:
            return Response(status_code=404)
        return JSONResponse(settings())
    except prefs.Invalid as exc:
        return JSONResponse({"error":str(exc)},400)
    except youtube.Rejected as exc:
        why=("YouTube's upload limit is reached for now. Try again in a few hours." if exc.limit else
             "YouTube refused this Short: "+(exc.message or exc.reason)[:200]+" Nothing was uploaded.")
        return JSONResponse({"error":why},409)
    except Exception as exc:
        t.failure("Settings or YouTube request failed",exc,params.get("key"))
        reason="Check YouTube Studio before trying again." if op=="upload" else "Check credentials, storage permissions and activity logs."
        return JSONResponse({"error":reason},502)
    finally:
        youtube.LOCK.release()


async def body(request,limit):
    """Read a JSON object, or give the error response."""
    if request.headers.get("content-type","").split(";")[0]!="application/json":
        return Response(status_code=415)
    raw=bytearray()
    async for chunk in request.stream():
        if len(raw)+len(chunk)>limit:
            return Response(status_code=413)
        raw.extend(chunk)
    try:
        data=json.loads(raw)
        if not isinstance(data,dict):
            raise ValueError()
    except (ValueError,RecursionError):
        return Response(status_code=400)
    return data


async def edit(request):
    data=await body(request,48000)
    if isinstance(data,Response):
        return data
    if request.path_params=={"op":"password"}:
        try:
            await run_in_threadpool(auth.change, PASSWORD, data.get("new"), data.get("confirm"),
                                    current=data.get("current"))
        except auth.Invalid as exc:
            return JSONResponse({"error":str(exc)},400)
        except (OSError,ValueError):
            return JSONResponse({"error":"Could not save the password. Check the dashboard auth folder and permissions."},503)
        t.event("Dashboard password changed")
        return JSONResponse({"changed":True})
    if request.path_params=={"op":"download-shorts"}:
        # Reading files needs no upload lock, so downloads work during a transfer.
        try:
            return JSONResponse(await run_in_threadpool(prepare_download,data))
        except prefs.Invalid as exc:
            return JSONResponse({"error":str(exc)},400)
    if request.path_params=={"op":"upload-order"}:
        # Only changes what goes out next, so it also works during a transfer.
        try:
            if set(data)!={"titles"}:
                raise prefs.Invalid("Choose the order of the series in the upload queue.")
            await run_in_threadpool(autopilot.set_title_order,STATE,data["titles"])
        except prefs.Invalid as exc:
            return JSONResponse({"error":str(exc)},400)
        except OSError:
            return JSONResponse({"error":"Could not save the upload order. Check storage permissions."},503)
        return JSONResponse({"saved":True})
    return await run_in_threadpool(mutate,request.path_params,data)


def callback(request):
    status="failed"
    try:
        q=request.query_params
        with youtube.LOCK:
            youtube.finish(STATE,q.get("state"),request.cookies.get("af_oauth"),q.get("code"))
            autopilot.disable(STATE)
        status="connected"
    except Exception as exc:
        t.failure("YouTube authorization failed",exc)
    response=RedirectResponse("/#youtube?oauth="+status,status_code=303)
    if status=="connected":
        response.delete_cookie("af_oauth",path="/youtube/callback")
    return response


def action(request):
    name, value = request.path_params["name"], request.path_params["value"]
    if name in PAUSES and value in ("pause","resume"):
        if value=="pause":
            write(PAUSES[name], True)
        else:
            PAUSES[name].unlink(missing_ok=True)
        t.event(name.title()+(" paused" if value=="pause" else " resumed"))
    elif name=="retry" and KEY.fullmatch(value):
        if (OUT/value).exists() or (EXCHANGE/value).is_symlink():
            return Response(status_code=409)
        for marker in (STATE/f"{value}.error.json", EXCHANGE/value/"analysis-error.json"):
            if marker.is_file():
                marker.unlink()
                t.event("Retry requested",value)
                break
        else:
            return Response(status_code=409)
    else:
        return Response(status_code=404)
    return Response(status_code=204)


def stories(request):
    try:
        if "sid" in request.path_params:
            return JSONResponse(longform.detail(STATE,request.path_params["sid"]))
        return JSONResponse(dict(stories=longform.listing(STATE),options=longform.options()))
    except prefs.Invalid as exc:
        return JSONResponse({"error":str(exc)},404)


def story_file(request):
    try:
        path=longform.asset(STATE,request.path_params["sid"],request.path_params["name"])
    except prefs.Invalid:
        return Response(status_code=404)
    kind={".jpg":"image/jpeg",".wav":"audio/wav",".mp4":"video/mp4",".srt":"text/plain"}[path.suffix]
    name=None
    if "download" in request.query_params:
        name=longform.load(STATE,request.path_params["sid"])["title"]+path.suffix
    return FileResponse(path,media_type=kind,filename=name)


def change_story(sid,op,data):
    """One edit from the Stories page. Answers with the updated story, so the page never shows an older state."""
    if op=="create" and sid=="new":
        return longform.detail(STATE,longform.create(STATE,data)["id"])
    if op=="delete":
        longform.delete(STATE,sid)
        t.event("Story deleted",story=sid)
        return {}
    if op=="run":
        longform.request(STATE,sid,data)
    elif op=="stop":
        longform.stop(STATE,sid,data.get("task"))
    elif op in ("save","scene","insert","remove","move","split","join","cast-add","cast-save","cast-remove","approve"):
        with longform.editing(STATE,sid) as story:
            target=data.pop("id",None)
            if op=="save":
                longform.save(story,data)
            elif op=="scene":
                longform.edit_scene(story,target,data)
            elif op=="approve":
                longform.approve(story,data.get("part"),data.get("scenes"))
            elif op.startswith("cast-"):
                longform.edit_cast(story,op,target,data)
            else:
                longform.arrange(story,op,target,data)
    else:
        raise prefs.Invalid("Unknown action.")
    return longform.detail(STATE,sid)


async def story_edit(request):
    data=await body(request,400000)   # Notes and pasted scripts are long.
    if isinstance(data,Response):
        return data
    try:
        return JSONResponse(await run_in_threadpool(change_story,request.path_params["sid"],request.path_params["op"],data))
    except prefs.Invalid as exc:
        return JSONResponse({"error":str(exc)},400)
    except OSError as exc:
        t.failure("Could not save the story",exc)
        return JSONResponse({"error":"Could not save. Check space and permissions of the state folder."},503)


def icon(request):
    return Response(status_code=204)


def asset(request):
    name = request.path_params.get("name","index.html")
    if name in ("cover-coast.webp","cover-city.webp","cover-lake.webp","cover-skyline.webp","cover-chip.webp"):
        return FileResponse(ASSETS/name,media_type="image/webp")
    if name not in ("index.html","app.js","series.js","overview.js","settings.js","stories.js","style.css","stories.css"):
        return Response(status_code=404)
    return FileResponse(ASSETS/name)


app = Starlette(lifespan=startup,routes=[
    Route("/favicon.ico", icon), Route("/",asset), Route("/api/state",snapshot), Route("/api/logs",logs),
    Route("/diagnostics",diagnostics), Route("/preview/{key}/{n:int}",preview), Route("/video/{key}/{n:int}",video),
    Route("/export/{key}/{n:int}",video), Route("/download/{token}",download), Route("/youtube/callback",callback),
    Route("/api/stories",stories), Route("/api/stories/{sid}",stories), Route("/story/{sid}/{name}",story_file),
    Route("/api/stories/{sid}/{op}",story_edit,methods=["POST"]),
    Route("/api/settings/{op}",edit,methods=["POST"]),
    Route("/api/clip/{key}/{n:int}/{op}",edit,methods=["POST"]),
    Route("/api/{name}/{value}",action,methods=["POST"]), Route("/{name}",asset)])


async def access(request,call_next):
    try:
        authorized=await run_in_threadpool(auth.authenticate,PASSWORD,request.headers.get("authorization",""))
    except OSError:
        return Response("Check the dashboard password file on the server.",503)
    if not authorized:
        return Response(status_code=401,headers={"WWW-Authenticate":'Basic realm="Afterframe", charset="UTF-8"'})
    if request.method=="POST" and (request.headers.get("x-afterframe")!="console" or request.headers.get("sec-fetch-site","same-origin")!="same-origin"):
        return Response(status_code=403)
    try:
        response=await call_next(request)
    except Exception as exc:
        t.failure("Dashboard request failed",exc)
        return Response(status_code=500)
    cache = "private, max-age=120" if request.url.path.startswith(("/preview/","/story/")) and response.status_code == 200 else "no-store"
    response.headers.update({"Referrer-Policy":"no-referrer","Cache-Control":cache,"X-Content-Type-Options":"nosniff",
                             "Content-Security-Policy":"default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"})
    return response


app.add_middleware(BaseHTTPMiddleware, dispatch=access)
