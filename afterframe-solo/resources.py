"""Probe the resources available to this process, including Linux cgroup v2 limits."""
import json
import os
from pathlib import Path
import shutil
import subprocess

FF = ["ffmpeg", "-nostdin", "-v", "error", "-y"]

MIB = 1024**2
PROFILE = {}
AUTOMATIC = {}


def limits():
    threads = len(os.sched_getaffinity(0))
    ram = {k:int(s.split()[0])//1024 for k,s in
           (line.split(":",1) for line in Path("/proc/meminfo").read_text().splitlines())}
    total, available = ram["MemTotal"], ram["MemAvailable"]
    base = Path("/sys/fs/cgroup")
    path = base
    for line in Path("/proc/self/cgroup").read_text().splitlines():
        if line.startswith("0::"):
            candidate = base/line[3:].lstrip("/")
            if ".." not in candidate.parts and candidate.is_dir():
                path = candidate
    while path.is_relative_to(base):
        try:
            q, period = (path/"cpu.max").read_text().split()
            if q != "max":
                threads = min(threads, max(1,int(q)//int(period)))
        except (OSError,ValueError):
            pass
        try:
            cap = int((path/"memory.max").read_text())
            used = int((path/"memory.current").read_text())
            cache = dict(line.split() for line in (path/"memory.stat").read_text().splitlines())
            total = min(total, cap//MIB)
            available = min(available, (cap-used+int(cache.get("inactive_file","0")))//MIB)
        except (OSError,ValueError):
            pass
        path = path.parent
    return threads,total,max(0,available)


def nvidia():
    if not shutil.which("nvidia-smi"):
        return []
    try:
        lines = subprocess.check_output(["nvidia-smi",
            "--query-gpu=index,uuid,name,memory.free,memory.total,utilization.gpu,temperature.gpu",
            "--format=csv,noheader,nounits"],text=True,timeout=4,stderr=subprocess.DEVNULL)
        cards = []
        for line in lines.splitlines():
            idx,uid,name,free,total,usage,temp = line.split(", ")
            cards.append(dict(index=int(idx),uid=uid,name=name,free=int(free),total=int(total),
                              usage=int(usage) if usage.isdigit() else None,
                              temp=int(temp) if temp.isdigit() else None))
        return sorted(cards,key=lambda g:-g["free"])
    except (OSError,ValueError,subprocess.SubprocessError):
        return []


# Available MB of system RAM needed before Automatic picks the 30B MoE model.
LARGE_RAM = 22000


def choose(threads, ram, free_gpu):
    """Use headroom rather than assigning the largest model that might fit."""
    cuda = free_gpu >= 2100 and ram >= 2304
    cpu_model = "small" if ram>=5600 and threads>=6 else "base" if ram>=3000 else "tiny"
    # Turbo's word timings drifted out of sync on full episodes, so automatic stays on small.
    # Turbo and large-v3 remain available as explicit choices in System.
    whisper = "small" if cuda else cpu_model
    # Qwen 3 30B MoE is the default where it fits. It needs about 19 GB in all: the layers that
    # do not fit on the card run from system RAM (common.LARGE_MODELS). It activates only 3B
    # parameters per word, so it is slower than 4B but still practical on a 6 GB card.
    if ram>=LARGE_RAM and (free_gpu>=4400 or threads>=10):
        llm = "qwen3:30b-a3b"
    elif (free_gpu>=8000 and ram>=5600) or (not free_gpu and threads>=10 and ram>=12000):
        llm = "qwen3:8b"
    elif (free_gpu>=4400 and ram>=4000) or (threads>=5 and ram>=6700):
        llm = "qwen3:4b"
    elif ram>=3700:
        llm = "qwen3:1.7b"
    else:
        llm = ""
    return dict(threads=threads,device="cuda" if cuda else "cpu",speech=whisper,
                cpu_model=cpu_model,llm=llm)


def gpu_free(index):
    return next((g["free"] for g in nvidia() if g["index"]==index),0)


def speech_device():
    """Where the small helper Whisper models run: the GPU whenever this host exposes one."""
    if os.getenv("CPU_ONLY")=="1":
        return "cpu"
    chosen=os.getenv("AF_SPEECH_DEVICE")
    if chosen in ("cuda","cpu"):
        return chosen
    try:
        import ctranslate2
        return "cuda" if ctranslate2.get_cuda_device_count()>0 else "cpu"
    except (ImportError,RuntimeError,OSError):
        return "cpu"


def speech_engine(model, threads=4, **options):
    """Load faster-whisper on the GPU, or on the CPU when CUDA is missing or out of memory."""
    from faster_whisper import WhisperModel
    if speech_device()=="cuda":
        try:
            return WhisperModel(model,device="cuda",compute_type="int8_float16",**options)
        except (RuntimeError,ValueError,OSError):
            pass
    return WhisperModel(model,device="cpu",compute_type="int8",cpu_threads=threads,**options)


def encoder_args(encoder, gpu=0):
    if encoder=="NVENC":
        return [],["-c:v","h264_nvenc","-gpu",str(gpu),"-b:v","7M"]
    if encoder.startswith("/dev/dri/"):
        return ["-vaapi_device",encoder],["-c:v","h264_vaapi","-b:v","7M"]
    return [],["-c:v","libx264","-preset","veryfast","-crf","19"]


def encoder_probe(encoder, gpu=0):
    device, codec=encoder_args(encoder,gpu)
    filters = ["-vf","format=nv12,hwupload"] if device else []
    try:
        subprocess.run(FF + device + ["-f","lavfi","-i","color=s=1080x1920:r=30",
            "-frames:v","5",*filters,*codec,"-f","null","-"], check=True,
            stderr=subprocess.PIPE,timeout=20)
        return True
    except (subprocess.SubprocessError,OSError):
        return False


def configure():
    threads,total,ram=limits()
    cpu_only=os.getenv("CPU_ONLY")=="1"
    cards=[] if cpu_only else nvidia()
    card=cards[0] if cards else {}
    p=choose(threads,ram,card.get("free",0))
    p.update(memory=total,gpu_name=card.get("name",""),gpu_index=card.get("index",0))
    p["speech"]=os.getenv("WHISPER_MODEL") or p["speech"]
    p["llm"]=os.getenv("LLM_MODEL") or p["llm"]
    AUTOMATIC.update(speech=p["speech"],llm=p["llm"])
    candidates=["NVENC"] if cards else []
    if not cpu_only:
        candidates.extend(str(d) for d in sorted(Path("/dev/dri").glob("renderD*")))
    for name in candidates+["x264"]:
        if encoder_probe(name,p["gpu_index"]):
            p["encoder"]=name
            break
    else:
        raise RuntimeError("FFmpeg encoder check failed")
    # Child processes and helper models follow the card the probe found, even when it was busy.
    os.environ["AF_SPEECH_DEVICE"]="cuda" if card else "cpu"
    if card:
        os.environ["CUDA_VISIBLE_DEVICES"]=card["uid"]
    os.environ["OMP_NUM_THREADS"]=str(threads)
    PROFILE.update(p)
    return p


def live():
    profile=dict(PROFILE,automatic=dict(AUTOMATIC))
    _,_,ram=limits()
    profile["available"]=ram
    for gpu in nvidia() if profile.get("gpu_name") else []:
        if gpu["index"]==profile["gpu_index"]:
            profile.update(utilization=gpu["usage"],temperature=gpu["temp"],
                           gpu_free=gpu["free"],gpu_total=gpu["total"])
    return profile


if __name__=="__main__":
    configure()
    print(json.dumps(live(),indent=2))
