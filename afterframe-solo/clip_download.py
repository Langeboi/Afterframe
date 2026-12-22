"""Public clip imports. Only canonical single-video URLs and Twitch clip lists reach yt-dlp."""
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlsplit

from common import clean, write
from preferences import Invalid, stored
import telemetry as log
import twitch

RANGES = ("24hr", "7d", "30d", "all")
MAX_BATCH = 200
EXTRACTORS = {"Twitch": "twitch:clips", "YouTube": "youtube,youtube:clip",
              "TikTok": "tiktok,vm.tiktok", "Instagram": "Instagram"}
ACTIVE = {"waiting", "working"}
WAKE = threading.Event()


def parse_link(value):
    """Discard tracking parameters, playlists, credentials and arbitrary hosts."""
    if not isinstance(value, str) or len(value) > 2048 or re.search(r"[\s\\]", value):
        raise Invalid("Enter one public clip link per line.")
    try:
        parts = urlsplit(value if "://" in value else "https://"+value)
    except ValueError:
        raise Invalid("Invalid clip link.") from None
    if parts.scheme not in ("http", "https"):
        raise Invalid("Use a public HTTPS link.")
    host = parts.netloc.lower().removeprefix("www.")
    path = parts.path.strip("/")
    query = parse_qs(parts.query)
    def item(site, key, url):
        return dict(site=site, id=key, url="https://"+url, status="waiting")

    if host in ("clips.twitch.tv", "twitch.tv", "m.twitch.tv"):
        if host == "clips.twitch.tv":
            slug = query.get("clip", [""])[0] if path == "embed" else path
        else:
            match = re.fullmatch(r"(?:[\w]+/)?clip/([\w-]+)", path)
            slug = match[1] if match else ""
        if twitch.CLIP_ID.fullmatch(slug):
            return item("Twitch", slug, "clips.twitch.tv/"+slug)
    if host in ("youtube.com", "m.youtube.com", "youtu.be"):
        if host != "youtu.be" and re.fullmatch(r"clip/[a-zA-Z0-9_-]{8,80}", path):
            return item("YouTube", "ytclip_"+path[5:], "www.youtube.com/"+path)
        key = path if host == "youtu.be" else (query.get("v", [""])[0] if path == "watch"
                                             else path[7:] if path.startswith("shorts/") else "")
        if re.fullmatch("[a-zA-Z0-9_-]{11}", key):
            return item("YouTube", "yt_"+key, "www.youtube.com/watch?v="+key)
    if host == "instagram.com":
        match = re.fullmatch(r"(?:[A-Za-z0-9_.]+/)?(?:reels?|p)/([A-Za-z0-9_-]{4,40})", path)
        if match:
            return item("Instagram", "ig_"+match[1], "www.instagram.com/p/"+match[1]+"/")
    if host in ("tiktok.com", "m.tiktok.com", "vm.tiktok.com", "vt.tiktok.com"):
        if host in ("tiktok.com", "m.tiktok.com") and re.fullmatch(r"@[A-Za-z0-9_.]{1,40}/video/[0-9]{6,24}", path):
            return item("TikTok", "tt_"+path.split("/")[-1], "www.tiktok.com/"+path)
        code = path if host.startswith(("vm.", "vt.")) else path[2:] if path.startswith("t/") else ""
        if re.fullmatch("[a-zA-Z0-9_-]{4,40}", code):
            return item("TikTok", "ttlink_"+code, host+"/"+path if host.startswith(("vm.", "vt.")) else "www.tiktok.com/t/"+code)
    raise Invalid("Use a Twitch clip, YouTube video or Short, TikTok video or Instagram Reel or post.")


def download_error(message):
    # Never include signed CDN addresses or the subprocess command in status or logs.
    text = message.lower()
    for needle, hint in (
        ("no module named yt_dlp", "Downloader missing. Rebuild the dashboard image."),
        ("429", "The site is rate limiting downloads. Try again later."),
        ("certificate_verify_failed", "HTTPS verification failed. Check the server clock and certificates."),
        ("login", "This site requires a sign-in. Only public clips are supported."),
        ("sign in", "The site requires a sign-in or verification."),
        ("private", "This clip is private."),
        ("requested format", "No compatible public MP4 was offered."),
        ("not found", "The clip or channel was not found."),
        ("proxy", "The server could not reach the site through its network proxy."),
        ("403", "The site denied this download."),
        ("timed out", "The site timed out. Try again later.")):
        if needle in text:
            return hint
    return "Could not read this public clip or channel. Check the link or retry later."


def extract(url, site, directory, limit=None):
    """Bound the process lifetime, output directory and extractor selection."""
    fields = "id,display_id,title,channel,channel_id,uploader,uploader_id,categories,duration,timestamp,view_count,language,section_start,section_end"
    args = [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-plugin-dirs", "--no-cache-dir",
            "--compat-options", "no-certifi", "--no-progress", "--no-warnings", "--socket-timeout", "18",
            "--retries", "1", "--extractor-retries", "1", "--use-extractors",
            "twitch:videos:clips" if limit else EXTRACTORS[site]]
    if limit:
        args += ["--flat-playlist", "--playlist-end", str(limit), "--print", "%(.{url,title,view_count,duration,language})j"]
    else:
        args += ["--no-playlist", "--playlist-end", "1", "--max-filesize", str(twitch.MAX_BYTES),
                 "--match-filters", "!is_live & duration >=? 5 & duration <=? 120", "--no-simulate",
                 "-f", "bv[ext=mp4][protocol=https][height<=1920]+ba[ext=m4a][protocol=https]/b[ext=mp4][protocol=https]/bv[ext=mp4][protocol=https][height<=1920]",
                 "--merge-output-format", "mp4", "-o", "video.%(ext)s", "--print", "after_move:%(.{"+fields+"})j"]
    # One process group lets a timeout stop FFmpeg and the JS runtime too.
    with subprocess.Popen(args+["--", url], cwd=directory, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, encoding="utf-8", errors="replace", start_new_session=True,
                          stdin=subprocess.DEVNULL) as proc:
        deadline = time.monotonic()+(75 if limit else 240)
        while True:
            try:
                output, error = proc.communicate(timeout=1)
                break
            except subprocess.TimeoutExpired:
                try:
                    oversized = sum(p.stat().st_size for p in directory.iterdir() if p.is_file()) > twitch.MAX_BYTES*2
                except FileNotFoundError:
                    # The downloader can rename a finished fragment while we measure.
                    oversized = False
                if oversized or time.monotonic() >= deadline:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    proc.communicate()
                    raise Invalid("Clip exceeds the size limit." if oversized else "Download timed out. Retry later.")
    if proc.returncode:
        raise Invalid(download_error(error))
    return [json.loads(line) for line in output.split("\n") if line.strip()]


def discover(job, directory):
    items = extract(job["url"], "Twitch", directory, job["limit"])
    result = []
    for row in items:
        if (row.get("language") or "en").lower() != "en":
            continue
        if row.get("duration") is not None and not 5 <= row["duration"] <= twitch.LONGEST:
            continue
        try:
            clip = parse_link(row.get("url"))
        except Invalid:
            continue
        if clip["site"] == "Twitch":
            result.append(dict(clip, title=clean(row.get("title") or "", 140), views=int(row.get("view_count") or 0)))
    if not result:
        raise Invalid("No eligible clips found. Check the channel name or widen the date range.")
    return sorted(result, key=lambda x: -x["views"])


def soundtrack(path):
    """The editor expects an audio stream. Keep genuinely silent public posts silent."""
    duration, kinds = twitch.inspect_video(path)
    if "audio" in kinds:
        return path, False
    output = path.with_name("silent.mp4")
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file", "-i", str(path),
                    "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-map", "0:V:0", "-map", "1:a:0",
                    "-c:v", "copy", "-c:a", "aac", "-t", str(duration), str(output)],
                   check=True, timeout=60, capture_output=True)
    if output.stat().st_size > twitch.MAX_BYTES:
        raise Invalid("Clip exceeds the size limit.")
    return output, True


def download(state, job, directory):
    if twitch.records(state).get(job["id"], {}).get("status") in ("ready", "done"):
        return "duplicate", "Already collected"
    site = job["site"]
    rows = extract(job["url"], site, directory)
    path = directory/"video.mp4"
    if not rows or not path.is_file() or not 0 < path.stat().st_size <= twitch.MAX_BYTES:
        raise Invalid("No eligible MP4. Check the duration, availability and 400 MB limit.")
    meta = rows[0]
    clip, url = job["id"], job["url"]
    owner = meta.get("channel") or meta.get("uploader")
    if site == "TikTok" and re.fullmatch(r"[0-9]{6,24}", str(meta.get("id"))):
        clip = "tt_"+str(meta["id"])
    if job.get("broadcaster") and str(meta.get("channel_id")) != job["broadcaster"]:
        raise Invalid("The broadcaster does not match the discovered clip.")
    if site == "Twitch" and not meta.get("channel"):
        raise Invalid("Missing Twitch broadcaster credit.")
    if not owner:
        raise Invalid("The site did not provide a creator credit.")
    streamer = clean(owner, 40)
    login = streamer.lower() if site == "Twitch" and twitch.LOGIN.fullmatch(streamer.lower()) else ""
    duration = meta.get("duration")
    if meta.get("section_end") is not None:
        duration = meta["section_end"]-meta["section_start"]
    path, silent = soundtrack(path)
    now = time.time()
    row = dict(id=clip, platform=site, url=url, title=clean(meta.get("title") or streamer, 140),
               streamer=streamer, login=login, clipper=clean(meta.get("uploader") or "", 40) if site=="Twitch" else "",
               game=clean((meta.get("categories") or [""])[0], 80) if site=="Twitch" else "",
               views=int(meta.get("view_count") or 0), seconds=duration, created=meta.get("timestamp") or now,
               found=now, status="new", imported=True, silent=silent)
    if job.get("broadcaster"):
        row.update(discovered=True, login=job["login"], game=row["game"] or job["game"])
    how = ("Twitch discovery" if row.get("discovered") else site+" link")+(" · video only" if silent else "")
    key = twitch.keep(state, clip, path, how, source=row)
    if not key:
        return "duplicate", "Already collected"
    return "ready", ("Video only · " if silent else "")+row["title"]


def status(state):
    return stored(state/"twitch"/"imports.json", {"jobs": []})


def save(state, batch):
    twitch.folder(state)
    write(state/"twitch"/"imports.json", batch)


def channel_names(channels):
    names = []
    for line in channels.splitlines():
        if line.strip():
            page = re.fullmatch(r"(?:https?://)?(?:www\.)?twitch\.tv/([a-z0-9_]{2,25})(?:/clips)?/?(?:[?#].*)?",
                                line.strip(), re.IGNORECASE)
            names.append(page[1] if page else line)
    return twitch.names(names, 10, True)


def enqueue(state, data):
    if data.get("permission") is not True:
        raise Invalid("Confirm permission to download and edit these clips.")
    links, channels = data.get("links", ""), data.get("channels", "")
    if not isinstance(links, str) or not isinstance(channels, str):
        raise Invalid("Enter one link or channel per line.")
    logins = channel_names(channels)
    period, limit = data.get("period", "7d"), data.get("limit", 10)
    if type(limit) is not int or not 1 <= limit <= 100 or period not in RANGES:
        raise Invalid("Choose a date range and 1–100 clips per channel.")
    jobs = {}
    for i, line in enumerate(links.splitlines(), 1):
        if line.strip():
            try:
                job = parse_link(line.strip())
            except Invalid as exc:
                raise Invalid(f"Line {i}. {exc}") from None
            jobs[job["url"]] = job
    if not jobs and not logins:
        raise Invalid("Add clip links or at least one Twitch channel.")
    if len(jobs)+limit*len(logins) > MAX_BATCH:
        raise Invalid(f"Choose at most {MAX_BATCH} clips per batch, including channel limits.")
    for login in logins:
        url = f"https://www.twitch.tv/{login}/clips?filter=clips&range={period}"
        jobs[url] = dict(site="Twitch", url=url, channel=login, limit=limit, status="waiting")
    with twitch.LOCK:
        if any(j["status"] in ACTIVE for j in status(state)["jobs"]):
            raise Invalid("Finish or stop the current batch before starting another.")
        save(state, dict(jobs=list(jobs.values()), channels=logins, period=period, limit=limit))
    log.event("Clip batch queued", links=len(jobs)-len(logins), channels=len(logins), limit=limit)
    WAKE.set()


def control(state, action):
    with twitch.LOCK:
        batch = status(state)
        for job in batch["jobs"]:
            if action == "stop" and job["status"] == "waiting":
                job.update(status="stopped")
            if action == "retry" and job["status"] in ("failed", "stopped"):
                job.update(status="waiting", message="")
        batch["stop"] = action == "stop"
        save(state, batch)
    WAKE.set()


def step(state):
    """A single consumer handles every source. A restart picks up the in-flight job."""
    with twitch.LOCK:
        batch = status(state)
        job = next((j for j in batch["jobs"] if j["status"] in ACTIVE), None)
        if not job:
            return False
        job.update(status="working")
        save(state, batch)
    children = []
    try:
        if shutil.disk_usage(state).free < 2*1024**3:
            raise Invalid("Less than 2 GB free. Free space and retry.")
        with tempfile.TemporaryDirectory(dir=state/"twitch", prefix=".import-") as tmp:
            if "channel" in job:
                children = discover(job, Path(tmp))
                outcome, message = "listed", ""
            else:
                outcome, message = download(state, job, Path(tmp))
    except Exception as exc:
        outcome = "failed"
        message = str(exc) if isinstance(exc, Invalid) else "Import failed. Check the downloader and storage."
        log.event("Clip import failed", level="warn", reason=message, source=job["site"], error=type(exc).__name__,
                  label=job.get("channel") or job.get("id"))
    with twitch.LOCK:
        batch = status(state)
        current = next(j for j in batch["jobs"] if j["url"] == job["url"])
        if children:
            known = {j["url"] for j in batch["jobs"]}
            count = 0
            for child in children:
                if child["url"] not in known:
                    if batch.get("stop"):
                        child["status"] = "stopped"
                    batch["jobs"].append(child)
                    known.add(child["url"])
                    count += 1
            message = "1 clip added" if count == 1 else f"{count} clips added"
        current.update(status=outcome, message=message)
        save(state, batch)
    return True
