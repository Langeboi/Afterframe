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

    if board["kind"]=="compare":
        unit = board["unit"]
        core = unit=="CORE"
        a,b = board["values"]
        count = max(a,b)
        cols = count if count<=12 else (count+1)//2
        pitch = min(112, 756/cols)
        x0 = 504-cols*pitch/2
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
        grow,move = ease((u-.23)/.25),ease((u-.46)/.24)
        label(504,733,"GPU memory",42)
        box(137,795,456+278*grow,147,edge=CYAN)
        for i in range(8):
            x = 155+88*i
            y = 817+(1-move)*187 if i>=5 else 817
            box(x,y,78,103,LIME,LIME,10)
            for k in range(3):
                d.line((x+18,y+31+k*19,x+60,y+31+k*19),"#548D54",5)
    elif board["kind"]=="steps":
        # Bring each spoken step into focus, without a second progress display.
        steps=board["labels"]
        marks=board.get("marks") or [i/len(steps) for i in range(len(steps))]
        active=max((i for i,mark in enumerate(marks) if u>=mark),default=0)
        for i,step in enumerate(steps):
            y=884+(i-(len(steps)-1)/2)*185
            f=ease((u-marks[i]+.03)/.12)
            color=CYAN if i==active else STROKE
            if i:
                d.line((504,y-124,504,y-61),color,5)
            box(180,y-60,648,120,edge=color,r=22)
            label(504,y+8*(1-f),step,52,WHITE if i==active else GREY,589)
