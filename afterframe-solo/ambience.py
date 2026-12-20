"""Small deterministic instrumental beds, generated locally before the final mix."""
import hashlib
import math
import wave

RATE=24000
# Bed level before ducking, about 10 dB below dialogue normalised to -16 LUFS.
LEVEL_DB=-27
PEAK=.16


def mood(clip):
    setting=clip.get("soundtrack","auto")
    if setting!="auto":
        return setting
    tone=(clip.get("edit") or {}).get("tone")
    tense=tone=="urgent" or (tone!="quiet" and clip.get("genre") in ("Action","Thriller","Mystery"))
    return "tension" if tense else "ambient"


def compose(path,clip,length,style):
    import numpy as np
    # Stable across the caption correction pass, including after subtitle retiming.
    key=f'{clip["title"]}/{clip["start"]}/{style}'.encode()
    seed=hashlib.sha256(key).digest()
    tense=style=="tension"
    beat=60/((92 if tense else 69)+seed[0]%9)
    root=43+seed[1]%6
    chords=(((0,7,12,15),(0,8,12,15),(-2,5,10,14),(0,7,12,13)) if tense else
            ((0,7,12,16),(-3,4,12,16),(-7,0,9,14),(-5,2,11,14)))
    track=np.zeros(round(length*RATE),np.float32)

    def note(at,steps,span,gain,attack,decay=0):
        pos=round(at*RATE)
        n=min(len(track)-pos,round(span*RATE))
        if n<=0:
            return
        t=np.arange(n,dtype=np.float32)/RATE
        freq=440*2**((root+steps-69)/12)
        phase=2*math.pi*freq*t
        tone=np.sin(phase)+.28*np.sin(phase*2.002)+.09*np.sin(phase*3)
        envelope=np.minimum(1,t/attack)*np.minimum(1,(span-t)/min(.8,span/2))
        if decay:
            envelope*=np.exp(-decay*t)
        track[pos:pos+n]+=gain*envelope*tone

    for bar in range(math.ceil(length/(beat*4))):
        chord=chords[(bar+seed[2])%4]
        at=bar*4*beat
        for n,pitch in enumerate(chord):
            note(at+.05*n,pitch,beat*5,.4/(1+n*.35),.7)
        # Sparse, felt-like high notes, or a muted low pulse with a lighter offbeat.
        if tense:
            for n in range(4):
                note(at+beat*n,chord[0],beat,.95,.025,5)
                if n%2==1:
                    note(at+beat*(n+.5),chord[1],beat*.45,.45,.018,8)
        else:
            for n in (0,1.5,3):
                pitch=chord[(bar+int(n)+seed[3])%4]+12
                note(at+n*beat,pitch,beat*2.8,.44,.038,1.8)
    # Ease back at the last line to give the payoff room.
    payoff=(clip.get("edit") or {}).get("payoff",length)
    t=np.arange(len(track),dtype=np.float32)/RATE
    track*=1-.42*np.exp(-((t-payoff)/1.2)**2)
    track*=np.minimum(1,t/.85)
    rms=float(np.sqrt(np.mean(track**2)))
    track*=min(PEAK/max(1e-6,float(np.max(abs(track)))),10**(LEVEL_DB/20)/max(1e-6,rms))
    with wave.open(str(path),"wb") as file:
        file.setparams((1,2,RATE,0,"NONE","not compressed"))
        file.writeframes((track*32767).astype("<i2").tobytes())
