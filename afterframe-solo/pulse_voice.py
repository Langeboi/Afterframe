"""Select a consistent Kokoro reading using an independent local transcription."""
from collections import Counter
from difflib import SequenceMatcher
from itertools import product
import os
import re

import telemetry as log

SPEEDS = (1.0, .94, 1.04, .97, 1.08)


def reviewer(threads):
    from faster_whisper import WhisperModel
    return WhisperModel(os.getenv("PULSE_WHISPER_MODEL","base.en"), device="cpu",
                        compute_type="int8", cpu_threads=threads,
                        local_files_only=os.getenv("AUTO_PULL","1")!="1")


def tokens(text):
    text=re.sub(r"\b(?:[a-z][ .]){1,}[a-z]\b",lambda m:re.sub("[ .]","",m[0]),text.lower())
    return re.findall(r"[a-z0-9]+",text.replace("’","").replace("'",""))


def similarity(line,heard):
    return SequenceMatcher(None,tokens(line),tokens(heard),autojunk=False).ratio()


INITIALISMS={"ai","openai","chatgpt","amd","api","cpu","gpu","ssd","llm","gpt","rtx","usb","vram"}


def terms(text):
    # Match the longest names first so OpenAI does not also count as AI.
    result=Counter()
    text=text.lower()
    for name in sorted(INITIALISMS,key=len,reverse=True):
        pattern=r"(?<!\w)"+r"[. ]*".join(name)+r"(?:['’]?s)?(?!\w)"
        text,count=re.subn(pattern," ",text)
        if count:
            result[name]=count
    return result


def assess(sound,rate,line,reader):
    import numpy as np
    # Whisper consumes mono float samples at 16 kHz. Keep the original audio for mixing.
    samples=np.interp(np.arange(0,len(sound),rate/16000),np.arange(len(sound)),sound).astype("float32")
    segments,_=reader.transcribe(samples,language="en",beam_size=3,temperature=0,
                                 condition_on_previous_text=False)
    heard=" ".join(s.text for s in segments)
    match=similarity(line,heard)
    missing=sorted(terms(line)-terms(heard))
    # Inspect pauses at 20 ms resolution, excluding silence at the edges.
    frames=samples[:len(samples)//320*320].reshape(-1,320)
    rms=np.sqrt(np.mean(frames**2,axis=1))
    voiced=np.flatnonzero(rms>max(.004,float(rms.max())*.04))
    if len(voiced)<20 or match<.5:
        return None
    gap=float(np.diff(voiced).max()-1)*.02
    duration=len(sound)/rate
    wpm=len(line.split())*60/duration
    score=match*5-abs(wpm-158)/100-max(0,gap-.48)*2
    return dict(score=round(score,4),match=round(match,3),missing=missing,wpm=round(wpm),
                pause=round(gap,2),duration=duration)


def select(rows,allow_adjust=False):
    # Six scenes, five choices each. Joint selection avoids an out-of-range final cut.
    def score(picks):
        return sum(p["score"] for p in picks)-sum(
            abs(a["speed"]-b["speed"])*.5 for a,b in zip(picks,picks[1:]))
    def valid(picks):
        seconds=.14+.26*(len(picks)-1)+.6+sum(p["duration"] for p in picks)
        return 30<=seconds<=59.9
    best=max((p for p in product(*rows) if valid(p)),key=score,default=None)
    if not best and allow_adjust:
        # Only rescue readings that can fit within the allowed tempo range.
        padding=.74+.26*(len(rows)-1)
        def fits(picks):
            seconds=sum(p["duration"] for p in picks)
            return .90*(30.35-padding)<=seconds<=1.20*(59.55-padding)
        best=max((p for p in product(*rows) if fits(p)),key=score,default=None)
        if best:
            log.event("Adjusting Pulse reading to fit duration")
    if not best:
        raise ValueError("No complete Pulse reading passed speech and duration checks")
    return best


def direct(beats,create,spoken,rate,threads,adjust=None):
    log.stage("Loading Pulse speech reviewer",model="Whisper")
    reader=reviewer(threads)
    rows=[]
    for i,beat in enumerate(beats,1):
        line=spoken(beat["line"])
        choices=[]
        for n,speed in enumerate(SPEEDS,1):
            log.stage("Reviewing Pulse narration",scene=i,take=n,takes=len(SPEEDS))
            sound=create(line,speed)
            report=assess(sound,rate,line,reader)
            if report:
                choices.append(dict(report,speed=speed,take=n,audio=sound))
            else:
                log.event("Pulse take rejected",level="warn",scene=i,take=n)
        if not choices:
            raise ValueError("No intelligible Pulse take for a scene")
        # A near-perfect transcript can still miss the central technical term.
        complete=[c for c in choices if not c.get("missing")]
        rows.append(complete or choices)
    chunks=[]
    for i,(beat,pick) in enumerate(zip(beats,select(rows,allow_adjust=adjust is not None)),1):
        chunks.append(pick.pop("audio"))
        beat["reading"]=pick
        log.event("Pulse take selected",scene=i,**pick)
    if adjust is None:
        return chunks
    final=adjust(chunks)
    for i,(beat,clip) in enumerate(zip(beats,final)):
        line=spoken(beat["line"])
        if not terms(line):
            continue
        reading=beat["reading"]
        if final is not chunks:
            after=assess(clip,rate,line,reader)
            if after is None or set(after["missing"])-set(reading["missing"]):
                log.event("Preserving original pace for technical terms",level="warn",scene=i+1)
                final[i]=chunks[i]
                beat["spoken_s"]=round(len(chunks[i])/rate,3)
            else:
                reading.update(final_match=after["match"],final_missing=after["missing"])
        if reading.get("final_missing",reading["missing"]):
            log.event("Check technical pronunciation",level="warn",scene=i+1,terms=reading.get("final_missing",reading["missing"]))
    if not 30<=sum(map(len,final))/rate+.74+.26*(len(final)-1)<=59.9:
        for beat,clip in zip(beats,chunks):
            beat["spoken_s"]=round(len(clip)/rate,3)
            beat["reading"].pop("final_match",None)
            beat["reading"].pop("final_missing",None)
        return chunks
    return final
