"""Draw several takes of every picture with ComfyUI. check.py then picks the best."""
import json, os, shutil, subprocess, sys, threading, time, urllib.error, urllib.request
from pathlib import Path
from report import DATA, load, save, say
from story import DESIGNS, PROP, SCENES, STORIES, numbers, scene_prompt, sheet_prompt

COMFY = Path(os.getenv("COMFY", "/opt/ComfyUI"))
URL = "http://127.0.0.1:8188"
W, H = 1664, 928
QWEN, QWEN_QUICK = "qwen_image_edit_2511_int8_convrot.safetensors", "Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors"
QWEN_TEXT, QWEN_VAE = "qwen_2.5_vl_7b_fp8_scaled.safetensors", "qwen_image_vae.safetensors"
MING, MING_TEXT, MING_VAE = "ming_image_0.2_design_int8_convrot.safetensors", "ming_image_0.2_ling_mini_2.0_int8_convrot.safetensors", "ming_image_vae_bf16.safetensors"
MODELS = {
    "ming": [
        ("Comfy-Org/Ming-Image", "diffusion_models/" + MING, "diffusion_models"),
        ("Comfy-Org/Ming-Image", "text_encoders/" + MING_TEXT, "text_encoders"),
        ("Comfy-Org/Ming-Image", "vae/" + MING_VAE, "vae"),
    ],
    "qwen": [
        ("Comfy-Org/Qwen-Image-Edit_ComfyUI", "split_files/diffusion_models/" + QWEN, "diffusion_models"),
        ("Comfy-Org/HunyuanVideo_1.5_repackaged", "split_files/text_encoders/" + QWEN_TEXT, "text_encoders"),
        ("Comfy-Org/Qwen-Image_ComfyUI", "split_files/vae/" + QWEN_VAE, "vae"),
        ("lightx2v/Qwen-Image-Edit-2511-Lightning", QWEN_QUICK, "loras"),
    ],
}


def node(kind, **inputs):
    return {"class_type": kind, "inputs": inputs}


def pictures(g, references, width, height):
    """Load the reference pictures and give their node outputs."""
    for n, reference in enumerate(references, 1):
        g[f"image{n}"] = node("LoadImage", image=reference)
        g[f"sized{n}"] = node("ImageScale", image=[f"image{n}", 0], upscale_method="area", width=width, height=height, crop="center")
    return [[f"sized{n}", 0] for n in range(1, len(references) + 1)]


def finish(g):
    g["decode"] = node("VAEDecode", samples=["sample", 0], vae=["vae", 0])
    g["save"] = node("SaveImage", images=["decode", 0], filename_prefix="take")
    return g


def ming(prompt, seed, references, steps):
    g = {
        "unet": node("UNETLoader", unet_name=MING, weight_dtype="default"),
        "model": node("ModelSamplingFlux", model=["unet", 0], max_shift=1.15, base_shift=.5, width=W, height=H),
        "clip": node("CLIPLoader", clip_name=MING_TEXT, type="qwen_image", device="default"),
        "vae": node("VAELoader", vae_name=MING_VAE),
        "noise": node("RandomNoise", noise_seed=seed),
        "sampler": node("SamplerLCM", s_noise=1.02, s_noise_end=1.0, noise_clip_std=0.0),
        "sigmas": node("BasicScheduler", model=["model", 0], scheduler="simple", steps=steps, denoise=1.0),
        "latent": node("EmptyLatentImage", width=W, height=H, batch_size=1),
    }
    # Ming wants its references on the same canvas as the picture it draws.
    images = {f"images.image_{n}": image for n, image in enumerate(pictures(g, references, W, H), 1)}
    g["text"] = node("TextEncodeMingImageEdit", clip=["clip", 0], vae=["vae", 0], prompt=prompt, **images)
    g["guider"] = node("BasicGuider", model=["model", 0], conditioning=["text", 0])
    g["sample"] = node("SamplerCustomAdvanced", noise=["noise", 0], guider=["guider", 0], sampler=["sampler", 0],
                       sigmas=["sigmas", 0], latent_image=["latent", 0])
    return finish(g)


def qwen(prompt, seed, references, steps):
    quick = steps < 10
    g = {
        "unet": node("UNETLoader", unet_name=QWEN, weight_dtype="default"),
        "shift": node("ModelSamplingAuraFlow", model=["unet", 0], shift=3.1),
        "model": node("CFGNorm", model=["shift", 0], strength=1.0),
        "clip": node("CLIPLoader", clip_name=QWEN_TEXT, type="qwen_image", device="default"),
        "vae": node("VAELoader", vae_name=QWEN_VAE),
        "latent": node("EmptySD3LatentImage", width=W, height=H, batch_size=1),
    }
    if quick:
        g["quick"] = node("LoraLoaderModelOnly", model=["model", 0], lora_name=QWEN_QUICK, strength_model=1.0)
    images = {f"image{n}": image for n, image in enumerate(pictures(g, references, 1344, 768), 1)}
    g["text"] = node("TextEncodeQwenImageEditPlus", clip=["clip", 0], vae=["vae", 0], prompt=prompt, **images)
    g["empty"] = node("TextEncodeQwenImageEditPlus", clip=["clip", 0], vae=["vae", 0], prompt="", **images)
    g["sample"] = node("KSampler", model=["quick" if quick else "model", 0], positive=["text", 0], negative=["empty", 0], latent_image=["latent", 0],
                       seed=seed, steps=steps, cfg=1.0 if quick else 4.0, sampler_name="euler", scheduler="simple", denoise=1.0)
    return finish(g)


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

    def draw(self, graph, target, limit=4 * 3600):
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
                time.sleep(1)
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


def draw(stage, design):
    """Draw each story's cast and the tulip root, or every scene, with one model. Pictures that already exist are kept."""
    family = design.split("-")[0]
    download(MODELS[family], cached=True)
    times = load("images")
    if stage == "sheets":
        if all((DATA / "images" / "cast" / f"{name}.png").exists() for name in (*STORIES, "root")):
            return
        prompts = {story: sheet_prompt(story) for story in STORIES} | {"root": PROP}
        jobs = {f"cast/{name}": (prompt, (), 1000 * n) for n, (name, prompt) in enumerate(prompts.items())}
        count, steps = 3, 4 if family == "qwen" else DESIGNS[design]["steps"]
    else:
        for name in (*STORIES, "root"):
            shutil.copy(DATA / "images" / "cast" / f"{name}.png", COMFY / "input" / f"{name}.png")
        jobs = {f"{design}/{i:02}": (scene_prompt(SCENES[i-1]), (SCENES[i-1]["story"] + ".png",) + ("root.png",) * SCENES[i-1].get("root", False), 100 * i)
                for i in numbers(design)}
        count, steps = DESIGNS[design]["takes"], DESIGNS[design]["steps"]
    todo = [(key, n) for n in range(1, count + 1) for key in jobs if not (DATA / "takes" / f"{key}-{n}.png").exists()]
    if not todo:
        return
    say(f"{DESIGNS[design]['name']}: drawing {len(todo)} pictures")
    with Server() as server:
        for done, (key, n) in enumerate(todo, 1):
            prompt, references, seed = jobs[key]
            seconds, vram = server.draw(globals()[family](prompt, seed + n, references, steps), DATA / "takes" / f"{key}-{n}.png")
            times[f"{key}-{n}"] = dict(seconds=seconds, vram=vram, references=len(references))
            save("images", times)
            say(f"{DESIGNS[design]['name']}: {done} of {len(todo)} drawn, {seconds / 60:.1f} minutes for the last one")


if __name__ == "__main__":
    if sys.argv[1] == "download":
        download(MODELS[sys.argv[2]])
    else:
        try:
            draw(sys.argv[1], sys.argv[2])
        except RuntimeError as e:
            say(f"{DESIGNS[sys.argv[2]]['name']} stopped: {e}")
            sys.exit(1)
