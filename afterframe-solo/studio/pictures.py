"""Draw pictures with a private ComfyUI process that only runs while it is needed."""
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

from PIL import Image, ImageOps

import downloads

COMFY = Path(os.getenv("COMFY", "/opt/ComfyUI"))
BASE = Path(os.getenv("COMFY_BASE", "/tmp/comfy"))
URL = "http://127.0.0.1:8188"
QWEN, QWEN_QUICK = "qwen_image_edit_2511_int8_convrot.safetensors", "Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors"
QWEN_TEXT, QWEN_VAE = "qwen_2.5_vl_7b_fp8_scaled.safetensors", "qwen_image_vae.safetensors"
MING, MING_TEXT, MING_VAE = ("ming_image_0.2_design_int8_convrot.safetensors", "ming_image_0.2_ling_mini_2.0_int8_convrot.safetensors",
                             "ming_image_vae_bf16.safetensors")
ZIMAGE, ZIMAGE_VAE = "z_image_turbo_int8_convrot.safetensors", "ae.safetensors"
KLEIN, KLEIN_TEXT, KLEIN_VAE = "flux-2-klein-4b-fp8.safetensors", "qwen_3_4b.safetensors", "flux2-vae.safetensors"
FILES = {
    "klein": [
        ("black-forest-labs/FLUX.2-klein-4b-fp8", KLEIN, "diffusion_models"),
        ("Comfy-Org/flux2-klein-4B", "split_files/text_encoders/" + KLEIN_TEXT, "text_encoders"),
        ("Comfy-Org/flux2-dev", "split_files/vae/" + KLEIN_VAE, "vae"),
    ],
    "ming": [
        ("Comfy-Org/Ming-Image", "diffusion_models/" + MING, "diffusion_models"),
        ("Comfy-Org/Ming-Image", "text_encoders/" + MING_TEXT, "text_encoders"),
        ("Comfy-Org/Ming-Image", "vae/" + MING_VAE, "vae"),
    ],
    # The text model is the one that klein uses, so it is downloaded once for both.
    "zimage": [
        ("Comfy-Org/z_image_turbo", "split_files/diffusion_models/" + ZIMAGE, "diffusion_models"),
        ("Comfy-Org/flux2-klein-4B", "split_files/text_encoders/" + KLEIN_TEXT, "text_encoders"),
        ("Comfy-Org/z_image_turbo", "split_files/vae/" + ZIMAGE_VAE, "vae"),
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


def measure(data):
    with Image.open(io.BytesIO(data)) as im:
        return im.size


def padded(data, width, height):
    with Image.open(io.BytesIO(data)) as im:
        if abs(im.width/im.height/(width/height)-1) < .06:
            return data
        result = io.BytesIO()
        ImageOps.pad(im.convert("RGB"), (width, height), color=(190, 190, 190)).save(result, "PNG")
    return result.getvalue()


def fitted(size, width, height):
    """The size a reference is given to the model at. A portrait or a square patch keeps its shape. Only pictures of about the
    same shape as the scene are cropped to the usual size."""
    if abs(size[0]/size[1]/(width/height)-1) < .06:
        return width, height
    scale = (width*height/(size[0]*size[1]))**.5
    return tuple(max(16, round(x*scale/16)*16) for x in size)


def pictures(g, references, width, height):
    """Load the reference pictures, given as (file, size), and give their node outputs."""
    for n, (reference, size) in enumerate(references, 1):
        w, h = fitted(size, width, height)
        g[f"image{n}"] = node("LoadImage", image=reference)
        g[f"sized{n}"] = node("ImageScale", image=[f"image{n}", 0], upscale_method="area", width=w, height=h, crop="center")
    return [[f"sized{n}", 0] for n in range(1, len(references) + 1)]


def finish(g):
    g["decode"] = node("VAEDecode", samples=["sample", 0], vae=["vae", 0])
    g["save"] = node("SaveImage", images=["decode", 0], filename_prefix="picture")
    return g


def klein(prompt, seed, references, width, height, full):
    g = {
        "model": node("UNETLoader", unet_name=KLEIN, weight_dtype="default"),
        "clip": node("CLIPLoader", clip_name=KLEIN_TEXT, type="flux2", device="default"),
        "vae": node("VAELoader", vae_name=KLEIN_VAE),
        "text": node("CLIPTextEncode", clip=["clip", 0], text=re.sub(r"\bPicture (?=[123]\b)", "image ", prompt)),
        "noise": node("RandomNoise", noise_seed=seed),
        "sampler": node("KSamplerSelect", sampler_name="euler"),
        "sigmas": node("Flux2Scheduler", steps=4, width=width, height=height),
        "latent": node("EmptyFlux2LatentImage", width=width, height=height, batch_size=1),
    }
    positive = ["text", 0]
    for n, image in enumerate(pictures(g, references, 896, 512), 1):
        g[f"encoded{n}"] = node("VAEEncode", pixels=image, vae=["vae", 0])
        g[f"reference{n}"] = node("ReferenceLatent", conditioning=positive, latent=[f"encoded{n}", 0])
        positive = [f"reference{n}", 0]
    g["guider"] = node("BasicGuider", model=["model", 0], conditioning=positive)
    g["sample"] = node("SamplerCustomAdvanced", noise=["noise", 0], guider=["guider", 0], sampler=["sampler", 0],
                       sigmas=["sigmas", 0], latent_image=["latent", 0])
    return finish(g)


def ming(prompt, seed, references, width, height, full):
    g = {
        "unet": node("UNETLoader", unet_name=MING, weight_dtype="default"),
        "model": node("ModelSamplingFlux", model=["unet", 0], max_shift=1.15, base_shift=.5, width=width, height=height),
        "clip": node("CLIPLoader", clip_name=MING_TEXT, type="qwen_image", device="default"),
        "vae": node("VAELoader", vae_name=MING_VAE),
        "noise": node("RandomNoise", noise_seed=seed),
        "sampler": node("SamplerLCM", s_noise=1.02, s_noise_end=1.0, noise_clip_std=0.0),
        "sigmas": node("BasicScheduler", model=["model", 0], scheduler="simple", steps=12, denoise=1.0),
        "latent": node("EmptyLatentImage", width=width, height=height, batch_size=1),
    }
    # Ming wants its references on the same canvas as the picture it draws.
    images = {f"images.image_{n}": image for n, image in enumerate(pictures(g, references, width, height), 1)}
    g["text"] = node("TextEncodeMingImageEdit", clip=["clip", 0], vae=["vae", 0], prompt=prompt, **images)
    g["guider"] = node("BasicGuider", model=["model", 0], conditioning=["text", 0])
    g["sample"] = node("SamplerCustomAdvanced", noise=["noise", 0], guider=["guider", 0], sampler=["sampler", 0],
                       sigmas=["sigmas", 0], latent_image=["latent", 0])
    return finish(g)


def qwen(prompt, seed, references, width, height, full, steps=40):
    g = {
        "unet": node("UNETLoader", unet_name=QWEN, weight_dtype="default"),
        "shift": node("ModelSamplingAuraFlow", model=["unet", 0], shift=3.1),
        "model": node("CFGNorm", model=["shift", 0], strength=1.0),
        "clip": node("CLIPLoader", clip_name=QWEN_TEXT, type="qwen_image", device="default"),
        "vae": node("VAELoader", vae_name=QWEN_VAE),
        "latent": node("EmptySD3LatentImage", width=width, height=height, batch_size=1),
    }
    if not full:
        g["quick"] = node("LoraLoaderModelOnly", model=["model", 0], lora_name=QWEN_QUICK, strength_model=1.0)
    images = {f"image{n}": image for n, image in enumerate(pictures(g, references, 1344, 768), 1)}
    g["text"] = node("TextEncodeQwenImageEditPlus", clip=["clip", 0], vae=["vae", 0], prompt=prompt, **images)
    g["empty"] = node("TextEncodeQwenImageEditPlus", clip=["clip", 0], vae=["vae", 0], prompt="", **images)
    g["sample"] = node("KSampler", model=["model" if full else "quick", 0], positive=["text", 0], negative=["empty", 0],
                       latent_image=["latent", 0], seed=seed, steps=steps if full else 4, cfg=4.0 if full else 1.0,
                       sampler_name="euler", scheduler="simple", denoise=1.0)
    return finish(g)


def zimage(prompt, seed, references, width, height, full):
    """For portraits and places. It draws from words alone."""
    g = {
        "unet": node("UNETLoader", unet_name=ZIMAGE, weight_dtype="default"),
        "model": node("ModelSamplingAuraFlow", model=["unet", 0], shift=3.0),
        "clip": node("CLIPLoader", clip_name=KLEIN_TEXT, type="lumina2", device="default"),
        "vae": node("VAELoader", vae_name=ZIMAGE_VAE),
        "text": node("CLIPTextEncode", clip=["clip", 0], text=prompt),
        "empty": node("ConditioningZeroOut", conditioning=["text", 0]),
        "latent": node("EmptySD3LatentImage", width=width, height=height, batch_size=1),
    }
    g["sample"] = node("KSampler", model=["model", 0], positive=["text", 0], negative=["empty", 0], latent_image=["latent", 0],
                       seed=seed, steps=9, cfg=1.0, sampler_name="euler", scheduler="simple", denoise=1.0)
    return finish(g)


GRAPHS = {"klein": klein, "ming": ming, "qwen": qwen, "zimage": zimage}


def call(path, body=None):
    req = urllib.request.Request(URL + path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(exc.read().decode(errors="replace")[:600]) from exc


class Painter:
    """One ComfyUI process. stop() ends it, which frees the graphics card at once."""
    def __init__(self):
        self.proc = None

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self, job):
        if self.running():
            return
        job.say("Starting the picture model")
        for name in ("models", "input", "output", "temp", "user", "custom_nodes"):
            (BASE/name).mkdir(parents=True, exist_ok=True)
        log = open(BASE/"comfy.log", "w")
        self.proc = subprocess.Popen([sys.executable, "main.py", "--listen", "127.0.0.1", "--disable-auto-launch",
                                      "--base-directory", str(BASE), *os.getenv("COMFY_ARGS", "").split()],
                                     cwd=COMFY, stdout=log, stderr=subprocess.STDOUT)
        log.close()
        for _ in range(240):
            job.check()
            if not self.running():
                raise RuntimeError("ComfyUI stopped while starting. "+self.tail())
            try:
                call("/system_stats")
                return
            except OSError:
                time.sleep(1)
        raise RuntimeError("ComfyUI did not start. "+self.tail())

    def tail(self):
        try:
            return " ".join((BASE/"comfy.log").read_text(errors="replace")[-500:].split())
        except OSError:
            return ""

    def stop(self):
        if self.proc is None:
            return
        self.proc.terminate()
        try:
            self.proc.wait(15)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.proc = None

    def draw(self, job, spec):
        family, full = spec["model"].partition("-")[0], spec["model"].endswith(("-full", "-fine"))
        for repo, name, folder in FILES[family]:
            link = BASE/"models"/folder/Path(name).name
            source = downloads.fetch(job, repo, name)
            link.parent.mkdir(parents=True, exist_ok=True)
            link.unlink(missing_ok=True)
            link.symlink_to(source)
        self.start(job)
        references = []
        for n, data in enumerate(spec["images"], 1):
            if family == "ming":   # Its references fill the whole canvas, so a portrait gets borders instead of losing its head.
                data = padded(data, spec["width"], spec["height"])
            (BASE/"input"/f"{job.id}-{n}.png").write_bytes(data)
            references.append((f"{job.id}-{n}.png", measure(data)))
        graph = GRAPHS[family](spec["prompt"], spec["seed"], references, spec["width"], spec["height"], full, *([20] if spec["model"].endswith("-fine") else []))
        job.say("Drawing")
        ticket = call("/prompt", {"prompt": graph})["prompt_id"]
        try:
            while True:
                job.check()
                if not self.running():
                    raise RuntimeError("The picture model stopped, probably out of memory. "+self.tail())
                record = call("/history/"+ticket).get(ticket)
                if record:
                    break
                time.sleep(.5)
        except InterruptedError:
            self.stop()   # Quicker than waiting for the current step on a large model.
            raise
        finally:
            for name, _ in references:
                (BASE/"input"/name).unlink(missing_ok=True)
        if record["status"]["status_str"] != "success":
            errors = [m[1].get("exception_message", "") for m in record["status"]["messages"] if m[0] == "execution_error"]
            raise RuntimeError("; ".join(errors)[:500] or "The picture model failed")
        info = record["outputs"]["save"]["images"][0]
        path = BASE/"output"/info["subfolder"]/info["filename"]
        shutil.move(path, job.result)
