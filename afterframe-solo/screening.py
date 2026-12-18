"""Local speech and picture filters for newly rendered TV and movie Shorts."""
import functools
import re
import subprocess

import telemetry

# Match whole words and common compounds. Preserve surrounding punctuation.
SWEAR=re.compile(r"""(?ix)(?<!\w)(?:
    (?:mother[- ]?|motha|un)?fuck(?:s|er[s]?|ed|ing|in['’]?|face|head|up|wit|tard|ery|off)?|
    (?:bull|horse|dog|dip|jack|bat|chicken|holy)?shit(?:s|ted|ting|ty|head[s]?|face|show|bag)?|
    (?:dumb|bad|smart|jack|kick|fat|hard|half)?ass(?:es|hole[s]?|hat)?|arse(?:hole[s]?)?|
    bastards?|bitch(?:es|y|ing)?|sonofabitch|cunts?|twats?|pricks?|dick(?:s|head[s]?)?|
    cock(?:s|sucker[s]?)?|puss(?:y|ies)|piss(?:es|ed|ing)?|(?:god[- ]?)?damn(?:ed|it)?|
    hell|wankers?|bollocks|crap|[fsb]\*{2,}(?:k|t|h)?
    )(?!\w)""")


def mask(text):
    return SWEAR.sub(lambda m:"*"*min(6,len(m[0])),text)


def clean_copy(clip):
    # The original transcript remains available for timing, including a retry.
    for field in ("title","description","brand"):
        if field in clip:
            clip[field]=mask(clip[field])
    for field in ("tags","topics"):
        clip[field]=[tag for tag in clip.get(field,[]) if not SWEAR.search(tag)]


def masked_words(words):
    return [[a,b,mask(word)] for a,b,word in words]


def windows(words,start,duration,heard=()):
    # Both signals are on the edited audio timeline. Don't use the visual caption lead.
    spans=[(a-start,b-start) for a,b,text in words if SWEAR.search(text)]
    result=[]
    for a,b in sorted([*spans,*heard],key=lambda span:span[0]):
        a,b=max(0,round(a-.055,4)),min(duration,round(b+.075,4))
        if a>=b:
            continue
        if result and result[-1][1]+.025>=a:
            result[-1][1]=max(result[-1][1],b)
        else:
            result.append([a,b])
    return result


def bleep(path,spans):
    """Replace speech after alignment. Copy H.264 unchanged and ramp the tone to avoid clicks."""
    import numpy as np
    ff=["ffmpeg","-v","error","-nostdin","-y"]
    raw=subprocess.check_output(ff+["-i",str(path),"-map","0:a:0","-ar","48000","-ac","2",
                                   "-f","f32le","pipe:1"],stderr=subprocess.PIPE,timeout=60)
    audio=np.frombuffer(raw,dtype="<f4").reshape(-1,2).copy()
    for a,b in spans:
        segment=audio[round(a*48000):round(b*48000)]
        n=len(segment)
        if not n:
            continue
        edge=min(384,n//2)
        segment[edge:n-edge]=0
        if edge:
            ramp=np.linspace(1,0,edge)[:,None]
            segment[:edge]*=ramp
            segment[n-edge:]*=ramp[::-1]
        # Mute the whole span even when the tone is shorter than the word.
        size=min(n,round(.23*48000))
        t=np.arange(size)
        gain=np.minimum(1,np.minimum(t,size-1-t)/384)
        tone=.105*gain*np.sin(2*np.pi*960*t/48000)
        offset=(n-size)//2
        segment[offset:offset+size]+=tone[:,None]
    tmp=path.with_suffix(".bleep.mp4")
    if tmp.is_symlink():
        raise ValueError("Unexpected link in audio staging")
    try:
        subprocess.run(ff+["-i",str(path),"-f","f32le","-ar","48000","-ac","2","-i","pipe:0",
            "-map","0:V:0","-map","1:a:0","-c:v","copy","-c:a","aac","-b:a","160k",
            "-metadata:s:a:0","language=eng","-movflags","+faststart",str(tmp)],input=audio.tobytes(),
            check=True,stderr=subprocess.PIPE,timeout=90)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


REPO="Xenova/clip-vit-base-patch32"
REVISION="6b7c523703ae26e39be4b03774966f8571c7f523"
POSITIVE=("a movie scene with visible blood on a person", "a bleeding wound with blood on the skin",
          "a close-up of blood splatter and bloodstains", "a pool of blood on the ground")
NEGATIVE=("a normal movie scene with people talking", "a person wearing red clothes",
          "a red object, sign or decoration", "a movie scene with red lighting",
          "a close-up of a face", "a scene of food, tomato sauce or red wine",
          "a clean hospital scene with doctors", "an ordinary room or outdoor scene")


@functools.lru_cache(maxsize=1)
def classifier(pull):
    import numpy as np
    import onnxruntime as rt
    from huggingface_hub import hf_hub_download
    from tokenizers import Tokenizer
    def file(name):
        return hf_hub_download(REPO,name,revision=REVISION,local_files_only=not pull)
    opts=rt.SessionOptions()
    opts.intra_op_num_threads=4
    def load(name):
        return rt.InferenceSession(file("onnx/"+name+"_model_quantized.onnx"),opts,
                                   providers=["CPUExecutionProvider"])
    def unit(v):
        return v/np.maximum(np.linalg.norm(v,axis=-1,keepdims=True),1e-8)
    tokenizer=Tokenizer.from_file(file("tokenizer.json"))
    encoder=load("text")
    prompts=[]
    for prompt in POSITIVE+NEGATIVE:
        ids=np.array([tokenizer.encode(prompt).ids],dtype=np.int64)
        prompts.append(encoder.run(["text_embeds"],{"input_ids":ids})[0][0])
    prompts=unit(np.stack(prompts))
    del encoder
    vision=load("vision")
    mean=np.array([.48145466,.4578275,.40821073],dtype=np.float32)
    std=np.array([.26862954,.26130258,.27577711],dtype=np.float32)
    def predict(frame):
        x=(frame.astype(np.float32)/255-mean)/std
        image=vision.run(["image_embeds"],{"pixel_values":x.transpose(2,0,1)[None]})[0]
        scores=prompts@unit(image)[0]
        return bool(scores[:len(POSITIVE)].max()>scores[len(POSITIVE):].max())
    return predict


def red_area(frame):
    import numpy as np
    r,g,b=frame.astype(np.int16).transpose(2,0,1)
    return ((r>=38)&(r>1.45*g)&(r>1.3*b)&(r-g>=24)&(g-b<.25*r)).mean()


def intervals(hits,duration):
    # Pad neighboring samples to cover transitions and bridge brief occlusion.
    ranges=[]
    for second in hits:
        a,b=round(max(0,second-.36),3),round(min(duration,second+.46),3)
        if ranges and a<=ranges[-1][1]+.25:
            ranges[-1][1]=b
        else:
            ranges.append([a,b])
    return ranges


def edited_ranges(ranges,cuts):
    """Use the exact same 30 fps cuts as the encoder when mapping scene boundaries."""
    def shift(t):
        return round(t-sum(max(0,min(t,b/30)-a/30) for a,b in cuts),4)
    return [[shift(a),shift(b)] for a,b in ranges if shift(a)<shift(b)]


def scan(source,clip,pull):
    """Scan only selected source ranges, before silence cuts, at four frames per second."""
    import numpy as np
    duration=clip["end"]-clip["start"]
    cmd=["ffmpeg","-v","error","-nostdin","-threads","2","-ss",str(clip["start"]),"-i",str(source),
         "-map","0:V:0","-an","-t",str(duration),"-vf","fps=4,scale=224:224:flags=area",
         "-pix_fmt","rgb24","-f","rawvideo","pipe:1"]
    raw=subprocess.check_output(cmd,stderr=subprocess.PIPE,timeout=150)
    if not raw:
        raise ValueError("No frames for blood detection")
    frames=np.frombuffer(raw,np.uint8).reshape(-1,224,224,3)
    hits=[]
    predict=None
    for i,frame in enumerate(frames):
        if red_area(frame)<.0008:
            continue
        if predict is None:
            telemetry.event("Loading local blood detection model",model=REPO)
            try:
                predict=classifier(pull)
            except Exception as exc:
                raise RuntimeError("Blood scan needs the local CLIP model. Enable model downloads or turn off the blood scan in Editing.") from exc
        if predict(frame):
            hits.append((i+.5)/4)
    return intervals(hits,duration)
