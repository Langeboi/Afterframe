"""Local profanity filters for newly rendered TV and movie Shorts."""
import re
import subprocess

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
