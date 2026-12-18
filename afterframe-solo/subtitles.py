"""Convert text subtitles into the timed transcript consumed by either ranker."""
import html
import os
import re
import stat
import subprocess
import time
from pathlib import Path

from common import clean
import telemetry as t

FORMATS={".srt":"srt",".vtt":"webvtt",".ass":"ass",".ssa":"ass"}
EMBEDDED={"subrip","srt","ass","ssa","webvtt","mov_text","text"}
LANG={"eng":"en","english":"en","dan":"da","danish":"da","deu":"de","ger":"de",
      "fra":"fr","fre":"fr","spa":"es","ita":"it","nld":"nl","swe":"sv","nor":"no",
      "jpn":"ja","kor":"ko","por":"pt","fin":"fi","pol":"pl","zho":"zh","chi":"zh","und":""}
TIME=re.compile(r"(?m)^(\d+:\d\d:\d\d[,.]\d{3})\s+-->\s+(\d+:\d\d:\d\d[,.]\d{3})[^\n]*\n")
SKIP=re.compile(r"(?i)\b(forced|signs|songs|commentary|foreign only|trivia)\b")


def language(value):
    code=value.casefold().split("-")[0]
    return LANG.get(code,code)


def english_audio(source,probe,duration,pull):
    """Return an audio-relative FFmpeg index, never a global stream index."""
    matches=[]
    unknown=[]
    for i,stream in enumerate(s for s in probe["streams"] if s.get("codec_type")=="audio"):
        tags={k.lower():v for k,v in stream.get("tags",{}).items()}
        title=tags.get("title","")
        flags=stream.get("disposition",{})
        if any(flags.get(k) for k in ("comment","visual_impaired","descriptions","karaoke")) or re.search(
                r"(?i)\b(commentary|audio description|descriptive audio|described video|isolated score|AD)\b",title):
            continue
        lang=language(tags.get("language","").strip().replace("_","-"))
        rank=(not flags.get("default"),-stream.get("channels",0),i)
        if lang=="en":
            matches.append((0,*rank))
        elif not lang and re.search(r"(?i)\b(english|eng)\b",title):
            matches.append((1,*rank))
        elif not lang:
            unknown.append(rank)
    if matches:
        return min(matches)[-1],"metadata"
    if unknown:
        import numpy as np
        from faster_whisper import WhisperModel
        engine=WhisperModel("base",device="cpu",compute_type="int8",cpu_threads=4,local_files_only=not pull)
        for _,_,i in sorted(unknown):
            samples=[]
            for fraction in (.18,.45,.72):
                raw=subprocess.check_output(["ffmpeg","-v","error","-nostdin","-ss",str(duration*fraction),
                    "-i",str(source),"-map",f"0:a:{i}","-t",str(min(16,duration*.25)),
                    "-ac","1","-ar","16000","-f","f32le","pipe:1"],stderr=subprocess.PIPE,timeout=60)
                samples.append(np.frombuffer(raw,dtype="<f4"))
            try:
                lang,confidence,_=engine.detect_language(audio=np.concatenate(samples),vad_filter=True)
            except ValueError:
                continue  # No speech in the sample.
            t.event("Checked untagged audio",track=i+1,language=lang,confidence=round(confidence,3))
            if lang=="en" and confidence>=.8:
                return i,"Whisper"
    return None,None


def timestamp(value):
    h,m,s=value.replace(",",".").split(":")
    return int(h)*3600+int(m)*60+float(s)


def words(srt,duration):
    cues=[]
    for block in re.split(r"\n[ \t]*\n",srt.replace("\r","").lstrip("\ufeff")):
        m=TIME.search(block)
        if not m:
            continue
        a,b=map(timestamp,m.groups())
        if a>=duration or b-a<.08 or b-a>35:
            continue
        text=html.unescape(block[m.end():])
        text=re.sub(r"<[^>]*>|\{[^}]*\}|\[[^\]]*\]|[♪♫]"," ",text)
        # Keep a speaker change attached to its word, without adding a timed token.
        text=re.sub(r"(?m)^[ \t]*[-–—][ \t]*(?=\S)", "—",text)
        tokens=[x for x in clean(text,600).split() if x not in ("-","–","—")]
        if not tokens or len(tokens)>max(12,(b-a)*10):
            continue
        cues.append((a,min(b,duration),tokens))
    cues.sort(key=lambda c:c[0])
    result=[]
    for i,(a,b,tokens) in enumerate(cues):
        if i+1<len(cues):
            b=min(b,cues[i+1][0])
        if b-a<.04*len(tokens):
            continue
        step=(b-a)/len(tokens)
        for j,token in enumerate(tokens):
            result.append([round(a+j*step,3),round(a+(j+1)*step,3),token])
    if len(result)<max(10,duration*.18):
        raise ValueError("Too little dialogue")
    if result[-1][1]-result[0][0]<max(30,duration*.5):
        raise ValueError("Incomplete subtitle coverage")
    return result


def candidates(source,streams,preferred):
    audio=next((x for x in streams if x.get("codec_type")=="audio"),{})
    audio_lang=language(audio.get("tags",{}).get("language",""))
    target=audio_lang if preferred=="auto" else language(preferred)
    choices=[]
    def add(lang,track,label,rank):
        if preferred!="auto" and target!=lang:
            return
        if target and lang and target!=lang:
            return
        quality=0 if lang==target else 1 if not lang or lang=="en" else 2
        choices.append(((quality,rank,label.casefold()),track,label,lang))
    for folder in (source.parent,source.parent/"Subs",source.parent/"Subtitles"):
        try:
            if folder.is_symlink() or not folder.is_dir():
                continue
            for file in folder.iterdir():
                if file.suffix.lower() not in FORMATS or not file.is_file() or file.is_symlink():
                    continue
                if not stat.S_ISREG(file.lstat().st_mode) or file.stat().st_size>8*1024*1024:
                    continue
                prefix=source.stem.casefold()
                name=file.stem.casefold()
                if name!=prefix and not name.startswith(prefix+"."):
                    continue
                suffix=name[len(prefix):].strip(".").replace("_",".")
                if SKIP.search(suffix):
                    continue
                tags=[v for v in suffix.split(".") if v and v not in {"sdh","hi","cc","default","full"}]
                if len(tags)>1 or (tags and not re.fullmatch(r"[a-z]{2,3}(-[a-z]{2})?|english|danish",tags[0])):
                    continue
                add(language(tags[0]) if tags else "",file,file.name,0)
        except OSError:
            continue
    for stream in streams:
        if stream.get("codec_type")!="subtitle" or stream.get("codec_name") not in EMBEDDED:
            continue
        dispo=stream.get("disposition",{})
        tags=stream.get("tags",{})
        if dispo.get("forced") or dispo.get("comment") or SKIP.search(tags.get("title","")):
            continue
        add(language(tags.get("language","")),stream["index"],str(stream["index"]),1 if dispo.get("default") else 2)
    return sorted(choices,key=lambda c:c[0])


def extract(source,track):
    cmd=["ffmpeg","-v","error","-nostdin","-protocol_whitelist","file,pipe"]
    if isinstance(track,Path):
        cmd+=["-f",FORMATS[track.suffix.lower()],"-i",str(track),"-map","0:s:0"]
    else:
        cmd+=["-i",str(source),"-map",f"0:{track}"]
    result=subprocess.run(cmd+["-c:s","srt","-f","srt","pipe:1"],stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE,timeout=180,check=True)
    return result.stdout.decode("utf-8-sig")


def reuse(source,probe,duration,key,english=False):
    preferred=os.getenv("SUBTITLE_LANGUAGE","auto").lower().strip() or "auto"
    if preferred=="off":
        return None,"Whisper"
    if english:
        preferred="en"
    started=time.monotonic()
    for _,track,_,lang in candidates(source,probe.get("streams",[]),preferred)[:6]:
        kind="Sidecar" if isinstance(track,Path) else "Embedded"
        try:
            transcript=words(extract(source,track),duration)
        except (ValueError,OSError,subprocess.SubprocessError) as exc:
            t.event("Subtitle track rejected",key,"warn",track=kind,language=lang,error=type(exc).__name__)
            continue
        t.event("Subtitles reused",key,track=kind,language=lang,words=len(transcript),
                elapsed_s=round(time.monotonic()-started,2))
        return transcript,kind+(" · "+lang if lang else "")
    t.event("No usable text subtitles. Using Whisper",key)
    return None,"Whisper"
