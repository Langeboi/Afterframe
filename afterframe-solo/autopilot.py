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


def status(state):
    config = configuration(state)
    return dict(available=edition.RELEASE, enabled=bool(config.get("session")),
                interval=config.get("interval",300), next_at=config.get("next_at",0),
                includeQueue=config.get("includeQueue",False), includePulse=config.get("includePulse",False),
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
    interval = data.get("interval")
    if type(interval) is not int or not 1 <= interval <= 10080:
        raise prefs.Invalid("Enter an interval of 1–10080 minutes.")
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
    youtube.verify(state,channel,primary)
    # Snapshot names too, so a partially copied file cannot become eligible as its size changes.
    excluded = []
    if not include_queue:
        index=media.discover(inbox,strict=True)
        excluded = [row["origin"]+"/"+row["relative"] for row in index["items"].values()]
    roots={name:str(path) for name,path in media.roots(inbox).items()}
    config = dict(policy=1, pulseChannel=pulse_channel, includeQueue=include_queue, includePulse=include_pulse,
                  session=secrets.token_hex(16), channel=channel, defaults=defaults,
                  interval=interval, next_at=0, excluded=excluded, roots=roots, started=time.time_ns())
    write(state/"autopilot.json",config)
    t.event("Autopilot enabled for new episodes",visibility=defaults["privacy"],interval=interval,
            includeQueue=include_queue,includePulse=include_pulse)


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
    if config["next_at"] > time.time():
        return
    if (youtube.connection(youtube.primary())["channel"].get("id") != config["channel"]
            or prefs.defaults(state) != config["defaults"]):
        raise prefs.Invalid("Channel or YouTube settings changed.")
    manifests = [p for p in out.glob("*/episode.json") if re.fullmatch("[0-9a-f]{20}",p.parent.name)
                 and not p.is_symlink() and not p.parent.is_symlink()]
    # A busy TV library can otherwise keep news (which lacks episode
    # priority metadata) at the bottom of the list indefinitely.
    preferred="pulse" if config.get("lastDestination")=="media" else "media"
    def priority(path):
        item=read(path)
        turn=config.get("includePulse",False) and youtube.destination(item)==preferred
        return (turn,item.get("media",{}).get("priority",[0]*4),-path.stat().st_mtime_ns)
    holds=redo_holds(media.revisions(state))
    for path in sorted(manifests,key=priority,reverse=True):
        key=path.parent.name
        manifest=read(path)
        if manifest.get("session") != config["session"]:
            continue
        for n in range(1,len(manifest["clips"])+1):
            if not eligible(state,config,key,manifest,n,holds):
                continue
            item=clip_file(key,n)
            if not item:
                raise prefs.Invalid("Expected a verified local video.")
            video,clip=item
            data=prefs.validate(prefs.draft(state,key,n,clip),clip=True)
            if data["privacy"]!=config["defaults"]["privacy"] or data["audience"]!=config["defaults"]["audience"]:
                raise prefs.Invalid("Review visibility and audience.")
            # Reserve the slot before starting. The upload ledger also blocks ambiguous retries.
            config["next_at"]=time.time()+60*config["interval"]
            write(state/"autopilot.json",config)
            channel=config["channel"]
            if youtube.destination(manifest)=="pulse":
                channel=config["pulseChannel"]
                if youtube.connection("pulse")["channel"].get("id")!=channel:
                    raise prefs.Invalid("Pulse channel changed. Review the connected channels.")
            youtube.transfer(state,key,n,video,data,channel,automatic=True)
            config["lastDestination"]=youtube.destination(manifest)
            config["next_at"]=time.time()+60*config["interval"]
            write(state/"autopilot.json",config)
            return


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
