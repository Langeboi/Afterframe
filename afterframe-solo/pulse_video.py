"""Local speech, motion graphics and sound design for Pulse."""
import caption_sync
import pulse_visuals
import pulse_scenes
import pulse_flow
import pulse_sets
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
import pulse_models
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
    # Fit the measured reading before rejecting an otherwise valid story.
    # Preserve pitch and the natural pause lengths within the 90–120% range.
    speed=max(.90,min(1.20,max(speech/(59.55-padding),min(percent/100,speech/(30.35-padding)))))
    if abs(speed-1)<.0001:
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
    from PIL import Image
    y,x=np.ogrid[:H,:W]
    g=np.exp(-((x-504)/547)**2-((y-840)/528)**2)
    rim=np.exp(-((x-220)/668)**2-((y-500)/620)**2)
    return Image.fromarray(np.stack([6+12*g+6*rim,9+30*g+4*rim,18+46*g+19*rim],axis=2).astype("uint8"))


@lru_cache(maxsize=2)
def scene_layers(setting,seed):
    from PIL import Image
    if setting=="plain":
        return backdrop(),()
    scenery,lamps=pulse_sets.scenery(setting,seed)
    return Image.composite(scenery,backdrop(),pulse_sets.visibility()),lamps


def groups(words):
    """Hold an entire thought in place. Avoid stranding the last word of a clause."""
    def split(row):
        while len(row)>7 or len(" ".join(w[2] for w in row))>44:
            candidates=range(2,min(len(row)-1,8))
            def cost(i):
                weak=row[i-1][2].casefold() in {"the","a","to","of","an","and","in","for","your","my","this","its","different"}
                good=row[i][2].casefold() in {"and","but","then","when","because","with","that","so","across","from","instead"}
                width=len(" ".join(w[2] for w in row[:i]))
                return 100*max(0,width-44)+4*weak-2*good+abs(i-min(6,len(row)/2))
            n=min(candidates,key=cost,default=1)
            yield row[:n]
            row=row[n:]
        if row:
            yield row
    # A complete opening lands as one headline with no duplicate subtitle.
    first=next((i+1 for i,w in enumerate(words) if w[2].endswith(("?","!","."))),0)
    if 1<=first<=14 and len(" ".join(w[2] for w in words[:first]))<=78:
        yield words[:first]
        words=words[first:]
    row=[]
    for word in words:
        if row and word[0]-row[-1][1]>.33:
            yield from split(row)
            row=[]
        row.append(word)
        if word[2].endswith(("?","!",".",";")) or (len(row)>=4 and word[2].endswith(",")):
            yield from split(row)
            row=[]
    yield from split(row)


@lru_cache(maxsize=128)
def typeset(phrase,size):
    words=phrase.split()
    if len(words)<2 or font(size).getlength(phrase)<=834:
        return (phrase,),fit(phrase,834,size)
    pairs=[(" ".join(words[:i])," ".join(words[i:])) for i in range(1,len(words))]
    lines=min(pairs,key=lambda pair:max(font(48).getlength(s) for s in pair)
              + (75 if pair[0].split()[-1].lower() in {"the","a","to","in","of","your"} else 0))
    return lines,fit(max(lines,key=font(48).getlength),834,size)


@lru_cache(maxsize=1)
def feather():
    from PIL import Image
    import numpy as np
    y,x=np.ogrid[:824,:1080]
    dist=np.minimum(np.minimum(x,1079-x),np.minimum(y,823-y))
    f=np.clip(dist/54,0,1)
    return Image.fromarray((255*f*f*(3-2*f)).astype("uint8"))


def subject(image,stage,beat,t,u,detail,samples=1,linked=None,outline_opacity=1):
    from PIL import Image,ImageChops,ImageFilter,ImageOps,ImageDraw
    kind=beat.get("shot",beat["art"])
    view=beat.get("visual",kind)
    # A close study holds the exploded pose. The closing shot builds inward.
    pos=pulse_scenes.position(view,u)
    if linked is not None:
        model=linked
    elif stage and beat.get("motion"):
        model=pulse_scenes.exposure(stage,beat,t,u,samples,FPS)
    else:
        model=pulse_motion.capture(stage,kind,t,pos,view) if stage else None
    if model is not None:
        model.putalpha(ImageChops.multiply(model.getchannel("A"),feather()))
        base=image.crop((0,470,1080,1294))
        if beat.get("setting","plain")!="plain":
            shadow=model.getchannel("A").reduce(8).filter(ImageFilter.GaussianBlur(3))
            base.paste("#030a15",(0,19,1080,843),shadow.point(lambda v:v*.58).resize(model.size))
        base.paste(model,(0,0),model)
        if linked is None and view==kind:
            pulse_motion.annotate(base,stage,kind,t,pos,fit)
        image.paste(base,(0,470))
    else:
        pulse_parts.draw(image,beat,pos*(beat["end"]-beat["start"]),detail)
        if view=="macro":
            center=round(437+134*u)
            detail=image.crop((center-285,666,center+285,1101)).resize((1080,824),3)
            image.paste(detail,(0,470),feather())
    if view=="inspect":
        # Sweep from drawn contours into the physical component.
        crop=image.crop((0,470,1080,1294))
        edges=crop.convert("L").filter(ImageFilter.FIND_EDGES)
        outline=ImageOps.colorize(edges,"#0f1c32","#6febdd")
        x=round(1080*pulse_explain.ease(u))
        mask=Image.new("L",crop.size)
        pen=ImageDraw.Draw(mask)
        pen.rectangle((x,0,1080,824),fill=255)
        pen.line((x,0,x,824),fill=0,width=5)
        outline.paste("#6febdd",(x+3,0,x+6,824))
        if outline_opacity<1:
            mask=mask.point(lambda value:round(value*outline_opacity))
        image.paste(outline,(0,470),ImageChops.multiply(mask,feather()))


def background_frame(beat,t):
    setting,seed=beat.get("setting","plain"),beat.get("set_seed",0)
    background,lamps=scene_layers(setting,seed)
    image=background.copy()
    if beat.get("background_motion",True):
        pulse_sets.illuminate(image,lamps,t)
        pulse_sets.animate(image,setting,seed,t)
    return image


def artwork(beat,i,t,stills,detail,stage,samples):
    from PIL import Image
    image=background_frame(beat,t)
    age=max(0,t-beat["start"])
    length=beat["end"]-beat["start"]
    u=min(1,age/max(.01,length))
    visual=beat.get("visual")
    insert=stills and i in stills and visual!="phrase" and age<min(1.7,.32*length)
    if insert:
        art=image.copy()
    physical=stage and beat.get("motion")
    if visual!="phrase" and (physical or not pulse_visuals.illustration(image,beat,pulse_visuals.progress(beat,u),fit)):
        subject(image,stage,beat,t,u,detail,samples)
    if insert:
        art.paste(stills[i],(92,575))
        image=Image.blend(image,art,pulse_explain.ease((min(1.7,.32*length)-age)/.26))
    return image,insert


def frame(beats,captions,t,brand,stills=None,detail=True,stage=None,samples=1):
    from PIL import Image,ImageDraw
    i=max(n for n,beat in enumerate(beats) if beat["start"]<=t)
    beat=beats[i]
    age=t-beat["start"]
    length=beat["end"]-beat["start"]
    visual=beat.get("visual")
    crossing=pulse_flow.window(beats,i,t)
    if not crossing:
        image,insert=artwork(beat,i,t,stills,detail,stage,samples)
    else:
        j,fraction=crossing
        a,b=beats[j-1],beats[j]
        method=b["join"]["kind"]
        q=pulse_explain.ease(fraction)
        connected=method not in ("wipe","dissolve") and stage and a.get("motion") and b.get("motion")
        if connected:
            image=background_frame(a,t)
            if a.get("setting")!=b.get("setting"):
                image=Image.blend(image,background_frame(b,t),q)
            model=pulse_flow.exposure(stage,a,b,t,samples,FPS)
            view=b if b["visual"]=="inspect" else a
            u=max(0,min(1,(t-view["start"])/(view["end"]-view["start"])))
            subject(image,stage,view,t,u,detail,linked=model,outline_opacity=q if view is b else 1-q)
            insert=False
        else:
            # Keep both scenes live, including on the CPU illustration path.
            old,outgoing=artwork(a,j-1,t,stills,detail,stage,samples)
            new,incoming=artwork(b,j,t,stills,detail,stage,samples)
            insert=outgoing or incoming
            if method=="dissolve":
                image=Image.blend(old,new,q)
            else:
                edge=round((W+240)*q)-120
                mask=Image.new("L",(W,1))
                mask.putdata([round(255*pulse_explain.ease((edge+120-x)/240)) for x in range(W)])
                image=Image.composite(new,old,mask.resize((W,H)))
    # Draw captions exactly once, on the original narration clock.
    d=ImageDraw.Draw(image)
    caption=next((g for g in reversed(captions) if g[0][0]<=t<g[-1][1]+.13),None)
    if captions and t<captions[0][0][0]:
        caption=captions[0]
    if caption:
        hook=caption is captions[0]
        big=hook or visual=="phrase"
        phrase=" ".join(w[2] for w in caption)
        lines,face=typeset(phrase,92 if big else 66)
        center=350 if hook else 855 if big else 1380
        center+=round(12*(1-pulse_explain.ease((t-caption[0][0])/.16)))
        for row,line in enumerate(lines):
            y=center+(row-(len(lines)-1)/2)*face.size*1.16
            accent=big and row==len(lines)-1
            d.text((504,y),line,font=face,anchor="mm",fill=pulse_visuals.GOLD if accent else WHITE,
                   stroke_width=2,stroke_fill="#0b101b")
    if i==len(beats)-1 and age>length-2.1:
        d.text((504,302),brand,font=fit(brand,587,37),fill=CYAN,anchor="mm")
    if insert:
        d.text((504,1235),"AI illustration",font=font(25),fill=GREY,anchor="mm")
    if i==len(beats)-1 and length-age<.48:
        image=Image.blend(Image.new("RGB",image.size),image,pulse_explain.ease((length-age)/.48))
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
    audio=folder/"voice.wav"
    with wave.open(str(audio),"wb") as wav:
        wav.setparams((1,2,RATE,0,"NONE","NONE"))
        wav.writeframes(pcm)
    log.stage("Aligning Pulse captions")
    words,sync=caption_sync.review(audio,words,0,duration,pulse=True,pull=os.getenv("AUTO_PULL","1")=="1")
    story=settings.get("story_model")
    if story:
        try:
            story=pulse_models.validate(story)
        except pulse_models.Invalid as exc:
            log.event("Pulse story model set aside",level="warn",reason=str(exc))
            story=None
    visuals=pulse_visuals.direct(beats,words,story)
    locations=pulse_sets.plan(beats,settings.get("backgrounds",True),settings.get("edition",""),
                              settings.get("backgroundMotion",True))
    joins=pulse_flow.plan(beats,stills)
    log.stage("Animating Pulse",transitions=joins,backgrounds=locations,duration_s=round(duration,2),detail=detail,visuals=visuals,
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
            deadline=settings.get("deadline")
            samples=1
            if settings.get("quality"):
                before=time.monotonic()
                try:
                    stats=pulse_scenes.prepare(stage,beats,settings.get("edition",""),deadline,frames,detail)
                except Exception as exc:
                    log.event("Pulse camera previews failed, using illustrations",level="warn",error=str(exc)[:240])
                    stage=None
                    stats=pulse_scenes.prepare(None,beats,"",deadline,frames,detail)
                timings["previews"]=round(time.monotonic()-before,2)
                if story:
                    stats["story_model"]=dict(subject=story["subject"],parts=len(story["parts"]),
                        scenes=[b["model"]["scene"] for b in beats if str(b.get("shot","")).startswith("story:")])
                stats["connections"]=sum(
                    bool(a.get("motion") and b.get("motion") and b["join"]["kind"] not in ("wipe","dissolve"))
                    for a,b in zip(beats,beats[1:]))
                if stage is not None:
                    stats["renderer"]=stage.renderer
                timings["animation"]=stats
                samples=stats["samples"]
                if stats["scenes"]:
                    log.event("Pulse cameras selected",**stats)
                    for i,b in enumerate(beats,1):
                        if b.get("motion"):
                            log.event("Pulse scene framed",scene=i,visual=b["visual"],**b["motion"])
            clock=time.monotonic()
            for n in range(frames):
                if n%FPS==0:
                    if n and samples>1 and deadline:
                        cost=(time.monotonic()-clock)/(FPS*samples)
                        limit=pulse_scenes.sample_count(cost,frames-n,deadline)
                        if limit<samples:
                            log.event("Reduced Pulse rendering passes to stay within budget",
                                      frame=n,samples=limit,remaining_s=round(deadline-time.monotonic()))
                            samples=limit
                            timings["animation"]["samples"]=samples
                    clock=time.monotonic()
                    log.progress(54+42*n/frames,frame=n,frames=frames)
                try:
                    img=frame(beats,captions,n/FPS,settings["brand"],stills,detail,stage,samples)
                except Exception as exc:
                    if stage is None:
                        raise
                    log.event("Pulse 3D interrupted, switching to illustrations",level="warn",
                              frame=n,error=str(exc)[:240])
                    if "animation" in timings:
                        timings["animation"]["fallback_frame"]=n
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
