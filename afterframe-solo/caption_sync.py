"""Measure word timing on the edited soundtrack without replacing subtitle text."""
from difflib import SequenceMatcher
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import telemetry


def align(words, heard, start, end):
    """Match runs of words in order. Never move a word onto an isolated sound-alike."""
    def tokens(rows):
        return [re.sub(r"[\W_]", "", w[2].casefold()) for w in rows]
    original, spoken=tokens(words),tokens(heard)
    anchors={}
    for i,j,n in SequenceMatcher(None,original,spoken,autojunk=False).get_matching_blocks():
        if n<2:
            continue
        for k in range(n):
            a,b,_,confidence=heard[j+k]
            old=words[i+k][0]
            if (original[i+k] and confidence>=.45 and abs(a+start-old)<=1.5
                    and 0<=a<b<=end-start+.05 and .025<=b-a<=1.8):
                anchors[i+k]=(start+a,min(end,start+b))
    report=dict(status="review",matched=len(anchors),count=len(words),
                coverage=round(100*len(anchors)/max(1,len(words))))
    if len(anchors)<max(4,.6*len(words)):
        return words,dict(report,reason="Too few matching words")
    result=[]
    prev=-1
    left=start
    for i,(a,b) in [*anchors.items(),(len(words),(end,end))]:
        gap=words[prev+1:i]
        if a-left<.02*len(gap):
            return words,dict(report,reason="Overlapping speech")
        if gap:
            # Preserve the relative rhythm of unmatched captions between known words.
            x=words[prev][1] if prev>=0 else start
            y=words[i][0] if i<len(words) else end
            def warped(t):
                return left+(a-left)*max(0,min(1,(t-x)/max(.001,y-x)))
            result.extend([warped(u),warped(v),text] for u,v,text in gap)
        if i<len(words):
            result.append([a,b,words[i][2]])
        prev,left=i,b
    result=[[max(start,round(a,4)),min(end,round(b,4)),text] for a,b,text in result]
    peak=max(abs(new[0]-old[0]) for old,new in zip(words,result))
    if (peak>1.5 or any(not start<=a<b<=end for a,b,_ in result)
            or any(w[1]>v[0] for w,v in zip(result,result[1:]))):
        return words,dict(report,reason="Uncertain timing between matches")
    report.update(shift_ms=round(peak*1000),status="aligned" if peak>=.065 else "checked")
    return (result if report["status"]=="aligned" else words),report


def samples(path):
    import numpy as np
    raw=subprocess.check_output(["ffmpeg","-v","error","-nostdin","-i",str(path),"-map","0:a:0",
        "-t","61","-ar","16000","-ac","1","-f","f32le","pipe:1"],stderr=subprocess.PIPE,timeout=12)
    return np.frombuffer(raw,dtype="<f4")


def recognize(path,model,pull,english):
    import numpy as np
    audio=samples(path)
    if not len(audio) or np.max(np.abs(audio))<.003:
        return []
    from faster_whisper import WhisperModel
    engine=WhisperModel(model,device="cpu",compute_type="int8",cpu_threads=min(6,os.cpu_count() or 2),
                        local_files_only=not pull)
    segments,_=engine.transcribe(audio,language="en" if english else None,
                                 word_timestamps=True,beam_size=3,condition_on_previous_text=False)
    return [[float(w.start),float(w.end),w.word,float(w.probability)]
            for s in segments for w in s.words if w.end>w.start]


def review(path,words,start,end,pulse=False,pull=True):
    model=os.getenv("PULSE_WHISPER_MODEL","base.en") if pulse else os.getenv("AF_CAPTION_MODEL","base")
    before=time.monotonic()
    try:
        # Keep the model's RAM lifetime and download/recognition time bounded per Short.
        proc=subprocess.run([sys.executable,str(Path(__file__).resolve()),str(path),model,
                             str(int(pull)),str(int(pulse))],capture_output=True,check=True,timeout=105)
        words,report=align(words,json.loads(proc.stdout),start,end)
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        report=dict(status="unavailable",reason="Speech check timed out" if isinstance(exc,subprocess.TimeoutExpired)
                    else "Check the local Whisper model and audio stream")
        telemetry.event("Caption review unavailable",level="warn",error=type(exc).__name__,model=Path(model).name)
    report["elapsed_s"]=round(time.monotonic()-before,2)
    return words,report


def verify(reference,output,report):
    """Check energy envelopes across the final AAC track, allowing gain changes."""
    import numpy as np
    def envelope(audio):
        blocks=audio[:len(audio)//160*160].reshape(-1,160)
        return np.log(np.mean(blocks**2,axis=1)+1e-7)
    try:
        a,b=envelope(reference),envelope(samples(output))
        size=min(len(a),len(b))
        if abs(len(a)-len(b))>8 or size<100:
            raise ValueError
        for part in np.array_split(np.arange(size),3):
            x,y=a[part],b[part]
            if np.std(x)>.3 and (np.std(y)<.01 or np.corrcoef(x,y)[0,1]<.85):
                raise ValueError
        report["audio_verified"]=True
    except (OSError,ValueError,subprocess.SubprocessError):
        report.update(status="review",audio_verified=False,reason="Check the final audio for drift")


if __name__=="__main__":
    print(json.dumps(recognize(sys.argv[1],sys.argv[2],sys.argv[3]=="1",sys.argv[4]=="1")))
