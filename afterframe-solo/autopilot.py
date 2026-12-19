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
SAMPLES = {430432:"e45b447f67bc5384c69277537b7ca57244e1c5c833ba413a56665c5bfa00db1c",
           6070196:"c5398e40cd21b14f8597fedac4689054c07ebe6a0a275b90723616436ebf99f6"}


def configuration(state):
    if not edition.RELEASE:
        return {}
    config = prefs.stored(state/"autopilot.json", {})
    # Pre-split sessions only had authorization for one channel.
    if config.get("includePulse") and not config.get("pulseChannel"):
        if youtube.primary()=="pulse":
            config["pulseChannel"]=config.get("channel")
        else:
            config["includePulse"]=False
    # Require explicit activation in this version. Never revive a pre-switch session.
    return config if not config.get("session") or config.get("policy")==1 else {}


def per_day(config):
    if config.get("perDay"):
        return config["perDay"]
    # Sessions started before the daily limit used a fixed gap in minutes.
    return max(1,min(100,round(1440/config.get("interval",1440/PER_DAY))))


def gap(config):
    """Seconds between upload starts, so the daily limit is spread evenly over 24 hours."""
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
    if youtube.primary()=="media":
        found["media"]=config.get("channel")
        if config.get("secondChannel"):
            found["media2"]=config["secondChannel"]
    if config.get("includePulse") and config.get("pulseChannel"):
        found["pulse"]=config["pulseChannel"]
    return found


def next_slot(config,destination,recent):
    """When this channel may start its next upload: evenly spaced, at most per_day in any 24 hours."""
    times=recent.get(targets(config).get(destination),[])
    limit=per_day(config)
    slots=config.get("slots") or {}
    return max(slots.get(destination,config.get("next_at",0)),
               times[-1]+gap(config) if times else 0,
               times[-limit]+DAY if len(times)>=limit else 0)


def status(state):
    config = configuration(state)
    recent=recent_uploads(state)
    on=bool(config.get("session"))
    channels={name:dict(channel=channel,today=len(recent.get(channel,[])),
                        next_at=next_slot(config,name,recent)) for name,channel in targets(config).items()} if on else {}
    return dict(available=edition.RELEASE, enabled=on,
                perDay=per_day(config) if on else PER_DAY,
                gapMinutes=round((gap(config) if on else DAY/PER_DAY)/60),
                channels=channels, next_at=min((c["next_at"] for c in channels.values()),default=0),
                includeQueue=config.get("includeQueue",False), includePulse=config.get("includePulse",False),
                includeSecond=bool(config.get("secondChannel")),
                stopped=config.get("stopped",""))


def disable(state, reason=""):
    write(state/"autopilot.json", {"stopped":reason})
    t.event("Autopilot stopped", level="warn" if reason else "info")


def enable(state, inbox, data):
    if not edition.RELEASE:
        raise prefs.Invalid("This test build only permits individually confirmed uploads.")
    if configuration(state).get("session"):
        raise prefs.Invalid("Autopilot is already running.")
    primary=youtube.primary()
    channel = youtube.connection(primary)["channel"].get("id")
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
    include_queue=data.get("includeQueue",False)
    include_pulse=data.get("includePulse",False)
    if type(include_queue) is not bool or type(include_pulse) is not bool:
        raise prefs.Invalid("Choose which sources to publish.")
    pulse_channel=None
    if primary=="pulse":
        if not include_pulse or data.get("pulseChannel")!=channel:
            raise prefs.Invalid("Confirm the Pulse channel.")
        pulse_channel=channel
    elif include_pulse:
        pulse_channel=youtube.connection("pulse")["channel"].get("id")
        if not pulse_channel or pulse_channel==channel or data.get("pulseChannel")!=pulse_channel:
            raise prefs.Invalid("Connect and confirm a separate Pulse channel first.")
        youtube.verify(state,pulse_channel,"pulse")
    second=None
    if data.get("includeSecond",False) is not False:
        second=youtube.connection("media2")["channel"].get("id") if primary=="media" else None
        if (data.get("includeSecond") is not True or not second or second==channel
                or data.get("secondChannel")!=second):
            raise prefs.Invalid("Connect and confirm the second TV and movies channel first.")
        youtube.verify(state,second,"media2")
    youtube.verify(state,channel,primary)
    # Snapshot names too, so a partially copied file cannot become eligible as its size changes.
    excluded = []
    if not include_queue:
        index=media.discover(inbox,strict=True)
        excluded = [row["origin"]+"/"+row["relative"] for row in index["items"].values()]
    roots={name:str(path) for name,path in media.roots(inbox).items()}
    config = dict(policy=1, pulseChannel=pulse_channel, includeQueue=include_queue, includePulse=include_pulse,
                  session=secrets.token_hex(16), channel=channel, defaults=defaults,
                  secondChannel=second, perDay=daily, next_at=0,
                  # Offset the second channel by half a gap so the two don't upload together.
                  slots=dict(media=0,pulse=0,media2=time.time()+DAY/daily/2 if second else 0), excluded=excluded, roots=roots, started=time.time_ns())
    write(state/"autopilot.json",config)
    t.event("Autopilot enabled for new episodes",visibility=defaults["privacy"],perDay=daily,
            includeQueue=include_queue,includePulse=include_pulse,secondChannel=bool(second))


def set_limit(state, daily):
    """Change the daily limit of a running session without asking for its confirmations again."""
    config = configuration(state)
    if not config.get("session"):
        raise prefs.Invalid("Turn on auto-upload first.")
    if type(daily) is not int or not 1 <= daily <= 100:
        raise prefs.Invalid("Choose between 1 and 100 Shorts a day.")
    before = per_day(config)
    config.update(perDay=daily)
    config.pop("interval", None)
    write(state/"autopilot.json", config)
    t.event("Auto-upload daily limit changed", previous=before, perDay=daily)


def admission(state,source,inbox=None):
    """Called once when the first local job record is created, never on a retry."""
    config = configuration(state)
    if not config.get("session"):
        return None
    inbox=inbox or source.parent
    if config.get("roots")!={name:str(path) for name,path in media.roots(inbox).items()}:
        return None
    origin,relative=media.location(source,inbox)
    if origin+"/"+relative in config["excluded"]:
        return None
    stat = source.stat()
    if not config["includeQueue"] and stat.st_ctime_ns <= config["started"]:
        return None
    if stat.st_size in SAMPLES and hashlib.sha256(source.read_bytes()).hexdigest() == SAMPLES[stat.st_size]:
        return None
    return config["session"]


def redo_holds(history):
    return {(r.get("parent",r["source"]),r.get("clip")) for r in history.values()}


def eligible(state,config,key,manifest,n,holds=None):
    session=config.get("session")
    if not edition.RELEASE or not session or manifest.get("session") != session:
        return False
    if youtube.destination(manifest)=="pulse":
        if not config.get("includePulse") or not config.get("pulseChannel"):
            return False
    elif prefs.stored(state/f"{key}.json",{}).get("session") != session:
        return False
    # When a user has requested a replacement, don't send the old cut automatically.
    if holds is None:
        holds=redo_holds(media.revisions(state))
    if (key,n) in holds or (key,None) in holds:
        return False
    if media.deleted(state,key,n).exists():
        return False
    ledger=state/"uploads"
    return not any(path.exists() for path in (
        ledger/f"{key}-{n}.pending", ledger/f"{key}-{n}.sent", prefs.draft_path(state,key,n)))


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
    if (youtube.connection(youtube.primary())["channel"].get("id") != config["channel"]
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
    for _,name in ready:
        found=next_short(state,config,ordered,name,holds)
        if not found:
            continue
        key,n,manifest=found
        item=clip_file(key,n)
        if not item:
            raise prefs.Invalid("Expected a verified local video.")
        video,clip=item
        data=prefs.validate(prefs.draft(state,key,n,clip),clip=True)
        if data["privacy"]!=config["defaults"]["privacy"] or data["audience"]!=config["defaults"]["audience"]:
            raise prefs.Invalid("Review visibility and audience.")
        # Reserve the slot before starting. The upload ledger also blocks ambiguous retries.
        config["slots"]={**slots,**due,name:time.time()+gap(config)}
        write(state/"autopilot.json",config)
        youtube.transfer(state,key,n,video,data,channels[name],automatic=True,target=name)
        config["slots"][name]=time.time()+gap(config)
        write(state/"autopilot.json",config)
        return


def next_short(state,config,ordered,destination,holds):
    for path in ordered:
        key=path.parent.name
        manifest=read(path)
        if manifest.get("session") != config["session"] or destination not in youtube.channels_for(youtube.destination(manifest)):
            continue
        for n in range(1,len(manifest["clips"])+1):
            if eligible(state,config,key,manifest,n,holds):
                return key,n,manifest
    return None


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
