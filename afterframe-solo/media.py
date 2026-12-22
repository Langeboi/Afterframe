"""Read-only, recursive share discovery and a local queue index for the dashboard."""
from datetime import date, datetime, timezone
from pathlib import Path
import hashlib
import os
import re
import stat
import secrets
import time

from common import clean, read, write
import telemetry as t
import preferences

VIDEOS = {".mp4",".m4v",".mov",".mkv",".webm",".avi",".ts",".m2ts"}
SKIP = {"extras","bonus","behind the scenes","trailers","featurettes","samples","sample",
        "deleted scenes","interviews","@eadir","recycle","subs","subtitles"}
EP = re.compile(r"(?i)(?<![a-z0-9])(?:s(\d{1,3})[ ._-]*e(\d{1,4})|(\d{1,2})x(\d{1,3}))(?!\d)")
DATE = re.compile(r"(?<!\d)((?:19|20)\d\d)[. _-](\d\d)[. _-](\d\d)(?!\d)")
YEAR = re.compile(r"(?<![a-z0-9])((?:19|20)\d\d)(?![a-z0-9])", re.I)


def roots(inbox):
    paths={"inbox":inbox}
    for key,var in (("tv","TV_ROOT"),("movies","MOVIE_ROOT")):
        if os.getenv(var):
            path=Path(os.environ[var])
            if not path.is_absolute() or path==Path("/") or ".." in path.parts:
                raise ValueError(f"{var} must be an absolute library directory")
            if any(path.is_relative_to(p) or p.is_relative_to(path) for p in paths.values()):
                raise ValueError("Use separate, non-overlapping media roots")
            paths[key]=path
    clips=twitch_library()
    if clips.is_dir() and not clips.is_symlink():
        paths["twitch"]=clips
    return paths


def twitch_library():
    """Clips collected by twitch.py. Written by Solo itself, unlike the read-only shares."""
    return Path(os.getenv("STATE","/state"))/"twitch"/"library"


def location(path,inbox):
    for name,base in roots(inbox).items():
        if path.is_relative_to(base):
            return name,str(path.relative_to(base))
    return "inbox",path.name


def file_id(origin,relative,st):
    name=relative if origin=="inbox" else origin+"/"+relative
    return hashlib.sha256(f"{name}/{st.st_size}/{st.st_mtime_ns}".encode()).hexdigest()[:20]


def identity(path,inbox):
    return file_id(*location(path,inbox),path.stat())


def release(value):
    match=DATE.search(value)
    if match:
        try:
            return date(*map(int,match.groups()))
        except ValueError:
            pass


def twitch_metadata(path,relative,st):
    """Clip details come from the sidecar twitch.py saves next to the video."""
    source=read(path.with_suffix(".json"))
    day=datetime.fromtimestamp(source["created"],timezone.utc).date()
    return dict(origin="twitch",relative=relative,kind="twitch",label=clean(source["streamer"]+" · "+source["title"],90),
                date=day.isoformat(),basis="Clipped",priority=[day.toordinal(),0,0,int(st.st_mtime)],modified=st.st_mtime,twitch=source)


def metadata(path,origin,relative,st,sidecar=None):
    if origin=="twitch":
        return twitch_metadata(path,relative,st)
    stem=path.stem
    ep=EP.search(stem)
    parent=Path(relative).parent.name
    year=next((m for m in reversed(list(YEAR.finditer(stem))) if m.start()>0),None)
    kind="movie" if origin=="movies" or (origin=="inbox" and year and not ep) else "tv"
    season,number=0,0
    when=None
    basis="Release date"
    nfo_year=None
    if sidecar is not None:
        try:
            with sidecar.open("rb") as f:
                xml=f.read(262144).decode("utf-8","ignore")
            for tag in (("aired","premiered") if kind=="tv" else ("premiered","releasedate")):
                match=re.search(r"<"+tag+r">\s*([^<]{4,24})",xml,re.I)
                if match:
                    when=release(match[1])
                    if when:
                        basis="Air date" if kind=="tv" else "Release date"
                        break
            match=re.search(r"<year>\s*((?:19|20)\d\d)",xml,re.I)
            if match:
                nfo_year=match[1]
        except OSError:
            pass
    when=when or release(stem)
    if kind=="tv":
        if ep:
            season,number=int(ep[1] or ep[3]),int(ep[2] or ep[4])
            prefix=stem[:ep.start()].strip(" ._-")
            if not prefix:
                prefix=Path(relative).parent.parent.name if re.match(r"(?i)season[ ._-]*\d",parent) else parent
            label=f"{prefix} S{season:02}E{number:02}"
        else:
            label=stem
    else:
        folder_year=YEAR.search(parent)
        y=str(when.year) if when else nfo_year or (year[1] if year else folder_year[1] if folder_year else None)
        if not when and y:
            when=date(int(y),1,1)
            basis="Release year"
        end=year.start() if year else len(stem)
        name=re.split(r"(?i)\b(?:2160p|1080p|720p|bluray|web-dl|webrip)\b",stem[:end])[0].strip(" ._-([")
        label=(name or stem)+(f" ({y})" if y else "")
    if not when:
        when=datetime.fromtimestamp(st.st_mtime,timezone.utc).date()
        basis="File date"
    priority=[when.toordinal(),season,number,int(st.st_mtime)]
    return dict(origin=origin,relative=relative,kind=kind,label=clean(re.sub(r"[._]+"," ",label),90),
                date=str(when.year) if basis=="Release year" else when.isoformat(),
                basis=basis,priority=priority,modified=st.st_mtime)


def discover(inbox,strict=False,local_only=False,previous=None,paths=None):
    previous=previous or {}
    items={}
    health=[]
    paths=paths or ({"inbox":inbox} if local_only else roots(inbox))
    for origin,base in paths.items():
        errors=[]
        count=len(items)
        def problem(exc):
            if strict:
                raise exc
            errors.append(exc.errno)
        if base.is_symlink():
            problem(OSError("Library root cannot be a symbolic link"))
        else:
            for folder,dirs,files in os.walk(base,onerror=problem,followlinks=False):
                dirs[:]=[d for d in dirs if origin!="inbox" and not d.startswith((".","#"))
                         and d.casefold() not in SKIP and not (Path(folder)/d).is_symlink()]
                nfos={f.casefold():Path(folder)/f for f in files if f.lower().endswith(".nfo")}
                for name in files:
                    path=Path(folder)/name
                    if name.startswith((".","#")) or path.suffix.lower() not in VIDEOS:
                        continue
                    if re.search(r"(?i)(?:^|[ ._-])(?:sample|trailer|featurette|extra|partial|part|tmp)$",path.stem):
                        continue
                    try:
                        st=path.lstat()
                        if not stat.S_ISREG(st.st_mode):
                            continue
                        relative=str(path.relative_to(base))
                        nfo=nfos.get(path.stem.casefold()+".nfo")
                        if not nfo and origin=="movies":
                            nfo=nfos.get("movie.nfo")
                        stamp=None
                        if nfo:
                            ns=nfo.lstat()
                            if stat.S_ISREG(ns.st_mode):
                                stamp=[nfo.name,ns.st_size,ns.st_mtime_ns]
                            else:
                                nfo=None
                        key=file_id(origin,relative,st)
                        cached=previous.get(key)
                        if cached and cached.get("nfo")==stamp:
                            items[key]=cached
                        else:
                            items[key]=dict(metadata(path,origin,relative,st,nfo),nfo=stamp)
                    except OSError as exc:
                        problem(exc)
                    except (ValueError,KeyError,TypeError):
                        # A clip whose details were damaged. Shares never raise these.
                        if origin!="twitch":
                            raise
        health.append(dict(origin=origin,count=len(items)-count,errors=len(errors)))
    # For undated episodes of one show, sort the available date slots by season/episode.
    # This keeps a recently copied older season from jumping ahead of the actual newest episode.
    groups={}
    for info in items.values():
        if info["kind"]=="tv" and info["basis"]=="File date" and info["priority"][2]:
            show=info["label"].rsplit(" S",1)[0].casefold()
            groups.setdefault(show,[]).append(info)
    for group in groups.values():
        slots=sorted(date.fromisoformat(x["date"]).toordinal() for x in group)
        for day,row in zip(slots,sorted(group,key=lambda x:x["priority"][1:])):
            row["priority"][0]=day
    return dict(items=items,roots=health,scanned=time.time())


def with_clips(index,inbox):
    """Bring the collected clips in a saved index up to date.

    The controller only rescans between jobs, so during a long movie new clips would be missing
    from the queue. Their folder is small and local, unlike the shares, so it is read every time."""
    library=twitch_library()
    if not library.is_dir() or library.is_symlink():
        return index
    found=discover(inbox,previous=index["items"],paths={"twitch":library})
    if found["roots"][0]["errors"]:
        return index
    rows={k:v for k,v in index["items"].items() if v["origin"]!="twitch"}
    for key,row in found["items"].items():
        row.setdefault("observed",found["scanned"])
        rows[key]=row
    index["items"]=rows
    index["roots"]=[r for r in index["roots"] if r["origin"]!="twitch"]+found["roots"]
    return index


def catalog(inbox,state,refresh=False):
    path=state/"media-index.json"
    previous={}
    if path.is_file() and not path.is_symlink():
        previous=read(path)
        if not refresh:
            return with_clips(previous,inbox)
        if previous.get("mounts")!={k:str(v) for k,v in roots(inbox).items()}:
            previous={}
        if previous and 0 <= time.time()-previous["scanned"] < int(os.getenv("LIBRARY_SCAN_SECONDS","30")):
            return with_clips(previous,inbox)
    index=discover(inbox,local_only=not refresh,previous=previous.get("items"))
    if refresh:
        if index["roots"]!=previous.get("roots"):
            for root in index["roots"]:
                t.event("Media source scan",level="warn" if root["errors"] else "info",**root)
        # Identity includes mount, relative path, byte count and nanosecond mtime.
        # Carry stability across boots only for an unchanged, observed file.
        old=previous.get("items",{})
        for key,row in index["items"].items():
            row["observed"]=old[key].get("observed",previous["scanned"]) if key in old else index["scanned"]
        index["mounts"]={k:str(v) for k,v in roots(inbox).items()}
        write(path,index)
    return index


def observe(inbox,state,seen):
    index=catalog(inbox,state,True)["items"]
    now=time.monotonic()
    wall=time.time()
    for key in list(seen):
        if key not in index:
            del seen[key]
    for key,info in index.items():
        if key not in seen:
            seen[key]=now-max(0,wall-info.get("observed",wall))
            if not (state/f"{key}.json").exists():
                t.event("Inbox file detected",key,kind=info["kind"],origin=info["origin"],
                        date=info["date"],basis=info["basis"])
    return index


def schedule(index,first,order):
    if order=="newest":
        return sorted(index,key=lambda k:(k==first,index[k]["priority"],k),reverse=True)
    # Rank the folder alongside movies by its freshest release, then walk it from the pilot.
    groups={}
    latest={}
    for key,info in index.items():
        show=series(info)
        group=show["id"] if show else key
        groups[key]=group
        latest[group]=max(latest.get(group,[]),info["priority"])
    def position(key):
        day,season,episode,modified=index[key]["priority"]
        group=groups[key]
        # Specials follow regular seasons. Air date breaks ties for unnumbered files.
        return (key!=first,tuple(-v for v in latest[group]),group,
                season==0,season,episode,day,modified,key)
    return sorted(index,key=position)


def revisions(state):
    return preferences.stored(state/"redo-jobs.json",{})


def jobs(index,history):
    """Expand library sources into versioned jobs without modifying the scan cache."""
    rows=dict(index)
    latest={}
    for key,redo in history.items():
        source=redo["source"]
        if source not in index:
            continue
        rows[key]=dict(index[source],redo=redo)
        if not redo.get("clip"):
            old=latest.get(source,source)
            rows[old]=dict(rows[old],superseded=True)
            latest[source]=key
    return rows


def redo(state,exchange,index,data):
    """Create independent work, plan, draft and upload identities for local review."""
    scope,key,clip=data.get("scope"),data.get("key"),data.get("clip")
    if (scope not in ("series","episode","short") or not isinstance(key,str)
            or not re.fullmatch("[a-f0-9]{20}",key)):
        raise preferences.Invalid("Choose a series, episode or Short.")
    history=revisions(state)
    source=history.get(key,{}).get("source",key)
    row=index.get(source)
    if not row:
        raise preferences.Invalid("Source no longer in the library. Check the media share.")
    show=series(row)
    if scope=="series" and not show:
        raise preferences.Invalid("Select a TV series.")
    if scope=="short":
        if type(clip) is not int or not 1<=clip<=10:
            raise preferences.Invalid("Choose a Short.")
        plan=exchange/key/"plan.json"
        if (plan.parent.is_symlink() or plan.is_symlink() or not plan.is_file()
                or len(read(plan))<clip):
            raise preferences.Invalid("The original edit plan is missing. Restart this episode to select scenes again.")
    rules=exclusions(state)
    latest={r["source"]:k for k,r in history.items() if not r.get("clip")}
    targets={k:v for k,v in index.items() if (series(v) or {}).get("id")==show["id"]} if scope=="series" else {source:row}
    targets={k:v for k,v in targets.items() if not skipped(latest.get(k,k),v,rules)}
    if not targets:
        raise preferences.Invalid("Restore the selection in the media queue first.")
    if data.get("confirm")!=f"{scope}/{key}/{clip if scope=='short' else len(targets)}":
        raise preferences.Invalid("The selection changed. Refresh and confirm again.")
    # Reject repeated clicks, including retries from a stale browser tab.
    for old,entry in history.items():
        if entry["source"] not in targets or old in rules["videos"]:
            continue
        if scope=="short" and entry.get("clip") and (entry["parent"],entry["clip"])!=(key,clip):
            continue
        if not ((exchange/old/"done.json").is_file() or (state/f"{old}.error.json").is_file()
                or (exchange/old/"analysis-error.json").is_file()):
            raise preferences.Invalid("A redo is already queued for this selection.")
    ids=[]
    now=time.time()
    for position,k in enumerate(schedule(targets,"","chronological")):
        new=secrets.token_hex(10)
        entry=dict(source=k,created=now,position=position,scope=scope)
        if scope=="short":
            entry.update(parent=key,clip=clip)
        history[new]=entry
        ids.append(new)
    write(state/"redo-jobs.json",history)
    # A redo goes to the front of the priority lane without preempting the active job.
    lane=priority(state)
    write_priority(state,ids+[k for k in lane["keys"] if k not in ids],ids,lane["jump"])
    t.event("Local redo queued",ids[0],scope=scope,count=len(ids),original=key)
    return dict(count=len(ids),key=ids[0])


def priority(state):
    """The priority lane: job keys in run order. `front` is the latest Run first title
    and `jump` changes whenever Run first should take over from the active job."""
    stored=preferences.stored(state/"queue-first.json",{})
    keys=[k for k in stored.get("keys",[]) if isinstance(k,str)]
    front=[k for k in stored.get("front",[]) if k in keys]
    jump=stored.get("jump",0)
    return dict(keys=keys,front=front,jump=jump if isinstance(jump,(int,float)) else 0)


def write_priority(state,keys,front=(),jump=None):
    keys=list(dict.fromkeys(keys))
    write(state/"queue-first.json",dict(keys=keys,front=[k for k in front if k in keys],
                                        jump=priority(state)["jump"] if jump is None else jump))


def run_first(state):
    return set(priority(state)["keys"])


def title_of(key,info):
    show=series(info)
    return show["id"] if show else key


def lane_positions(keys,index):
    """Number each title in the priority lane from 1, in run order."""
    titles={}
    ranks={}
    for k in keys:
        if k not in index:
            continue
        title=title_of(k,index[k])
        titles.setdefault(title,len(titles)+1)
        ranks[k]=titles[title]
    return ranks


def prioritize(state,exchange,out,index,key,clear,mode="first"):
    """Put one title's current jobs in the priority lane. New seasons added later enter normally.
    `first` moves the title to the front and takes over from the active job at its next safe
    point. `next` adds the title to the end of the lane. `clear` takes it out of the lane.
    `clips` works like `first` for every waiting clip."""
    row=index.get(key)
    if not row:
        raise preferences.Invalid("This title is no longer in the library.")
    show=series(row)
    if not show and row["kind"] not in ("movie","twitch"):
        raise preferences.Invalid("Choose a movie, series or clip.")
    if mode=="clips":
        if row["kind"]!="twitch":
            raise preferences.Invalid("Choose a clip.")
        group=[k for k,item in index.items() if item["kind"]=="twitch"]
    else:
        group=[k for k,item in index.items() if series(item)==show] if show else [key]
    lane=priority(state)
    current=lane["keys"]
    if clear:
        if not set(current).intersection(group):
            raise preferences.Invalid("The priority selection has changed.")
        members=set(group)
        write_priority(state,[k for k in current if k not in members],[k for k in lane["front"] if k not in members])
        t.event("Queue priority cleared",key,label=show["label"] if show else row["label"],count=0)
        return
    rules=exclusions(state)
    keys=[k for k in group if not index[k].get("superseded") and not skipped(k,index[k],rules) and not (out/k).exists()
          and not (exchange/k/"done.json").exists() and not (exchange/k/"analysis-error.json").exists()
          and not (state/f"{k}.error.json").exists()]
    if not keys:
        raise preferences.Invalid("No waiting work for this title. Restore or retry the video first.")
    order=preferences.pipeline(state)["episodeOrder"]
    keys=schedule({k:index[k] for k in keys},"",order)
    members=set(group)
    # Drop finished or vanished entries so the lane only holds waiting work.
    rest=[k for k in current if k not in members and k in index and not (out/k).exists()
          and not (exchange/k/"done.json").exists()]
    label=show["label"] if show else row["label"]
    if mode=="next":
        if set(current).intersection(group):
            raise preferences.Invalid("This title is already in Up next.")
        write_priority(state,rest+keys,[k for k in lane["front"] if k in rest])
        t.event("Title added to Up next",key,label=label,count=len(keys),position=len(lane_positions(rest+keys,index)))
        return
    write_priority(state,keys+rest,keys,time.time())
    t.event("Title selected to run first",key,label=label,count=len(keys))


def next_video(state,exchange):
    """The single video picked with Make Shorts next, until it finishes or fails."""
    target=preferences.stored(state/"media-release.json",{}).get("target","")
    if (isinstance(target,str) and re.fullmatch("[a-f0-9]{20}",target) and not (state/f"{target}.error.json").exists()
            and not (exchange/target/"done.json").exists()
            and not (exchange/target/"analysis-error.json").exists()):
        return target
    return ""


def choose_next(state,exchange,target):
    if target and (exchange/"processing.pause").exists():
        raise preferences.Invalid("Resume processing first.")
    write(state/"media-release.json",dict(target=target))
    t.event("Next video changed",target=target or "schedule")


def queue_order(index,first,order,selected):
    ordered=schedule(index,first,order)
    # Twitch clips are short and date quickly, so they run between episodes, not after the library.
    ordered.sort(key=lambda k:(k!=first,index[k]["kind"]!="twitch"))
    if selected:
        # The priority lane runs in its own order.
        rank={k:i for i,k in enumerate(selected)} if not isinstance(selected,(set,frozenset)) else dict.fromkeys(selected,0)
        ordered.sort(key=lambda k:(k!=first,k not in rank,rank.get(k,0)))
    return ordered


def queue(inbox,state,seen,exchange,first=""):
    index=jobs(observe(inbox,state,seen),revisions(state))
    now=time.monotonic()
    sources=roots(inbox)
    rules=exclusions(state)
    ordered=queue_order(index,first,preferences.pipeline(state)["episodeOrder"],priority(state)["keys"])
    for key in ordered:
        if (exchange/"processing.pause").exists():
            return
        info=index[key]
        source=info.get("redo",{}).get("source",key)
        # Collected clips appear complete, so only shares and the inbox need time to settle.
        settle=0 if info["origin"]=="twitch" else int(os.getenv("SETTLE_SECONDS","90"))
        if info.get("superseded") or now-seen[source]<settle:
            continue
        if ((exchange/key/"done.json").exists() or (state/f"{key}.error.json").exists()
                or (exchange/key/"analysis-error.json").exists()):
            continue
        if skipped(key,info,rules) or info["origin"] not in sources:
            continue
        root=sources[info["origin"]]
        path=root/info["relative"]
        if not path.is_relative_to(root) or ".." in path.parts:
            continue
        try:
            if path.resolve()!=path or not path.is_file() or identity(path,inbox)!=source:
                continue
        except (OSError,RuntimeError):
            continue
        yield path,key,info


def dashboard_order(job):
    done=job["stage"] in ("Complete","Archived")
    priority=job.get("priority",[0,0,0,0])
    lane=job.get("upNext") or 10**6
    return (not job.get("active"),lane,done,[-v for v in priority] if not done else [],-job["ts"])


def series(info):
    """Use a stable show directory across seasons, falling back to a flat library's filename."""
    if info.get("kind")!="tv":
        return None
    path=Path(info["relative"])
    parent=path.parent
    for folder in path.parents:
        if re.fullmatch(r"(?i)(?:season|series|s)[ ._-]*\d+|specials|\d{1,3}",folder.name):
            parent=folder.parent
            break
    match=EP.search(path.stem)
    title=path.stem[:match.start()].strip(" ._-") if match else ""
    if parent.name:
        title=parent.name
    if not title:
        return None
    label=clean(re.sub(r"[._]+"," ",title),100)
    identity=str(parent) if parent.name else label
    key=hashlib.sha256((info["origin"]+"/"+identity.casefold()).encode()).hexdigest()[:20]
    return dict(id=key,label=label)


def exclusions(state):
    path=state/"queue-skips.json"
    return read(path) if path.is_file() else {"videos":[],"series":[]}


def skipped(key,info,rules):
    show=series(info) if rules["series"] else None
    if show and show["id"] in rules["series"]:
        return "series"
    return "video" if key in rules["videos"] else ""


def deleted(state,key,n):
    return state/f"deleted-{key}-{n}.json"
