"""Story models: a 3D model designed for one edition's subject. Units are illustrative.

The local writer describes the subject in a small, constrained format: named
parts from a kit of shapes, where each part sits relative to another, and one
action per illustrated scene. This module checks the description, lays the
parts out, animates them on the scene clock and draws them with the same
renderer as the hand-built shots. Anything it cannot use is dropped, and an
unusable description leaves the scene on its ordinary shot.

    {"subject": "solid-state battery cell", "label": "Solid electrolyte", "focus": "electrolyte",
     "parts": [{"name": "casing", "shape": "block", "size": "wide", "color": "body",
                "on": "ground", "side": "top", "count": 1, "arrange": "single"}, ...],
     "scenes": [{"scene": "mechanism", "action": "lift", "part": "lid", "target": ""}, ...]}
"""
from functools import lru_cache
from math import ceil, cos, pi, sin, sqrt, tau
import json
import re

from pulse_explain import ease
from pulse_materials import (AQUA, BODY, COPPER, DIE, GOLD, GUN, HOT, INK, LIME, METAL, PCB, SILVER, TEAL,
                             mix, part as group)

SCENES=("opening","context","mechanism","evidence","limits","takeaway")
WHITE=(.86,.92,.96,0)
CERAMIC=(.72,.8,.86,0)
COLORS={"body":BODY,"gun":GUN,"metal":METAL,"silver":SILVER,"copper":COPPER,"gold":GOLD,"pcb":PCB,
        "teal":TEAL,"die":DIE,"ink":INK,"white":WHITE,"ceramic":CERAMIC,"aqua":AQUA,"lime":LIME,"hot":HOT}
# Medium size of each shape as width (x), depth (y) and height (z).
SHAPES={"block":(1.4,1.,.6),"slab":(1.6,1.2,.12),"board":(2.4,1.5,.1),"chip":(.8,.8,.16),
        "cylinder":(.8,.8,1.),"disc":(1.2,1.2,.12),"ring":(1.2,1.2,.18),"fan":(1.,1.,.22),
        "sphere":(.7,.7,.7),"light":(.26,.26,.26),"screen":(1.6,.12,1.),"panel":(1.4,.08,1.),
        "cell":(.45,.45,.9),"tower":(1.,.8,1.6),"packet":(.32,.32,.2),"pipe":(1.6,.18,.18),
        "key":(.9,.35,.25)}
SIZES={"tiny":(.35,.35,.35),"small":(.6,.6,.6),"medium":(1,1,1),"large":(1.6,1.6,1.6),
       "wide":(2.,1.2,.8),"tall":(.9,.9,2.2),"flat":(1.3,1.3,.3)}
SIDES=("top","front","back","left","right","inside","around","below")
ARRANGE=("single","row","grid","stack","ring")
ACTIONS={
    "reveal":"the part's copies appear one after another",
    "lift":"the part and everything on it rise to show what is underneath or inside",
    "open":"the part slides back like a lid to show what is inside",
    "spin":"the part turns continuously, like a fan, disk or rotor",
    "glow":"the part lights up and pulses, showing activity, heat or a signal",
    "flow":"small packets travel from the part to the target, showing data, power or heat moving",
    "move_to":"the part moves onto the target",
    "grow":"the part gets larger, showing more capacity or size",
    "shrink":"the part gets smaller, showing miniaturisation or less of something",
    "explode":"every part separates by layer, showing how the model is built",
    "assemble":"separated layers come together into the finished model",
    "isolate":"everything except the part dims, focusing attention on it",
}
NEEDS_TARGET={"flow","move_to"}
LIMITS=dict(parts=14,instances=360,name=24,label=28,subject=60)


class Invalid(ValueError):
    pass


def design_schema():
    """Ollama structured output. Enums keep every value inside the kit."""
    text={"type":"string"}
    piece=dict(type="object",additionalProperties=False,
               required=["name","shape","size","color","on","side","count","arrange"],
               properties=dict(name=text,shape=dict(type="string",enum=list(SHAPES)),
                               size=dict(type="string",enum=list(SIZES)),
                               color=dict(type="string",enum=list(COLORS)),on=text,
                               side=dict(type="string",enum=list(SIDES)),
                               count=dict(type="integer",minimum=1,maximum=12),
                               arrange=dict(type="string",enum=list(ARRANGE))))
    step=dict(type="object",additionalProperties=False,required=["scene","action","part","target"],
              properties=dict(scene=dict(type="string",enum=list(SCENES)),
                              action=dict(type="string",enum=list(ACTIONS)),part=text,target=text))
    return dict(type="object",additionalProperties=False,required=["subject","label","focus","parts","scenes"],
                properties=dict(subject=text,label=text,focus=text,
                                parts=dict(type="array",items=piece,minItems=3,maxItems=LIMITS["parts"]),
                                scenes=dict(type="array",items=step,minItems=1,maxItems=3)))


PROMPT=("Design one simple 3D model that shows the physical subject or mechanism of this story, "
        "for an animated explainer. Use 4 to 12 named parts built from the listed shapes. "
        "Put the largest part on the ground and place every other part relative to a named part "
        "with side top, front, back, left, right, inside, around or below. Use count and arrange for "
        "repeated parts such as cells, chips, servers or blades. Keep names short, lowercase and unique. "
        "Then pick one to three scenes that the model illustrates best and give each one action on a named "
        "part. flow and move_to need a target part. Actions: "
        +"; ".join(f"{k}: {v}" for k,v in ACTIONS.items())+
        ". Choose colours from the list: metal and silver for metal, pcb and gold for circuit boards, "
        "copper for wiring, aqua, lime and hot only for small glowing parts. The model is a generic "
        "illustration, never a specific product. Do not add text, logos or people. The label names the "
        "focus part in up to 28 characters.")


def clean_name(value):
    return re.sub(r"[^a-z0-9 _-]","",str(value).lower()).strip()[:LIMITS["name"]]


def validate(spec):
    """Return a cleaned copy of a writer's description or raise Invalid."""
    if not isinstance(spec,dict):
        raise Invalid("The model description is not an object.")
    parts=[]
    names=set()
    for raw in (spec.get("parts") or [])[:LIMITS["parts"]]:
        if not isinstance(raw,dict):
            continue
        name=clean_name(raw.get("name",""))
        # "ground" is the floor every root part stands on, never a part of its own.
        if not name or name=="ground" or name in names or raw.get("shape") not in SHAPES:
            continue
        names.add(name)
        try:
            count=max(1,min(12,int(raw.get("count",1))))
        except (TypeError,ValueError):
            count=1
        parts.append(dict(name=name,shape=raw["shape"],
                          size=raw.get("size") if raw.get("size") in SIZES else "medium",
                          color=raw.get("color") if raw.get("color") in COLORS else "body",
                          on=clean_name(raw.get("on","ground")) or "ground",
                          side=raw.get("side") if raw.get("side") in SIDES else "top",
                          count=count,arrange=raw.get("arrange") if raw.get("arrange") in ARRANGE else "single"))
    if len(parts)<3:
        raise Invalid("The model needs at least three usable parts.")
    # Attach unknown or circular parents to the ground.
    parent={p["name"]:p["on"] for p in parts}
    for p in parts:
        seen={p["name"]}
        node=p["on"]
        while node in parent and node not in seen:
            seen.add(node)
            node=parent[node]
        if p["on"] not in parent or node in seen:
            p["on"]="ground"
            parent[p["name"]]="ground"
    if not any(p["on"]=="ground" for p in parts):
        parts[0]["on"]="ground"
    if instances(parts)>LIMITS["instances"]:
        raise Invalid("The model repeats too many parts.")
    focus=clean_name(spec.get("focus",""))
    if focus not in names:
        focus=next(p["name"] for p in parts if p["on"]!="ground") if any(p["on"]!="ground" for p in parts) else parts[0]["name"]
    scenes=[]
    used=set()
    for raw in spec.get("scenes") or []:
        if not isinstance(raw,dict) or raw.get("scene") not in SCENES or raw["scene"] in used:
            continue
        action=raw.get("action")
        name=clean_name(raw.get("part",""))
        target=clean_name(raw.get("target",""))
        if action not in ACTIONS:
            continue
        if action in ("explode","assemble") and name not in names:
            name=parts[0]["name"]
        if name not in names:
            continue
        if action in NEEDS_TARGET and (target not in names or target==name):
            continue
        used.add(raw["scene"])
        scenes.append(dict(scene=raw["scene"],action=action,part=name,target=target if action in NEEDS_TARGET else ""))
        if len(scenes)==3:
            break
    if not scenes:
        raise Invalid("The model has no usable scene action.")
    subject=re.sub(r"\s+"," ",str(spec.get("subject",""))).strip()[:LIMITS["subject"]] or parts[0]["name"]
    label=re.sub(r"\s+"," ",str(spec.get("label",""))).strip()[:LIMITS["label"]] or focus.title()
    return dict(subject=subject,label=label,focus=focus,parts=parts,scenes=scenes)


def instances(parts):
    """Total drawn copies, with children repeated on every copy of their parent."""
    by={p["name"]:p for p in parts}
    @lru_cache(maxsize=None)
    def copies(name):
        p=by[name]
        return p["count"]*(1 if p["on"]=="ground" or p["on"] not in by else copies(p["on"]))
    return sum(copies(p["name"]) for p in parts)


def dims(p):
    w,d,h=SHAPES[p["shape"]]
    a,b,c=SIZES[p["size"]]
    return w*a,d*b,h*c


def spread(n,arrange,w,d,h):
    """Offsets for repeated copies around the slot centre."""
    if n==1:
        return [(0,0,0)]
    if arrange in ("single","row"):
        return [((i-(n-1)/2)*w*1.15,0,0) for i in range(n)]
    if arrange=="stack":
        return [(0,0,i*(h*1.25+.03)) for i in range(n)]
    if arrange=="ring":
        r=max(w,d)*max(.9,n/tau*1.2)
        return [(r*cos(i*tau/n),r*sin(i*tau/n),0) for i in range(n)]
    cols=ceil(sqrt(n))
    rows=ceil(n/cols)
    return [((i%cols-(cols-1)/2)*w*1.15,(i//cols-(rows-1)/2)*d*1.15,0) for i in range(n)]


def footprint(offsets,w,d,h):
    xs=[o[0] for o in offsets]
    ys=[o[1] for o in offsets]
    zs=[o[2] for o in offsets]
    return max(xs)-min(xs)+w,max(ys)-min(ys)+d,max(zs)-min(zs)+h


class Model:
    """Laid-out copies of every part, ready to animate."""
    def __init__(self,spec):
        self.spec=spec
        self.parts={p["name"]:p for p in spec["parts"]}
        self.children={}
        for p in spec["parts"]:
            if p["on"]!=p["name"]:
                self.children.setdefault(p["on"],[]).append(p["name"])
        self.copies=[]  # dict(name, center, size, depth, parent index, hidden)
        roots=self.children.get("ground",[])
        cursor=0.
        boxes=[]
        for name in roots:
            p=self.parts[name]
            w,d,h=dims(p)
            offsets=spread(p["count"],p["arrange"],w,d,h)
            fw,fd,fh=footprint(offsets,w,d,h)
            boxes.append((name,offsets,(w,d,h),fw))
        total=sum(b[3] for b in boxes)+.5*(len(boxes)-1)
        cursor=-total/2
        for name,offsets,(w,d,h),fw in boxes:
            cx=cursor+fw/2
            cursor+=fw+.5
            self._place(name,[(cx+o[0],o[1],h/2+o[2]) for o in offsets],(w,d,h),None,0)
        self._normalize()

    def _place(self,name,centers,size,parent,depth,hidden=False,container=None,lineage=()):
        p=self.parts[name]
        lineage=lineage+(name,)
        for center in centers:
            index=len(self.copies)
            self.copies.append(dict(name=name,center=center,size=size,depth=depth,parent=parent,hidden=hidden,
                                    shape=p["shape"],color=COLORS[p["color"]],side=p["side"],
                                    container=container if hidden else None))
            # A part never sits on itself or on one of its own descendants.
            kids=[kid for kid in self.children.get(name,[]) if kid not in lineage]
            by_side={}
            for kid in kids:
                by_side.setdefault(self.parts[kid]["side"],[]).append(kid)
            for side,names in by_side.items():
                for slot,kid in enumerate(names):
                    inner=hidden or side=="inside"
                    box=self.copies[index]["container"] if hidden else index if side=="inside" else None
                    self._attach(kid,index,side,slot,len(names),depth+1,inner,box,lineage)

    def _attach(self,name,index,side,slot,slots,depth,hidden,container=None,lineage=()):
        host=self.copies[index]
        hx,hy,hz=host["center"]
        hw,hd,hh=host["size"]
        p=self.parts[name]
        w,d,h=dims(p)
        # Flat parts stand up against a face, like a panel on a rack front.
        if side in ("front","back") and h<d:
            d,h=h,d
        elif side in ("left","right") and h<w:
            w,h=h,w
        offsets=spread(p["count"],p["arrange"],w,d,h)
        fw,fd,fh=footprint(offsets,w,d,h)
        if side in ("top","below","inside"):
            room=(hw*.9/slots,hd*.9,hh*.8 if side=="inside" else 99)
        elif side in ("front","back"):
            room=(hw*.9/slots,99,hh*.95)
        elif side in ("left","right"):
            room=(99,hd*.9/slots,hh*.95)
        else:
            room=(99,99,hh*1.2)
        k=min(1,room[0]/fw,room[1]/fd,room[2]/fh)
        w,d,h=w*k,d*k,h*k
        offsets=[(x*k,y*k,z*k) for x,y,z in offsets]
        fw,fd,fh=fw*k,fd*k,fh*k
        lane=(slot-(slots-1)/2)
        if side=="top":
            base=(hx+lane*hw*.9/slots,hy,hz+hh/2+h/2)
        elif side=="below":
            base=(hx+lane*hw*.9/slots,hy,hz-hh/2-fh+h/2)
        elif side=="inside":
            base=(hx+lane*hw*.9/slots,hy,hz-hh/2+h/2+hh*.08)
        elif side=="front":
            base=(hx+lane*hw*.9/slots,hy-hd/2-fd/2-.02,hz-fh/2+h/2)
        elif side=="back":
            base=(hx+lane*hw*.9/slots,hy+hd/2+fd/2+.02,hz-fh/2+h/2)
        elif side=="left":
            base=(hx-hw/2-fw/2-.04,hy+lane*hd*.9/slots,hz-fh/2+h/2)
        elif side=="right":
            base=(hx+hw/2+fw/2+.04,hy+lane*hd*.9/slots,hz-fh/2+h/2)
        else:
            r=max(hw,hd)/2+max(w,d)*.8
            n=p["count"]
            centers=[(hx+r*cos(i*tau/n+lane),hy+r*sin(i*tau/n+lane),hz) for i in range(n)]
            self._place(name,centers,(w,d,h),index,depth,hidden,container,lineage)
            return
        # Centre the group of copies on the slot, offsets grow from the first copy.
        mx=sum(o[0] for o in offsets)/len(offsets)
        my=sum(o[1] for o in offsets)/len(offsets)
        centers=[(base[0]+x-mx,base[1]+y-my,base[2]+z) for x,y,z in offsets]
        self._place(name,centers,(w,d,h),index,depth,hidden,container,lineage)

    def _normalize(self):
        lo=[min(c["center"][i]-c["size"][i]/2 for c in self.copies) for i in range(3)]
        hi=[max(c["center"][i]+c["size"][i]/2 for c in self.copies) for i in range(3)]
        span=max(hi[0]-lo[0],(hi[1]-lo[1])*1.1,(hi[2]-lo[2])*1.3,.1)
        k=max(.35,min(3.,4.6/span))
        cx,cy=(lo[0]+hi[0])/2,(lo[1]+hi[1])/2
        for c in self.copies:
            x,y,z=c["center"]
            c["center"]=((x-cx)*k,(y-cy)*k,(z-lo[2])*k)
            c["size"]=tuple(v*k for v in c["size"])
        self.lo=[(lo[0]-cx)*k,(lo[1]-cy)*k,0]
        self.hi=[(hi[0]-cx)*k,(hi[1]-cy)*k,(hi[2]-lo[2])*k]
        self.depth=max(c["depth"] for c in self.copies)
        # A cutaway lifts hidden contents just clear of their container and
        # slides the parts covering it out of the way.
        self.rise={}
        self.covers=set()
        for box in {c["container"] for c in self.copies if c["container"] is not None}:
            host=self.copies[box]
            top=host["center"][2]+host["size"][2]/2
            inner=[c for c in self.copies if c["container"]==box]
            bottom=min(c["center"][2]-c["size"][2]/2 for c in inner)
            self.rise[box]=top-bottom+.06
            for i,c in enumerate(self.copies):
                if c["parent"]==box and c["side"]=="top" and not c["hidden"]:
                    self.covers|=self.subtree_of(i)
        span=max(.4,max(c["center"][2]+c["size"][2]/2+self.rise.get(c["container"],0)
                        for c in self.copies))
        self.reach=span

    def subtree_of(self,index):
        chosen={index}
        for i,c in enumerate(self.copies):
            if c["parent"] in chosen:
                chosen.add(i)
        return chosen

    def view(self,step=None):
        w=self.hi[0]-self.lo[0]
        d=self.hi[1]-self.lo[1]
        h=max(self.hi[2],self.reach)
        if step and step["action"] in ("explode","assemble"):
            h+=self.depth*.6
        if step and step["action"]=="lift":
            h+=1.
        return -22,26,max(4.,w*1.6,d*1.9,h*2.3),(0,-.1*d,h*.45)

    def subtree(self,name):
        """Copy indices of a part and everything attached to it."""
        chosen={i for i,c in enumerate(self.copies) if c["name"]==name}
        changed=True
        while changed:
            changed=False
            for i,c in enumerate(self.copies):
                if i not in chosen and c["parent"] in chosen:
                    chosen.add(i)
                    changed=True
        return chosen

    def pose(self,step,t,u):
        """Per-copy (center, size, colour, spin, visible scale) at scene progress u."""
        action=step["action"] if step else None
        q=ease((u-.16)/.5)
        moving=self.subtree(step["part"]) if step else set()
        own={i for i,c in enumerate(self.copies) if step and c["name"]==step["part"]}
        if action in ("lift","open","explode"):
            expose=q
        elif action=="assemble":
            expose=1-q
        elif any(self.copies[i]["hidden"] for i in own|{self._target(step)}-{None}):
            # Acting on a hidden part opens a cutaway at the start of the scene.
            expose=ease(u/.22)
        else:
            expose=0.
        poses=[]
        for i,c in enumerate(self.copies):
            x,y,z=c["center"]
            scale=1.
            color=c["color"]
            spin=0.
            # Parts inside another stay hidden until something opens the host.
            shown=1.
            if c["hidden"]:
                shown=expose
                z+=expose*self.rise.get(c["container"],0)
            elif i in self.covers and expose and not (action=="lift" and i in moving):
                y+=expose*(self.hi[1]-self.lo[1])*.9
                z+=expose*.2
            if action=="lift" and i in moving and not c["hidden"]:
                z+=q*(c["size"][2]*1.4+.55)
            elif action=="open" and i in moving and not c["hidden"] and i not in self.covers:
                y+=q*(self.hi[1]-self.lo[1])*.85
                z+=q*.25
            elif action in ("explode","assemble"):
                level=c["depth"]*(q if action=="explode" else 1-q)
                z+=level*.6
            elif action=="spin" and i in own:
                spin=t*3.2*ease(u/.15)
            elif action=="glow" and i in own:
                pulse=.55+.45*sin(6*t)
                color=tuple(mix(a,b,q*pulse) for a,b in zip(color[:3],AQUA[:3]))+(q*pulse,)
            elif action=="grow" and i in moving:
                k=1+.6*q
                x,y,z=self._scaled((x,y,z),own,i,k)
                scale=k
            elif action=="shrink" and i in moving:
                k=1-.45*q
                x,y,z=self._scaled((x,y,z),own,i,k)
                scale=k
            elif action=="isolate" and i not in moving:
                color=tuple(mix(a,b,.85*q) for a,b in zip(color[:3],INK[:3]))+(color[3]*(1-q),)
            elif action=="isolate" and i in own:
                z+=q*.18
                color=tuple(mix(a,b,.25*q) for a,b in zip(color[:3],AQUA[:3]))+(max(color[3],.25*q),)
            elif action=="move_to" and i in moving:
                tx,ty,tz=self.top(step["target"])
                bx,by,bz=self.copies[min(own)]["center"]
                k=ease((u-.18)/.52)
                bottom=bz-self.copies[min(own)]["size"][2]/2
                dx,dy,dz=tx-bx,ty-by,tz-bottom
                x,y,z=x+dx*k,y+dy*k,z+dz*k+sin(pi*k)*.8
            if action=="reveal" and i in moving:
                n=max(1,len(own))
                order=sorted(own).index(i) if i in own else n-1
                shown*=ease((u-.12-.5*order/n)/.16)
            poses.append(((x,y,z),tuple(v*scale for v in c["size"]),color,spin,shown))
        return poses

    def _target(self,step):
        if not step or not step.get("target"):
            return None
        return next((i for i,c in enumerate(self.copies) if c["name"]==step["target"]),None)

    def _scaled(self,point,own,i,k):
        cx,cy,cz=self.copies[min(own)]["center"]
        base=cz-self.copies[min(own)]["size"][2]/2
        x,y,z=point
        return cx+(x-cx)*k,cy+(y-cy)*k,base+(z-base)*k

    def top(self,name):
        rows=[c for c in self.copies if c["name"]==name]
        x=sum(c["center"][0] for c in rows)/len(rows)
        y=sum(c["center"][1] for c in rows)/len(rows)
        return x,y,max(c["center"][2]+c["size"][2]/2 for c in rows)

    def anchor(self,step,t,u):
        name=self.spec["focus"]
        poses=self.pose(step,t,u)
        for c,(center,size,_,_,shown) in zip(self.copies,poses):
            if c["name"]==name and shown>.5:
                return center[0],center[1],center[2]+size[2]/2
        return None


def shape(p,kind,center,size,color,spin,t):
    """Draw one copy. Sizes are full width, depth and height."""
    x,y,z=center
    w,d,h=size
    if kind=="block":
        p("case",center,size,color,spin)
    elif kind=="slab":
        p("box",center,size,color,spin)
    elif kind=="board":
        p("case",center,size,color,spin)
        p("box",(x,y-d*.46,z+h*.52),(w*.8,d*.06,h*.1),GOLD,spin)
    elif kind=="chip":
        p("case",(x,y,z-h*.12),(w,d,h*.76),INK,spin)
        p("case",(x,y,z+h*.34),(w*.62,d*.62,h*.18),color if color[3] else DIE,spin)
        for side in (-1,1):
            p("box",(x+side*w*.53,y,z-h*.3),(w*.06,d*.8,h*.12),GOLD,spin)
    elif kind=="cylinder" or kind=="disc":
        p("drum",center,size,color,spin)
        p("trim",(x,y,z+h*.5),(w*1.01,d*1.01,min(.05,h*.2)),METAL if color!=METAL else SILVER,spin)
    elif kind=="ring":
        p("rim",center,size,color,spin)
    elif kind=="fan":
        p("rim",center,(w,d,h),GUN,0)
        p("impeller",(x,y,z+h*.05),(w*.9,d*.9,h*.8),color,spin+t*5)
        p("drum",(x,y,z+h*.3),(w*.22,d*.22,h*.5),INK)
    elif kind in ("sphere","light"):
        p("orb",center,size,color if kind=="sphere" else (*color[:3],1),spin)
    elif kind=="screen":
        p("case",center,size,GUN,spin)
        p("box",(x,y-d*.52,z+h*.02),(w*.88,d*.05,h*.78),(*AQUA[:3],.55) if not color[3] else color,spin)
    elif kind=="panel":
        p("box",center,size,color,spin)
    elif kind=="cell":
        p("drum",center,(w,d,h*.94),color,spin)
        p("drum",(x,y,z+h*.49),(w*.42,d*.42,h*.08),SILVER,spin)
        p("trim",(x,y,z+h*.2),(w*1.02,d*1.02,h*.06),COPPER,spin)
    elif kind=="tower":
        blades=max(2,min(6,round(h/.28)))
        for i in range(blades):
            bz=z-h/2+(i+.5)*h/blades
            p("case",(x,y,bz),(w,d,h/blades*.9),color,spin)
            p("box",(x-w*.32,y-d*.51,bz),(w*.08,d*.02,h/blades*.25),LIME if (i+int(t*2))%3 else AQUA,spin)
    elif kind=="packet":
        p("case",center,size,color,spin)
    elif kind=="pipe":
        p("drum",center,(d,h,w),color,pi/2,pi/2)
    elif kind=="key":
        p("key",center,size,color,spin)
    else:
        p("case",center,size,color,spin)


def draw(p,model,step,t,u):
    """Emit the model for one scene and return the camera parameters."""
    poses=model.pose(step,t,u)
    shared=group(p,"story")
    lo,hi=model.lo,model.hi
    margin=.45
    shared("case",(0,0,-.07),(hi[0]-lo[0]+2*margin,hi[1]-lo[1]+2*margin,.12),BODY)
    shared("trim",(0,0,-.012),(min(hi[0]-lo[0],hi[1]-lo[1])+margin,min(hi[0]-lo[0],hi[1]-lo[1])+margin,.02),
           (*AQUA[:3],.35))
    for c,(center,size,color,spin,shown) in zip(model.copies,poses):
        k=max(1e-3,shown)
        shape(shared,c["shape"],center,tuple(v*k for v in size),color,spin,t)
    if step and step["action"]=="flow":
        stream(group(p,"flow"),model,step,t,u)
    return model.view(step)


def stream(p,model,step,t,u):
    """Packets travel in a gentle arc from the part to the target."""
    sx,sy,sz=model.top(step["part"])
    tx,ty,tz=model.top(step["target"])
    span=((tx-sx)**2+(ty-sy)**2)**.5
    lift=.35+.25*span
    density=ease((u-.12)/.2)
    for i in range(6):
        phase=(t*.45+i/6)%1
        if i/6>density:
            continue
        x=mix(sx,tx,phase)
        y=mix(sy,ty,phase)
        z=mix(sz,tz,phase)+sin(pi*phase)*lift+.08
        fade=min(1,phase/.12,(1-phase)/.12)
        p("case",(x,y,z),(.18*fade,.18*fade,.12*fade),(*AQUA[:3],1))


@lru_cache(maxsize=8)
def compile_spec(text):
    return Model(json.loads(text))


def build(spec):
    return compile_spec(json.dumps(spec,sort_keys=True))


def step_for(spec,scene):
    return next((s for s in spec["scenes"] if s["scene"]==scene),None)


def scene_function(spec,scene):
    model=build(spec)
    step=step_for(spec,scene)
    def capture(p,t,u):
        return draw(p,model,step,t,u)
    return capture


def label(spec,scene,t,u):
    model=build(spec)
    point=model.anchor(step_for(spec,scene),t,u)
    return (spec["label"],point) if point else None
