"""Render the selected dialogue scene with Close, Focus or Poster."""
import math
import re
import telemetry
import close
import focus
import accents
import screening
import twitch_edit
import ambience
import json
from resources import PROFILE,encoder_args
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap

from common import clean, OutputCheckError

FF = ["ffmpeg", "-nostdin", "-v", "error", "-y"]


def probe(path):
    out = subprocess.check_output(["ffprobe", "-v", "error", "-show_format", "-show_streams",
                                   "-of", "json", str(path)], stderr=subprocess.PIPE)
    return json.loads(out)


def stamp(seconds):
    n = round(max(seconds, 0)*100)
    return f"{n//360000}:{n//6000%60:02}:{n//100%60:02}.{n%100:02}"


HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Head,DejaVu Sans,78,&H00F3F7FA,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,-2,0,1,0,0,7,0,0,0,1
Style: Tag,DejaVu Sans Mono,32,&H0091F7C2,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,2,0,1,0,0,7,0,0,0,1
Style: Voice,DejaVu Sans,61,&H00F3F7FA,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,8,0,0,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def headline(text):
    """Balance short hooks across the fixed-width text area."""
    text=clean(text,64)
    if len(text)<=16:
        return [text]
    options=[]
    for width in range(10,26):
        parts=textwrap.wrap(text,width,break_long_words=False)
        if not 2<=len(parts)<=3 or max(map(len,parts))>25:
            continue
        spread=max(map(len,parts))-min(map(len,parts))
        orphan=sum(part.lower().split()[-1] in {"a","an","the","of","to","in"} for part in parts[:-1])
        options.append((spread+orphan*6+5*len(parts)+max(map(len,parts)),parts))
    return min(options)[1] if options else textwrap.wrap(text,22,max_lines=3,placeholder="…")


def overlay(clip, series, index):
    length = clip["end"]-clip["start"]
    events = [HEADER]

    def line(style, effect, text, a=0, b=length):
        if b>a:
            events.append(f"Dialogue: 0,{stamp(a)},{stamp(b)},{style},,0,0,0,,{{{effect}}}{text}\n")

    brand=clean(clip.get("brand","AF / AFTERFRAME"),24)
    if brand=="AF / AFTERFRAME":
        brand="AFTERFRAME"
    line("Tag",r"\pos(151,240)\fs33\fsp3",brand.upper())
    line("Tag",r"\an9\pos(934,243)\fs28\c&HCEB4A3&",f"CUT   {index:02}")
    line("Tag",r"\an7\pos(80,242)\c&H91F7C2&\p1",
         "m 0 25 l 14 0 25 0 11 25 m 17 25 l 31 0 42 0 28 25 m 34 25 l 40 14 47 25")
    marks=accents.highlights(clip)
    lines=headline(focus.on_screen(clip))
    width=max(sum(.94 if c.isupper() else .65 for c in part) for part in lines)
    size=min(103,int(880/max(1,width)))
    for n,part in enumerate(lines):
        y=475+int((n-(len(lines)-1)/2)*size*1.07)-size//2
        text=accents.headline(part,clip["words"],marks)
        line("Head",rf"\move(76,{y+8},76,{y},0,140)\fs{size}\c&HFFFFFF&",text)
    kind="FILM" if clip.get("kind")=="movie" else "TV"
    source=clean(series,38).upper()
    line("Tag",r"\pos(82,1540)\fs29\c&H6196FF&",kind)
    line("Tag",r"\pos(192,1540)\fs29\fsp1\c&HDAC5B3&",source)
    for i,j,a,b in focus.caption_windows(clip,max_chars=20):
        phrase=[clean(w[2],25) for w in clip["words"][i:j]]
        face,slant,_=focus.caption_face(clip,i,j)
        area=740 if face=="DejaVu Serif" else 820
        size=min(64,int(area/max(1,sum(.93 if c.isupper() else .63 for c in " ".join(phrase)))))
        position=accents.motion(505,1382,0,any(k in marks for k in range(i,j)))
        line("Voice",rf"\an5{position}\fn{face}\i{int(slant)}\bord5\3c&H000000&\fs{size}",
             accents.painted(phrase,i,marks),a,b)
    return "".join(events)


MAX_CUTS=30


def tighten(source,clip,minimum):
    """Trim measured quiet stretches between lines. All offsets are on the 30 fps output grid."""
    start=clip["start"]
    budget=int((clip["end"]-start-minimum)*30)
    words=clip["words"]
    edit=clip.get("edit")
    if not edit or budget<5:
        return
    # Keep a short breath after each line and before the next one. Mid-sentence pauses
    # also go when they are long and truly quiet.
    gaps=[(w[1]-start+.14,v[0]-start-.10) for w,v in zip(words,words[1:])
          if (v[0]-w[1]>=.42 if w[2].endswith((".","!","?",",",":","…")) else v[0]-w[1]>=.75)
          and v[0]-start<edit["payoff"]-.1]
    if not gaps:
        return
    try:
        log=subprocess.run(FF+["-v","info","-ss",str(start),"-i",str(source),"-t",str(clip["end"]-start),
            "-map",f"0:a:{clip.get('audio',0)}","-af","silencedetect=n=-33dB:d=0.22","-f","null","-"],
            check=True,stderr=subprocess.PIPE,timeout=20).stderr.decode(errors="replace")
    except (OSError,subprocess.SubprocessError):
        telemetry.event("Silence check unavailable, keeping pauses",level="warn")
        return
    quiet=re.findall(r"silence_start: ([\d.]+).*?silence_end: ([\d.]+)",log,re.S)
    cuts=[]
    for a,b in gaps:
        for x,y in quiet:
            lo=math.ceil(max(a,float(x)+.06)*30)
            hi=min(math.floor(min(b,float(y)-.06)*30),lo+budget)
            if hi-lo>=5 and len(cuts)<MAX_CUTS:
                cuts.append((lo,hi))
                budget-=hi-lo
                break
    if not cuts:
        return
    def shift(t):
        return t-sum(b-a for a,b in cuts if t>=b/30)/30
    clip["cuts"]=cuts
    clip["words"]=[[start+shift(a-start),start+shift(b-start),w] for a,b,w in words]
    clip["end"]=start+shift(clip["end"]-start)
    clip["edit"]=dict(edit,cuts=len(cuts),trim_s=round(sum(b-a for a,b in cuts)/30,2),
                      turn=round(shift(edit["turn"]),3),payoff=round(shift(edit["payoff"]),3))
    if edit.get("acts"):
        clip["edit"]["acts"]=[[label,round(shift(at),3)] for label,at in edit["acts"]]
    telemetry.event("Tightened quiet pauses",cuts=len(cuts),trim_s=clip["edit"]["trim_s"])


def encode_progress(cmd,tmp,length,correcting):
    first,last,phase=(74,97,"Correcting captions") if correcting else (5,60,"Encoding")
    with tempfile.TemporaryFile() as errors, subprocess.Popen(cmd,cwd=tmp,stdout=subprocess.PIPE,stderr=errors) as proc:
        for line in proc.stdout:
            if line.startswith(b"out_time_us="):
                value=line.strip().split(b"=")[1]
                if value.isdigit():
                    telemetry.clip_progress(first+(last-first)*min(1,int(value)/1e6/length),phase)
        if proc.wait():
            errors.seek(0)
            raise subprocess.CalledProcessError(proc.returncode,cmd,stderr=errors.read()[-2000:])


def ending(clip):
    # Keep the original dialogue timeline for Whisper. A retimed second pass must use
    # precisely the same audio, score, fade and source out-point as the first pass.
    length=clip["end"]-clip["start"]
    if "_output_length" not in clip:
        fade=clip.get("fade","1.25")
        fade=0 if fade=="off" else min(float(fade),length)
        tail=max(0,clip["end"]-clip["words"][-1][1]) if clip["words"] else length
        clip["_output_length"]=min(180,max(length,length-tail+fade))
        clip["_fade"]=fade
        clip["_dry_fade"]=min(length,max(.04,min(tail,fade)))
    return clip["_output_length"],clip["_fade"],clip["_dry_fade"]


def mix(clip,tmp,audio,length,duration,fade,dry_fade):
    # Cut the source audio before mixing so no dialogue from the next scene leaks in.
    graph=(f"[0:a:{clip.get('audio',0)}]{audio}atrim=duration={length},aformat=channel_layouts=stereo,"
           "loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000,afade=t=in:d=0.018,"
           f"afade=t=out:st={length-dry_fade}:d={dry_fade},apad,atrim=duration={duration}")
    style=ambience.mood(clip)
    if style=="off":
        return [],graph+"[audio]"
    ambience.compose(Path(tmp)/"score.wav",clip,duration,style)
    graph+=",asplit=2[original][side];[1:a]aresample=48000,aformat=channel_layouts=stereo,"
    fade=fade or .08
    graph+=(f"afade=t=out:st={duration-fade}:d={fade}[music];"
            "[music][side]sidechaincompress=threshold=0.05:ratio=2.5:attack=15:release=350[bed];"
            "[original][bed]amix=inputs=2:duration=first:normalize=0[audio]")
    return ["-i","score.wav"],graph


def render(source, dest, clip, series, index):
    length = clip["end"]-clip["start"]
    duration,fade,dry_fade=ending(clip)
    if clip.get("edit"):
        clip["edit"].update(fade=fade,soundtrack=ambience.mood(clip))
    telemetry.event("Finishing Short",clip=index,fade=fade,soundtrack=ambience.mood(clip),
                    hold_s=round(duration-length,3),duration_s=round(duration,3))
    hw,encode=encoder_args(PROFILE.get("encoder","x264"),PROFILE.get("gpu_index",0))
    threads=str(PROFILE.get("threads",2))
    device=bool(hw)
    with tempfile.TemporaryDirectory() as tmp:
        display=dict(clip,words=screening.masked_words(clip["words"])) if clip.get("profanity") else clip
        style = clip.get("style", os.getenv("EDIT_STYLE", "close"))
        output="format=nv12,hwupload" if device else "format=yuv420p"
        if fade:
            output=f"fade=out:st={duration-fade}:d={fade},"+output
        if style in ("close", "focus"):
            ratio = focus.aspect(probe(source))
            cam=None
            if clip.get("kind")=="twitch":
                if "_facecam" not in clip:
                    span=clip.get("_source",clip)
                    clip["_facecam"]=twitch_edit.facecam(source,span["end"]-span["start"],ratio)
                    if clip.get("edit"):
                        clip["edit"]["facecam"]=bool(clip["_facecam"])
                cam=clip["_facecam"]
            if cam:
                clip["_framing"]=([],[])
                display=dict(display,caption_y=twitch_edit.SEAM)
            if "_framing" not in clip:
                original=clip.get("_source",clip)
                if style == "close":
                    crops,medium=close.plan(source,original,ratio)
                else:
                    crops,medium=focus.plan(source,original,ratio),[]
                crops,medium,changes=focus.rhythm(original,ratio,crops,medium,clip.get("cuts",()))
                if clip.get("edit"):
                    clip["edit"]["reframes"]=changes
                    telemetry.event("Dialogue framing planned",reframes=changes)
                clip["_framing"]=(crops,medium)
            crops,medium=clip["_framing"]
            script = focus.overlay(display, HEADER, stamp, headline, crops, ratio, lower=style=="close")
            Path(tmp, "cue.ass").write_text(script)
            mirror=clip.get("mirror",False)
            if mirror:
                # Go back and forth every few cuts instead of mirroring the whole Short.
                span=clip.get("_source",clip)
                mirror=focus.mirror_windows(crops,medium,clip.get("cuts",()),span["end"]-span["start"]) or True
            filters = (twitch_edit.stacked(ratio,cam,twitch_edit.zooms(clip.get("_source",clip))) if cam else focus.graph(ratio,crops,medium,mirror))+output+"[v]"
        else:
            Path(tmp, "cue.ass").write_text(overlay(display, series, index))
            filters = (
                "[0:V:0]fps=30,scale=trunc(ih*dar/2)*2:ih,setsar=1,"+("hflip," if clip.get("mirror") else "")+"scale=1080:608:force_original_aspect_ratio=decrease:"
                "force_divisible_by=2,pad=1080:608:(ow-iw)/2:(oh-ih)/2:black,"
                "pad=1080:1920:0:650:0x0F151E,"
                "drawbox=x=0:y=0:w=1080:h=650:c=0x131E2B:t=fill,"
                "drawbox=x=82:y=303:w=78:h=6:c=0xFF9661:t=fill,"
                "drawbox=x=170:y=305:w=764:h=2:c=0x40606D:t=fill,"
                "drawbox=x=82:y=1510:w=850:h=2:c=0x40606D:t=fill,"
                "ass=cue.ass[base];"
                "color=c=0xC2F791:s=1080x8:r=30[bar];"
                f"[base][bar]overlay=x='-W+W*t/{duration}':y=1258:shortest=1,"
                + output + "[v]")
        audio=""
        if clip.get("cuts"):
            keep="not("+"+".join(f"between(n,{a},{b-1})" for a,b in clip["cuts"])+")"
            # select drops the declared frame rate. setpts retimes the kept frames,
            # but tpad also needs a known rate to turn the fade hold into frames.
            video=f"select='{keep}',setpts=N/(30*TB),fps=30,"
            filters=filters.replace("ass=cue.ass",video+"ass=cue.ass")
            audio=f"aresample=48000,asetnsamples=n=1600:p=0,aselect='{keep}',asetpts=N/SR/TB,"
        # Extend only the last clean picture, before burning text. Never freeze the captions.
        tail=f"trim=duration={length},"
        if duration>length:
            tail+=f"tpad=stop_mode=clone:stop_duration={duration-length+.04},"
        filters=filters.replace("ass=cue.ass",tail+"eq=contrast=1.045:saturation=1.09,ass=cue.ass")
        inputs,sound=mix(clip,tmp,audio,length,duration,fade,dry_fade)
        encode_progress(FF + hw + ["-progress","pipe:1","-nostats","-filter_complex_threads",threads,"-threads",threads,"-ss", str(clip["start"]), "-i", str(source.resolve()),
                       *inputs, "-filter_complex", filters+";"+sound, "-map", "[v]", "-map", "[audio]", "-t", str(duration),
                       *encode, "-threads",threads, "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
                       "-metadata:s:a:0","language=eng","-movflags", "+faststart", str(dest.resolve())],tmp,duration,clip.get("_correcting",False))
    verify_output(probe(dest),duration)


def verify_output(data,duration):
    def seconds(stream):
        try:
            value=float(stream.get("duration"))
        except (TypeError,ValueError):
            return None
        return value if math.isfinite(value) else None

    streams={s["codec_type"]:s for s in data.get("streams",[])}
    video=streams.get("video",{})
    audio=streams.get("audio",{})
    video_s,audio_s=seconds(video),seconds(audio)
    if ((video.get("width"),video.get("height"),video.get("codec_name"))!=(1080,1920,"h264")
            or audio.get("codec_name")!="aac"
            or any(t is None or abs(t-duration)>.3 for t in (video_s,audio_s))):
        raise OutputCheckError(duration,video,audio,video_s,audio_s)
