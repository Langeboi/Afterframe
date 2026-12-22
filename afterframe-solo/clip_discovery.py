"""Scheduled discovery of public Twitch highlights. Manual batches have priority."""
from datetime import datetime
import json
import shutil
import tempfile
import time
from pathlib import Path

import clip_download as clips
from common import clean, write
from preferences import Invalid, stored
import telemetry as log
import twitch

DAY = 86400
WINDOWS = {"24hr": ("LAST_DAY", DAY), "7d": ("LAST_WEEK", 7*DAY), "30d": ("LAST_MONTH", 30*DAY)}
DEFAULTS = dict(enabled=False, scope="popular", sources=[], period="24hr", every=6,
                perDay=5, minViews=500, minSeconds=10)


def validate(data):
    if type(data.get("enabled")) is not bool:
        raise Invalid("Choose whether to enable automatic discovery.")
    if data["enabled"] and data.get("permission") is not True:
        raise Invalid("Confirm permission to download and edit clips from these sources.")
    config = {k: data.get(k) for k in DEFAULTS}
    scope = config["scope"]
    if scope not in ("popular", "channels", "games") or config["period"] not in tuple(WINDOWS):
        raise Invalid("Choose a discovery source and date range.")
    for key, low, high, label in (("every",1,24,"hours between searches"), ("perDay",1,25,"downloads per day"),
                                  ("minViews",0,1000000,"minimum views"), ("minSeconds",5,60,"minimum seconds")):
        if type(config[key]) is not int or not low <= config[key] <= high:
            raise Invalid(f"Set {label} between {low} and {high}.")
    names = config["sources"]
    if not isinstance(names, str):
        raise Invalid("Enter one channel or category per line.")
    config["sources"] = []
    if scope == "channels":
        config["sources"] = clips.channel_names(names)
    elif scope == "games":
        config["sources"] = twitch.names([v for v in names.splitlines() if v.strip()], 10, False)
    if scope != "popular" and not config["sources"]:
        raise Invalid("Add at least one source or choose popular categories.")
    return config


def directory(config):
    """Read only public listings using the Twitch client bundled with the pinned yt-dlp."""
    from yt_dlp import YoutubeDL
    from yt_dlp.extractor.twitch import TwitchBaseIE
    window = WINDOWS[config["period"]][0]
    # UserClipsInput has no language filter. Check the returned language in ranked too.
    language = "" if config["scope"] == "channels" else ", languages: [EN]"
    selection = """clips(first: 20, criteria: {filter: %s%s}) {
        edges { node { slug title viewCount durationSeconds createdAt language
                       broadcaster { id login } game { name } } }
    }""" % (window, language)
    if config["scope"] == "popular":
        query = "{ games(first: 10) { edges { node { name "+selection+" } } } }"
    else:
        source = "user(login:" if config["scope"] == "channels" else "game(name:"
        query = "{ "+" ".join(f"s{i}: {source}{json.dumps(name)}) {{ {selection} }}"
                              for i,name in enumerate(config["sources"]))+" }"
    with YoutubeDL(dict(quiet=True, no_warnings=True, cachedir=False, socket_timeout=20,
                        compat_opts={"no-certifi"})) as dl:
        reply = TwitchBaseIE(dl)._download_base_gql("highlights", {"query":query}, "Reading Twitch highlights")
    data = reply.get("data") or {}
    if not data:
        raise Invalid("Twitch did not return a public clip directory. Will retry automatically.")
    missing = []
    if config["scope"] == "popular":
        groups = [edge["node"] for edge in data["games"]["edges"]]
    else:
        groups = []
        for i,name in enumerate(config["sources"]):
            if data.get(f"s{i}"):
                groups.append(data[f"s{i}"])
            else:
                missing.append(name)
    return [edge["node"] for group in groups if group and group.get("clips")
            for edge in group["clips"]["edges"] if edge.get("node")], missing


def ranked(rows, config, saved, now):
    """Favour fast-growing clips, taking one per broadcaster before repeats."""
    found = {}
    cutoff = now-WINDOWS[config["period"]][1]
    for row in rows:
        try:
            slug = row["slug"]
            owner = row["broadcaster"]
            login = owner["login"].lower()
            created = datetime.fromisoformat(row["createdAt"].replace("Z","+00:00")).timestamp()
            if (not twitch.CLIP_ID.fullmatch(slug) or not twitch.LOGIN.fullmatch(login) or not owner["id"]
                    or saved.get(slug,{}).get("status") in ("hidden","ready","done")
                    or row["language"].lower() != "en" or not cutoff <= created <= now+60
                    or not config["minSeconds"] <= row["durationSeconds"] <= twitch.LONGEST
                    or row["viewCount"] < config["minViews"]):
                continue
            if config["scope"] == "channels" and login not in config["sources"]:
                continue
            job = clips.parse_link("https://clips.twitch.tv/"+slug)
            found[slug] = dict(job, broadcaster=str(owner["id"]), login=login, views=int(row["viewCount"]),
                               title=clean(row["title"],140), game=clean((row.get("game") or {}).get("name",""),80),
                               created=created)
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
            continue
    seen = set()
    first, rest = [], []
    for job in sorted(found.values(), key=lambda j: -twitch.popularity(j,now)):
        (rest if job["broadcaster"] in seen else first).append(job)
        seen.add(job["broadcaster"])
    return first+rest


def load(state):
    return stored(state/"twitch"/"discovery.json", dict(config=DEFAULTS, next=0, pending=[]))


def save(state, value):
    twitch.folder(state)
    write(state/"twitch"/"discovery.json", value)


def recent(saved, now):
    return sorted(r["ready"] for r in saved.values() if r.get("discovered") and r.get("ready",0)>now-DAY)


def status(state):
    value = load(state)
    pending = value.pop("pending")
    value["remaining"] = len(pending)
    value["today"] = len(recent(twitch.records(state), time.time()))
    return value


def configure(state, data):
    with twitch.LOCK:
        old = load(state)
        if data.get("enabled") is False:
            config = dict(old["config"], enabled=False)
        else:
            config = validate(data)
        # Discard old selections immediately. An in-flight request may finish
        # but cannot restore its pending list after the scope changes.
        save(state, dict(config=config, generation=old.get("generation",0)+1, next=0, pending=[]))
    log.event("Twitch discovery settings saved", enabled=config["enabled"], scope=config["scope"])
    clips.WAKE.set()


def request(state):
    with twitch.LOCK:
        value = load(state)
        if not value["config"]["enabled"]:
            raise Invalid("Enable automatic Twitch discovery first.")
        if value.get("working") or value["pending"]:
            raise Invalid("A search or download is already queued.")
        value.update(next=0, error="")
        save(state,value)
    clips.WAKE.set()


def tick(state):
    """Execute one search or one clip. Keep the claimed item until the library commit."""
    with twitch.LOCK:
        value = load(state)
        config = value["config"]
        now = time.time()
        if not config["enabled"] or (not value["pending"] and value["next"] > now):
            return False
        saved = twitch.records(state)
        times = recent(saved, now)
        if len(times) >= config["perDay"]:
            value.update(next=times[-config["perDay"]]+DAY, pending=[], working="")
            save(state,value)
            return False
        job = value["pending"][0] if value["pending"] else None
        value["working"] = "Downloading "+job["login"]+" · "+job["title"] if job else "Searching Twitch"
        save(state,value)

    # Never hold the dashboard lock during network calls or transcoding.
    try:
        if shutil.disk_usage(state).free < 2*1024**3:
            raise Invalid("Less than 2 GB free. Free space before the next search.")
        if job:
            if (job["created"] < now-WINDOWS[config["period"]][1]
                    or saved.get(job["id"], {}).get("status") == "hidden"):
                result = "skipped"
            else:
                with tempfile.TemporaryDirectory(dir=state/"twitch", prefix=".import-") as tmp:
                    result, _ = clips.download(state, job, Path(tmp))
            value["pending"].pop(0)
            value["added"] += int(result=="ready")
        else:
            rows, missing = directory(config)
            candidates = ranked(rows, config, saved, time.time())
            value.update(checked=now, found=len(candidates), missing=missing, error="", failed=0, added=0,
                         pending=candidates[:config["perDay"]+3])
            log.event("Twitch discovery finished", scanned=len(rows), eligible=len(candidates), missing=missing)
        delay = config["every"]*3600
    except Exception as exc:
        reason = str(exc) if isinstance(exc,Invalid) else "Twitch discovery failed. Check connectivity and Activity."
        log.event("Automatic Twitch download failed" if job else "Twitch discovery failed", level="warn",
                  reason=reason, error=type(exc).__name__, label=job["id"] if job else config["scope"])
        if job:
            value["pending"].pop(0)
            value["failed"] += 1
            if value["failed"] >= 3:
                value["pending"] = []
        else:
            value.update(checked=now, found=0, missing=[], added=0, failed=0)
        value["error"] = reason
        delay = 3600

    with twitch.LOCK:
        if load(state)["generation"] == value["generation"]:
            times = recent(twitch.records(state),time.time())
            if len(times) >= config["perDay"]:
                value.update(next=times[-config["perDay"]]+DAY, pending=[])
            elif not value["pending"]:
                value["next"] = time.time()+delay
            value["working"] = ""
            save(state,value)
    return True


def monitor(stop, state):
    while not stop.is_set():
        try:
            if not clips.step(state) and not tick(state):
                clips.WAKE.wait(5)
                clips.WAKE.clear()
        except Exception as exc:
            log.event("Clip queue unavailable", level="error", error=type(exc).__name__)
            stop.wait(30)
