"""Draw character sheets and scenes with ComfyUI, and time every image."""
import json, os, shutil, subprocess, sys, threading, time, urllib.error, urllib.request
from pathlib import Path
from report import DATA, load, save, say
from story import DESIGNS, SCENES, scene_prompt, sheet_prompt

COMFY = Path(os.getenv("COMFY", "/opt/ComfyUI"))
URL = "http://127.0.0.1:8188"
W, H = 1344, 768
KLEIN, ENCODER, VAE = "flux-2-klein-4b-fp8.safetensors", "qwen_3_4b.safetensors", "flux2-vae.safetensors"
BIG, BIG_VAE = "z_image_turbo_bf16.safetensors", "ae.safetensors"
MODELS = [
    ("black-forest-labs/FLUX.2-klein-4b-fp8", KLEIN, "diffusion_models"),
    ("Comfy-Org/flux2-klein-4B", "split_files/text_encoders/" + ENCODER, "text_encoders"),
    ("Comfy-Org/flux2-dev", "split_files/vae/" + VAE, "vae"),
]
BIG_MODELS = [
    ("Comfy-Org/z_image_turbo", "split_files/diffusion_models/" + BIG, "diffusion_models"),
    ("Comfy-Org/z_image_turbo", "split_files/vae/" + BIG_VAE, "vae"),
]


def node(kind, **inputs):
    return {"class_type": kind, "inputs": inputs}


def klein(prompt, seed, prefix, reference=None):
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
    if reference:
        g["image"] = node("LoadImage", image=reference)
        g["small"] = node("ImageScale", image=["image", 0], upscale_method="area", width=896, height=512, crop="disabled")
        g["encoded"] = node("VAEEncode", pixels=["small", 0], vae=["vae", 0])
        g["ref"] = node("ReferenceLatent", conditioning=["text", 0], latent=["encoded", 0])
        positive = ["ref", 0]
    g["guider"] = node("BasicGuider", model=["model", 0], conditioning=positive)
    g["sample"] = node("SamplerCustomAdvanced", noise=["noise", 0], guider=["guider", 0], sampler=["sampler", 0],
                       sigmas=["sigmas", 0], latent_image=["latent", 0])
    g["decode"] = node("VAEDecode", samples=["sample", 0], vae=["vae", 0])
    g["save"] = node("SaveImage", images=["decode", 0], filename_prefix=prefix)
    return g


def big(prompt, seed, prefix):
    return {
        "model": node("UNETLoader", unet_name=BIG, weight_dtype="default"),
        "shift": node("ModelSamplingAuraFlow", model=["model", 0], shift=3.0),
        "clip": node("CLIPLoader", clip_name=ENCODER, type="lumina2", device="default"),
        "vae": node("VAELoader", vae_name=BIG_VAE),
        "text": node("CLIPTextEncode", clip=["clip", 0], text=prompt),
        "none": node("ConditioningZeroOut", conditioning=["text", 0]),
        "latent": node("EmptySD3LatentImage", width=W, height=H, batch_size=1),
        "sample": node("KSampler", model=["shift", 0], seed=seed, steps=8, cfg=1.0, sampler_name="res_multistep", scheduler="simple",
                       positive=["text", 0], negative=["none", 0], latent_image=["latent", 0], denoise=1.0),
        "decode": node("VAEDecode", samples=["sample", 0], vae=["vae", 0]),
        "save": node("SaveImage", images=["decode", 0], filename_prefix=prefix),
    }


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


def main():
    download(MODELS, cached=True)
    times = load("images")
    def record(key, model, result):
        times[key] = dict(model=model, seconds=result[0], vram=result[1])
        save("images", times)
        say(f"{key}: {result[0]} s")
    with Server() as server:
        for d, design in enumerate(DESIGNS):
            sheet = DATA / "images" / design / "sheet.png"
            if not sheet.exists():
                record(f"{design}/sheet", "klein", server.draw(klein(sheet_prompt(design), 1637 + d, "sheet"), sheet))
            shutil.copy(sheet, COMFY / "input" / f"{design}.png")
            for i, scene in enumerate(SCENES, 1):
                target = DATA / "images" / design / f"{i:02}.png"
                if not target.exists():
                    record(f"{design}/{i:02}", "klein", server.draw(klein(scene_prompt(design, scene), 7000 + i, "scene", f"{design}.png"), target))


def main_big():
    download(MODELS[1:2] + BIG_MODELS, cached=True)
    times = load("images")
    with Server() as server:
        for i in (1, 5, 8):
            target = DATA / "images" / "bigger" / f"{i:02}.png"
            if target.exists():
                continue
            seconds, vram = server.draw(big(scene_prompt("pompom", SCENES[i-1], False), 7000 + i, "big"), target)
            times[f"bigger/{i:02}"] = dict(model="z-image", seconds=seconds, vram=vram)
            save("images", times)
            say(f"Bigger model, scene {i}: {seconds} s")


if __name__ == "__main__":
    {"download": lambda: download(MODELS), "download-big": lambda: download(BIG_MODELS), "draw": main, "big": main_big}[sys.argv[1]]()
