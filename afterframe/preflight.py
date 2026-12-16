"""Run inside either container before the first episode. No user media or uploads."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import urllib.request

from common import EXCHANGE, read, write


def check_folder(folder):
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        path = Path(temp)/"probe.json"
        write(path, {"ok": True})
        if read(path) != {"ok": True}:
            raise OSError("Storage probe failed")
    print("Writable", folder)


def controller():
    from controller import INBOX, OUT, STATE
    from render import FF
    for folder in (OUT, STATE):
        check_folder(folder)
    from media import roots
    for name,path in roots(INBOX).items():
        if path.is_symlink() or not path.is_dir() or not os.access(path, os.R_OK | os.X_OK):
            raise PermissionError(path)
        print("Readable",name,path)
    device = os.getenv("VAAPI_DEVICE")
    base = FF + (["-vaapi_device", device] if device else [])
    args = (["-vf", "format=nv12,hwupload", "-c:v", "h264_vaapi", "-b:v", "7M"]
            if device else ["-c:v", "libx264"])
    subprocess.run(base + ["-f", "lavfi", "-i", "color=s=1080x1920:r=30", "-frames:v", "5",
                           *args, "-f", "null", "-"], check=True)
    print("Encoder ready", device or "software")


def analyzer():
    if os.getenv("AF_ROLE") != "ranker":
        speech()
    if os.getenv("AF_ROLE") != "speech":
        ranking()


def speech():
    import ctranslate2
    from worker import model
    if ctranslate2.get_cuda_device_count() != 1:
        raise RuntimeError("Expected one GPU visible to Whisper")
    model()
    print("Whisper model loaded")


def ranking():
    url = os.getenv("OLLAMA_URL", "http://ollama:11434")
    name = os.getenv("LLM_MODEL", "qwen2.5:7b")
    req = urllib.request.Request(url+"/api/generate", json.dumps({
        "model": name, "prompt": "Reply OK", "stream": False,
        "options": {"num_ctx": 6144, "num_predict": 3}}).encode(),
        {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as response:
        if not json.load(response).get("done"):
            raise RuntimeError("Local model did not respond")
    with urllib.request.urlopen(url+"/api/ps", timeout=10) as response:
        models = json.load(response)["models"]
        if not any(m["name"] == name and m.get("size_vram", 0) > 0 for m in models):
            raise RuntimeError("Check Ollama GPU assignment")
    print("Ollama inference ready", name)


if __name__ == "__main__":
    check_folder(EXCHANGE)
    if not os.getenv("AF_ROLE") and Path(__file__).with_name("controller.py").exists():
        controller()
    else:
        analyzer()
