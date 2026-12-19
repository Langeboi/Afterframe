"""Optional SD 1.5 / SDXL stills from a trusted local ComfyUI server."""
import hashlib
import io
import json
import os
import time
from urllib.parse import urlencode, quote
import urllib.request

from pulse_parts import SUBJECTS
import telemetry as log


def workflow(checkpoint, title, scene, width):
    subject=SUBJECTS[scene["art"]]
    prompt=("Detailed technical illustration of a "+subject+". Three-quarter view on a deep navy backdrop, "
            "one recognizable unbranded example with realistic proportions, correct orientation, "
            "physically connected components, restrained cyan rim light, no typography. "
            + title + ". " + scene["label"] + ". " + scene["line"])
    seed=int(hashlib.sha256(prompt.encode()).hexdigest()[:12],16)
    def node(kind,**inputs):
        return {"class_type":kind,"inputs":inputs}
    return {
        "1":node("CheckpointLoaderSimple",ckpt_name=checkpoint),
        "2":node("CLIPTextEncode",clip=["1",1],text=prompt),
        "3":node("CLIPTextEncode",clip=["1",1],text="letters, text, chart, watermark, logo, people, portrait, photo, imaginary ports, duplicate components, impossible geometry"),
        "4":node("EmptyLatentImage",width=width,height=width*3//4,batch_size=1),
        "5":node("KSampler",seed=seed,steps=24,cfg=6.0,sampler_name="euler",scheduler="normal",
                 denoise=1.0,model=["1",0],positive=["2",0],negative=["3",0],latent_image=["4",0]),
        "6":node("VAEDecode",samples=["5",0],vae=["1",2]),
        "7":node("PreviewImage",images=["6",0])
    }


def call(path,data=None,binary=False):
    base=os.environ["PULSE_COMFY_URL"].rstrip("/")
    req=urllib.request.Request(base+path,data=None if data is None else json.dumps(data).encode(),
                               headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(req,timeout=30) as reply:
        raw=reply.read(8_000_001)
    if len(raw)>8_000_000:
        raise ValueError("Oversized artwork response")
    return raw if binary else json.loads(raw)


def generate(graph):
    from PIL import Image,ImageOps
    task=call("/prompt",{"prompt":graph})["prompt_id"]
    deadline=time.monotonic()+600
    while time.monotonic()<deadline:
        record=call("/history/"+quote(task,safe="")).get(task)
        if record:
            info=record["outputs"]["7"]["images"][0]
            args=urlencode({k:info[k] for k in ("filename","subfolder","type")})
            with Image.open(io.BytesIO(call("/view?"+args,binary=True))) as im:
                if max(im.size)>2048:
                    raise ValueError("Unexpected image size")
                return ImageOps.fit(im.convert("RGB"),(824,618))
        time.sleep(2)
    raise TimeoutError("Artwork timed out")


def illustrate(title,beats):
    checkpoint=os.getenv("PULSE_CHECKPOINT")
    if not (os.getenv("PULSE_COMFY_URL") and checkpoint):
        return {}
    results={}
    try:
        log.stage("Illustrating Pulse")
        width=1024 if os.getenv("PULSE_SDXL")=="1" else 640
        # Interleave two editorial stills with the animated diagrams.
        for i in (0,3):
            results[i]=generate(workflow(checkpoint,title,beats[i],width))
    except Exception as exc:
        log.event("Falling back to Pulse diagrams",level="warn",error=type(exc).__name__)
    return results
