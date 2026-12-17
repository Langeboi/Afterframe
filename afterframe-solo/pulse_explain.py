"""Small visual explanations derived from reviewed scene copy."""
import re

CYAN, LIME, WHITE, GREY = "#5DE9FF", "#C5FC74", "#F1F6FF", "#AAC1D4"
INK, STROKE = "#0A1B2A", "#386079"


def ordered_steps(line, steps):
    """Keep only short phrases that occur in order as whole words in this line."""
    if not isinstance(steps, list) or not 2 <= len(steps) <= 3:
        return []
    pos = 0
    kept = []
    for step in steps:
        if not isinstance(step, str) or not re.fullmatch(r"[\w]+(?:[ -][\w]+)*", step) or len(step)>20:
            return []
        match = re.compile(r"(?<!\w)" + re.escape(step) + r"(?!\w)", re.I).search(line, pos)
        if not match or step.casefold() in kept:
            return []
        kept.append(step.casefold())
        pos = match.end()
    return steps


def plan(beat):
    """Compare explicit same-unit pairs. Never infer units or values from model names."""
    line = beat["line"]
    pair = re.fullmatch(r"([1-9]\d?)\s*(GB|MB|TB|(?i:cores?))?\s*(?:→|(?i:vs\.?|to))\s*"
                        r"([1-9]\d?)\s*(GB|MB|TB|(?i:cores?))", beat["label"])
    if pair:
        a, first, b, unit = pair.groups()
        unit = unit.upper().rstrip("S")
        if (not first or first.upper().rstrip("S")==unit) and max(int(a),int(b))<=24:
            return dict(kind="compare", values=[int(a),int(b)], unit=unit)
    # Avoid illustrating the opposite of a reported failure or caveat.
    if re.search(r"\b(?:no|never|not|cannot|unable|fails?|without|avoid|prevent)\b|n['’]t\b",line,re.I):
        return None
    if (re.search(r"\bmodel\b", line, re.I)
            and re.search(r"\bfit (?:in|on|into) (?:the |a )?(?:graphics card|gpu|vram)\b", line, re.I)
            and re.search(r"\b(?:extra|more|larger|additional)\b", line, re.I)):
        return dict(kind="fit")
    if re.search(r"\bpackets?\b",line,re.I) and re.search(r"\b(?:network|router\w*|data|internet|file|transfer|photo|picture|image|receiv\w*|arriv\w*)\b",line,re.I):
        if re.search(r"\b(?:different|separate) (?:paths|routes)\b",line,re.I):
            return dict(kind="routes")
        if re.search(r"\b(?:back in order|reassembl\w*|put\w* .{0,24}together)\b",line,re.I):
            return dict(kind="reassemble")
        if re.search(r"\b(?:postcard|photo|picture|image)\b",line,re.I):
            return dict(kind="packets")
    steps = ordered_steps(line, beat.get("steps"))
    if steps:
        return dict(kind="steps", labels=steps)


def ease(x):
    x = max(0, min(1, x))
    return x*x*(3-2*x)


def draw(image, board, u, fit):
    from PIL import ImageDraw
    d = ImageDraw.Draw(image)

    def label(x,y,s,size=38,color=WHITE,width=785,mono=False):
        d.text((x,y),s,anchor="mm",font=fit(s,width,size,mono),fill=color)

    def box(x,y,w,h,fill=INK,edge=STROKE,r=14):
        d.rounded_rectangle((x,y,x+w,y+h),radius=r,fill=fill,outline=edge,width=3)

    if board["kind"] in ("packets","routes","reassemble"):
        packets(image,u,label,board["kind"])
    elif board["kind"]=="compare":
        unit = board["unit"]
        core = unit=="CORE"
        a,b = board["values"]
        count = max(a,b)
        cols = count if count<=12 else (count+1)//2
        pitch = min(112, 756/cols)
        x0 = 504-cols*pitch/2
        label(504,630,"ONE BLOCK  =  "+("ONE CORE" if core else "1 "+unit),35,CYAN,mono=True)
        for row,(value,color) in enumerate(((a,CYAN),(b,LIME))):
            y = 735+233*row
            name = ("core" if value==1 else "cores") if core else unit
            label(504,y,f"{value} {name}",58,color)
            h = 63 if count>12 else 107
            for i in range(cols*(2 if count>12 else 1)):
                x = x0+(i%cols)*pitch+4
                top = y+57+i//cols*(h+6)
                box(x,top,pitch-8,h,r=8)
                f = ease((u*2.7-row*.78-.61*i/count)*5) if i<value else 0
                if f>0:
                    box(x,top+h*(1-f),pitch-8,h*f,color,color,8)
    elif board["kind"]=="fit":
        # The same model pieces occupy the same space before and after the change.
        label(504,619,"EXAMPLE   /   LOADING AN AI MODEL",32,CYAN,mono=True)
        grow,move = ease((u-.23)/.25),ease((u-.46)/.24)
        label(504,733,"GPU memory",42)
        box(137,795,456+278*grow,147,edge=CYAN)
        for i in range(8):
            x = 155+88*i
            y = 817+(1-move)*187 if i>=5 else 817
            box(x,y,78,103,LIME,LIME,10)
            for k in range(3):
                d.line((x+18,y+31+k*19,x+60,y+31+k*19),"#548D54",5)
        if u<.45:
            label(355,1058,"Still outside",41,GREY,380)
            d.line((515,1058,573,1058),GREY,4)
        elif u<.70:
            label(355,1058,"More room",41,CYAN,380)
        else:
            label(504,1058,"The whole model fits",49,LIME)
    else:
        steps = board["labels"]
        for i,step in enumerate(steps):
            y = 884+(i-(len(steps)-1)/2)*203
            active = u*len(steps)>=i
            color = LIME if active else GREY
            if i:
                d.line((504,y-139,504,y-79),color,6)
                d.polygon([(485,y-93),(523,y-93),(504,y-71)],color)
            box(138,y-62,732,124,edge=color,r=22)
            label(220,y,"%02d"%(i+1),40,color,mono=True)
            label(552,y,step,54,WHITE if active else GREY,555)
            progress = ease(u*len(steps)-i)
            if progress:
                d.line((161,y+60,161+685*progress,y+60),CYAN,6)


def packets(image, u, label, mode):
    """Use a postcard analogy. Packet payloads aren't literal strips of pixels."""
    from PIL import Image, ImageDraw
    d = ImageDraw.Draw(image)
    if mode=="routes":
        label(504,630,"EXAMPLE   /   TWO POSSIBLE PATHS",32,CYAN,mono=True)
        for side,color in [(-1,CYAN),(1,LIME)]:
            path = [(191,885),(345,885+side*117),(660,885+side*117),(817,885)]
            d.line(path,color,6,joint="curve")
            for x,y in path[1:-1]:
                d.rounded_rectangle((x-48,y-32,x+48,y+32),12,INK,color,4)
                for k in range(-1,2):
                    d.rectangle((x+22*k-6,y-7,x+22*k+6,y+7),color)
            for k in range(2):
                progress = ease((u-.17*k-(.1 if side==1 else 0))/.69)*3
                if 0<progress<3:
                    i = int(progress)
                    x,y = [a+(b-a)*(progress-i) for a,b in zip(path[i],path[i+1])]
                    d.rounded_rectangle((x-28,y-20,x+28,y+20),6,color,WHITE,3)
        for x,name in [(175,"Send"),(833,"Receive")]:
            d.ellipse((x-43,842,x+43,928),INK,WHITE,5)
            d.ellipse((x-16,869,x+16,901),WHITE)
            label(x,984,name,34)
        label(504,1135,"Each packet travels separately",39)
        return

    receive = mode=="reassemble"
    label(504,630,"EXAMPLE   /   A POSTCARD IN PIECES",32,CYAN,mono=True)
    # Construct one original four-strip landscape, then move the strips independently.
    card = Image.new("RGB",(300,288),"#288BB4")
    art = ImageDraw.Draw(card)
    art.ellipse((177,25,256,104),"#FFE485")
    art.polygon([(0,141),(63,48),(179,180),(250,110),(300,150),(300,232),(0,232)],"#235578")
    art.polygon([(34,91),(63,48),(97,87),(72,80),(63,94),(53,82)],WHITE)
    art.polygon([(0,197),(60,179),(115,198),(216,120),(300,208),(300,270),(0,270)],"#1E4156")
    art.rectangle((0,209,300,288),"#2DBEBC")
    for x,y in [(45,231),(160,245),(175,264),(20,280)]:
        art.line((x,y,x+64,y),WHITE,4)
    for i in range(4):
        for x,top in ((143,681+i*110 if receive else 740+i*72),
                      (573,740+i*72 if receive else 681+i*110)):
            d.rectangle((x,top,x+299,top+71),INK,STROKE,2)
    for i in range(4):
        order = (1,3,0,2)[i] if receive else i
        f = ease((u-.08-.095*order)/.47)
        x = round(143+430*f)
        y = round((681+order*110)*(1-f)+(740+i*72)*f if receive else
                  (740+i*72)*(1-f)+(681+i*110)*f)
        piece = card.crop((0,i*72,300,i*72+72))
        image.paste(piece,(x,y))
        if (receive and f<.99) or (not receive and f>.01):
            d.rectangle((x,y,x+299,y+71),outline=WHITE,width=2)
            d.rounded_rectangle((x+6,y+8,x+64,y+63),9,INK)
            label(x+35,y+35,str(i+1),32,LIME)
    label(293,1160,"Arrival order" if receive else "One photo",40)
    label(723,1160,"Reassembled" if receive else "Small packets",40,LIME)
