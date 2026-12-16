"""Runs on the NAS only. Local state is authoritative, worker data is validated."""
import media
import subtitles
import os
from pathlib import Path
import re
import subprocess
import time
import telemetry as t

from common import EXCHANGE, clean, number, read, write
from render import FF, probe, render
from youtube import publish_next

INBOX = Path(os.getenv("INBOX", "/inbox"))
OUT = Path(os.getenv("OUTPUT", "/finished"))
STATE = Path(os.getenv("STATE", "/state"))


def identity(path):
    return media.identity(path,INBOX)


def episode(path):
    name = re.sub(r"[._]+", " ", path.stem)
    match = re.search(r"(?i)\bS\d{1,3}E\d{1,4}\b", name)
    return clean(name[:match.end()] if match else name, 80)


def validate(plan, duration):
    if not isinstance(plan, list) or not 1 <= len(plan) <= 10:
        raise ValueError("Invalid clip count")
    intervals = []
    for c in plan:
        a, b = number(c["start"]), number(c["end"])
        if not (0 <= a < b <= duration and 30 <= b-a <= 59.9):
            raise ValueError("Invalid interval")
        if any(a < end and b > start for start, end in intervals):
            raise ValueError("Overlapping scenes")
        intervals.append((a, b))
        if not isinstance(c["words"], list) or not 1 <= len(c["words"]) <= 600:
            raise ValueError("Missing or excessive captions")
        last = a
        for word in c["words"]:
            start, end, text = word
            if not last <= number(start) < number(end) <= b:
                raise ValueError("Invalid word timing")
            last = start
            word[2] = clean(text, 60)
        c["title"] = clean(c["title"], 64)
        c["description"] = clean(c["description"], 450)
        if not c["title"] or not c["description"]:
            raise ValueError("Empty metadata")
    return plan


def thumbnail(source, key, index, seconds):
    """Derive a small local still from the source. Never block a render on a poster."""
    folder = STATE/"thumbnails"
    name = folder/f"{key}-{index}.jpg"
    try:
        folder.mkdir(exist_ok=True)
        if name.is_file():
            return
        temp = name.with_suffix(".part.jpg")
        subprocess.run(FF + ["-ss", str(seconds), "-i", str(source), "-map", "0:V:0", "-frames:v", "1",
                             "-vf", "scale=640:360:force_original_aspect_ratio=increase,crop=640:360,setsar=1",
                             "-q:v", "4", "-update", "1", str(temp)],
                       timeout=30, check=True, stderr=subprocess.PIPE)
        temp.replace(name)
    except (OSError, subprocess.SubprocessError) as exc:
        t.event("Preview unavailable", key, "warn", clip=index, **t.describe(exc))


def process(source, key, item=None):
    job = EXCHANGE/key
    if job.is_symlink() or (job/"speech.flac").is_symlink():
        raise ValueError("Unexpected symlink in exchange")
    final = OUT/key
    if final.exists():
        if job.is_dir() and not (job/"done.json").exists():
            write(job/"done.json", {"clips": len(read(final/"episode.json")["clips"])})
        if job.is_dir():
            (job/"speech.flac").unlink(missing_ok=True)
        return
    job.mkdir(exist_ok=True)
    if (job/"done.json").exists():
        return  # the owner moved a completed folder
    local = STATE/f"{key}.json"
    probe_data=None
    if not local.exists():
        t.stage("Inspecting media", key)
        probe_data=probe(source)
        duration = number(float(probe_data["format"]["duration"]))
        if duration < 30:
            raise ValueError("Video too short")
        if item is None:
            item=media.metadata(source,*media.location(source,INBOX),source.stat())
        info=dict(item,file=source.name,duration=duration)
        write(local,info)
        thumbnail(source, key, 0, duration * .23)
    info = read(local)
    if not (job/"request.json").exists():
        t.stage("Checking subtitles",key)
        transcript,method=subtitles.reuse(source,probe_data or probe(source),info["duration"],key)
        if transcript:
            write(job/"words.json",transcript)
        else:
            # A crash before publishing a request may leave an uncommitted subtitle transcript.
            (job/"words.json").unlink(missing_ok=True)
            t.stage("Extracting audio", key, duration_s=info["duration"])
            subprocess.run(FF + ["-i", str(source), "-map", "0:a:0", "-ac", "1", "-ar", "16000",
                                 "-af", "aresample=async=1:first_pts=0", "-sample_fmt", "s16", str(job/"speech.flac")],
                           check=True, stderr=subprocess.PIPE)
            t.finished("Audio ready", size_bytes=(job/"speech.flac").stat().st_size)
        if identity(source) != key:
            raise ValueError("File changed during extraction")
        info["transcript"]=method
        write(local,info)
        # Request is the ready marker. Never expose a partially written transcript.
        write(job/"request.json",{k:v for k,v in info.items() if k not in ("session","relative")})
        return True
    if not (job/"plan.json").exists():
        return
    t.stage("Checking edit plan", key)
    plan = validate(read(job/"plan.json"), info["duration"])
    series = info.get("label") or episode(source)
    staging = OUT/f".{key}"
    staging.mkdir(exist_ok=True)
    metadata = []
    for index, c in enumerate(plan, 1):
        c["kind"]=info.get("kind","tv")
        t.stage("Rendering", key, clip=index, total=len(plan), start_s=c["start"], end_s=c["end"])
        slug = re.sub(r"[^\w]+", "-", c["title"]).strip("-")
        name = f"{index:02}-{slug}.mp4"
        c["style"] = os.getenv("EDIT_STYLE", "close")
        render(source, staging/name, c, series, index)
        t.finished("Clip verified", clip=index, size_bytes=(staging/name).stat().st_size)
        thumbnail(source, key, index, c["start"]+3)
        metadata.append(dict(style=c["style"],kind=info.get("kind","tv"),file=name, title=f"{c['title']} | {series}"[:96],
                             description=f"{c['description']}\n\n{series}\n#Shorts #Afterframe",
                             start=c["start"], end=c["end"]))
    if identity(source) != key:
        raise ValueError("File changed during render")
    write(staging/"episode.json", dict(source=source.name, media={k:info[k] for k in ("kind","label","origin","priority","date","basis","transcript") if k in info}, clips=metadata))
    staging.rename(final)
    write(job/"done.json", {"clips": len(plan)})
    (job/"speech.flac").unlink(missing_ok=True)
    t.event("Media complete", key, clips=len(plan))


def tick(seen):
    for path,key,item in media.queue(INBOX,STATE,seen,EXCHANGE):
        try:
            dispatched=process(path,key,item)
            if (OUT/key).exists() or dispatched:
                break
        except Exception as exc:
            write(STATE/f"{key}.error.json", dict(source=path.name, reason=t.failure("Media processing failed", exc, key)))
        finally:
            if t.current.get("job"):
                t.stage("Idle")
    if not (STATE/"publishing.pause").exists():
        try:
            publish_next(OUT, STATE)
        except Exception as exc:
            t.failure("YouTube publish failed", exc)
        finally:
            if t.current.get("job"):
                t.stage("Idle")


if __name__ == "__main__":
    t.start("controller")
    t.event("Inbox watcher ready", settle_s=os.getenv("SETTLE_SECONDS","90"), upload_mode=os.getenv("UPLOAD_MODE","off"))
    seen = {}
    while True:
        try:
            tick(seen)
        except Exception as exc:
            t.failure("Controller scan failed", exc)
        time.sleep(10)
