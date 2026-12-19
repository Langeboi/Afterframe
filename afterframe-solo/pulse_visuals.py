"""Plan one main action per beat. Illustrations are examples, never measured results."""
from functools import lru_cache
from math import cos, sin, pi
import re

import pulse_explain
import pulse_motion
import pulse_parts

ease = pulse_explain.ease
WHITE, AQUA, GOLD, CORAL = "#f4f7ff", "#6febdd", "#ffd080", "#ff836e"
DARK, SLATE, EDGE = "#0e192c", "#223756", "#536e91"

# Unlike a general subject tag, an action needs support in the spoken copy.
ACTIONS = (
    ("resend", r"retransmit\w*|resend\w*|sent again|send\w* .{0,26}again"),
    ("gap", r"missing|gap|lost|loss|dropped"),
    ("reassemble", r"reassembl\w*|back in order|put\w* .{0,24}together"),
    ("routes", r"(?:different|separate) (?:paths|routes)"),
    ("packets", r"postcard|strips|small packets|split\w*"),
    ("patch", r"patch(?:ed|es)?|fix(?:ed|es)?|security update"),
    ("access", r"passwords?|permissions?|access|sign[ -]in|log[ -]?in|credentials?|authentication"),
    ("flaw", r"vulnerabilit\w*|cve|flaws?|bugs?|weakness\w*|security hole"),
    ("account", r"accounts?|profiles?|identity|personal information|credentials?|users?"),
    ("update", r"updates?|versions?|installed|downloadable|upgrade\w*"),
    ("alert", r"security|breach\w*|risks?|threats?|warning\w*|attacks?|advisory|ransomware"),
    ("queue", r"bottleneck\w*|queue\w*|wait\w*|latency|backlog|traffic jam"),
    ("concurrent", r"simultaneously|in parallel|at once|at the same time"),
    ("context", r"context window|tokens?|prompt\w*|language models?|chatbots?"),
    ("match", r"search\w*|filter\w*|look(?:s|ing)? for|find(?:s|ing)?"),
    ("storage", r"storage|memory|capacity|gigabytes?|vram|fits? (?:in|on)"),
    ("transfer", r"transfers?|upload\w*|download\w*|send\w*|data moves?|transmit\w*"),
    ("records", r"documents?|filings?|reports?|records?|agreement|lawsuit|investigation|regulator\w*"),
    ("price", r"prices?|costs?|pricing|fees?|subscriptions?|pay(?:ing|ments?)?|revenue"),
)
PACKET = {"gap","resend","packets","routes","reassemble"}
TECHNICAL = {"pairs","tiles","accumulate","roundtrip","warehouse","traffic","workers","cooling","rebuild","robot"}


def camera_cuts(tokens,speech,start,duration):
    """Use sentence ends, clause breaks or audible pauses with room to hold each view."""
    if duration<4.5:
        return []
    choices=[]
    for j,token in enumerate(tokens[:len(speech)-1]):
        when=(speech[j+1][0]-start)/duration
        if min(when,1-when)*duration<1.8:
            continue
        word=token.rstrip('"”’')
        if word.endswith((".","?","!")):
            priority=2
        elif word.endswith((",",";",":")) or speech[j+1][0]-speech[j][1]>=.22:
            priority=1
        else:
            continue
        choices.append((round(when,3),priority))
    if duration>=6.5:
        pairs=[(p+q-abs(a-.33)-abs(b-.67),a,b)
               for a,p in choices for b,q in choices if (b-a)*duration>=1.8]
        if pairs:
            _,a,b=max(pairs)
            return [a,b]
    if choices:
        return [max(choices,key=lambda item:item[1]-abs(.5-item[0]))[0]]
    return []


def direct(beats, words, story=None):
    """Make a single shot list after alignment, before rendering any frames."""
    pulse_motion.plan(beats,story)
    topic=" ".join(b["line"] for b in beats).lower()
    packets=bool(re.search(r"\b(?:packets?|tcp)\b",topic))
    security=bool(re.search(r"\b(?:security|vulnerabilit\w*|cve|breach|attack\w*|software|bugs?|patch\w*)\b",topic))
    used=set()
    offset=0
    for i,b in enumerate(beats):
        b.pop("motion",None)
        b.pop("cuts",None)
        b.pop("cut_at",None)
        line=b["line"]
        tokens=line.split()
        speech=words[offset:offset+len(tokens)]
        offset+=len(tokens)
        board=b.get("explanation") or {}
        shot=b["shot"]
        choices=[]
        if board.get("kind") in ("compare","fit"):
            choices.append((board["kind"],None))
        if board.get("kind") in PACKET and i:
            choices.append((board["kind"],re.search(board["kind"],line,re.I)))
        if packets and i==0 and re.search(r"\b(photo|picture|image|postcard)\b",line,re.I):
            choices.append(("postcard",re.search(r"lost|missing|loss|hole",line,re.I)))
        if shot in TECHNICAL or shot.startswith("story:"):
            choices.append((shot,None))
        # Prefer the part the viewer just heard over an abstract capacity
        # or price metaphor. Keep explicit packet demonstrations intact.
        if not packets and pulse_parts.device(line)==shot:
            choices.append((shot,None))
        # A concrete noun can anchor the opening. A model-suggested generic
        # chip is a poor choice for a lawsuit, breach or service announcement.
        if i==0 and shot not in ("clock","signal","stack") and not security and re.search(
                r"\b(gpu|cpu|chip|processor|phone|camera|battery|laptop|graphics card)\b",line,re.I):
            choices.append((shot,None))
        for kind,pattern in ACTIONS:
            if (kind in PACKET and not packets) or (kind=="patch" and not security):
                continue
            if kind=="access" and not security and not re.search(r"password|log[ -]?in|credentials|authentication",line,re.I):
                continue
            if kind in {"patch","resend","concurrent","reassemble","routes"} and re.search(
                    r"(?i)\b(no|never|not|cannot|without|fails?|unable)\b|n['’]t\b",line):
                continue
            match=re.search(r"\b(?:"+pattern+r")\b",line,re.I)
            if match:
                choices.append((kind,match))
        if board.get("kind")=="steps":
            choices.append(("steps",None))
        # Never cut to irrelevant hardware just to vary the image. When the copy
        # keeps returning to one subject, change the demonstration or composition.
        choices.append((shot,None))
        # Keep the assembly on screen while the narration stays on the same
        # component. Explicit document mentions still take precedence above.
        if i and shot==beats[i-1]["shot"]:
            choices.extend((key,None) for key in ("macro","inspect","assembly"))
        choices.extend((key,None) for key in ("phrase","records","macro","inspect","assembly"))
        visual,match=next(pair for pair in choices if pair[0] not in used)
        used.add(visual)
        b["visual"]=visual
        # Bind the central action to the word that introduces it.
        if visual=="postcard":
            b["missing"]=bool(match)
        if not speech:  # Pre-narration editorial audit.
            continue
        duration=max(.01,b["end"]-b["start"])
        cue=.5
        if match:
            idx=len(line[:match.start()].split())
            if idx<len(speech):
                cue=max(.24,min(.76,(speech[idx][0]-b["start"])/duration))
        b["action_at"]=round(cue,3)
        b["cuts"]=camera_cuts(tokens,speech,b["start"],duration)
        if b["cuts"]:
            b["cut_at"]=b["cuts"][0]
        if visual=="steps":
            marks=[]
            for step in board["labels"]:
                n=len(line[:line.lower().find(step.lower())].split())
                marks.append((speech[n][0]-b["start"])/duration if n<len(speech) else 0)
            board["marks"]=marks
    return [b["visual"] for b in beats]


def progress(beat,u):
    cue=beat.get("action_at",.5)
    # Keep both the lead-in and payoff visible for late or early words.
    cue=.5+.68*(cue-.5)
    return .5*u/cue if u<cue else .5+.5*(u-cue)/(1-cue)


@lru_cache(maxsize=1)
def landscape():
    """The same postcard is split, routed, lost, resent and pieced together."""
    from PIL import Image,ImageDraw
    im=Image.new("RGB",(640,464))
    d=ImageDraw.Draw(im)
    for y in range(464):
        f=y/270 if y<270 else (y-270)/194
        a,b=((82,95,183),(255,163,112)) if y<270 else ((78,203,195),(17,92,139))
        d.line((0,y,640,y),tuple(round(i+(j-i)*f) for i,j in zip(a,b)))
    for i in range(4):
        x=132+82*i
        d.rounded_rectangle((x,62+18*i,x+130,68+18*i),3,"#f7b19d")
    d.ellipse((356,54,524,222),"#ffe6a4")
    for x,y,s,c in [(30,128,240,"#794c79"),(208,93,207,"#604a83"),(561,140,220,"#764d73"),(117,160,197,"#393e74"),(630,177,223,"#2c3b66")]:
        d.polygon([(x-s,269),(x,y),(x+s,269)],c)
        d.polygon([(x,y),(x+40,269),(x+s,269)],"#995b76")
        if y<155:
            d.polygon([(x,y),(x-48,y+(269-y)*48/s),(x-11,y+20),(x+16,y+32),(x+34,y+(269-y)*34/s)],"#ffe2ca")
    for i in range(45):
        x=(i*173)%630
        y=277+(i*37)%175
        d.rounded_rectangle((x,y,x+12+32*(i%3),y+3),2,"#f8d994" if 350<x<485 else "#69c7ca")
    d.polygon([(243,369),(342,369),(320,391),(261,391)],"#182547")
    d.polygon([(292,241),(292,359),(236,359)],WHITE)
    d.polygon([(299,269),(299,359),(338,359)],CORAL)
    for i in range(13):
        x=(i*59)%690
        if 110<x<540:
            continue
        y=454-i*4
        d.polygon([(x,y-117),(x-46,y),(x+46,y)],"#103752")
        d.polygon([(x,y-80),(x-64,464),(x+64,464)],"#10273f")
    return im


def postcard(im,kind,u,fit,missing):
    from PIL import Image,ImageDraw
    d=ImageDraw.Draw(im)
    card=landscape()
    def piece(n,x,y,scale=1):
        w,h=round(640*scale),round(116*scale)
        strip=card.crop((0,n*116,640,(n+1)*116))
        if scale!=1:
            strip=strip.resize((w,h),3)
        im.paste(strip,(round(x-w/2),round(y-h/2)))
    if kind in ("postcard","reassemble"):
        # A landscape handset provides a visual callback at the payoff.
        rise=1 if kind=="postcard" else ease((u-.61)/.36)
        clean=im.copy() if rise<1 else None
        w,h=357+round(60*(1-rise)),274+round(60*(1-rise))
        for pad,color in ((8,"#0a0e18"),(5,"#acb8ca"),(2,"#5a6680"),(0,"#172032"),(-8,"#050911")):
            d.rounded_rectangle((504-w-pad,884-h-pad,504+w+pad,884+h+pad),56+pad,color)
        d.rounded_rectangle((160,834,172,934),6,"#273c50")
        d.ellipse((162,842,170,850),AQUA)
        if clean:
            im.paste(clean,(0,0),Image.new("L",im.size,round(255*(1-rise))))
    if kind=="routes":
        # Each moving parcel carries the actual strip from the previous scene.
        for side in (-1,1):
            points=[(121,882),(300,882+side*191),(708,882+side*191),(887,882)]
            d.line(points,EDGE,8,joint="curve")
            for x,y in points[1:3]:
                d.rounded_rectangle((x-42,y-34,x+42,y+34),14,SLATE,AQUA,3)
                for j in range(3):
                    d.ellipse((x-22+j*17,y-5,x-12+j*17,y+5),AQUA)
        for i in range(4):
            f=max(0,min(1,(u-i*.109)/.67))
            q=(.66*f+.34*ease(f))*3
            j=min(2,int(q))
            a=[121,300,708,887]
            b=[0,191,191,0]
            x=a[j]+(a[j+1]-a[j])*(q-j)
            y=882+(1 if i%2 else -1)*(b[j]+(b[j+1]-b[j])*(q-j))
            y+=(i-1.5)*39*(1-min(1,q,3-q))
            piece(i,x,y,.26)
        return
    for i in range(4):
        x,y=504,710+i*116
        if kind=="postcard":
            if missing and i in (1,2):
                slip=ease((u-.035)/.3)*(1-ease((u-.63)/.32))
                d.rectangle((184,y-58,824,y+57),SLATE)
                if slip>.95 and i==2:
                    d.text((504,884),"?",font=fit("?",150,108),anchor="mm",fill=GOLD)
                x+=(1 if i==1 else -1)*1020*slip
            elif not missing:
                y+=(-1 if i<2 else 1)*26*sin(pi*u)
        elif kind=="packets":
            f=ease((u-.09*i)/.7)
            x+=(-95 if i%2 else 95)*f
            y+=(i-1.5)*53*f
        elif kind=="gap":
            y+=(i-1.5)*22
            if i==2:
                d.rounded_rectangle((186,y-58,822,y+58),13,SLATE,CORAL,4)
                for j in range(3):
                    z=496+45*(j-1)
                    d.ellipse((z,y-9,z+18,y+9),CORAL if int(u*9)%3==j else EDGE)
                continue
            x-=850*(1-ease((u+.13-.165*i)/.34))
        elif kind=="resend":
            top=804+i*56
            if i!=2:
                piece(i,731,top,.49)
            else:
                d.rounded_rectangle((571,top-28,891,top+28),6,SLATE,AQUA,3)
            piece(i,277,top,.49)
        else:
            f=1-ease((u-.082*i)/.58)
            y+=(((1,3,0,2)[i]-1.5)*168-(i-1.5)*116)*f
            x+=(-105 if i%2 else 105)*f
        if kind!="resend":
            piece(i,x,y)
    if kind=="resend":
        f=ease((u-.13)/.72)
        arc=[(277+454*j/60,916-329*sin(pi*j/60)) for j in range(61)]
        d.line(arc,EDGE,5)
        d.line(arc[:max(2,round(60*f))],AQUA,6)
        piece(2,277+454*f,916-329*sin(pi*f),.49)


def illustration(im,beat,u,fit):
    """Object-level motion with one example on the stage at a time."""
    from PIL import ImageDraw
    kind=beat.get("visual")
    d=ImageDraw.Draw(im)
    def box(x,y,w,h,fill=SLATE,stroke=None,r=17):
        d.rounded_rectangle((x-w/2,y-h/2,x+w/2,y+h/2),r,fill,stroke,4)
    def dot(x,y,r,color):
        d.ellipse((x-r,y-r,x+r,y+r),color)
    def text(x,y,s,w=750,size=47,color=WHITE):
        d.text((x,y),s,font=fit(s,w,size),fill=color,anchor="mm")
    if kind in PACKET or kind=="postcard":
        postcard(im,kind,u,fit,beat.get("missing"))
    elif kind in ("compare","fit","steps"):
        pulse_explain.draw(im,beat["explanation"],u,fit)
    elif kind=="concurrent":
        for lane in range(3):
            x=226+lane*277
            box(x,867,214,278,SLATE,EDGE,35)
            for i in range(8):
                angle=pi*(i/4+u*4)
                dot(x+57*cos(angle),855+57*sin(angle),21,AQUA)
            dot(x,855,53,AQUA)
            dot(x,855,24,DARK)
            for i in range(4):
                y=545+(i+u*4)*145%685
                if not 696<y<1035:
                    box(x,y,89,61,GOLD if y<696 else AQUA,DARK)
    elif kind in ("queue","transfer"):
        for lane in range(3):
            y=736+lane*144
            join=880 if kind=="queue" else y
            path=[(109,y),(334,y),(467,join),(540,join),(677,y),(899,y)]
            d.line(path,SLATE,24,joint="curve")
            d.line(path,EDGE,3,joint="curve")
            for i in range(3):
                f=u*1.12-.12*i
                if kind=="queue":
                    f=min(.34-.11*i,f) if f<.34+lane*.12 else f-lane*.12
                if kind=="transfer":
                    f-=.08*lane
                if 0<=f<1:
                    n=int(f*5)
                    a,b=path[n:n+2]
                    x,z=[p+(q-p)*(f*5-n) for p,q in zip(a,b)]
                    box(x,z,60,48,(AQUA,GOLD,CORAL)[lane],DARK,10)
        if kind=="queue":
            for y in (802,958):
                box(504,y,103,87,EDGE,None,10)
    elif kind=="storage":
        # A file is made of tiles. The container is a metaphor, not a capacity chart.
        box(504,903,674,396,DARK,EDGE,34)
        tiles=[(257+i%5*124,1022-i//5*119) for i in range(15)]
        for x,y in tiles:
            box(x,y,105,98,SLATE)
        for i,(x,y) in enumerate(tiles):
            f=ease((u-.04*i)/.33)
            if f:
                top=y-555*(1-f)
                box(x,top,105,98,AQUA if i<10 else GOLD)
                for k in (-1,0,1):
                    box(x,top+k*16,55,6,DARK,None,3)
    elif kind=="access":
        # A key approaches the lock. Never imply success or a breach.
        d.arc((369,571,639,926),180,360,AQUA,47)
        box(504,880,446,334,SLATE,AQUA,48)
        dot(504,856,51,DARK)
        box(504,907,45,103,DARK)
        x=185+211*ease(u)
        y=1143-56*sin(pi*u)
        d.line((x,y,x+275,y),GOLD,33)
        for dx in (210,261):
            d.line((x+dx,y,x+dx,y+58),GOLD,26)
        dot(x,y,78,GOLD)
        dot(x,y,42,DARK)
    elif kind=="flaw":
        box(504,867,690,524,DARK,EDGE,36)
        for i,color in enumerate((CORAL,GOLD,AQUA)):
            dot(215+42*i,656,12,color)
        scan=683+386*ease(u)
        for j in range(7):
            y=736+54*j
            for i in range(3):
                x=220+190*i+(j%3)*20
                color=CORAL if j==3 and i==1 and scan>=y else SLATE
                box(x+65,y,112+(i+j)%3*25,22,color,None,8)
        d.line((193,scan,815,scan),GOLD,5)
    elif kind=="account":
        box(504,864,673,422,DARK,EDGE,36)
        dot(327,803,62,AQUA)
        d.pieslice((219,878,435,1064),180,360,AQUA)
        for i in range(3):
            box(615,780+63*i,285,22,SLATE,None,10)
        for i in range(6):
            r=round(14*ease((u-.12*i)/.22))
            if r:
                dot(495+47*i,970,r,GOLD)
    elif kind=="update":
        d.ellipse((265,615,743,1093),outline=SLATE,width=31)
        d.arc((265,615,743,1093),-90,round(-89+334*ease(u)),AQUA,width=31)
        y=885+round(38*sin(pi*u*4))
        d.line((504,y-152,504,y),WHITE,29)
        d.polygon([(429,y-16),(579,y-16),(504,y+57)],WHITE)
        box(504,1005,201,15,EDGE,None,7)
    elif kind=="alert":
        vertices=[(504,616),(801,1113),(207,1113),(504,616)]
        d.line(vertices,SLATE,44,joint="curve")
        p=3*ease(u)
        for j in range(3):
            a,b=vertices[j:j+2]
            f=max(0,min(1,p-j))
            d.line([a,tuple(x*(1-f)+y*f for x,y in zip(a,b))],GOLD,28)
        box(504,879,45,177,CORAL)
        dot(504,1025,24,CORAL)
    elif kind=="patch":
        for i in range(12):
            x=291+i%4*142
            y=772+i//4*142
            if i==6:
                box(x,y,128,128,DARK,CORAL)
                y-=330*(1-ease((u-.21)/.52))
            box(x,y,128,128,AQUA if i==6 else SLATE)
            dot(x,y,21,DARK if i==6 else EDGE)
    elif kind=="context":
        box(504,890,751,290,DARK,EDGE,35)
        words=beat["line"].split()
        # Emphasise a sliding window of words from this very sentence.
        for i in range(10):
            x=505+(i-1-7*ease(u))*225
            if not 166<x<842:
                continue
            active=abs(x-505)<113
            box(x,890,209,111,AQUA if active else SLATE)
            text(x,890,words[i%len(words)].strip(".,?!"),183,37,DARK if active else WHITE)
    elif kind=="match":
        for i in range(15):
            x,y=232+i%5*136,709+i//5*156
            box(x,y,112,131,AQUA if i==8 else SLATE)
            for k in range(3):
                box(x,y-26+26*k,67,9,DARK if i==8 else EDGE,None,4)
        x=232+408*ease(u*1.32)
        y=709+156*ease(u*1.32)+231*sin(2*pi*u)*(1-u)
        d.line((x+87,y+87,x+200,y+200),GOLD,36)
        d.ellipse((x-119,y-119,x+119,y+119),outline=GOLD,width=18)
    elif kind=="price":
        # An unpriced swinging tag avoids inventing currency or price direction.
        a=.33*sin(u*pi*2)*(1-u)
        def point(x,y):
            return 504+x*cos(a)-y*sin(a),552+x*sin(a)+y*cos(a)
        d.line([point(0,0),point(0,168)],WHITE,8)
        d.polygon([point(x,y) for x,y in [(0,91),(203,238),(203,614),(-203,614),(-203,238)]],GOLD)
        dot(*point(0,168),26,DARK)
        for i in range(19):
            x=i*16-146
            d.line([point(x,351),point(x,510)],DARK,(6,13,4,10,7)[i%5])
    elif kind=="records":
        # An editorial document, not a fabricated quote or a screenshot of a site.
        for i in (2,1,0):
            x=504+i*27
            y=881-i*26+round(120*(1-ease(u*3)))
            box(x,y,538,585,("#e8eff9","#829aba",SLATE)[i],None,21)
        name=(beat.get("publishers") or [""])[0]
        if name:
            text(x,y-201,name,438,44,DARK)
        for j in range(7):
            width=(410,377,340,405,294,414,239)[j]
            box(306+width/2,y-108+j*49,width,16,"#7c8fa8",None,6)
        end=411*ease((u-.17)/.62)
        if end>1:
            box(298+end/2,y+39,end,41,GOLD,None,4)
            box(308+end*.47,y+39,end*.94,14,DARK,None,4)
    else:
        return False
    return True
