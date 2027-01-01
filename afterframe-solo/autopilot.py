"""One local scheduler per Solo installation. No OAuth or network access on intake."""
import hashlib
import re
import secrets
import time

import edition
import media
import preferences as prefs
import telemetry as t
import youtube
from common import read, write

DAY = 86400
PER_DAY = 25    # default daily limit; YouTube allows 100 API uploads per project per day
LIMIT_BACKOFF = 3*3600   # wait after YouTube reports its upload limit, then try again
QUEUE = "upload-queue.json"   # Shorts added by hand, sent before newly finished ones
ORDER = "upload-order.json"   # series and movies in the order they should go out, if the owner chose one
SAMPLES = {430432:"e45b447f67bc5384c69277537b7ca57244e1c5c833ba413a56665c5bfa00db1c",
           6070196:"c5398e40cd21b14f8597fedac4689054c07ebe6a0a275b90723616436ebf99f6"}


def configuration(state):
    if not edition.RELEASE:
        return {}
    config = prefs.stored(state/"autopilot.json", {})
    # Require explicit activation in this version. Never revive a pre-switch session.
    return config if not config.get("session") or config.get("policy")==1 else {}


QUOTA = 100     # uploads one Google project can make in a day, shared by every channel


def per_day(config,destination=None):
    """The daily limit, for one channel when it has its own share."""
    own=(config.get("limits") or {}).get(destination)
    if own:
        return own
    if config.get("perDay"):
        return config["perDay"]
    # Sessions started before the daily limit used a fixed gap in minutes.
    return max(1,min(100,round(1440/config.get("interval",1440/PER_DAY))))


def gap(config,destination=None):
    """Seconds between upload starts, so the daily limit is spread evenly over 24 hours."""
    if (config.get("limits") or {}).get(destination):
        return DAY/per_day(config,destination)
    return DAY/per_day(config) if config.get("perDay") or not config.get("interval") else 60*config["interval"]


def recent_uploads(state,now=None):
    """{channel id: [start times]} for manual and automatic uploads in the last 24 hours."""
    now=now or time.time()
    ledger=state/"uploads"
    found={}
    if not ledger.is_dir():
        return found
    for path in ledger.iterdir():
        # A receipt's file time is when it last changed, never before its upload started.
        if path.suffix not in (".sent",".pending") or path.is_symlink() or path.stat().st_mtime<=now-DAY:
            continue
        try:
            receipt=read(path)
        except (OSError,ValueError):
            receipt={}
        when=receipt.get("started") or path.stat().st_mtime
        if when>now-DAY:
            found.setdefault(receipt.get("channel",""),[]).append(when)
    return {channel:sorted(times) for channel,times in found.items()}


def targets(config):
    """Destination name -> channel id for every channel this session may publish to."""
    found={}
    found["media"]=config.get("channel")
    if config.get("secondChannel"):
        found["media2"]=config["secondChannel"]
    if config.get("thirdChannel"):
        found["media3"]=config["thirdChannel"]
    return found


def next_slot(config,destination,recent):
    """When this channel may start its next upload: evenly spaced, at most per_day in any 24 hours."""
    times=recent.get(targets(config).get(destination),[])
    limit=per_day(config,destination)
    slots=config.get("slots") or {}
    return max(slots.get(destination,config.get("next_at",0)),
               times[-1]+gap(config,destination) if times else 0,
               times[-limit]+DAY if len(times)>=limit else 0)


def status(state):
    config = configuration(state)
    recent=recent_uploads(state)
    on=bool(config.get("session"))
    channels={name:dict(channel=channel,today=len(recent.get(channel,[])),perDay=per_day(config,name),
                        gapMinutes=round(gap(config,name)/60),
                        next_at=next_slot(config,name,recent)) for name,channel in targets(config).items()} if on else {}
    return dict(available=edition.RELEASE, enabled=on,
                perDay=per_day(config) if on else PER_DAY,
                gapMinutes=round((gap(config) if on else DAY/PER_DAY)/60),
                channels=channels, next_at=min((c["next_at"] for c in channels.values()),default=0),
                includeQueue=config.get("includeQueue",False),
                includeSecond=bool(config.get("secondChannel")),
                includeThird=bool(config.get("thirdChannel")),
                ownLimits=bool(config.get("limits")),
                stopped=config.get("stopped",""))


def disable(state, reason=""):
    write(state/"autopilot.json", {"stopped":reason})
    t.event("Autopilot stopped", level="warn" if reason else "info")


def enable(state, inbox, data):
    if not edition.RELEASE:
        raise prefs.Invalid("This test build only permits individually confirmed uploads.")
    if configuration(state).get("session"):
        raise prefs.Invalid("Autopilot is already running.")
    channel = youtube.connection("media")["channel"].get("id")
    defaults = prefs.validate(prefs.defaults(state))
    daily = data.get("perDay",PER_DAY)
    if type(daily) is not int or not 1 <= daily <= 100:
        raise prefs.Invalid("Choose between 1 and 100 Shorts a day.")
    if not channel or not defaults["audience"]:
        raise prefs.Invalid("Verify a channel and save the correct audience first.")
    if (data.get("channel") != channel or data.get("defaults") != defaults
            or data.get("confirm") is not True or data.get("rights") is not True):
        raise prefs.Invalid("Confirm the saved visibility, audience, channel and publishing rights.")
    if any((state/"uploads").glob("*.pending")):
        raise prefs.Invalid("Check unfinished uploads in YouTube Studio first.")
    include_queue=data.get("includeQueue",True)
    if type(include_queue) is not bool:
        raise prefs.Invalid("Choose whether to include the queue.")
    def extra(destination,include,field,label):
        if data.get(include,False) is False:
            return None
        found=youtube.connection(destination)["channel"].get("id")
        if data.get(include) is not True or not found or found==channel or data.get(field)!=found:
            raise prefs.Invalid(f"Connect and confirm the {label} TV and movies channel first.")
        youtube.verify(state,found,destination)
        return found
    second=extra("media2","includeSecond","secondChannel","second")
    third=extra("media3","includeThird","thirdChannel","third")
    if third and third==second:
        raise prefs.Invalid("Use a different YouTube channel for each destination.")
    youtube.verify(state,channel)
    excluded = []   # kept for older readers; admission no longer skips files already in the library
    roots=shares(inbox)
    config = dict(policy=1, includeQueue=include_queue,
                  session=secrets.token_hex(16), channel=channel, defaults=defaults,
                  secondChannel=second, thirdChannel=third, perDay=daily, next_at=0,
                  slots=dict(media=0,media2=0,media3=0), excluded=excluded, roots=roots, started=time.time_ns())
    write(state/"autopilot.json",config)
    t.event("Autopilot enabled for new episodes",visibility=defaults["privacy"],perDay=daily,
            includeQueue=include_queue,secondChannel=bool(second),thirdChannel=bool(third))


def set_limit(state, daily):
    """Change the daily limit of a running session without asking for its confirmations again."""
    config = configuration(state)
    if not config.get("session"):
        raise prefs.Invalid("Turn on auto-upload first.")
    if type(daily) is not int or not 1 <= daily <= 100:
        raise prefs.Invalid("Choose between 1 and 100 Shorts a day.")
    before = per_day(config)
    config.update(perDay=daily)
    config.pop("limits", None)
    config.pop("interval", None)
    write(state/"autopilot.json", config)
    t.event("Auto-upload daily limit changed", previous=before, perDay=daily)


def check_limits(config,limits):
    """Validate a {destination: Shorts per day} split for the channels of this session."""
    channels=targets(config)
    if (type(limits) is not dict or set(limits)!=set(channels)
            or any(type(n) is not int or not 1<=n<=QUOTA for n in limits.values())):
        raise prefs.Invalid("Choose between 1 and 100 Shorts a day for each channel.")
    if sum(limits.values())>QUOTA:
        raise prefs.Invalid(f"The channels share {QUOTA} uploads a day. Lower one of the limits.")
    return dict(limits)


def set_limits(state, limits):
    """Give each channel its own daily limit, for example 70, 15 and 15."""
    config = configuration(state)
    if not config.get("session"):
        raise prefs.Invalid("Turn on auto-upload first.")
    before={name:per_day(config,name) for name in targets(config)}
    config["limits"]=check_limits(config,limits)
    config.pop("interval", None)
    write(state/"autopilot.json", config)
    t.event("Auto-upload daily limits changed", previous=before, limits=config["limits"])


def shares(inbox):
    """The library folders a session was confirmed for."""
    return {name:str(path) for name,path in media.roots(inbox).items()}


def admission(state,source,inbox=None):
    """Called once when the first local job record is created, never on a retry."""
    config = configuration(state)
    if not config.get("session"):
        return None
    inbox=inbox or source.parent
    if config.get("roots")!=shares(inbox):
        return None
    # Every job that starts while auto-upload is on publishes, however long its file has been in the library.
    stat = source.stat()
    if stat.st_size in SAMPLES and hashlib.sha256(source.read_bytes()).hexdigest() == SAMPLES[stat.st_size]:
        return None
    return config["session"]


def redo_holds(history):
    """(job, clip) pairs replaced by a later redo. Clip None holds every Short of that job."""
    holds=set()
    versions={}
    for key,r in history.items():
        earlier=versions.setdefault(r["source"],[r["source"]])
        if r.get("clip"):
            holds.add((r.get("parent",r["source"]),r["clip"]))
        else:
            # A restart replaces the original and every redo requested before it.
            holds.update((old,None) for old in earlier)
        earlier.append(key)
    return holds


def redo_admission(state,source,inbox,redo):
    """Redone work publishes like a new episode. A redone Short whose scene already went to YouTube stays manual."""
    history=media.revisions(state)
    ledger=state/"uploads"
    step=redo
    while step.get("clip"):
        sent=f"{step['parent']}-{step['clip']}"
        if (ledger/f"{sent}.sent").exists() or (ledger/f"{sent}.pending").exists():
            return None
        # The replaced Short can be a redo itself. Its job holds a single Short, so its own entry names the scene.
        step=history.get(step["parent"],{})
    return admission(state,source,inbox)


def queue(state):
    """Shorts picked by hand for automatic upload, oldest first, as (key, n)."""
    try:
        rows=prefs.stored(state/QUEUE,[])
    except (OSError,ValueError):
        return []
    if not isinstance(rows,list):
        return []
    found=[]
    for row in rows:
        if (isinstance(row,str) and re.fullmatch(r"[a-f0-9]{20}/([1-9]|10)",row)):
            key,n=row.split("/")
            if (key,int(n)) not in found:
                found.append((key,int(n)))
    return found


def save_queue(state,rows):
    write(state/QUEUE,[f"{key}/{n}" for key,n in rows])


def title_id(state,key):
    """The series or movie a finished job belongs to. Restarted versions share their title's place."""
    try:
        info=prefs.stored(state/f"{key}.json",{})
        show=media.series(info) if info.get("relative") and info.get("origin") else None
        if show:
            return show["id"]
        if info.get("relative") and info.get("origin"):
            return hashlib.sha256((info["origin"]+"/"+info["relative"]).encode()).hexdigest()[:20]
    except (OSError,ValueError,AttributeError,TypeError):
        pass
    return key


def title_order(state):
    """Title ids in the chosen upload order. Empty means the automatic order."""
    try:
        rows=prefs.stored(state/ORDER,[])
    except (OSError,ValueError):
        return []
    if not isinstance(rows,list):
        return []
    return list(dict.fromkeys(x for x in rows if isinstance(x,str) and re.fullmatch("[a-f0-9]{20}",x)))


def set_title_order(state,titles):
    """Save which titles upload first. An empty list goes back to the automatic order."""
    if (not isinstance(titles,list) or len(titles)>1000
            or not all(isinstance(x,str) and re.fullmatch("[a-f0-9]{20}",x) for x in titles)
            or len(set(titles))!=len(titles)):
        raise prefs.Invalid("Choose the order of the series in the upload queue.")
    rows=list(titles)
    if rows:
        # A title with nothing waiting right now isn't on the list. Keep it behind the one it followed.
        previous=None
        for title in title_order(state):
            if title not in rows:
                rows.insert(rows.index(previous)+1 if previous else 0,title)
            previous=title
    write(state/ORDER,rows[:2000])
    t.event("Upload order changed" if rows else "Upload order set to automatic",count=len(titles))


def by_title(state,rows):
    """Put (key, ...) rows in the chosen title order. Titles without a place keep their order at the end."""
    places={title:i for i,title in enumerate(title_order(state))}
    if not places:
        return rows
    ids={key:title_id(state,key) for key in {row[0] for row in rows}}
    return sorted(rows,key=lambda row:places.get(ids[row[0]],len(places)))


def waiting_titles(state,jobs,picked):
    """Titles with Shorts waiting to upload, in the order they go out, for the dashboard."""
    place={short:i for i,short in enumerate(picked)}
    rows=[]
    for job in sorted((j for j in jobs if j["clips"]),key=lambda j:(j.get("priority") or [0]*4,-j["ts"]),reverse=True):
        for clip in job["clips"]:
            if clip["status"] in ("Queued","Scheduled"):
                rows.append((job["key"],clip["index"],job))
    rows.sort(key=lambda row:place.get(row[:2],len(place)))
    found={}
    for key,_,job in by_title(state,rows):
        title=title_id(state,key)
        label=(job.get("series") or {}).get("label") or job.get("label") or job["source"]
        found.setdefault(title,dict(id=title,label=label,count=0))["count"]+=1
    return list(found.values())


def blocked(state,key,n,holds=None):
    """Why this Short can't go out automatically at all, or an empty string."""
    if holds is None:
        holds=redo_holds(media.revisions(state))
    if (key,n) in holds or (key,None) in holds:
        return "held for a redo"
    if media.deleted(state,key,n).exists():
        return "deleted"
    ledger=state/"uploads"
    if (ledger/f"{key}-{n}.sent").exists():
        return "already uploaded"
    if (ledger/f"{key}-{n}.pending").exists():
        return "needs checking in Studio"
    if (ledger/f"{key}-{n}.rejected").exists():
        return "refused by YouTube"
    return ""


def enqueue(state,shorts,clip_file,add=True):
    """Add picked Shorts to the upload queue, or take them out. Caller holds youtube.LOCK."""
    rows=queue(state)
    picked=[(key,int(n)) for key,n in (x.split("/") for x in dict.fromkeys(shorts))]
    if not add:
        left=[row for row in rows if row not in picked]
        save_queue(state,left)
        t.event("Removed from upload queue",count=len(rows)-len(left))
        return dict(removed=len(rows)-len(left),queued=len(left))
    base=prefs.defaults(state)
    holds=redo_holds(media.revisions(state))
    added,skipped=0,{}
    for key,n in picked:
        item=clip_file(key,n)
        why=("no longer available" if not item else "download only" if item[1].get("kind") in youtube.RETIRED
             else blocked(state,key,n,holds))
        if not why and prefs.draft_path(state,key,n).exists():
            # The scheduler only sends with the saved visibility and audience.
            data=prefs.draft(state,key,n,item[1])
            if data.get("privacy")!=base["privacy"] or data.get("audience")!=base["audience"]:
                why="draft visibility or audience differs from Video defaults"
        if why:
            skipped[why]=skipped.get(why,0)+1
        elif (key,n) not in rows:
            rows.append((key,n))
            added+=1
    save_queue(state,rows)
    t.event("Added to upload queue",count=added,skipped=sum(skipped.values()))
    return dict(added=added,skipped=skipped,queued=len(rows))


def eligible(state,config,key,manifest,n,holds=None,picked=None):
    session=config.get("session")
    if not edition.RELEASE or not session:
        return False
    if picked is None:
        picked=set(queue(state))
    chosen=(key,n) in picked
    if not chosen and manifest.get("session") != session:
        return False
    if youtube.destination(manifest)=="retired":
        return False
    if not chosen and prefs.stored(state/f"{key}.json",{}).get("session") != session:
        return False
    # When a user has requested a replacement, don't send the old cut automatically.
    if blocked(state,key,n,holds):
        return False
    # A saved draft holds a Short for manual upload, unless it was added to the queue by hand.
    return chosen or not prefs.draft_path(state,key,n).exists()


def tick(state,out,clip_file):
    """Run at most one transfer. Caller holds the same lock as the manual upload API."""
    config=configuration(state)
    if not config.get("session"):
        return
    if any((state/"uploads").glob("*.pending")):
        raise prefs.Invalid("An upload needs checking in Studio.")
    now=time.time()
    channels=targets(config)
    slots=config.get("slots") or {}
    if min((slots.get(name,config.get("next_at",0)) for name in channels),default=now+1) > now:
        return
    # Count every upload, manual ones and earlier sessions included, so switching
    # auto-upload off and on again can't burst past the daily limit.
    recent=recent_uploads(state,now)
    due={name:next_slot(config,name,recent) for name in channels}
    ready=sorted((when,name) for name,when in due.items() if when<=now)
    if not ready:
        config["slots"]={**slots,**due}
        write(state/"autopilot.json",config)
        return
    if (youtube.connection("media")["channel"].get("id") != config["channel"]
            or prefs.defaults(state) != config["defaults"]):
        raise prefs.Invalid("Channel or YouTube settings changed.")
    for name,channel in channels.items():
        if youtube.connection(name)["channel"].get("id")!=channel:
            raise prefs.Invalid("A connected channel changed. Review the YouTube page.")
    manifests = [p for p in out.glob("*/episode.json") if re.fullmatch("[0-9a-f]{20}",p.parent.name)
                 and not p.is_symlink() and not p.parent.is_symlink()]
    def priority(path):
        item=read(path)
        return (item.get("media",{}).get("priority",[0]*4),-path.stat().st_mtime_ns)
    ordered=sorted(manifests,key=priority,reverse=True)
    holds=redo_holds(media.revisions(state))
    # The channel that has waited longest goes first. Each Short is sent once, to one channel:
    # the shared upload ledger rules out the same Short on both TV and movie channels.
    picked=queue(state)
    for _,name in ready:
        for key,n,manifest in candidates(state,config,ordered,name,holds,picked):
            item=clip_file(key,n)
            if not item:
                raise prefs.Invalid("Expected a verified local video.")
            video,clip=item
            data=prefs.validate(prefs.draft(state,key,n,clip),clip=True)
            if data["privacy"]!=config["defaults"]["privacy"] or data["audience"]!=config["defaults"]["audience"]:
                if (key,n) in picked:
                    # A draft edited after queuing: leave it for manual review instead of stopping everything.
                    save_queue(state,[row for row in queue(state) if row!=(key,n)])
                    t.event("Removed from upload queue",key,clip=n,level="warn",
                            reason="Draft visibility or audience differs from Video defaults")
                    continue
                raise prefs.Invalid("Review visibility and audience.")
            # Reserve the slot before starting. The upload ledger also blocks ambiguous retries.
            config["slots"]={**slots,**due,name:time.time()+gap(config,name)}
            write(state/"autopilot.json",config)
            try:
                youtube.transfer(state,key,n,video,data,channels[name],automatic=True,target=name)
            except youtube.Rejected as exc:
                refused(state,config,name,key,n,exc)
                return
            config["slots"][name]=time.time()+gap(config,name)
            write(state/"autopilot.json",config)
            if (key,n) in picked:
                save_queue(state,[row for row in queue(state) if row!=(key,n)])
            return


def refused(state,config,name,key,n,exc):
    """YouTube refused to open an upload. Nothing was sent, so carry on instead of stopping auto-upload."""
    if exc.limit:
        # The channel or Google project is out of uploads for now. Try the same Short again later.
        config["slots"][name]=time.time()+LIMIT_BACKOFF
        write(state/"autopilot.json",config)
        t.event("Auto-upload waiting for YouTube's upload limit",level="warn",destination=name,reason=exc.reason,
                retry_in_h=LIMIT_BACKOFF//3600)
        return
    # Something about this Short was refused (title, tags, file). Skip it and move on to the next one.
    write(state/"uploads"/f"{key}-{n}.rejected",dict(http=exc.http,reason=exc.reason,detail=exc.message[:240],at=time.time()))
    save_queue(state,[row for row in queue(state) if row!=(key,n)])
    t.event("Short skipped by auto-upload",key,level="warn",clip=n,reason=exc.reason,detail=exc.message[:240])


def candidates(state,config,ordered,destination,holds,picked):
    """Shorts for this channel in upload order. Without a chosen title order, the hand-picked
    queue goes first, in the order added, then new episodes."""
    rows=automatic_order(state,config,ordered,destination,holds,picked)
    yield from by_title(state,list(rows)) if title_order(state) else rows


def automatic_order(state,config,ordered,destination,holds,picked):
    paths={path.parent.name:path for path in ordered}
    fits=lambda manifest: destination in youtube.channels_for(youtube.destination(manifest))
    for key,n in picked:
        path=paths.get(key)
        if not path:
            continue
        manifest=read(path)
        if n<=len(manifest["clips"]) and fits(manifest) and eligible(state,config,key,manifest,n,holds,set(picked)):
            yield key,n,manifest
    for path in ordered:
        key=path.parent.name
        manifest=read(path)
        if manifest.get("session") != config["session"] or not fits(manifest):
            continue
        for n in range(1,len(manifest["clips"])+1):
            if (key,n) not in picked and eligible(state,config,key,manifest,n,holds,set(picked)):
                yield key,n,manifest


def next_short(state,config,ordered,destination,holds,picked=()):
    return next(candidates(state,config,ordered,destination,holds,list(picked)),None)


def run_once(state,out,clip_file):
    if not edition.RELEASE or not youtube.LOCK.acquire(blocking=False):
        return
    try:
        tick(state,out,clip_file)
    except Exception as exc:
        t.failure("Autopilot stopped after an error",exc)
        disable(state,"Review activity logs and YouTube Studio before enabling again.")
    finally:
        youtube.LOCK.release()


def monitor(stop,state,out,clip_file):
    while not stop.wait(10):
        run_once(state,out,clip_file)
