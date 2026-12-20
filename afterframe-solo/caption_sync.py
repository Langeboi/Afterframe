"""Measure word timing on the edited soundtrack without replacing subtitle text."""
from difflib import SequenceMatcher
import json
import os
from pathlib import Path
import re
import subprocess
from statistics import median
import sys
import time

import telemetry


def sentence_end(text):
    """Recognize dialogue punctuation even inside quotes. Keep titles with names."""
    text=text.rstrip(" \t\"”’')]}»")
    if not text.endswith((".", "!", "?", "。", "！", "？", "…")):
        return False
    last=text.split()[-1].lstrip('"“‘(').casefold()
    return last not in {"dr.","mr.","mrs.","ms.","prof.","lt.","sgt.","capt.","det.","st.","e.g.","i.e."}


def display_words(words,start=0,lead_ms=90):
    """Advance the visible words only. Preserve speech timings for audio, cuts and SRT."""
    result=[]
    for a,b,text in words:
        # ASS rounds to centiseconds. Round down within the chosen video frame so
        # libass paints it on that frame, never an extra frame later.
        frame=max(0,round((a-start-lead_ms/1000)*30))
        visible=start+(frame*100//30)/100
        result.append([visible,b,text])
    return result


def tokens(rows):
    return [re.sub(r"[\W_]", "", w[2].casefold()) for w in rows]


def align(words, heard, start, end):
    """Match runs of words in order. Never move a word onto an isolated sound-alike."""
    original, spoken=tokens(words),tokens(heard)
    anchors={}
    for i,j,n in SequenceMatcher(None,original,spoken,autojunk=False).get_matching_blocks():
        if n<2:
            continue
        for k in range(n):
            a,b,_,confidence=heard[j+k]
            old=words[i+k][0]
            if (original[i+k] and confidence>=.45 and abs(a+start-old)<=4
                    and 0<=a<b<=end-start+.05 and .025<=b-a<=1.8):
                anchors[i+k]=(start+a,min(end,start+b))
    # Recover a consistently early or late subtitle track. Isolated distant
    # matches still cannot pull dialogue onto a different line or speaker.
    shifts = [a-words[i][0] for i,(a,_) in anchors.items()]
    center = median(shifts) if shifts else 0
    consistent = sum(abs(s-center)<=.4 for s in shifts)
    extended = (abs(center)>1.1 and consistent>=max(10,.7*len(words))
                and len({original[i] for i in anchors})>=6)
    if extended:
        anchors={i:v for i,v in anchors.items() if abs(v[0]-words[i][0]-center)<=.65}
    else:
        anchors={i:v for i,v in anchors.items() if abs(v[0]-words[i][0])<=1.5}
    report=dict(status="review",matched=len(anchors),count=len(words),
                coverage=round(100*len(anchors)/max(1,len(words))))
    if len(anchors)<max(4,.6*len(words)):
        return words,dict(report,reason="Too few matching words")
    if extended:
        report["offset_ms"]=round(center*1000)
    result=[]
    prev=-1
    left=start
    for i,(a,b) in [*anchors.items(),(len(words),(end,end))]:
        gap=words[prev+1:i]
        # Whisper can attach an unmatched contraction to the end of the previous
        # token. Preserve both reliable onsets and reclaim just the needed space.
        if result and a-left<.04*len(gap):
            available=a-result[-1][0]
            if available<.025*(len(gap)+1):
                return words,dict(report,reason="Overlapping speech")
            space=min(available*len(gap)/(len(gap)+1),max(.04*len(gap),sum(v-u for u,v,_ in gap)))
            left=result[-1][1]=a-space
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
    if (peak>(4 if extended else 1.5) or any(not start<=a<b<=end for a,b,_ in result)
            or any(w[1]>v[0] for w,v in zip(result,result[1:]))):
        return words,dict(report,reason="Uncertain timing between matches")
    report.update(shift_ms=round(peak*1000),status="aligned" if peak>=.033 else "checked")
    return (result if report["status"]=="aligned" else words),report


def repair_runs(words,heard,start,end,report):
    """Recover confident dialogue islands when the whole-clip alignment is unsafe."""
    result=list(words)
    original=tokens(words)
    corrected=0
    spoken=tokens(heard)
    for k,(a,b,_,p) in enumerate(heard):
        if not spoken[k] or p<.55 or not .03<=b-a<=1.8:
            spoken[k]=None  # A weak match should not discard good matches on either side.
    for i,j,n in SequenceMatcher(None,original,spoken,autojunk=False).get_matching_blocks():
        if n<4 or len(set(original[i:i+n]))<3:
            continue
        chunk=heard[j:j+n]
        candidate=[[round(start+a,4),round(start+b,4),words[i+k][2]]
                   for k,(a,b,_,_) in enumerate(chunk)]
        shifts=[w[0]-words[i+k][0] for k,w in enumerate(candidate)]
        if (max(map(abs,shifts))>.85 or max(shifts)-min(shifts)>.55
                or any(x[1]>y[0] for x,y in zip(candidate,candidate[1:]))):
            continue
        # Do not move unrelated words or push a caption across a neighbor.
        if (candidate[0][0]<(result[i-1][1] if i else start)
                or candidate[-1][1]>(words[i+n][0] if i+n<len(words) else end)):
            continue
        if max(map(abs,shifts))>=.033:
            result[i:i+n]=candidate
            corrected+=n
    if not corrected:
        return words,report
    peak=max(abs(a[0]-b[0]) for a,b in zip(result,words))
    return result,dict(report,status="aligned",partial=corrected,shift_ms=round(peak*1000),
                       reason="Partial timing correction. Review the remaining dialogue.")


def samples(path):
    import numpy as np
    raw=subprocess.check_output(["ffmpeg","-v","error","-nostdin","-i",str(path),"-map","0:a:0",
        "-t","121","-ar","16000","-ac","1","-f","f32le","pipe:1"],stderr=subprocess.PIPE,timeout=20)
    return np.frombuffer(raw,dtype="<f4")


def refine(engine,audio,language,words):
    """Time the known text in overlapping local windows after independent transcription."""
    from faster_whisper.audio import pad_or_trim
    from faster_whisper.tokenizer import Tokenizer
    tokenizer=Tokenizer(engine.hf_tokenizer,engine.model.is_multilingual,task="transcribe",language=language)
    result=[w.copy() for w in words]
    checked=0
    for offset in range(0,len(audio),16*16000):
        base=offset/16000
        indices=[i for i,(a,b,_) in enumerate(words) if base-2<=a<base+18]
        if len(indices)<3:
            continue
        lo=max(0,int((words[indices[0]][0]-.20)*16000))
        hi=min(len(audio),int((words[indices[-1]][1]+.20)*16000))
        if hi<=lo or hi-lo>28*16000:
            continue
        token_ids=[tokenizer.encode(" "+words[i][2]) for i in indices]
        flat=[t for group in token_ids for t in group]
        if not flat or len(flat)>420:
            continue
        features=engine.feature_extractor(audio[lo:hi])
        encoded=engine.encode(pad_or_trim(features))
        rows=engine.find_alignment(tokenizer,[flat],encoded,(hi-lo)//160)[0]
        # Map token spans back onto the original spelling, including punctuation.
        boundaries={}
        pos=0
        for row in rows:
            boundaries[pos]=(lo/16000+float(row["start"]),float(row["probability"]))
            pos+=len(row["tokens"])
        pos=0
        for i,group in zip(indices,token_ids):
            match=boundaries.get(pos)
            pos+=len(group)
            a,b,_=words[i]
            if not match or not base<=a<base+16 or i==indices[0]:
                continue
            onset,confidence=match
            # Forced alignment cannot supply missing words or override uncertain dialogue.
            if confidence<.45 or abs(onset-a)>.20:
                continue
            refined=round((a+onset)/2,4)
            if result[i-1][0]+.04<=refined<=b-.04:
                result[i-1][1]=min(result[i-1][1],refined)
                result[i][0]=refined
                checked+=1
    return result,checked


def recognize(path,model,pull,pulse,words,start,end):
    import numpy as np
    audio=samples(path)
    if not len(audio) or np.max(np.abs(audio))<.003:
        return align(words,[],start,end)
    import resources
    engine=resources.speech_engine(model,min(6,os.cpu_count() or 2),local_files_only=not pull)
    segments,info=engine.transcribe(audio,language="en",
                                 word_timestamps=True,beam_size=5,condition_on_previous_text=False)
    heard=[[float(w.start),float(w.end),w.word,float(w.probability)]
            for s in segments for w in s.words if w.end>w.start]
    aligned,report=align(words,heard,start,end)
    if not pulse:
        import screening
        report["heard_profanity"]=[[a,b] for a,b,text,p in heard if p>=.45 and screening.SWEAR.search(text)]
        if report["status"]=="review":
            return repair_runs(words,heard,start,end,report)
    if report["status"] in ("aligned","checked"):
        local=[[a-start,b-start,text] for a,b,text in aligned]
        try:
            refined,count=refine(engine,audio,info.language,local)
            report["refined"]=count
            if count:
                candidate=[[max(start,a+start),min(end,b+start),text] for a,b,text in refined]
                peak=max(abs(a[0]-b[0]) for a,b in zip(candidate,words))
                if (.033<=peak<=(4 if "offset_ms" in report else 1.5) and all(a<b for a,b,_ in candidate)
                        and all(x[1]<=y[0] for x,y in zip(candidate,candidate[1:]))):
                    aligned=candidate
                    report.update(status="aligned",shift_ms=round(peak*1000))
        except (ValueError,RuntimeError,IndexError,TypeError,AttributeError) as exc:
            report["refinement_error"]=type(exc).__name__
    return aligned,report


def recognize_in_child(path,model,pull,pulse,words,start,end):
    import resources
    cmd=[sys.executable,str(Path(__file__).resolve()),str(path),model,str(int(pull)),str(int(pulse))]
    payload=json.dumps([words,start,end]).encode()
    try:
        proc=subprocess.run(cmd,input=payload,capture_output=True,check=True,timeout=180+int(end-start))
    except subprocess.CalledProcessError:
        # A GPU that runs out of memory mid-check gets one CPU retry before the check gives up.
        if resources.speech_device()!="cuda":
            raise
        proc=subprocess.run(cmd,input=payload,capture_output=True,check=True,timeout=180+int(end-start),
                            env=dict(os.environ,AF_SPEECH_DEVICE="cpu"))
    return json.loads(proc.stdout)


def review(path,words,start,end,pulse=False,pull=True):
    model=os.getenv("PULSE_WHISPER_MODEL","base.en") if pulse else os.getenv("AF_CAPTION_MODEL","base")
    before=time.monotonic()
    try:
        # Keep the model's RAM lifetime and download/recognition time bounded per Short.
        words,report=recognize_in_child(path,model,pull,pulse,words,start,end)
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
        for part in np.array_split(np.arange(size),max(3,size//500)):
            x,y=a[part],b[part]
            if np.std(x)>.3 and (np.std(y)<.01 or np.corrcoef(x,y)[0,1]<.85):
                raise ValueError
        report["audio_verified"]=True
    except (OSError,ValueError,subprocess.SubprocessError):
        report.update(status="review",audio_verified=False,reason="Check the final audio for drift")


if __name__=="__main__":
    print(json.dumps(recognize(sys.argv[1],sys.argv[2],sys.argv[3]=="1",sys.argv[4]=="1",*json.load(sys.stdin))))
