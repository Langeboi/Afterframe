"""Render the selected dialogue scene with Close, Focus or Poster."""
import close
import focus
import json
from resources import PROFILE,encoder_args
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap

from common import clean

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
    lines=headline(clip["title"])
    width=max(sum(.94 if c.isupper() else .65 for c in part) for part in lines)
    size=min(103,int(880/max(1,width)))
    for n,part in enumerate(lines):
        y=475+int((n-(len(lines)-1)/2)*size*1.07)-size//2
        accent=r"\c&H91F7C2&" if len(lines)>1 and n==len(lines)-1 else ""
        line("Head",rf"\move(76,{y+8},76,{y},0,140)\fs{size}{accent}",part)
    kind="FILM" if clip.get("kind")=="movie" else "TV"
    source=clean(series,38).upper()
    line("Tag",r"\pos(82,1540)\fs29\c&H6196FF&",kind)
    line("Tag",r"\pos(192,1540)\fs29\fsp1\c&HDAC5B3&",source)
    words=clip["words"] if clip.get("captions",True) else []
    i=0
    while i<len(words):
        j=i+1
        while (j<min(i+4,len(words)) and words[j][0]-words[j-1][1]<.42
               and words[j][1]-words[i][0]<=1.75
               and not words[j-1][2].endswith((".","!","?",",",":","…"))
               and len(" ".join(w[2] for w in words[i:j+1]))<=19):
            j+=1
        if j<len(words) and j-i>=3 and words[j-1][2].casefold() in {"the","a","an","my","your","to"}:
            j-=1
        phrase=[clean(w[2],25) for w in words[i:j]]
        size=min(74,int(820/max(1,sum(.93 if c.isupper() else .63 for c in " ".join(phrase)))))
        for k in range(i,j):
            parts=phrase.copy()
            parts[k-i]=r"{\c&H6196FF&}"+parts[k-i]+r"{\c&HF3F7FA&}"
            a=words[k][0]-clip["start"]
            b=min(words[k][1]+.42,words[k+1][0] if k+1<len(words) else clip["end"])
            line("Voice",rf"\an5\pos(505,1382)\fs{size}"," ".join(parts),a,b-clip["start"])
        i=j
    return "".join(events)


def render(source, dest, clip, series, index):
    length = clip["end"]-clip["start"]
    hw,encode=encoder_args(PROFILE.get("encoder","x264"),PROFILE.get("gpu_index",0))
    threads=str(PROFILE.get("threads",2))
    device=bool(hw)
    with tempfile.TemporaryDirectory() as tmp:
        style = clip.get("style", os.getenv("EDIT_STYLE", "close"))
        if style in ("close", "focus"):
            ratio = focus.aspect(probe(source))
            if style == "close":
                crops, medium = close.plan(source, clip, ratio)
            else:
                crops, medium = focus.plan(source, clip, ratio), []
            script = focus.overlay(clip, HEADER, stamp, headline, crops, ratio, lower=style=="close")
            Path(tmp, "cue.ass").write_text(script)
            filters = focus.graph(ratio,crops,medium)+("format=nv12,hwupload" if device else "format=yuv420p")+"[v]"
        else:
            Path(tmp, "cue.ass").write_text(overlay(clip, series, index))
            filters = (
                "[0:V:0]fps=30,scale=trunc(ih*dar/2)*2:ih,setsar=1,scale=1080:608:force_original_aspect_ratio=decrease:"
                "force_divisible_by=2,pad=1080:608:(ow-iw)/2:(oh-ih)/2:black,"
                "pad=1080:1920:0:650:0x0F151E,"
                "drawbox=x=0:y=0:w=1080:h=650:c=0x131E2B:t=fill,"
                "drawbox=x=82:y=303:w=78:h=6:c=0xFF9661:t=fill,"
                "drawbox=x=170:y=305:w=764:h=2:c=0x40606D:t=fill,"
                "drawbox=x=82:y=1510:w=850:h=2:c=0x40606D:t=fill,"
                "ass=cue.ass[base];"
                "color=c=0xC2F791:s=1080x8:r=30[bar];"
                f"[base][bar]overlay=x='-W+W*t/{length}':y=1258:shortest=1,"
                + ("format=nv12,hwupload" if device else "format=yuv420p") + "[v]")
        subprocess.run(FF + hw + ["-filter_complex_threads",threads,"-threads",threads,"-ss", str(clip["start"]), "-i", str(source.resolve()),
                       "-filter_complex", filters, "-map", "[v]", "-map", "0:a:0",
                       "-af", f"loudnorm=I=-16:TP=-1.5:LRA=11,afade=t=in:d=0.018,afade=t=out:st={length-.08}:d=0.08", "-t", str(length),
                       *encode, "-threads",threads, "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
                       "-movflags", "+faststart", str(dest.resolve())], cwd=tmp, check=True, stderr=subprocess.PIPE)
    data = probe(dest)
    streams = {s["codec_type"]: s for s in data["streams"]}
    v = streams["video"]
    if ((v["width"], v["height"], v["codec_name"]) != (1080, 1920, "h264")
            or streams["audio"]["codec_name"] != "aac"
            or any(abs(float(streams[k]["duration"])-length) > .3 for k in ("video", "audio"))):
        raise ValueError("Output failed format or duration check")
