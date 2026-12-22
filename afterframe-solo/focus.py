"""Frame individual shots locally. Only the selected scene is analysed."""
from math import ceil
from statistics import median
import subprocess
import time

from common import clean
import telemetry
import accents
from caption_sync import display_words, sentence_end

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


def settled(x):
    """A crop centre, or the destination of an eased (from, to, seconds) move.
    A face track stays a track, so it keeps following the subject after a split."""
    if hasattr(x,"keys") and not isinstance(x,dict):
        return x
    return x[1] if isinstance(x,(tuple,list)) else x


def position(a,x):
    """FFmpeg expression for a crop centre. Moves ease in and out (smoothstep)."""
    if hasattr(x,"keys") and not isinstance(x,dict):
        # A face track: the first centre plus one eased step per key, on the source clock.
        keys=x.keys
        terms=[f"{keys[0][1]:.5f}"]
        for (t0,x0),(t1,x1) in zip(keys,keys[1:]):
            u=f"clip((t-{t0:.3f})/{max(t1-t0,.05):.3f},0,1)"
            terms.append(f"{x1-x0:+.5f}*{u}*{u}*(3-2*{u})")
        return "("+"".join(terms)+")"
    if not isinstance(x,(tuple,list)):
        return f"{x:.5f}"
    x0,x1,d=x
    u=f"clip((t-{a:.3f})/{max(d,.05):.3f},0,1)"
    return f"({x0:.5f}+{x1-x0:.5f}*{u}*{u}*(3-2*{u}))"


def views(clip):
    """Which framing each view cuts to. Nothing cuts out to a small letterboxed picture:
    the two tighter sizes alternate and the widest cuts in to the usual size."""
    import close
    top, usual, wide = close.levels(clip)
    return {top: usual, usual: top, wide: usual}, usual


def height(span, default):
    return span[3] if len(span) > 3 else default


def zoom(span, default, wider, usual):
    """The size the rhythm may cut to in a span. Close adds it as a fifth value when it
    knows where the faces are (close.zoom_to), so a group is never punched in past its
    outer faces. Older spans use the fixed swap in views()."""
    return span[4] if len(span) > 4 else wider.get(height(span, default), usual)


ZOOMS = 2     # Fewest changes of picture size the rhythm adds per Short.
MAX_ZOOMS = 5
ZOOM_EVERY = 12  # Seconds of Short per change of picture size.
NUDGE = .06   # Sideways reframe that hides a removed pause.


def zooms_for(length):
    """How many times the picture changes size: 2 for a 30 s Short, 5 for a minute."""
    return max(ZOOMS,min(MAX_ZOOMS,round(length/ZOOM_EVERY)))


def rhythm(clip,ratio,tight,medium,cuts=()):
    """Plan the framing between face crops.

    The picture changes size a few times (zooms_for), near the turn, the payoff and in long stretches, so the
    view no longer pulses in and out. The two tighter sizes swap there and the widest cuts in to the usual size (see
    close.SIZES). Stretches without a planned crop use the usual size, never the letterbox. Pauses removed by tighten() always change the view
    with a small sideways reframe, so the jump is hidden instead of a visible skip."""
    if not clip.get("edit") or ratio<=1.51:
        return tight,medium,0
    edit=clip["edit"]
    start=clip["start"]
    length=clip["end"]-start
    marks=[(word[0]-start,1 if prev[2].endswith((".","!","?")) or word[0]-prev[1]>.22 else 0)
           for prev,word in zip(clip["words"],clip["words"][1:]) if prev[2].endswith(BREAKS) or word[0]-prev[1]>.14]
    marks.extend((edit[k],2) for k in ("turn","payoff") if k in edit)
    # Removed pauses are on the output frame grid, measured from the original start.
    jumps=sorted(b/30 for a,b in cuts)
    wider,usual=views(clip)
    spans=sorted([(c[0],c[1],c[2],height(c,1200),zoom(c,1200,wider,usual)) for c in tight]
                 +[(c[0],c[1],c[2],height(c,720),zoom(c,720,wider,usual)) for c in medium])
    segments=[]
    cursor=0
    for a,b,x,h,other in spans+[(length,length,.5,0,0)]:
        if a-cursor>.6 or (a>cursor and not segments):
            segments.append((cursor,a,.5,usual,wider[usual]))
        elif a>cursor:
            # Absorb a sliver between two crops instead of flashing another view.
            segments[-1]=(segments[-1][0],a,*segments[-1][2:])
        if a<b:
            segments.append((a,b,x,h,other))
        cursor=b
    fast=edit.get("tone")=="urgent" or clip.get("genre") in ("Action","Thriller")
    # Prefer changes of framing at the turn and payoff, with shorter holds for tense scenes.
    hold,target,minimum=(2.8,1.9,1.25) if fast else (3.4,2.4,1.5)
    plans=[]
    for a,b,x,h,other in segments:
        view=other if h>=1200 and b-a>=hold*1.6 else h
        bounds=[]
        while b-a>=hold or any(a+.8<=j<=b-.8 for j in jumps):
            forced=[j for j in jumps if a+.8<=j<=min(a+hold,b-.8)]
            if forced:
                boundary=forced[0]
            else:
                options=[(abs(t-a-target)-weight,t) for t,weight in marks if a+minimum<=t<=min(a+hold,b-1.1)]
                if not options:
                    options=[(abs(w[0]-start-a-target),w[0]-start) for w in clip["words"]
                             if a+minimum<=w[0]-start<=min(a+hold,b-1.1)]
                if not options:
                    later=[j for j in jumps if j>a+.8 and j<=b-.8]
                    if not later:
                        break
                    boundary=later[0]
                else:
                    boundary=min(options)[1]
            boundary=round(boundary*30)/30
            bounds.append((boundary,bool(forced) or boundary in jumps))
            a=boundary
        plans.append((x,h,other,view,bounds))
    # Zoom in or out a few times per Short: at the turn and the payoff when they are
    # near a beat, then in the longest stretches left, about one zoom per ZOOM_EVERY seconds.
    beats=[t for t,_ in (b for *_,bounds in plans for b in bounds)]
    count=zooms_for(length)
    gap=max(hold,length/(max(1,count)*2.5))
    goals=[edit[k] for k in ("turn","payoff") if k in edit and 0<edit[k]<length][:count]
    zooms=set()
    while len(zooms)<count:
        if goals:
            goal=goals.pop(0)
        else:
            marks_=sorted({0,length,*zooms})
            a,b=max(zip(marks_,marks_[1:]),key=lambda p:p[1]-p[0])
            goal=(a+b)/2
        free=[t for t in beats if t not in zooms and all(abs(t-z)>=gap for z in zooms)]
        if not free:
            break
        zooms.add(min(free,key=lambda t:abs(t-goal)))
    result=[]
    changes=0
    last=None
    for (x,h,other,view,bounds),(a,b,*_) in zip(plans,segments):
        if last and last[:2]==(h,other):
            view=last[2]  # Stay at the chosen size into the next crop instead of popping back.
        for boundary,forced in bounds:
            if boundary in zooms:
                result.append((a,boundary,x,view))
                view=other if view==h else h
                x=settled(x)  # A move happens once, at the start of the span.
                changes+=1
            elif forced and not hasattr(settled(x),"keys") and other!=h:
                # A removed pause is hidden by a small sideways reframe at the same size.
                # A face track keeps the face centred instead, so it is a plain jump cut,
                # and so does a group with no room to spare (its zoom keeps its own size).
                result.append((a,boundary,x,view))
                x=settled(x)
                x=x+NUDGE if x<.5 else x-NUDGE
                changes+=1
            else:
                continue
            a=boundary
        result.append((a,b,x,view))
        last=(h,other,view)
    framed=[r for r in result if r[3]]
    if len(framed)>140:
        return tight,medium,0
    widest=min(wider)
    tight=[(a,b,x,v) for a,b,x,v in framed if v>widest]
    medium=[(a,b,x,v) for a,b,x,v in framed if v==widest]
    return tight,medium,changes


MIRROR_EVERY = (3, 4)  # Cuts between mirror flips, taken in turn.


def mirror_windows(crops, medium=(), cuts=(), length=None):
    """Source-time windows [(a, b)] to show mirrored. The picture flips at every 3rd,
    then 4th cut (framing changes and removed pauses), so it goes back and forth
    instead of staying mirrored for the whole Short."""
    spans = list(crops)+list(medium)
    end = length if length is not None else max((c[1] for c in spans), default=0)
    bounds = sorted({round(c[0]*30)/30 for c in spans if 0 < c[0] < end-.5}
                    | {round(b)/30 for _, b in cuts if 0 < b/30 < end-.5})
    # Merge cuts closer than half a second, which read as one cut.
    merged = []
    for t in bounds:
        if not merged or t-merged[-1] >= .5:
            merged.append(t)
    if len(merged) < MIRROR_EVERY[0]:
        # Too few cuts to alternate: flip once, at the cut nearest the middle.
        merged = [min(merged, key=lambda t: abs(t-end/2))] if merged else []
        flips = merged
    else:
        flips, i, k = [], 0, 0
        while True:
            i += MIRROR_EVERY[k % len(MIRROR_EVERY)]
            k += 1
            if i > len(merged):
                break
            flips.append(merged[i-1])
    windows = []
    for n, t in enumerate(flips):
        if n % 2 == 0:
            windows.append((t, flips[n+1] if n+1 < len(flips) else end))
    return windows


def flip_filter(mirror):
    """hflip for the whole picture (True) or only during the given windows."""
    if mirror is True:
        return "hflip,"
    if not mirror:
        return ""
    active = "+".join(f"between(round(t*30),{round(a*30)},{round(b*30)-1})" for a, b in mirror)
    return f"hflip=enable='{active}',"


def graph(ratio, crops, medium=(), mirror=False):
    """Compose the vertical frame. A blurred extension sits behind the uncropped fallback.

    Crops are 1080 wide at any even height up to 1920 (1920 fills the screen).
    Mirroring flips the finished picture before captions, so text stays readable.
    mirror is True for the whole Short or a list of source-time windows."""
    base = "[0:V:0]fps=30,scale=trunc(ih*dar/2)*2:ih,setsar=1"
    flip = flip_filter(mirror)
    if ratio <= .64:
        return base+",scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"+flip+"ass=cue.ass,"
    groups = {}
    for c in medium:
        groups.setdefault(height(c,720),[]).append(c)
    for c in crops:
        groups.setdefault(height(c,1200),[]).append(c)
    layers = [(h, groups[h]) for h in sorted(groups) if groups[h]]
    graph = base+f",split={2+len(layers)}[bg][wide]"+"".join(f"[v{h}]" for h,_ in layers)+";"
    graph += ("[bg]scale=108:192:force_original_aspect_ratio=increase,crop=108:192,"
              "gblur=sigma=8,eq=brightness=-0.12:contrast=0.56:saturation=0.72,scale=1080:1920[matte];"
              "[wide]scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2[full];"
              "[matte][full]overlay=(W-w)/2:(H-h)/2:shortest=1")
    for h, spans in layers:
        # Evaluate both filters on the same integer output frame to avoid a flash at cuts.
        intervals = [f"between(round(t*30),{round(a*30)},{round(b*30)-1})" for a,b,*_ in spans]
        xpos = "+".join(f"{active}*{position(c[0],c[2])}" for active,c in zip(intervals,spans))
        active = "+".join(intervals)
        graph += (f"[base{h}];[v{h}]scale=-2:{h},"
                  f"crop=1080:{h}:x='iw*({xpos})-ow/2':y=0[sub{h}];"
                  f"[base{h}][sub{h}]overlay=0:{(1920-h)//2}:shortest=1:enable='{active}'")
    return graph+","+flip+"ass=cue.ass,"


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
# Score a break between two words for both cue boundaries and line wrapping.
JOIN = set("""a an the this these those my your his her our their its some any every each no
              to for from with without about at by into of on in through as than
              and or but so if because when while before after until unless who which that
              how where what why whether whose not never very really too just still only
              whole little big single other first last new old same next""".split())
AUX = set("""am is are was were do did does can could should would will might must have has had
             can't don't didn't couldn't wouldn't shouldn't won't isn't wasn't aren't""".split())
CLAUSE = set("but because when while before after unless until if who which where how why".split())


def boundary(left,right):
    a,b=accents.token(left),accents.token(right)
    if left.rstrip(" \"'”’)]").endswith((",",":",";","—","–")):
        return -3
    if left.endswith(".") and not sentence_end(left):
        return 12
    if (a,b) in accents.FIXED or (a in accents.NAMES and b in accents.NAMES):
        return 10
    if a in {"a","an","the","my","our","his","her","your","their"}:
        return 9
    if a in JOIN or a.endswith("'s"):
        return 5
    if b in {"me","him","us","them","it"}:
        return 3
    if a in AUX or a in {"i","we","he","she","they","you","i'm","i've","there"}:
        return 3
    if b in CLAUSE:
        return -1.6
    if b in {"and","or","to","from","with","in","on","at","about","for","out"}:
        return -1
    return 0


def phrases(words, max_chars=30):
    """Balance whole thoughts, pauses and reading time across the entire clip."""
    size=len(words)
    cost=[0.]*(size+1)
    stop={}
    # A full stop or a clear pause always ends a cue. Shorter pauses and
    # clause breaks are good places to turn the page if the line needs it.
    weights=[0.]*(size+1)
    hard={size}
    for j in range(1,size):
        last,following=words[j-1],words[j]
        gap=following[0]-last[1]
        if sentence_end(last[2]) or gap>.36 or following[2].startswith(("—","–")):
            hard.add(j)
        else:
            weights[j]=boundary(last[2],following[2])-min(3,max(0,gap-.08)*12)
    for i in reversed(range(size)):
        choices=[]
        for j in range(i+1,min(size,i+6)+1):
            width=len(" ".join(w[2] for w in words[i:j]))
            span=words[j-1][1]-words[i][0]
            if j>i+1 and (width>max_chars or span>2.25):
                break
            penalty=3+.22*abs(4-(j-i))+max(0,.68-span)*5
            if j==i+1:
                penalty+=4
            if j not in hard:
                penalty+=weights[j]
            # Avoid tacking the first word of the next clause onto this card.
            penalty+=sum(max(0,-weights[k]-1) for k in range(i+1,j))
            choices.append((penalty+cost[j],j))
            if j in hard:
                break
        cost[i],stop[i]=min(choices)
    i=0
    while i<size:
        yield i,stop[i]
        i=stop[i]


def row_split(tokens):
    if len(tokens)<2 or (len(" ".join(tokens))<=15 and len(tokens)<5):
        return len(tokens)
    def score(k):
        left,right=" ".join(tokens[:k])," ".join(tokens[k:])
        balance=abs(len(left)-len(right)-2)
        return (balance + 2.5*boundary(tokens[k-1],tokens[k])
                + 4*max(0,max(len(left),len(right))-19)
                + 6*(len(tokens)>=4 and k in (1,len(tokens)-1)))
    split=min(range(1,len(tokens)),key=score)
    # A compact single row is easier to read than a dangling article or lone word.
    if len(" ".join(tokens))<=20 and (score(split)>12 or min(split,len(tokens)-split)==1):
        return len(tokens)
    return split


def caption_windows(clip, max_chars=30):
    if not clip.get("captions",True):
        return
    offset = clip["start"]
    words = clip["words"]
    visible = display_words(words,offset,clip.get("captionLead",160))
    groups=list(phrases(words,max_chars))
    # Clamping a lead at the very start can collapse two quick lines to frame zero.
    # Give the first line the space before the next spoken onset in that case.
    starts=[]
    for i,j in groups:
        begin=visible[i][0]
        if starts:
            begin=max(begin,min(words[i][0],starts[-1]+.20))
        starts.append(begin)
    for k,(i,j) in enumerate(groups):
        begin=starts[k]
        limit=starts[k+1] if k+1<len(starts) else clip["end"]
        finish = min(limit,clip["end"],words[j-1][1]+.38)
        yield i,j,begin-offset,finish-offset


# Caption and headline sizes in pixels on the 1080x1920 frame. Kept modest so text
# never covers much of the scene.
CAPTION_SIZE = dict(speech=44, strong=47, accent=51)
HEAD_SIZE = 52
# Centre of the caption block in the Close layout, near the bottom of the picture.
CAPTION_Y = 1345
BIG = 1.18


def scaled(clip, windows, marks):
    """Pick the caption phrases to enlarge: the turn, the payoff and short punchy lines.

    About one phrase in four at most, never two in a row, so size stays a signal."""
    words = clip["words"]
    edit = clip.get("edit") or {}
    turn = edit.get("turn_word", -1)
    beats, others = [], []
    for k,(i,j,_,_) in enumerate(windows):
        text = " ".join(w[2] for w in words[i:j]).rstrip(' "”’\'')
        if (i <= turn < j) or ("payoff" in edit and j == len(words)):
            beats.append(k)
        elif (j-i <= 3 and text.endswith(("!","?","！","？"))) or (j-i <= 4 and any(n in marks for n in range(i,j))):
            others.append(k)
    chosen = set(beats)
    for k in others:
        if len(chosen) >= max(1, len(windows)//4):
            break
        if k-1 not in chosen and k+1 not in chosen:
            chosen.add(k)
    return chosen


def fontsize(text, limit, area=820):
    width = sum(.98 if c in "MW@" else .34 if c in " I'.,!:" else .74 for c in text)
    return min(limit, int(area/max(width,1)))


def on_screen(clip):
    """The on-screen headline: the writer's short hook when there is one, else the title."""
    hook = clip.get("hook")
    return hook if isinstance(hook,str) and hook.strip() else clip["title"]


def overlay(clip, header, stamp, headline, crops=(), ratio=16/9, lower=False):
    events = [header]
    offset = clip["start"]
    duration = clip["end"]-offset

    def add(layer, style, a, b, fx, text):
        if stamp(a) != stamp(b) and b > a:
            events.append(f"Dialogue: {layer},{stamp(a)},{stamp(b)},{style},,0,0,0,,{{{fx}}}{text}\n")

    brand = clean(clip.get("brand","AF / AFTERFRAME"),36).upper()
    if brand == "AF / AFTERFRAME":
        brand = "AFTERFRAME"
    add(1,"Tag",0,duration,r"\an5\pos(524,1460)\fs32\fsp5\c&HFFFFFF&\alpha&H45&\bord2\blur2",brand)
    marks=accents.highlights(clip)
    lines = headline(on_screen(clip).upper())
    size = min(fontsize(part,HEAD_SIZE,820) for part in lines)
    # The headline stays at the top for the whole Short, above the picture, including
    # the held last frame.
    end = max(duration, clip.get("_output_length", 0))
    top = 263
    for n,part in enumerate(lines):
        y = int(top + (n-(len(lines)-1)/2)*size*.98)
        text=accents.headline(part,clip["words"],marks)
        add(2,"Head",0,end,rf"\an5\pos(535,{y})\fs{size}"
            r"\bord3\blur1\shad2\c&HFFFFFF&\fscx94\fscy94\t(0,170,\fscx100\fscy100)",text)

    windows = list(caption_windows(clip))
    big = scaled(clip, windows, marks)
    for k,(i,j,begin,finish) in enumerate(windows):
        tokens = [clean(w[2],32).upper() for w in clip["words"][i:j]]
        tight = ratio < 1.35 or any(c[0]<=begin<c[1] for c in crops)
        y = clip.get("caption_y") or CAPTION_Y if lower else (1140 if tight else 1200)
        face,slant,kind = caption_face(clip,i,j)
        # Both rows enter together on the first word, even during rapid dialogue.
        split = row_split(tokens)
        rows = [(0,split,y if split==len(tokens) else y-27,False)]
        if split < len(tokens):
            rows.append((split,len(tokens),y+26,True))
        for first,last,cy,accent in rows:
            text = " ".join(tokens[first:last])
            limit = CAPTION_SIZE["accent" if accent else "strong" if kind in ("urgent","reveal") else "speech"]
            if k in big:
                # A larger phrase pops in slightly oversized and settles.
                size = fontsize(text, round(limit*BIG), 760 if face=="DejaVu Serif" else 840)
                pop = r"\fscx110\fscy110\t(0,130,\fscx100\fscy100)"
                cy = cy-5 if cy<y else cy+5 if cy>y else cy
            else:
                size = fontsize(text, limit, 640 if face=="DejaVu Serif" else 710)
                pop = ""
            fx = rf"\an5\fs{size}\fn{face}\fsp1\i{int(slant or (accent and kind=="speech"))}"+pop
            emphasis=any(i+n in marks for n in range(first,last))
            position=accents.motion(510,cy,0,emphasis)
            shown=accents.painted(tokens[first:last],i+first,marks)
            add(3,"Voice",begin,finish,fx+position+r"\bord4\3c&H000000&\shad2\4a&H60&\c&HFFFFFF&",shown)
    return "".join(events)
