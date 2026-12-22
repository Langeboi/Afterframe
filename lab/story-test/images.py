"""Draw several takes of every picture with ComfyUI. check.py then picks the best."""
import json, os, shutil, subprocess, sys, threading, time, urllib.error, urllib.request
from pathlib import Path
from report import DATA, load, save, say
from story import DESIGNS, PROP, SCENES, scene_prompt, sheet_prompt

COMFY = Path(os.getenv("COMFY", "/opt/ComfyUI"))
URL = "http://127.0.0.1:8188"
W, H = 1344, 768
KLEIN, ENCODER, VAE = "flux-2-klein-4b-fp8.safetensors", "qwen_3_4b.safetensors", "flux2-vae.safetensors"
MODELS = [
    ("black-forest-labs/FLUX.2-klein-4b-fp8", KLEIN, "diffusion_models"),
    ("Comfy-Org/flux2-klein-4B", "split_files/text_encoders/" + ENCODER, "text_encoders"),
    ("Comfy-Org/flux2-dev", "split_files/vae/" + VAE, "vae"),
]

def node(kind, **inputs):
    return {"class_type": kind, "inputs": inputs}


def klein(prompt, seed, references=()):
    g = {
        "model": node("UNETLoader", unet_name=KLEIN, weight_dtype="default"),
        "clip": node("CLIPLoader", clip_name=ENCODER, type="flux2", device="default"),
        "vae": node("VAELoader", vae_name=VAE),
        "text": node("CLIPTextEncode", clip=["clip", 0], text=prompt),
        "noise": node("RandomNoise", noise_seed=seed),
        "sampler": node("KSamplerSelect", sampler_name="euler"),
        "sigmas": node("Flux2Scheduler", steps=4, width=W, height=H),
        "latent": node("EmptyFlux2LatentImage", width=W, height=H, batch_size=1),
    }
    positive = ["text", 0]
    for n, reference in enumerate(references, 1):
        g[f"image{n}"] = node("LoadImage", image=reference)
        g[f"small{n}"] = node("ImageScale", image=[f"image{n}", 0], upscale_method="area", width=896, height=512, crop="disabled")
        g[f"encoded{n}"] = node("VAEEncode", pixels=[f"small{n}", 0], vae=["vae", 0])
        g[f"ref{n}"] = node("ReferenceLatent", conditioning=positive, latent=[f"encoded{n}", 0])
        positive = [f"ref{n}", 0]
    g["guider"] = node("BasicGuider", model=["model", 0], conditioning=positive)
    g["sample"] = node("SamplerCustomAdvanced", noise=["noise", 0], guider=["guider", 0], sampler=["sampler", 0],
                       sigmas=["sigmas", 0], latent_image=["latent", 0])
    g["decode"] = node("VAEDecode", samples=["sample", 0], vae=["vae", 0])
    g["save"] = node("SaveImage", images=["decode", 0], filename_prefix="take")
    return g


def call(path, body=None):
    req = urllib.request.Request(URL + path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(e.read().decode()[:1500]) from e


class Server:
    def __enter__(self):
        self.log = open(DATA / "comfy.log", "a")
        self.proc = subprocess.Popen([sys.executable, "main.py", "--listen", "127.0.0.1", "--disable-auto-launch", *os.getenv("COMFY_ARGS", "").split()],
                                     cwd=COMFY, stdout=self.log, stderr=subprocess.STDOUT)
        for _ in range(180):
            if self.proc.poll() is not None:
                raise RuntimeError("ComfyUI stopped while starting. See comfy.log")
            try:
                call("/system_stats")
                return self
            except OSError:
                time.sleep(1)
        raise RuntimeError("ComfyUI did not start")

    def __exit__(self, *_):
        self.proc.terminate()
        try:
            self.proc.wait(20)
        except subprocess.TimeoutExpired:
            self.proc.kill()

    def draw(self, graph, target, limit=1500):
        peak = [0]
        done = threading.Event()
        def watch():
            while not done.wait(1):
                out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout
                peak[0] = max(peak[0], int((out.split() or ["0"])[0]))
        watcher = threading.Thread(target=watch, daemon=True)
        if shutil.which("nvidia-smi"):
            watcher.start()
        start = time.monotonic()
        try:
            job = call("/prompt", {"prompt": graph})["prompt_id"]
            while time.monotonic() - start < limit:
                if self.proc.poll() is not None:
                    raise RuntimeError("ComfyUI stopped, probably out of memory. See comfy.log")
                record = call("/history/" + job).get(job)
                if record:
                    if record["status"]["status_str"] != "success":
                        errors = [m[1].get("exception_message", "") for m in record["status"]["messages"] if m[0] == "execution_error"]
                        raise RuntimeError("; ".join(errors)[:500] or "image failed")
                    info = record["outputs"]["save"]["images"][0]
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy(COMFY / "output" / info["subfolder"] / info["filename"], target)
                    return round(time.monotonic() - start, 1), peak[0]
                time.sleep(.5)
            raise RuntimeError("image took too long")
        finally:
            done.set()


def download(models, cached=False):
    """Fetch the models and link them into ComfyUI. Every container starts clean, so drawing links the saved copies again."""
    from huggingface_hub import hf_hub_download
    for repo, name, folder in models:
        if not cached:
            say(f"Downloading {Path(name).name}")
        link = COMFY / "models" / folder / Path(name).name
        source = hf_hub_download(repo, name, local_files_only=cached)
        link.unlink(missing_ok=True)
        link.symlink_to(source)


def takes(kind, picks, count, most=6):
    """Which takes still need drawing: the first round for everything, then more only where every take so far has a mistake."""
    for key in kind:
        pick = picks.get(key, {})
        if pick.get("ok"):
            continue
        start = len(pick.get("scores", []))
        if start >= most:
            continue
        for n in range(start + 1, start + count + 1):
            yield key, n


def draw(stage):
    download(MODELS, cached=True)
    times, picks = load("images"), load("picks")
    if stage == "sheets":
        jobs = {f"{d}/sheet": (sheet_prompt(d), ()) for d in DESIGNS} | {"prop/root": (PROP, ())}
    else:
        jobs = {f"{d}/{i:02}": (scene_prompt(d, scene), (f"{d}.png", "root.png") if scene.get("root") else (f"{d}.png",))
                for d in DESIGNS for i, scene in enumerate(SCENES, 1)}
        for d in DESIGNS:
            shutil.copy(DATA / "images" / d / "sheet.png", COMFY / "input" / f"{d}.png")
        shutil.copy(DATA / "images" / "prop" / "root.png", COMFY / "input" / "root.png")
    todo = [(key, n) for key, n in takes(jobs, picks, 3 if stage == "sheets" else 2) if not (DATA / "takes" / f"{key}-{n}.png").exists()]
    if not todo:
        return say("Nothing left to redraw")
    say(f"Drawing {len(todo)} pictures")
    with Server() as server:
        for done, (key, n) in enumerate(todo, 1):
            prompt, references = jobs[key]
            seconds, vram = server.draw(klein(prompt, 100 * list(jobs).index(key) + n, references), DATA / "takes" / f"{key}-{n}.png")
            times[f"{key}-{n}"] = dict(seconds=seconds, vram=vram, references=len(references))
            save("images", times)
            if done % 10 == 0 or done == len(todo):
                say(f"{done} of {len(todo)} pictures drawn, {seconds} s for the last one")


if __name__ == "__main__":
    download(MODELS) if sys.argv[1] == "download" else draw(sys.argv[1])
