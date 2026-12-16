"""One rotating JSONL journal and heartbeat per process. No transcript or OAuth payloads."""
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
import urllib.request

from common import EXCHANGE, write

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
    if isinstance(exc, subprocess.CalledProcessError):
        info["exit"] = exc.returncode
        if exc.stderr:
            info["detail"] = exc.stderr.decode(errors="replace")[-700:]
    elif frames and Path(frames[-1].filename).name in {
            "controller.py", "worker.py", "render.py", "youtube.py", "common.py"}:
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


def stage(name, job="", **data):
    global current
    current = dict(stage=name, job=job, since=time.time(), **data)
    beat()
    if name != "Idle":
        event(name, job, **data)


def finished(message, **data):
    event(message, elapsed_s=round(time.time()-current.get("since", time.time()), 2), **data)


def failure(message, exc, job=None):
    info = describe(exc)
    event(message, job, "error", stage=current.get("stage"), **info)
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
    if role == "controller":
        disk = shutil.disk_usage(os.getenv("OUTPUT", "/finished"))
        return {"free": disk.free, "disk_total": disk.total,
                "encoder": "Intel VAAPI" if os.getenv("VAAPI_DEVICE") else "CPU · x264"}
    data = {"speech": os.getenv("WHISPER_MODEL", "turbo"), "llm": os.getenv("LLM_MODEL", "qwen2.5:7b")}
    try:
        gpu = os.getenv("CUDA_VISIBLE_DEVICES","").split(",")[0]
        target = ["-i",gpu] if gpu else []
        first = subprocess.check_output(["nvidia-smi", *target, "--query-gpu=utilization.gpu,temperature.gpu,memory.used,memory.total",
                                        "--format=csv,noheader,nounits"], timeout=3,
                                        stderr=subprocess.DEVNULL).splitlines()[0]
        data["gpu"] = list(map(int, first.split(b",")))
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        pass
    if role == "speech":
        data.pop("llm")
        return data
    if role == "ranker":
        data.pop("speech")
    try:
        url = os.getenv("OLLAMA_URL", "http://ollama:11434")
        with urllib.request.urlopen(url+"/api/ps", timeout=3) as response:
            data["vram"] = sum(m.get("size_vram", 0) for m in json.load(response)["models"])
    except (OSError, ValueError, KeyError):
        data["ollama_offline"] = True
    return data


def monitor():
    previous = None
    while True:
        try:
            sample = metrics()
            beat(sample)
            if role in ("worker", "speech", "ranker"):
                status = (bool(sample.get("ollama_offline")), "gpu" not in sample)
                if previous != status:
                    event("Worker health", level="warn" if any(status) else "info",
                          ollama_offline=status[0], gpu_metrics_unavailable=status[1])
                    previous = status
        except Exception as exc:
            failure("Health check failed", exc)
        time.sleep(10)


def start(component):
    global role, root
    role = component
    root = EXCHANGE if role in ("worker", "speech", "ranker") else STATE
    log.setLevel(logging.INFO)
    log.addHandler(RotatingFileHandler(root/f"{role}.jsonl", maxBytes=2_000_000,
                                      backupCount=4, encoding="utf-8"))
    log.addHandler(logging.StreamHandler())
    event("Service started", version="0.5")
    if role != "dashboard":
        stage("Idle")
        threading.Thread(target=monitor, daemon=True).start()
