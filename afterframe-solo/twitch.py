"""Find popular Twitch clips and collect the ones the owner may use.

Search works for any channel. Twitch only hands an app a clip's video when the signed-in
account is the broadcaster or one of their editors, so automatic downloads are limited to
those channels. Public link imports use the separate clip_download worker.

Runs in the dashboard process, which is the only one that can read the saved credentials.
Clips land in STATE/twitch/library as <clip id>.mp4 with a .json sidecar. media.py treats that
folder as a third library, so the controller edits them like any other source.
"""
import json
import os
from datetime import datetime, timedelta, timezone
import re
import shutil
import subprocess
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from common import EXCHANGE, clean, write
import media
from preferences import Invalid, stored
import telemetry as t
import youtube

API = "https://api.twitch.tv/helix/"
AUTH = "https://id.twitch.tv/oauth2/"
SCOPES = "editor:manage:clips channel:manage:clips"
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
CLIP_ID = re.compile(r"[A-Za-z0-9_-]{4,120}")
LOGIN = re.compile(r"[a-z0-9_]{2,25}")
LANGUAGE = "en"            # The transcription and caption checks only read English.
LONGEST = 65               # Twitch clips run up to 60 seconds.
MAX_BYTES = 400*1024*1024
KEEP_SOURCE = 14*86400     # Finished source clips stay this long so a Short can be redone.
KEEP_FOUND = 14*86400
SHOWN = 60
LOCK = threading.RLock()


class ApiError(OSError):
    def __init__(self, status, message):
        super().__init__(message)
        self.code = status
        self.message = message


def defaults():
    return dict(enabled=True, every=6, perDay=5, days=3, minViews=500, minSeconds=10,
                games=[], watch=[], approved=[])


def names(value, limit, login):
    if not isinstance(value, list) or len(value) > limit or not all(isinstance(x, str) for x in value):
        raise Invalid(f"Enter at most {limit} names.")
    result = []
    for name in value:
        name = name.strip()
        if login:
            name = name.lower().removeprefix("https://").removeprefix("www.").removeprefix("twitch.tv/").strip("@/ ")
            if name and not LOGIN.fullmatch(name):
                raise Invalid(f"{name[:40]} is not a Twitch channel name. Use the name from twitch.tv/name.")
        elif len(name) > 80 or re.search(r"[<>\x00-\x1f]", name):
            raise Invalid("Enter game names exactly as Twitch shows them.")
        if name and name.casefold() not in {x.casefold() for x in result}:
            result.append(name)
    return result


def validate(data):
    if not isinstance(data, dict) or data.keys() != defaults().keys() or type(data["enabled"]) is not bool:
        raise Invalid("Incomplete Twitch settings.")
    for key, low, high, label in (("every", 1, 24, "hours between searches"), ("perDay", 0, 25, "clips a day"),
                                  ("days", 1, 30, "clip age in days"), ("minViews", 0, 1000000, "minimum views"),
                                  ("minSeconds", 5, 45, "minimum seconds")):
        if type(data[key]) is not int or not low <= data[key] <= high:
            raise Invalid(f"Set {label} between {low} and {high}.")
    return dict(data, games=names(data["games"], 10, False), watch=names(data["watch"], 30, True),
                approved=names(data["approved"], 30, True))


def config(state):
    return {**defaults(), **stored(state/"twitch-settings.json", {})}


def folder(state):
    path = state/"twitch"/"library"
    if path.is_symlink() or path.parent.is_symlink():
        raise Invalid("Unexpected Twitch folder link.")
    path.mkdir(parents=True, exist_ok=True)
    return path


def records(state):
    """Clips found so far, keyed by clip ID."""
    return stored(state/"twitch"/"clips.json", {}) if (state/"twitch").is_dir() else {}


def save_records(state, rows):
    folder(state)
    write(state/"twitch"/"clips.json", rows)


def note(state, **fields):
    write(state/"twitch-status.json", {**stored(state/"twitch-status.json", {}), **fields})


# Sign-in. The device flow needs a client ID only: no secret and no redirect address.

def account():
    return stored(youtube.DIRECTORY/"twitch.json", {})


def save_account(data):
    path = youtube.DIRECTORY/"twitch.json"
    write(path, data)
    path.chmod(0o600)


def send(url, data=None, headers=None, timeout=25):
    request = Request(url, urlencode(data).encode() if data is not None else None, headers or {})
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except HTTPError as exc:
        try:
            message = str(json.loads(exc.read(20000).decode("utf-8", "replace")).get("message", ""))
        except (OSError, ValueError, AttributeError):
            message = ""
        raise ApiError(exc.code, clean(message, 200) or f"HTTP {exc.code}") from None


def begin(client_id):
    """Ask Twitch for a code the owner enters on twitch.tv."""
    client_id = client_id.strip() if isinstance(client_id, str) else ""
    if not re.fullmatch(r"[a-z0-9]{20,40}", client_id):
        raise Invalid("Paste the Client ID from your app in the Twitch developer console.")
    try:
        reply = send(AUTH+"device", dict(client_id=client_id, scopes=SCOPES))
    except ApiError as exc:
        raise Invalid(f"Twitch did not accept this Client ID ({exc.message}). Check it and that the app's Client Type is Public.") from None
    uri = str(reply["verification_uri"])
    if urlsplit(uri).scheme != "https" or not (urlsplit(uri).hostname or "").endswith("twitch.tv"):
        raise Invalid("Twitch returned an unexpected sign-in address.")
    with LOCK:
        write(youtube.DIRECTORY/"twitch-flow.json", dict(client_id=client_id, device=reply["device_code"], code=reply["user_code"],
              uri=uri, interval=max(5, int(reply.get("interval", 5))), expires=time.time()+int(reply["expires_in"])))
    t.event("Twitch sign-in started")


def poll(state):
    """Finish a sign-in once the owner has approved it on twitch.tv."""
    path = youtube.DIRECTORY/"twitch-flow.json"
    with LOCK:
        flow = stored(path, {})
        if not flow:
            return False
        if time.time() > flow["expires"]:
            path.unlink(missing_ok=True)
            note(state, error="The Twitch code expired. Connect again to get a new one.")
            return False
        try:
            token = send(AUTH+"token", dict(client_id=flow["client_id"], scopes=SCOPES, device_code=flow["device"],
                                            grant_type=DEVICE_GRANT))
        except ApiError as exc:
            if exc.code == 400 and "pending" in exc.message.lower():
                return False
            path.unlink(missing_ok=True)
            note(state, error=f"Twitch sign-in failed ({exc.message}). Connect again.")
            return False
        path.unlink(missing_ok=True)
        data = dict(client_id=flow["client_id"], access=token["access_token"], refresh=token["refresh_token"],
                    expires=time.time()+int(token.get("expires_in", 14400)), checked=time.time())
        user = send(API+"users", headers={"Authorization": "Bearer "+data["access"], "Client-Id": data["client_id"]})["data"][0]
        data.update(id=user["id"], login=user["login"], name=user["display_name"])
        save_account(data)
        note(state, error="", next=0)
    t.event("Twitch connected")
    return True


def disconnect(state):
    with LOCK:
        for name in ("twitch.json", "twitch-flow.json"):
            (youtube.DIRECTORY/name).unlink(missing_ok=True)
        note(state, error="")
    t.event("Twitch disconnected locally")


def refresh(data):
    """Each refresh token works once, so the new pair is saved before anything else happens."""
    try:
        token = send(AUTH+"token", dict(client_id=data["client_id"], grant_type="refresh_token", refresh_token=data["refresh"]))
    except ApiError as exc:
        if exc.code in (400, 401):
            (youtube.DIRECTORY/"twitch.json").unlink(missing_ok=True)
            raise Invalid("The Twitch sign-in has expired. Connect Twitch again.") from None
        raise
    data = dict(data, access=token["access_token"], refresh=token["refresh_token"],
                expires=time.time()+int(token.get("expires_in", 14400)), checked=time.time())
    save_account(data)
    return data


def session():
    with LOCK:
        data = account()
        if not data:
            raise Invalid("Connect Twitch first.")
        if time.time() > data["expires"]-300:
            return refresh(data)
        if time.time() > data.get("checked", 0)+3600:
            # Twitch asks apps that stay signed in to validate their token every hour.
            try:
                send(AUTH+"validate", headers={"Authorization": "OAuth "+data["access"]})
            except ApiError as exc:
                if exc.code != 401:
                    raise
                return refresh(data)
            data["checked"] = time.time()
            save_account(data)
        return data


def api(path, **params):
    data = session()
    query = urlencode([(k, v) for k, values in params.items() for v in (values if isinstance(values, list) else [values])])
    for attempt in range(2):
        try:
            return send(API+path+"?"+query, headers={"Authorization": "Bearer "+data["access"], "Client-Id": data["client_id"]})
        except ApiError as exc:
            if exc.code == 401 and not attempt:
                with LOCK:
                    current = account()
                    data = refresh(data) if current.get("access") == data["access"] else current
                continue
            if exc.code == 429 and not attempt:
                time.sleep(5)
                continue
            raise


# Search

def popularity(row, now):
    """Views, favouring clips that reached them quickly."""
    age = max(0, now-row["created"])/3600
    return row["views"]/(age+12)**.6


def entry(row, games, users):
    created = datetime.fromisoformat(row["created_at"].replace("Z", "+00:00")).timestamp()
    login = users.get(row["broadcaster_id"], "")
    return dict(id=row["id"], url="https://clips.twitch.tv/"+row["id"], title=clean(row.get("title", ""), 140),
                streamer=clean(row["broadcaster_name"], 40), login=login, broadcaster=row["broadcaster_id"],
                clipper=clean(row.get("creator_name", ""), 40), game=games.get(row.get("game_id", ""), ""),
                views=int(row["view_count"]), seconds=float(row["duration"]), created=created, found=time.time(), status="new")


def lookup(path, field, values, key="id"):
    found = {}
    for i in range(0, len(values), 100):
        for row in api(path, **{field: values[i:i+100]})["data"]:
            found[row[key]] = row
    return found


def search(state, settings):
    """Look through the chosen games and channels and keep the clips that qualify."""
    now = time.time()
    me = session()
    since = datetime.fromtimestamp(now, timezone.utc)-timedelta(days=settings["days"])
    window = dict(started_at=since.strftime("%Y-%m-%dT%H:%M:%SZ"),
                  ended_at=datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), first=100)
    logins = list(dict.fromkeys([me["login"], *settings["approved"], *settings["watch"]]))
    channels = lookup("users", "login", logins, "login")
    missing = [x for x in logins if x not in channels]
    games = lookup("games", "name", settings["games"]) if settings["games"] else {}
    # Named channels alone are a complete choice. Otherwise start from what people watch now.
    if not settings["games"] and not settings["watch"]:
        games = {row["id"]: row for row in api("games/top", first=12)["data"]}
    known = {x["name"].casefold() for x in games.values()}
    missing += [x for x in settings["games"] if x.casefold() not in known]
    rows = []
    for field, ids in (("broadcaster_id", [x["id"] for x in channels.values()]), ("game_id", list(games))):
        for value in ids:
            cursor = {}
            for _ in range(3):
                reply = api("clips", **{field: value}, **window, **cursor)
                rows += reply["data"]
                after = (reply.get("pagination") or {}).get("cursor")
                # Results are sorted by views, so stop once they drop below the minimum.
                if not after or not reply["data"] or reply["data"][-1]["view_count"] < settings["minViews"]:
                    break
                cursor = dict(after=after)
    own = {channels[x]["id"] for x in (me["login"], *settings["approved"]) if x in channels}
    fresh = {}
    for row in rows:
        if (row.get("language") == LANGUAGE and settings["minSeconds"] <= row["duration"] <= LONGEST
                and row["view_count"] >= (0 if row["broadcaster_id"] == me["id"] else settings["minViews"])
                and CLIP_ID.fullmatch(row["id"])):
            fresh[row["id"]] = row
    extra = sorted({r["game_id"] for r in fresh.values() if r.get("game_id") and r["game_id"] not in games})
    titles = {k: v["name"] for k, v in {**games, **(lookup("games", "id", extra) if extra else {})}.items()}
    users = {x["id"]: x["login"] for x in channels.values()}
    unknown = sorted({r["broadcaster_id"] for r in fresh.values()}-set(users))
    if unknown:
        users.update({k: v["login"] for k, v in lookup("users", "id", unknown).items()})
    with LOCK:
        saved = records(state)
        before = len(saved)
        for key, row in fresh.items():
            item = entry(row, titles, users)
            if key in saved:
                saved[key].update({k: item[k] for k in ("views", "title", "login", "game")})
            else:
                saved[key] = item
            saved[key]["auto"] = row["broadcaster_id"] in own
        added = len(saved)-before
        for key, row in list(saved.items()):
            if row["status"] in ("new", "hidden", "failed") and now-row["found"] > KEEP_FOUND:
                del saved[key]
        save_records(state, saved)
    t.event("Twitch search finished", clips=len(fresh), added=added, games=len(games), channels=len(channels))
    return added, missing


def add_link(state, url):
    """Add one clip by its Twitch link."""
    parts = urlsplit(url.strip()) if isinstance(url, str) else urlsplit("")
    host = (parts.hostname or "").removeprefix("www.").removeprefix("m.")
    path = parts.path.strip("/").split("/")
    clip = path[0] if host == "clips.twitch.tv" else path[2] if host == "twitch.tv" and len(path) == 3 and path[1] == "clip" else ""
    if not CLIP_ID.fullmatch(clip):
        raise Invalid("Paste a clip link such as https://clips.twitch.tv/ClipName.")
    rows = api("clips", id=clip)["data"]
    if not rows:
        raise Invalid("Twitch has no clip at this link. It may have been deleted.")
    row = rows[0]
    if row["duration"] > LONGEST:
        raise Invalid("This clip is longer than a minute.")
    games = lookup("games", "id", [row["game_id"]]) if row.get("game_id") else {}
    users = lookup("users", "id", [row["broadcaster_id"]])
    with LOCK:
        saved = records(state)
        old = saved.get(row["id"], {})
        if old.get("status") != "ready":
            saved[row["id"]] = dict(entry(row, {k: v["name"] for k, v in games.items()}, {k: v["login"] for k, v in users.items()}),
                                    picked=True, auto=approved(state, users.get(row["broadcaster_id"], {}).get("login")))
            save_records(state, saved)
    t.event("Twitch clip added by link")


def approved(state, login):
    return bool(login) and (login == account().get("login") or login in config(state)["approved"])


def hide(state, clip):
    with LOCK:
        saved = records(state)
        if saved.get(clip, {}).get("status") not in ("new", "failed"):
            raise Invalid("This clip is no longer in the list.")
        saved[clip]["status"] = "hidden"
        save_records(state, saved)


# Collecting the video

def inspect_video(path):
    """Check length and streams before using any downloaded file."""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-show_entries", "format=duration:stream=codec_type",
                              "-of", "json", str(path)], capture_output=True, check=True, timeout=60).stdout
        data = json.loads(out)
        duration = float(data["format"]["duration"])
        kinds = {s["codec_type"] for s in data["streams"]}
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        raise Invalid("This file is not a readable video.") from None
    if "video" not in kinds:
        raise Invalid("The clip needs a video track.")
    if not 5 <= duration <= 120:
        raise Invalid("Choose a clip between 5 and 120 seconds.")
    return duration, kinds


def check_video(path, seconds):
    duration, kinds = inspect_video(path)
    if "audio" not in kinds:
        raise Invalid("The clip needs both picture and sound.")
    if seconds is not None and abs(duration-seconds) > 3:
        raise Invalid(f"This video is {duration:.0f} seconds long and the clip is {seconds:.0f}. Check that you picked the right file.")
    return duration


def keep(state, clip, part, how, source=None):
    """Move a checked video into the library with its credits, then mark the clip ready."""
    with LOCK:
        saved = records(state)
        row = saved.get(clip)
        if source is not None:
            if row and (row["status"] in ("ready", "done") or
                        (source.get("discovered") and row["status"] == "hidden")):
                return None
            row = saved[clip] = source
        if not row or row["status"] in ("ready", "done"):
            raise Invalid("This clip is already in the queue." if row else "This clip is no longer in the list.")
        row["seconds"] = check_video(part, row["seconds"])
        library = folder(state)
        path = library/f"{clip}.mp4"
        fields = ("id", "url", "title", "streamer", "login", "clipper", "game", "views", "created", "platform", "imported", "silent")
        write(path.with_suffix(".json"), {k: row[k] for k in fields if k in row})
        os.replace(part, path)
        row.update(status="ready", how=how, ready=time.time(), key=media.file_id("twitch", path.name, path.stat()))
        row.pop("error", None)
        save_records(state, saved)
    t.event("Clip ready to edit", row["key"], label=row["streamer"]+" · "+row["title"], how=how)
    return row["key"]


def temporary(state, clip):
    return folder(state)/f".{clip}.{threading.get_ident()}.part"


def fetch(state, clip):
    """Download one clip through Twitch's own endpoint, which checks the channel's permission."""
    row = records(state)[clip]
    me = session()
    reply = api("clips/downloads", editor_id=me["id"], broadcaster_id=row["broadcaster"], clip_id=clip)["data"]
    url = next((x.get("landscape_download_url") or x.get("portrait_download_url") for x in reply if x.get("clip_id") == clip), None)
    if not url or urlsplit(url).scheme != "https":
        raise Invalid("Twitch offered no download for this clip.")
    part = temporary(state, clip)
    try:
        with urlopen(url, timeout=60) as response, part.open("wb") as target:
            size = 0
            while chunk := response.read(1 << 20):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise Invalid("The clip file is too large.")
                target.write(chunk)
        return keep(state, clip, part, "Twitch download")
    finally:
        part.unlink(missing_ok=True)


def explain(exc, row):
    if isinstance(exc, ApiError) and exc.code == 403:
        return f"{row['streamer']} has not made your Twitch account an editor."
    return exc.message if isinstance(exc, ApiError) else str(exc) if isinstance(exc, Invalid) else "Download failed. It will be tried again."


def collect(state, settings):
    """Download the most popular new clips from approved channels, up to the daily limit."""
    now = time.time()
    saved = records(state)
    room = settings["perDay"]-sum(r.get("how") == "Twitch download" and now-r.get("ready", 0) < 86400 for r in saved.values())
    refused = set()
    count = 0
    ready = [r for r in saved.values() if r["status"] in ("new", "failed") and approved(state, r["login"])
             and r.get("tries", 0) < 3]
    for row in sorted(ready, key=lambda r: (not r.get("picked"), -popularity(r, now))):
        if count >= room:
            break
        if row["broadcaster"] in refused:
            continue
        if shutil.disk_usage(state).free < 2*1024**3:
            t.event("Twitch downloads paused", level="warn", reason="Less than 2 GB of free space")
            break
        try:
            fetch(state, row["id"])
            count += 1
        except (OSError, KeyError, ValueError) as exc:
            reason = explain(exc, row)
            forbidden = isinstance(exc, ApiError) and exc.code == 403
            if forbidden:
                refused.add(row["broadcaster"])
            with LOCK:
                latest = records(state)
                if latest.get(row["id"], {}).get("status") in ("new", "failed"):
                    # A missing permission can be granted later, so it does not use up the tries.
                    latest[row["id"]].update(status="failed", error=reason, tries=row.get("tries", 0)+(not forbidden))
                    save_records(state, latest)
            t.event("Twitch download failed", level="warn", reason=reason, label=row["streamer"])
    return count


def tidy(state):
    """Remove source clips that were finished two weeks ago. The Shorts stay."""
    with LOCK:
        saved = records(state)
        changed = False
        for clip, row in list(saved.items()):
            if row["status"] != "ready" or time.time()-row.get("ready", 0) < KEEP_SOURCE:
                continue
            if not (EXCHANGE/row["key"]/"done.json").is_file():
                continue
            for suffix in (".mp4", ".json"):
                (folder(state)/(clip+suffix)).unlink(missing_ok=True)
            # Remember the ID so the same clip is not collected twice.
            row["status"] = "done"
            changed = True
        for clip, row in list(saved.items()):
            if row["status"] == "done" and time.time()-row["ready"] > 90*86400:
                del saved[clip]
                changed = True
        if changed:
            save_records(state, saved)


def run(state):
    """One search and collection. Returns the number of downloaded clips."""
    settings = config(state)
    now = time.time()
    note(state, running=True, error="", requested=False)
    problem, missing, added, count = "", [], 0, 0
    try:
        added, missing = search(state, settings)
        count = collect(state, settings)
        tidy(state)
    except Invalid as exc:
        problem = str(exc)
    except (OSError, KeyError, ValueError) as exc:
        t.failure("Twitch search failed", exc)
        problem = f"Twitch search failed ({exc.message})." if isinstance(exc, ApiError) else "Twitch could not be reached. Check the server's internet connection."
    finally:
        # A failed search is retried after an hour instead of a full interval.
        delay = 3600 if problem else settings["every"]*3600
        note(state, running=False, error=problem, missing=missing, checked=now, next=now+delay, added=added, downloaded=count)
    return count


def request_run(state):
    if not account():
        raise Invalid("Connect Twitch first.")
    note(state, requested=True)


def tick(state):
    if (youtube.DIRECTORY/"twitch-flow.json").is_file():
        poll(state)
    if not account():
        return
    status_ = stored(state/"twitch-status.json", {})
    due = config(state)["enabled"] and time.time() >= status_.get("next", 0)
    if status_.get("requested") or due:
        run(state)


def monitor(stop, state):
    note(state, running=False)
    next_cleanup = 0
    while not stop.wait(6):
        try:
            if time.time() >= next_cleanup:
                tidy(state)
                next_cleanup = time.time()+86400
            tick(state)
        except Exception as exc:
            t.failure("Twitch check failed", exc)
            stop.wait(60)


def status(state):
    data = account()
    flow = stored(youtube.DIRECTORY/"twitch-flow.json", {})
    last = stored(state/"twitch-status.json", {})
    now = time.time()
    saved = records(state)
    waiting = [r for r in saved.values() if r["status"] in ("new", "failed")]
    waiting.sort(key=lambda r: (not r.get("picked"), -popularity(r, now)))
    done = sorted((r for r in saved.values() if r["status"] == "ready"), key=lambda r: -r["ready"])
    fields = ("id", "url", "title", "streamer", "game", "views", "seconds", "created", "error", "key", "how")
    def public(row):
        return dict({k: row[k] for k in fields if k in row}, auto=row["login"] == data.get("login") or row["login"] in settings["approved"])
    settings = config(state)
    return dict(config=settings, connected=bool(data), login=data.get("login", ""), name=data.get("name", ""), clientId=data.get("client_id", ""),
                flow=dict(code=flow["code"], uri=flow["uri"], expires=flow["expires"]) if flow else None,
                running=bool(last.get("running")), queued=bool(last.get("requested")), error=last.get("error", ""),
                missing=last.get("missing", []), checked=last.get("checked"), next=last.get("next"),
                today=sum(now-r.get("ready", 0) < 86400 for r in saved.values() if r["status"] in ("ready", "done")),
                waiting=len(waiting), clips=[public(r) for r in waiting[:SHOWN]], recent=[public(r) for r in done[:12]])
