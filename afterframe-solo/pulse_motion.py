"""Choose and capture procedural technical shots. Units are illustrative, never benchmark measurements."""
from math import sin, cos, pi
import re

from pulse_explain import ease  # noqa: F401  Re-exported for pulse_flow and pulse_scenes.
from pulse_materials import (AQUA, BODY, COPPER, DIE, GOLD, GUN, HOT, INK, LIME, METAL, PCB, SILVER, TEAL,  # noqa: F401
                             mix, part)
from pulse_hardware import (battery, camera, card, chip, clock, disk, laptop, modules,  # noqa: F401
                            phone, rack, screw, sound, traffic, warehouse, workers)
from pulse_attention import accumulate, draw_math, flow, pairs
import pulse_models
import pulse_parts
import pulse_rigs


ROBOT=re.compile(r"\b(?:robots?|robotic\w*|robot arms?|humanoids?|pick[ -]and[ -]place|"
                 r"automated (?:factory|factories|assembly|warehouses?))\b",re.I)
ATTENTION=re.compile(r"\b(?:flash[ -]?attention|full attention|dense attention|self[ -]attention|attention scores)\b",re.I)


def shot(beat,attention=False):
    line=beat["line"].lower()
    if attention or ATTENTION.search(line):
        if ("full attention" in line or "dense attention" in line) and "token" in line and (
                "double" in line or "doubling" in line or "quadratic" in line):
            return "pairs"
        if re.search(r"\b(tiles?|tiling|blocks?)\b",line):
            if re.search(r"\b(running (result|sum|total)|partial result)\b",line):
                return "accumulate"
            if re.search(r"\b(on[ -]chip|flash[ -]?attention|sram)\b",line):
                return "tiles"
        if "scores" in line and "memory" in line and "writ" in line and "read" in line:
            return "roundtrip"
    if ROBOT.search(line):
        return "robot"
    if re.search(r"\b(warehouse|storage shelves|shelves)\b",line):
        if re.search(r"\b(travel|traffic|trips|transfer|back and forth)\b",line):
            return "traffic"
        return "warehouse"
    if re.search(r"\b(video memory|vram|gddr\d*)\b",line):
        return "vram"
    if re.search(r"\b(bandwidth|data transfer|data traffic)\b",line):
        return "traffic"
    if re.search(r"\b(parallel|independent tasks)\b",line) and re.search(r"\b(workers|tasks|cores|processors)\b",line):
        return "workers"
    if beat["art"]=="gpu" and re.search(r"\b(cooling|heat|fans|cooler|heatsink|pipes)\b",line):
        return "cooling"
    return beat["art"]


# Precise demonstrations that a story model should not replace.
EXACT={"pairs","tiles","accumulate","roundtrip","robot","warehouse","traffic","workers","cooling","vram","rebuild"}
STORY={}


def story_shot(b,spec):
    """Use the edition's own model when the writer chose it for this scene."""
    step=b.get("model")
    if not spec or not isinstance(step,dict) or step.get("scene") not in pulse_models.SCENES:
        return None
    if pulse_models.step_for(spec,step["scene"]) is None:
        return None
    if b["shot"] in EXACT or pulse_parts.device(b["line"])==b["shot"]:
        return None
    kind="story:"+step["scene"]
    SCENES[kind]=pulse_models.scene_function(spec,step["scene"])
    STORY[kind]=(spec,step["scene"])
    return kind


def plan(beats,story=None):
    attention=any(ATTENTION.search(b["line"]) for b in beats)
    for i,b in enumerate(beats):
        b["shot"]=shot(b,attention)
        if b["shot"]=="gpu" and i==len(beats)-1 and beats[0]["shot"]=="gpu":
            b["shot"]="rebuild"
        b["shot"]=story_shot(b,story) or b["shot"]


def capture(stage,kind,t,u,view=None,camera=None):
    p=stage.put
    if kind in ("gpu","cooling","vram","rebuild"):
        params=card(p,kind,t,u)
    else:
        fn=SCENES.get(kind)
        if fn is None:
            return None
        params=fn(p,t,u)
    if view in ("macro","inspect","assembly"):
        az,el,width,target=params
        if view=="macro":
            params=(az-20,el+6,width*.61,target)
        elif view=="inspect":
            params=(0,84,width,target)
        else:
            params=(az+18,el-8,width*(.82+.24*u),target)
    return stage.capture(*(camera(params) if camera else params))


def reference(kind,t,u):
    """Use the same part coordinates as the assembly, including moving parts."""
    if kind=="ssd":
        z=.18+sin(pi*u)**2*(.68+.37*sin(3*t))
        return "M.2 SSD",(-2.95,0,z+.079)
    if kind=="memory":
        y=-.5*(2.01+.7*sin(pi*u))
        return "RAM module",(-1.6,y-.78,.067)
    if kind=="stack":
        y=-1.52-1.04*(.5+.5*cos(t*3+4+1))**8
        return "Drive bay",(.3895,y-.1,0)
    if kind=="phone":
        z=.4+sin(pi*u)**2*(.77+.28*cos(t))
        return "Phone camera",(-.797,2.013,z+.2)
    if kind=="gpu":
        z=1.21+2.94*.52*sin(pi*u)**2
        return "Graphics card",(-1.746,0,z+.55)
    if kind=="robot":
        return "Gripper",pulse_rigs.gripper(t,u)
    if kind in STORY:
        return pulse_models.label(*STORY[kind],t,u)
    return {
        "network":("Ethernet port",(-1.1685,-1.63,.02)),
        "battery":("Battery pack",(0,-1.49,.14)),
        "laptop":("Trackpad",(0,-1.233,.15)),
        "camera":("Lens barrel",(0,-1.44,0)),
        "microphone":("Mic grille",(0,-.97,1.22)),
    }.get(kind)


def annotate(image,stage,kind,t,u,fit):
    """Tie one brief, readable annotation to a moving component at a time."""
    from PIL import Image,ImageDraw
    if kind in ("pairs","tiles","accumulate","roundtrip"):
        draw_math(image,kind,u,fit)
        return
    if kind=="cooling":
        start,end=.28,.756
        anchor=(-1.8,-1.67,.78+1.38*ease(u/.49))
        text="Heat pipes"
    elif kind=="vram":
        start,end=.1,.61
        focus=ease((u-.32)/.68)
        anchor=(0,-1.32,.285+ease(u*3.1)*(.29+.08*cos(4*t+.72))+focus*1.18)
        text="Memory chip"
    elif kind=="chip":
        start,end=.25,.74
        anchor=(0,-1.19,.535)
        text="Socket contacts"
    elif kind=="warehouse":
        start,end=.56,.975
        anchor=(1.58,.74,1.43)
        text="Stored data"
    elif kind=="traffic":
        start,end=.12,.92
        phase=(t*.26+1/3)%1
        if not .25<phase<.75:
            return
        anchor=(7.04*phase-3.52,-1.23,.54)
        text="Data in transit"
    elif kind=="rebuild":
        start,end=.045,.379
        anchor=(0,0,.37)
        text="Graphics processor"
    else:
        label=reference(kind,t,u)
        if not label:
            return
        text,anchor=label
        start,end=.16,.46
    if not start<u<end:
        return
    x,y=stage.project(anchor)
    if not 22<=x<=1058 or not 22<=y<=802:
        return
    alpha=ease((u-start)/.058)*ease((end-u)/.053)
    if kind=="traffic":
        alpha*=ease((phase-.25)/.08)*ease((.75-phase)/.08)
    overlay=Image.new("RGBA",image.size)
    d=ImageDraw.Draw(overlay)
    right=kind in ("cooling","vram","rebuild")
    top=kind not in ("cooling","rebuild")
    cx,cy=(760 if right else 267),(77 if top else 742)
    f=fit(text,328,36)
    half=round(f.getlength(text)/2)+26
    elbow=cx-half-29 if right else cx+half+29
    aqua="#63EBF9"
    for width,color in ((7,"#0B202A"),(3,aqua)):
        d.line([(x,y),(elbow,cy),(cx,cy)],color,width,joint="curve")
    radius=13+round(3*sin(6*t))
    d.ellipse((x-radius,y-radius,x+radius,y+radius),"#081622",aqua,3)
    d.ellipse((x-5,y-5,x+5,y+5),"#D0FF88")
    d.rounded_rectangle((cx-half,cy-36,cx+half,cy+36),14,fill="#0A1B2A",outline=aqua,width=2)
    d.text((cx,cy),text,font=f,anchor="mm",fill="#F4F9FF")
    if alpha<1:
        overlay.putalpha(overlay.getchannel("A").point(lambda a:round(a*alpha)))
    image.paste(overlay,(0,0),overlay)


SCENES={"warehouse":warehouse,"traffic":traffic,"robot":pulse_rigs.robot}


SCENES.update(chip=chip, workers=workers, memory=modules, ssd=lambda *a:modules(*a,ssd=True),
              camera=camera,phone=phone,battery=battery,laptop=laptop,stack=rack,
              network=lambda *a:rack(*a,switch=True),clock=clock,signal=sound,
              microphone=lambda *a:sound(*a,mic=True))


SCENES.update(pairs=pairs,accumulate=accumulate,
              roundtrip=lambda p,t,u:flow(p,t,u,"roundtrip"),
              tiles=lambda p,t,u:flow(p,t,u,"tiles"))
