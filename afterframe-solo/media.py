"""Read-only, recursive share discovery and a local queue index for the dashboard."""
from datetime import date, datetime, timezone
from pathlib import Path
import hashlib
import os
import re
import stat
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
    return paths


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


def metadata(path,origin,relative,st,sidecar=None):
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


def discover(inbox,strict=False,local_only=False,previous=None):
    previous=previous or {}
    items={}
    health=[]
    paths={"inbox":inbox} if local_only else roots(inbox)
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


def catalog(inbox,state,refresh=False):
    path=state/"media-index.json"
    previous={}
    if path.is_file() and not path.is_symlink():
        previous=read(path)
        if not refresh:
            return previous
        if previous.get("mounts")!={k:str(v) for k,v in roots(inbox).items()}:
            previous={}
        if previous and 0 <= time.time()-previous["scanned"] < int(os.getenv("LIBRARY_SCAN_SECONDS","30")):
            return previous
    index=discover(inbox,local_only=not refresh,previous=previous.get("items"))
    if refresh:
        if index["roots"]!=previous.get("roots"):
            for root in index["roots"]:
                t.event("Media source scan",level="warn" if root["errors"] else "info",**root)
        index["mounts"]={k:str(v) for k,v in roots(inbox).items()}
        write(path,index)
    return index


def observe(inbox,state,seen):
    index=catalog(inbox,state,True)["items"]
    now=time.monotonic()
    for key in list(seen):
        if key not in index:
            del seen[key]
    for key,info in index.items():
        if key not in seen:
            seen[key]=now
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


def run_first(state):
    return set(preferences.stored(state/"queue-first.json",{}).get("keys",[]))


def prioritize(state,exchange,out,index,key,clear):
    """Select one title's current jobs. New seasons added later enter normally."""
    row=index.get(key)
    if not row:
        raise preferences.Invalid("This title is no longer in the library.")
    show=series(row)
    if not show and row["kind"]!="movie":
        raise preferences.Invalid("Choose a movie or series.")
    group=[k for k,item in index.items() if series(item)==show] if show else [key]
    if clear:
        if not run_first(state).intersection(group):
            raise preferences.Invalid("The priority selection has changed.")
        keys=[]
    else:
        rules=exclusions(state)
        keys=[k for k in group if not skipped(k,index[k],rules) and not (out/k).exists()
              and not (exchange/k/"done.json").exists() and not (exchange/k/"analysis-error.json").exists()
              and not (state/f"{k}.error.json").exists()]
        if not keys:
            raise preferences.Invalid("No waiting work for this title. Restore or retry the video first.")
    write(state/"queue-first.json",dict(keys=keys))
    t.event("Queue priority cleared" if clear else "Title selected to run first",key,
            label=show["label"] if show else row["label"],count=len(keys))


def queue(inbox,state,seen,exchange,first=""):
    index=observe(inbox,state,seen)
    now=time.monotonic()
    sources=roots(inbox)
    rules=exclusions(state)
    ordered=schedule(index,first,preferences.pipeline(state)["episodeOrder"])
    selected=run_first(state)
    if selected:
        # Preserve episode order and any explicit single-video Pulse release.
        ordered.sort(key=lambda k:(k!=first,k not in selected))
    for key in ordered:
        if (exchange/"processing.pause").exists():
            return
        if now-seen[key]<int(os.getenv("SETTLE_SECONDS","90")):
            continue
        if ((exchange/key/"done.json").exists() or (state/f"{key}.error.json").exists()
                or (exchange/key/"analysis-error.json").exists()):
            continue
        info=index[key]
        if skipped(key,info,rules) or info["origin"] not in sources:
            continue
        root=sources[info["origin"]]
        path=root/info["relative"]
        if not path.is_relative_to(root) or ".." in path.parts:
            continue
        try:
            if path.resolve()!=path or not path.is_file() or identity(path,inbox)!=key:
                continue
        except (OSError,RuntimeError):
            continue
        yield path,key,info


def dashboard_order(job):
    done=job["stage"] in ("Complete","Archived")
    priority=job.get("priority",[0,0,0,0])
    return (not job.get("active"),not job.get("runFirst"),done,[-v for v in priority] if not done else [],-job["ts"])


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
