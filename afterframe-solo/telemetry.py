"""One rotating JSONL journal and heartbeat per process. No transcript or OAuth payloads."""
from collections import deque
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time
import traceback

from common import OllamaError, OutputCheckError, write

STATE = Path(os.getenv("STATE", "/state"))
log = logging.getLogger("afterframe")
log.propagate = False
role = "local"
current = {}
root = None
latest = {}
lock = threading.Lock()


def describe(exc):
    # Avoid serializing request URLs, model responses, credentials and subprocess arguments.
    frames = traceback.extract_tb(exc.__traceback__)
    info = {"error": type(exc).__name__, "trace": " > ".join(
        f"{Path(f.filename).name}:{f.lineno} {f.name}" for f in frames[-6:])}
    if hasattr(exc, "errno"):
        info["errno"] = exc.errno
    status = getattr(getattr(exc, "resp", None), "status", None) or getattr(exc, "code", None)
    if isinstance(status, int):
        info["http"] = status
    if isinstance(exc, OllamaError):
        info["detail"] = exc.detail
    elif isinstance(exc, OutputCheckError):
        info.update(detail=str(exc),expected_s=exc.expected_s,video_s=exc.video_s,audio_s=exc.audio_s)
    elif isinstance(exc, subprocess.CalledProcessError):
        info["exit"] = exc.returncode
        if exc.stderr:
            err=exc.stderr
            info["detail"]=(err.decode(errors="replace") if isinstance(err,bytes) else str(err))[-700:]
    elif frames and Path(frames[-1].filename).name in {
            "controller.py", "worker.py", "screening.py", "render.py", "youtube.py", "common.py", "pulse_voice.py", "pulse_video.py"}:
        if type(exc) in (ValueError, RuntimeError) and frames[-1].line.startswith("raise "):
            info["detail"] = str(exc)[:240]
    elif isinstance(exc, OSError) and exc.strerror:
        info["detail"] = exc.strerror[:160]
    if "detail" not in info:
        # Keep recognizable failure categories without retaining external response bodies.
        msg = str(exc).lower()
        for keyword, hint in (("out of memory", "GPU or host memory exhausted"),
                              ("cudnn", "Check CUDA and cuDNN libraries"),
                              ("cuda", "Check NVIDIA driver and CUDA visibility"),
                              ("invalid_grant", "Refresh the OAuth authorization"),
                              ("quotaexceeded", "YouTube API quota exceeded"),
                              ("connection refused", "Service refused connection"),
                              ("timed out", "Request timed out")):
            if keyword in msg:
                info["detail"] = hint
                break
    return info


def event(message, job=None, level="info", **data):
    if not root:
        return
    record = dict(ts=time.time(), role=role, level=level, message=message,
                  job=job or current.get("job", ""), **data)
    log.info(json.dumps(record, ensure_ascii=False))


# Percentages weight stages, not wall-clock time. 100 is reserved for published manifests.
STAGES = {"Inspecting media":2,"Checking subtitles":4,"Extracting audio":6,
          "Transcribing":8,"Ranking scenes":32,"Checking edit plan":49,
          "Reading Pulse feeds":2,"Downloading Pulse writer":6,"Comparing Pulse sources":10,"Writing and checking Pulse":12,
          "Comparing Pulse scripts":21,"Editing repeated Pulse wording":22,
          "Planning Pulse examples":23,"Rewriting Pulse explainer":24,"Choosing Pulse opening":25,
          "Illustrating Pulse":25,"Downloading Pulse voice":28,"Narrating Pulse":30,
          "Loading Pulse speech reviewer":31,"Aligning Pulse captions":50,
          "Animating Pulse":54,"Verifying Pulse audio":97}


def stage(name, job="", **data):
    global current
    now=time.time()
    same=(current.get("job")==job and (job or ("Pulse" in current.get("stage","") and "Pulse" in name)))
    percent=STAGES.get(name)
    if name=="Reviewing Pulse narration":
        percent=32+int(17*((data["scene"]-1)+(data["take"]-1)/data["takes"])/6)
    if name=="Rendering":
        percent=50+int(48*(data["clip"]-1)/data["total"])
    if percent is not None:
        data.update(percent=max(percent,current.get("percent",0) if same else 0),
                    started=current.get("started",now) if same else now)
    current = dict(stage=name, job=job, since=now, **data)
    beat()
    if name != "Idle":
        event(name, job, **data)


def progress(percent, **details):
    current.update(percent=max(current.get("percent",0),min(99,int(percent))),**details)
    beat()


def clip_progress(percent,phase):
    if current.get("stage")!="Rendering":
        return
    total=current["total"]
    progress(50+48*(current["clip"]-1+percent/100)/total,clipPercent=int(percent),phase=phase)


def finished(message, **data):
    event(message, elapsed_s=round(time.time()-current.get("since", time.time()), 2), **data)


def failure(message, exc, job=None, **context):
    info=describe(exc)
    if not job or current.get("job")==job or "Pulse" in current.get("stage",""):
        for field in ("stage","phase","percent","clip","total","clipPercent","window","windows","model","device"):
            if field in current:
                info[field]=current[field]
        if current.get("started"):
            info["elapsed_s"]=round(max(0,time.time()-current["started"]),2)
    info.update(context)
    if info.get("errno") in (28,122):
        info["hint"]="Check space and quotas on the work and output volumes."
    elif info.get("errno") in (1,13,30):
        info["hint"]="Check the app account's permissions on the source, work and output mounts."
    elif info.get("error")=="NoClips":
        info["detail"]=str(exc)[:240]
        info["hint"]="Review the transcript language, clip duration and minimum score in System."
    elif info.get("stage")=="Transcribing":
        info["hint"]="Check the selected English track, model download and available memory."
    elif info.get("phase")=="Selecting English audio":
        info["hint"]="Verify the English audio tags. Untagged tracks need the multilingual Whisper base model."
    elif info.get("stage") in ("Inspecting media","Extracting audio"):
        info["hint"]="Check the source mount and verify the file has readable audio and video."
    elif isinstance(exc, OutputCheckError):
        info["hint"]="Retry video keeps verified Shorts. If it repeats, download diagnostics from Activity logs."
    elif info.get("stage")=="Rendering":
        info["hint"]="Check storage and encoder errors. Retry reuses verified Shorts."
    event(message, job, "error", **info)
    return json.dumps(info)


def beat(metrics=None):
    global latest
    if root is None:
        return
    try:
        with lock:
            if metrics is not None:
                latest = metrics
            write(root/f"{role}.pulse", {**latest, **current, "ts":time.time()})
    except OSError as exc:
        print("Cannot update heartbeat", role, exc.errno, flush=True)


def metrics():
    from resources import live
    disk=shutil.disk_usage(os.getenv("OUTPUT", "/finished"))
    return dict(free=disk.free,disk_total=disk.total,**live())


def cpu_sample():
    """Aggregate Linux host counters. Guest time is already counted in user time."""
    try:
        with Path("/proc/stat").open() as counters:
            row=counters.readline().split()
        if len(row)<5 or row[0]!="cpu":
            return None
        values=list(map(int,row[1:9]))
        return sum(values),sum(values[3:5])
    except (OSError,ValueError):
        return None


def cpu_load(previous,current):
    if not previous or not current:
        return None
    elapsed=current[0]-previous[0]
    idle=current[1]-previous[1]
    if elapsed<=0 or not 0<=idle<=elapsed:
        return None
    return round(100*(elapsed-idle)/elapsed)


def monitor():
    previous=None
    samples=deque(maxlen=24)
    while True:
        try:
            reading=metrics()
            current=cpu_sample()
            reading["cpu"]=cpu_load(previous,current)
            previous=current
            samples.append([reading["cpu"],reading.get("utilization")])
            beat(dict(reading,loadHistory=list(samples)))
        except Exception as exc:
            failure("Health check failed", exc)
        time.sleep(10)


def start(component):
    global role, root
    role = component
    root = STATE
    log.setLevel(logging.INFO)
    log.addHandler(RotatingFileHandler(root/f"{role}.jsonl", maxBytes=2_000_000,
                                      backupCount=4, encoding="utf-8"))
    log.addHandler(logging.StreamHandler())
    event("Service started", version="0.8")
    if role != "dashboard":
        stage("Idle")
        threading.Thread(target=monitor, daemon=True).start()
