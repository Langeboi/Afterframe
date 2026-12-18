"""Frame individual shots locally. Only the selected scene is analysed."""
from math import ceil
from statistics import median
import subprocess
import time

from common import clean
import telemetry
import accents
from caption_sync import display_words

FPS = 10
WINDOW = 1080/1200


def aspect(probe):
    stream = next(s for s in probe["streams"] if s["codec_type"] == "video"
                  and not s.get("disposition", {}).get("attached_pic"))
    try:
        w, h = map(int, stream.get("display_aspect_ratio", "").split(":"))
        ratio = w/h if w > 0 else stream["width"]/stream["height"]
    except (ValueError, ZeroDivisionError):
        ratio = stream["width"]/stream["height"]
    for side in stream.get("side_data_list", []):
        if int(side.get("rotation", 0)) % 180:
            return 1/ratio
    return ratio


def center(observations, width):
    """Keep the crop still. Decline a tight crop if any substantial face won't fit."""
    frames = [group for group in observations if group]
    if len(frames) < max(2, ceil(len(observations)*.45)):
        return None
    faces = [box for group in frames for box in group]
    left = min(x - w*.72 for x,w in faces)
    right = max(x + w*.72 for x,w in faces)
    if right-left > width:
        return None
    target = median(x for x,_ in faces)
    return max(width/2, min(1-width/2, max(right-width/2, min(left+width/2, target))))


def shots(source, clip, ratio):
    import cv2
    import numpy as np
    cv2.setNumThreads(2)
    detector = cv2.CascadeClassifier(cv2.data.haarcascades+"haarcascade_frontalface_default.xml")
    if detector.empty():
        raise RuntimeError("Missing local face detector")
    width, height = 384, max(64, round(192/ratio)*2)
    length = clip["end"]-clip["start"]
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-threads", "3", "-ss", str(clip["start"]),
           "-i", str(source), "-t", str(length), "-map", "0:V:0", "-an",
           "-vf", f"fps={FPS}:round=up,scale={width}:{height}:flags=fast_bilinear,format=gray",
           "-f", "rawvideo", "pipe:1"]
    raw = subprocess.run(cmd, check=True, capture_output=True, timeout=100).stdout
    frames = np.frombuffer(raw, np.uint8).reshape((-1, height, width))
    # Cut positions on a tenth-second grid. Avoid a change of crop on every head movement.
    boundaries = [0]
    for i in range(1,len(frames)):
        diff = cv2.absdiff(frames[i-1,::4,::4], frames[i,::4,::4])
        if diff.mean() > 25 and (diff > 25).mean() > .33:
            boundaries.append(i)
    boundaries.append(len(frames))
    if len(boundaries)>48:
        return []
    crops = []
    for a,b in zip(boundaries,boundaries[1:]):
        if b-a < 6:
            continue
        tests = []
        for i in np.linspace(a+1,b-2,max(3,ceil((b-a)/6)),dtype=int):
            faces = detector.detectMultiScale(frames[i], 1.12, 5, minSize=(24,24))
            tests.append([((x+w/2)/width,w/width) for x,y,w,h in faces])
        x = center(tests, WINDOW/ratio)
        if x is not None:
            crops.append((a/FPS, length if b==len(frames) else b/FPS, x))
    return crops


def plan(source, clip, ratio):
    if ratio <= 1.03:
        return []
    start = time.monotonic()
    try:
        import cv2
        try:
            crops = shots(source,clip,ratio)
        except cv2.error as exc:
            raise RuntimeError("Framing unavailable") from exc
    except (ImportError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        telemetry.event("Using original framing", level="warn", error=type(exc).__name__)
        return []
    telemetry.event("Shot framing complete", closeups=len(crops), elapsed_s=round(time.monotonic()-start,2))
    return crops


def rhythm(clip,ratio,tight,medium):
    """Cut between a detected crop and a wider view on speech beats within long holds."""
    if not clip.get("edit") or ratio<=1.51:
        return tight,medium,0
    edit=clip["edit"]
    start=clip["start"]
    length=clip["end"]-start
    marks=[(word[0]-start,1 if prev[2].endswith((".","!","?")) or word[0]-prev[1]>.22 else 0)
           for prev,word in zip(clip["words"],clip["words"][1:]) if prev[2].endswith(BREAKS) or word[0]-prev[1]>.14]
    marks.extend((edit[k],2) for k in ("turn","payoff") if k in edit)
    # No extra cut immediately before or after a source shot change.
    spans=sorted([(a,b,x,2) for a,b,x in tight]+[(a,b,x,1) for a,b,x in medium])
    segments=[]
    cursor=0
    for a,b,x,level in spans+[(length,length,.5,0)]:
        if a-cursor>6:
            segments.append((cursor,a,.5,0))
        if a<b:
            segments.append((a,b,x,level))
        cursor=b
    result={0:[],1:[],2:[]}
    cuts=0
    fast=edit.get("tone")=="urgent" or clip.get("genre") in ("Action","Thriller")
    # Prefer changes of framing at the turn and payoff, with shorter holds for tense scenes.
    hold,target,minimum=(4.6,3.0,1.95) if fast else (5.6,3.8,2.35)
    for a,b,x,level in segments:
        other=max(0,level-1) if level else 1
        view=other if level==2 and b-a>=6 else level
        while b-a>=hold:
            options=[(abs(t-a-target)-weight,t) for t,weight in marks if a+minimum<=t<=min(a+hold,b-1.6)]
            if not options:
                options=[(abs(w[0]-start-a-target),w[0]-start) for w in clip["words"]
                         if a+minimum<=w[0]-start<=min(a+hold,b-1.6)]
            if not options:
                break
            boundary=round(min(options)[1]*30)/30
            result[view].append((a,boundary,x))
            a=boundary
            view=other if view==level else level
            cuts+=1
        result[view].append((a,b,x))
    if len(result[1])+len(result[2])>95:
        return tight,medium,0
    return result[2],result[1],cuts


def graph(ratio, crops, medium=()):
    """Make a low-resolution blurred extension behind the uncropped fallback."""
    base = "[0:V:0]fps=30,scale=trunc(ih*dar/2)*2:ih,setsar=1"
    if ratio <= .64:
        return base+",scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,ass=cue.ass,"
    layers = [(h, spans) for h, spans in ((720,medium), (1200,crops)) if spans]
    graph = base+f",split={2+len(layers)}[bg][wide]"+"".join(f"[v{h}]" for h,_ in layers)+";"
    graph += ("[bg]scale=108:192:force_original_aspect_ratio=increase,crop=108:192,"
              "gblur=sigma=8,eq=brightness=-0.12:contrast=0.56:saturation=0.72,scale=1080:1920[matte];"
              "[wide]scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2[full];"
              "[matte][full]overlay=(W-w)/2:(H-h)/2:shortest=1")
    for height, spans in layers:
        # Evaluate both filters on the same integer output frame to avoid a flash at cuts.
        intervals = [f"between(round(t*30),{round(a*30)},{round(b*30)-1})" for a,b,_ in spans]
        xpos = "+".join(f"{active}*{c[2]:.5f}" for active,c in zip(intervals,spans))
        active = "+".join(intervals)
        graph += (f"[base{height}];[v{height}]scale=-2:{height},"
                  f"crop=1080:{height}:x='iw*({xpos})-ow/2':y=0[sub{height}];"
                  f"[base{height}][sub{height}]overlay=0:{(1920-height)//2}:shortest=1:enable='{active}'")
    return graph+",ass=cue.ass,"


# Punctuation and tone control typography, never which words receive colour.
FACES = {
    "speech":   ("DejaVu Sans",      False),
    "question": ("DejaVu Sans",      True),
    "urgent":   ("DejaVu Sans",      True),
    "reveal":   ("DejaVu Serif",     False),
    "quiet":    ("DejaVu Serif",     False),
    "figure":   ("DejaVu Sans Mono", False),
}


def impact(text,beat="",tone=""):
    text=text.rstrip(' "”’\'')
    if text.endswith(("!","！")) or (beat and tone=="urgent"):
        return "urgent"
    if text.endswith(("?","？")):
        return "question"
    if beat:
        return "quiet" if tone=="quiet" else "reveal"
    if any(c.isdigit() for c in text):
        return "figure"
    return "speech"


def caption_face(clip,i,j):
    edit=clip.get("edit") or {}
    words=clip["words"]
    beat=""
    # Anchor emphasis to token indices so a second timing pass cannot move it to another line.
    if "payoff" in edit and j==len(words):
        beat="payoff"
    elif i<=edit.get("turn_word",-1)<j:
        beat="turn"
    kind=impact(" ".join(w[2] for w in words[i:j]),beat,edit.get("tone"))
    face,slant=FACES[kind]
    # Keep one typeface through a phrase and repeat the same design on every render.
    if kind=="speech" and i and words[i-1][2].endswith((".","?","!")):
        variation=(sum(map(ord,clip.get("title","")))+i)%7
        if variation==0:
            face="DejaVu Serif"
        elif variation==1:
            slant=True
    return face,slant,kind


BREAKS = (".","!","?",",",":","…")
JOIN = {"a","an","as","at","by","for","in","my","of","on","the","to","your"}


def phrases(words):
    i = 0
    while i < len(words):
        j = i+1
        while j < len(words) and j-i < 6:
            if (words[j-1][2].endswith(BREAKS) or words[j][0]-words[j-1][1] > .36
                    or words[j][1]-words[i][0] > 1.85
                    or len(" ".join(w[2] for w in words[i:j+1])) > 29):
                break
            j += 1
        if j < len(words) and j-i >= 3 and words[j-1][2].casefold() in JOIN:
            j -= 1
        yield i,j
        i = j


def fontsize(text, limit, area=820):
    width = sum(.98 if c in "MW@" else .34 if c in " I'.,!:" else .74 for c in text)
    return min(limit, int(area/max(width,1)))


def overlay(clip, header, stamp, headline, crops=(), ratio=16/9, lower=False):
    events = [header]
    offset = clip["start"]
    duration = clip["end"]-offset

    def add(layer, style, a, b, fx, text):
        if stamp(a) != stamp(b) and b > a:
            events.append(f"Dialogue: {layer},{stamp(a)},{stamp(b)},{style},,0,0,0,,{{{fx}}}{text}\n")

    brand = clean(clip.get("brand","AF / AFTERFRAME"),24).upper()
    if brand == "AF / AFTERFRAME":
        brand = "AFTERFRAME"
    add(1,"Tag",0,duration,r"\an5\pos(524,1460)\fs32\fsp5\c&HFFFFFF&\alpha&H45&\bord2\blur2",brand)
    marks=accents.highlights(clip)
    lines = headline(clip["title"].upper())
    size = min(fontsize(part,66,930) for part in lines)
    # A compact opening headline slides away, leaving the scene unobstructed.
    end = min(duration,max(5.2,min(7.5,len(clip["title"].split())*.55)))
    until = round(end*1000)
    top = 470 if not lower and ratio >= 1.5 and not any(a < end for a,_,_ in crops) else 263
    for n,part in enumerate(lines):
        y = int(top + (n-(len(lines)-1)/2)*size*.98)
        text=accents.headline(part,clip["words"],marks)
        add(2,"Head",0,end,rf"\an5\move(535,{y},535,{y-36},{until-300},{until})\fad(0,250)\fs{size}"
            r"\bord3\blur1\shad2\c&HFFFFFF&\fscx94\fscy94\t(0,170,\fscx100\fscy100)",text)

    words = display_words(clip["words"],offset,clip.get("captionLead",90)) if clip.get("captions",True) else []
    for i,j in phrases(words):
        tokens = [clean(w[2],32).upper() for w in words[i:j]]
        begin = words[i][0]-offset
        finish = min(duration,words[j-1][1]-offset+.35,
                     words[j][0]-offset if j<len(words) else duration)
        tight = ratio < 1.35 or any(a<=begin<b for a,b,_ in crops)
        y = 1272 if lower else (1060 if tight else 1120)
        face,slant,kind = caption_face(clip,i,j)
        # Anchor the full phrase, including invisible future words, to prevent horizontal jitter.
        split = len(tokens)
        if len(" ".join(tokens))>15 or len(tokens)>=5:
            split = min(range(1,len(tokens)),default=1,key=lambda k:
                        abs(len(" ".join(tokens[:k]))-len(" ".join(tokens[k:]))-3))
        rows = [(0,split,y if split==len(tokens) else y-34,False)]
        if split < len(tokens):
            rows.append((split,len(tokens),y+32,True))
        for first,last,cy,accent in rows:
            text = " ".join(tokens[first:last])
            size = fontsize(text, 78 if accent else 70 if kind in ("urgent","reveal") else 66,
                            740 if face=="DejaVu Serif" else 820)
            fx = rf"\an5\fs{size}\fn{face}\fsp1\i{int(slant or (accent and kind=="speech"))}"
            # The right and left edges stay anchored as each new word is revealed.
            emphasis=any(i+n in marks for n in range(first,last))
            for k in range(first,last):
                a = words[i+k][0]-offset
                b = words[i+k+1][0]-offset if k+1<last else finish
                shown = accents.painted(tokens[first:k+1],i+first,marks)
                hidden = (r"{\alpha&HFF&} "+" ".join(tokens[k+1:last])) if k+1<last else ""
                position=accents.motion(510,cy,words[i+k][0]-words[i+first][0],emphasis)
                # A soft timed halo only on the emphasized token. Keep the rest neutral.
                if i+k in marks:
                    color=accents.COLORS[marks[i+k]]
                    before=(r"{\alpha&HFF&}"+" ".join(tokens[first:k])+" ") if k>first else ""
                    glow=before+rf"{{\alpha&HA8&\t(0,200,\alpha&HFF&)}}"+tokens[k]+hidden
                    add(2,"Voice",a,b,fx+position+rf"\bord7\blur12\3c&H{color}&",glow)
                add(3,"Voice",a,b,fx+position+r"\bord5\3c&H000000&\shad2\4a&H60&\c&HFFFFFF&",shown+hidden)
    return "".join(events)
