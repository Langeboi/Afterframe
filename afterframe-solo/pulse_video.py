"""Local speech, motion graphics and sound design for Pulse."""
import caption_sync
import focus
import hashlib
from functools import lru_cache
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
import urllib.request
import wave
import time

import pulse_explain
import pulse_parts
import pulse_gl
import pulse_motion
import pulse_voice
import resources
import telemetry as log
from render import FF, probe

ASSETS = {
    "kokoro-v1.0.int8.onnx": "6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb",
    "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
}
BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
RATE = 24000
FPS = 30
ART = tuple(pulse_parts.SUBJECTS)
PULSE_INK={"speech":"7FFF77","question":"20EAFF","urgent":"FF5948","reveal":"FFCA25",
           "quiet":"D795FF","figure":"57CFFF"}
DEFAULT_VOICE = "am_michael"
VOICES = {"am_michael":"Michael · Male", "am_fenrir":"Fenrir · Male",
          "am_onyx":"Onyx · Male", "am_puck":"Puck · Male",
          "af_heart":"Heart · Female", "af_bella":"Bella · Female"}


def asset(root, name):
    root.mkdir(exist_ok=True, parents=True)
    file = root/name
    if not file.exists():
        log.stage("Downloading Pulse voice", model=name)
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            part = Path(tmp)/name
            with urllib.request.urlopen(BASE+name, timeout=90) as response, part.open("wb") as target:
                while block := response.read(1024*1024):
                    target.write(block)
                    if target.tell() > 100_000_000:
                        raise ValueError("Unexpected voice file size")
            verify(part, ASSETS[name])
            part.replace(file)
    else:
        verify(file, ASSETS[name])
    return str(file)


def verify(file, digest):
    h = hashlib.sha256()
    with file.open("rb") as f:
        while block := f.read(1024*1024):
            h.update(block)
    if h.hexdigest() != digest:
        raise ValueError("Voice file checksum failed")


def spoken(text):
    text = re.sub(r"\b(RTX|GTX) ([1-5]\d)(\d\d)\b", r"\1 \2 \3", text)
    text = re.sub(r"(\d)\s*GB\b",r"\1 gigabytes",text,flags=re.I)
    text = re.sub(r"(\d)\s*nm\b",r"\1 nanometers",text)
    # Keep initialisms intact. With spaces eSpeak reduces the first A to an article.
    text = re.sub(r"\bA\.\s*I\.(?=\s+[a-z]|-)", "AI", text)
    text = re.sub(r"\bA(?:\.\s*| +)I\b", "AI", text)
    text = re.sub(r"\bVRAM\b","V RAM",text)
    text = re.sub(r"(\d)\s*GHz\b",r"\1 gigahertz",text)
    text = re.sub(r"(\d)\s*MHz\b",r"\1 megahertz",text)
    return text


def pronunciation(tokenizer,line):
    # Apply stress after contextual phonemization. Keep punctuation and caption text.
    phones=tokenizer.phonemize(line,"en-us")
    return phones.replace("ˌeɪˈaɪ","ˈeɪ ˈaɪ").replace("ˌeɪpˌiːˈaɪ","ˈeɪ pˌiː ˈaɪ")


def narrate(beats, voice, cache, quality=False, pace=100):
    import numpy as np
    import onnxruntime as rt
    from kokoro_onnx import Kokoro
    model, styles = [asset(cache, name) for name in ASSETS]
    options = rt.SessionOptions()
    options.intra_op_num_threads = min(6,resources.PROFILE.get("threads",2))
    engine = Kokoro.from_session(rt.InferenceSession(model, options, providers=["CPUExecutionProvider"]),styles)
    log.stage("Narrating Pulse", model=voice)
    @lru_cache(maxsize=12)
    def phones(line):
        return pronunciation(engine.tokenizer,line)
    def create(line,speed):
        sound, rate = engine.create(phones(line),voice=voice,is_phonemes=True,speed=speed)
        sound = np.asarray(sound,dtype=np.float32).reshape(-1)
        if rate!=RATE or not RATE < len(sound) < RATE*20 or not np.isfinite(sound).all() or np.max(abs(sound)) < .03:
            raise ValueError("Check Pulse narration")
        return sound
    if quality:
        return pulse_voice.direct(beats,create,spoken,RATE,options.intra_op_num_threads,
                                  adjust=lambda chunks:adjust_pace(chunks,beats,pace))
    chunks=[create(spoken(beat["line"]),1.) for beat in beats]
    return adjust_pace(chunks,beats,pace)


def adjust_pace(chunks, beats, percent):
    """Time-stretch each sentence before mixing, preserving pitch and scene boundaries."""
    import numpy as np
    speech=sum(map(len,chunks))/RATE
    padding=.14+.26*(len(chunks)-1)+.60
    if percent==100:
        return chunks
    # Leave headroom for atempo's overlap windows. Never pad a short script with silence.
    speed=min(percent/100,speech/(30.35-padding)) if percent>100 else max(percent/100,speech/(59.55-padding))
    if (percent>100 and speed<=1) or (percent<100 and speed>=1):
        return chunks
    adjusted=[]
    for chunk in chunks:
        proc=subprocess.run(FF+["-f","f32le","-ar",str(RATE),"-ac","1","-i","pipe:0",
                            "-af",f"atempo={speed:.6f}","-f","f32le","pipe:1"],
                            input=np.asarray(chunk,dtype="<f4").tobytes(),capture_output=True,check=True,timeout=30)
        adjusted.append(np.frombuffer(proc.stdout,dtype="<f4"))
    actual=sum(map(len,adjusted))/RATE
    if not 30<=actual+padding<=59.9:
        log.event("Keeping original pace for Pulse duration",level="warn")
        return chunks
    for beat,chunk in zip(beats,adjusted):
        beat["spoken_s"]=round(len(chunk)/RATE,3)
    log.event("Pulse speech pace applied",requested_percent=percent,actual_percent=round(100*speech/actual,1))
    return adjusted


def score(chunks, beats, music):
    import numpy as np
    # Match the exact sentence boundaries. Word timing inside each sentence is approximate.
    sound = [np.zeros(int(.14*RATE))]
    cursor = len(sound[0])
    words = []
    for i,(chunk, beat) in enumerate(zip(chunks, beats)):
        beat["start"] = cursor/RATE if i else 0
        tokens = beat["line"].split()
        weights = [max(2,len(w)**.77)+(1.8 if w.endswith((",",".","?","!")) else 0) for w in tokens]
        bounds = np.r_[0,np.cumsum(weights)]/sum(weights)*len(chunk)/RATE+cursor/RATE
        words.extend([[round(float(a),3),round(float(b),3),w] for a,b,w in zip(bounds,bounds[1:],tokens)])
        silence = np.zeros(int((.26 if i<len(beats)-1 else .6)*RATE))
        sound.extend([chunk,silence])
        cursor += len(chunk)+len(silence)
        beat["end"] = cursor/RATE
    audio = np.concatenate(sound)
    audio *= .83/max(.01,np.abs(audio).max())
    if music:
        # Original plucked synth. Let consonants and sibilants sit above the bed.
        for n,start in enumerate(range(0,len(audio),RATE//2)):
            sample = audio[start:start+RATE]
            t = np.arange(len(sample))/RATE
            hz = (146.83,220,293.66,369.99,130.81,196,293.66,329.63)[n%8]
            note = np.sin(math.tau*hz*t)+.18*np.sin(math.tau*2*hz*t)
            sample += (.023 if n%4==0 else .014)*note*(1-np.exp(-80*t))*np.exp(-5*t)
        for beat in beats:
            k = int(beat["start"]*RATE)
            t = np.arange(RATE//4)/RATE
            audio[k:k+len(t)] += .022*np.sin(math.tau*(840*t-1100*t*t))*np.exp(-26*t)
    audio[-RATE//3:] *= np.linspace(1,0,RATE//3)
    return (np.clip(audio,-1,1)*32767).astype("<i2").tobytes(),words


# Leave the right rail and lower controls clear on portrait displays.
W,H = 1080,1920
CYAN, LIME, WHITE, GREY = "#5DE9FF","#C5FC74","#F1F6FF","#93A9BE"


@lru_cache(maxsize=80)
def font(size, mono=False):
    from PIL import ImageFont
    families={"reveal":"DejaVuSerif-Bold.ttf","figure":"DejaVuSansMono-Bold.ttf",
              "question":"DejaVuSans-BoldOblique.ttf"}
    if mono in families:
        try:
            return ImageFont.truetype(families[mono],size)
        except OSError:
            return ImageFont.truetype("DejaVuSans-Bold.ttf",size)
    return ImageFont.truetype("DejaVuSansMono.ttf" if mono is True else "DejaVuSans-Bold.ttf",size)


def fit(text,limit,size,mono=False):
    while size>14 and font(size,mono).getlength(text)>limit:
        size -= 2
    return font(size,mono)


@lru_cache(maxsize=64)
def heading(value):
    """Fit scene titles above the artwork. Keep the two lines close in visual width."""
    value=value.upper()
    if font(62).getlength(value)<=838:
        return (value,),fit(value,838,96)
    words=value.split()
    if len(words)<2:
        return (value,),fit(value,838,62)
    pairs=[(" ".join(words[:i])," ".join(words[i:])) for i in range(1,len(words))]
    lines=min(pairs,key=lambda pair:max(font(48).getlength(s) for s in pair)
              + (50 if pair[0].split()[-1] in {"THE","A","AN","OF","TO"} else 0))
    return lines,fit(max(lines,key=font(48).getlength),838,50)


@lru_cache(maxsize=1)
def backdrop():
    import numpy as np
    from PIL import Image,ImageDraw
    y,x = np.ogrid[:H,:W]
    g = np.exp(-((x-505)/480)**2-((y-893)/475)**2)
    image = Image.fromarray(np.stack([8+4*g,14+31*g,26+45*g],axis=2).astype("uint8"))
    d=ImageDraw.Draw(image)
    for i in range(34,W,46):
        for j in range(70,H-100,46):
            d.point((i,j),fill="#355365")
    return image


def groups(words):
    chunk=[]
    for word in words:
        if chunk and (len(chunk)==4 or len(" ".join(w[2] for w in chunk+[word]))>23):
            yield chunk
            chunk=[]
        chunk.append(word)
        if word[2].endswith((",","?",".","!")):
            yield chunk
            chunk=[]
    if chunk:
        yield chunk


@lru_cache(maxsize=1)
def feather():
    from PIL import Image
    import numpy as np
    y,x=np.ogrid[:824,:1080]
    dist=np.minimum(np.minimum(x,1079-x),np.minimum(y,823-y))
    f=np.clip(dist/54,0,1)
    return Image.fromarray((255*f*f*(3-2*f)).astype("uint8"))


def motion_layer(image,stage,beats,i,t,stills):
    from PIL import Image,ImageChops
    beat=beats[i]
    age=t-beat["start"]
    kind=beat["shot"]
    u=age/(beat["end"]-beat["start"])
    art=pulse_motion.capture(stage,kind,t,u)
    if art is None:
        return False
    def layer(model):
        model.putalpha(ImageChops.multiply(model.getchannel("A"),feather()))
        base=image.crop((0,470,1080,1294))
        base.paste(model,(0,0),model)
        return base
    current=layer(art)
    pulse_motion.annotate(current,stage,kind,t,u,fit)
    if i and age<.33:
        previous=beats[i-1]
        if previous.get("explanation"):
            prior=image.copy()
            pulse_explain.draw(prior,previous["explanation"],1.,fit)
            outgoing=prior.crop((0,470,1080,1294))
        elif stills and i-1 in stills:
            outgoing=image.crop((0,470,1080,1294))
            outgoing.paste(stills[i-1],(92,105))
        else:
            outgoing=layer(pulse_motion.capture(stage,previous["shot"],t,1.))
        current=Image.blend(outgoing,current,pulse_explain.ease(age/.33))
    image.paste(current,(0,470))
    return True


def frame(beats, captions, t, brand, stills=None, detail=True, stage=None):
    from PIL import Image, ImageDraw
    image=backdrop().copy()
    d=ImageDraw.Draw(image)
    i=max(n for n,beat in enumerate(beats) if beat["start"]<=t)
    beat=beats[i]
    age=t-beat["start"]
    def text(x,y,value,size=34,color=WHITE,limit=850,mono=False,anchor="mm"):
        d.text((x,y),value,font=fit(value,limit,size,mono),fill=color,anchor=anchor)
    for k in range(3):
        x=82+22*k
        d.line((x,195,x+15,153),LIME if k==2 else CYAN,12)
    text(172,175,brand.upper(),32,WHITE,492,anchor="lm")
    text(908,175,"TECH   /   %02d"%(i+1),26,GREY,215,True,"rm")
    for n in range(len(beats)):
        width=824/len(beats)
        x=84+n*width
        d.rectangle((x,237,x+width-10,243),"#22374A")
        f=1 if n<i else min(1,age/(beat["end"]-beat["start"])) if n==i else 0
        if f:
            d.rectangle((x,237,x+(width-10)*f,243),LIME if n==i else CYAN)
    shift=round(22*math.exp(-9*age))-(56 if stage else 0)
    text(504,343+shift,beat["kicker"].upper(),34,CYAN,810,True)
    lines,face=heading(beat["label"])
    for row,line in enumerate(lines):
        y=451 if len(lines)==1 else 416+row*54
        d.text((504,y+shift),line,font=face,anchor="mm",fill=WHITE if row==0 else LIME)
    board=beat.get("explanation")
    length=beat["end"]-beat["start"]
    reveal=min(2.6,.38*length)
    fade=pulse_explain.ease((age-reveal)/.32) if board else 0
    area=(0,470,1080,1294) if stage else (54,534,954,1234)
    clean=image.crop(area) if 0<fade<1 else None
    if fade<1 and stills and i in stills:
        image.paste(stills[i],(92,575))
        d.rectangle((92,575,916,1193),outline="#286077",width=3)
        d.rectangle((92,575,331,619),fill="#0b2132")
        text(211,597,"AI ILLUSTRATION",22,CYAN,220,True)
        d.line((92,1193,92+824*age/(beat["end"]-beat["start"]),1193),LIME,5)
    elif fade<1:
        if not stage or not motion_layer(image,stage,beats,i,t,stills):
            pulse_parts.draw(image,beat,age,detail)
    if fade:
        if clean is not None:
            part=image.crop(area)
            image.paste(clean,area)
        pulse_explain.draw(image,board,(age-reveal)/(length-reveal),fit)
        if clean is not None:
            image.paste(Image.blend(part,image.crop(area),fade),area)
    caption=next((g for g in reversed(captions) if g[0][0]<=t<g[-1][1]+.14),None)
    if caption:
        index=max(j for j,w in enumerate(caption) if w[0]<=t)
        tokens=[w[2] for w in caption]
        phrase=" ".join(tokens)
        takeaway=i==len(beats)-1 and caption is captions[-1]
        kind=focus.impact(phrase,"payoff" if takeaway else "")
        f=fit(phrase,828,62,kind)
        highlight="#"+PULSE_INK[kind]
        x=504-f.getlength(" ".join(tokens))/2
        for j,token in enumerate(tokens):
            d.text((x,1350 if stage else 1320),token,font=f,anchor="lm",fill=highlight if j==index else "#ffffff",stroke_width=4,stroke_fill="#050709")
            x+=f.getlength(token+" ")
    text(504,1484,"  /  ".join(beat["publishers"]),28,GREY,825,True)
    return image


def render(folder, beats, settings, cache, stills=None, timings=None):
    if timings is None:
        timings={}
    started=time.monotonic()
    chunks=narrate(beats,settings["voice"],cache,settings.get("quality",False),settings.get("pace",108))
    pcm,words=score(chunks,beats,settings["music"])
    duration=len(pcm)/(2*RATE)
    if not 30<=duration<=59.9:
        raise ValueError("Pulse narration outside 30–60 seconds")
    timings["narration"]=round(time.monotonic()-started,2)
    started=time.monotonic()
    detail=settings.get("detail",True)
    for beat in beats:
        beat["explanation"]=pulse_explain.plan(beat) if beat["end"]-beat["start"]>=4 else None
    pulse_motion.plan(beats)
    audio=folder/"voice.wav"
    with wave.open(str(audio),"wb") as wav:
        wav.setparams((1,2,RATE,0,"NONE","NONE"))
        wav.writeframes(pcm)
    log.stage("Aligning Pulse captions")
    words,sync=caption_sync.review(audio,words,0,duration,pulse=True,pull=os.getenv("AUTO_PULL","1")=="1")
    log.stage("Animating Pulse",duration_s=round(duration,2),detail=detail,
              subjects=[b["art"] for b in beats],
              diagrams=[(b["explanation"] or {}).get("kind") for b in beats])
    output=folder/"pulse.mp4"
    sync["lead_ms"]=90
    captions=list(groups(caption_sync.display_words(words)))
    def encode(encoder):
        hardware, codec=resources.encoder_args(encoder,resources.PROFILE.get("gpu_index",0))
        vf="format=nv12,hwupload" if hardware else "format=yuv420p"
        cmd=FF+hardware+["-f","rawvideo","-pix_fmt","rgb24","-s","1080x1920","-r",str(FPS),
            "-i","pipe:0","-i",str(audio),"-vf",vf,"-af","loudnorm=I=-16:TP=-1.5:LRA=9",
            *codec,"-threads",str(min(8,resources.PROFILE.get("threads",2))),"-c:a","aac",
            "-ar","48000","-b:a","160k","-movflags","+faststart",str(output)]
        with pulse_gl.renderer(settings.get("cinematic",True),detail) as stage, subprocess.Popen(cmd,stdin=subprocess.PIPE) as proc:
            frames=round(duration*FPS)
            for n in range(frames):
                if n%FPS==0:
                    log.progress(54+42*n/frames,frame=n,frames=frames)
                try:
                    img=frame(beats,captions,n/FPS,settings["brand"],stills,detail,stage)
                except Exception as exc:
                    if stage is None:
                        raise
                    log.event("Pulse 3D interrupted, switching to illustrations",level="warn",
                              frame=n,error=type(exc).__name__)
                    stage=None
                    img=frame(beats,captions,n/FPS,settings["brand"],stills,detail)
                if n==FPS:
                    img.save(folder/"cover.jpg",quality=92)
                proc.stdin.write(img.tobytes())
        if proc.returncode:
            raise RuntimeError("Pulse encode failed")
    encoder=resources.PROFILE.get("encoder","x264")
    try:
        encode(encoder)
    except (BrokenPipeError,RuntimeError):
        if encoder=="x264":
            raise
        log.event("Retrying Pulse on CPU",level="warn")
        encode("x264")
    log.stage("Verifying Pulse audio")
    caption_sync.verify(caption_sync.samples(audio),output,sync)
    timings["sync"]=sync
    log.event("Pulse caption timing checked",level="info" if sync["status"] in ("aligned","checked") else "warn",**sync)
    audio.unlink()
    streams={s["codec_type"]:s for s in probe(output)["streams"]}
    v,a=streams["video"],streams["audio"]
    if ((v["width"],v["height"],v["codec_name"],a["codec_name"])!=(1080,1920,"h264","aac")
            or any(abs(float(s["duration"])-duration)>.2 for s in (v,a))):
        raise ValueError("Pulse output failed verification")
    timings["render"]=round(time.monotonic()-started,2)
    return duration, words
