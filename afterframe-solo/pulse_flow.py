"""Carry recognizable objects across Pulse cuts using their 3D poses."""
from math import pi, sin, tau

import pulse_scenes as scenes
from pulse_motion import ease, mix


# Only join actions that tell a coherent story in this order.
PHOTO_EDITS={("postcard","packets"),("packets","routes"),("packets","gap"),
             ("routes","gap"),("routes","reassemble"),("gap","resend"),
             ("resend","reassemble")}
CARDS={"gpu","cooling","vram","rebuild"}
DEVICES={"chip","ssd","memory","camera","laptop","phone","battery","stack","network","clock"}


def connection(a,b):
    left,right=a["visual"],b["visual"]
    if (left,right) in PHOTO_EDITS:
        return "photo"
    if (left,right)==("flaw","patch"):
        return "socket"
    if {left,right}=={"records","match"}:
        return "document"
    if {left,right}<={"queue","concurrent","transfer"}:
        return "conveyor"
    if left in ("macro","assembly","inspect"):
        left=a["shot"]
    if right in ("macro","assembly","inspect"):
        right=b["shot"]
    if left in CARDS and right in CARDS:
        return "graphics card"
    if left==right and left in DEVICES:
        return "device"
    if left.startswith("story:") and right.startswith("story:"):
        return "device"
    return "wipe"


def plan(beats,stills=None):
    """Time each move around the speech boundary, without retiming audio."""
    for b in beats:
        for field in ("join","continues","leads_to","socket_variant"):
            b.pop(field,None)
    for i,(a,b) in enumerate(zip(beats,beats[1:]),1):
        kind=connection(a,b)
        if (stills and i in stills) or "phrase" in (a["visual"],b["visual"]):
            kind="dissolve"
        limit=min(a["end"]-a["start"],b["end"]-b["start"])*.18
        half=min(limit,{"wipe":.32,"dissolve":.16}.get(kind,.58))
        b["join"]={"kind":kind,"half":half}
        if kind=="photo":
            a["leads_to"]=b["visual"]
            b["continues"]=a["visual"]
        elif kind=="socket":
            # The repair arm must land on exactly the socket the scanner found.
            a["socket_variant"]=b["socket_variant"]=a.get("set_seed",0)%2
    return [b["join"]["kind"] for b in beats[1:]]


def window(beats,i,t):
    """Locate a handoff without relying on the previous frame being cached."""
    for j in (i,i+1):
        if 0<j<len(beats) and "join" in beats[j]:
            half=beats[j]["join"]["half"]
            dt=t-beats[j]["start"]
            if abs(dt)<half:
                return j,(dt/half+1)/2
    return None


class Pose:
    """Record named assemblies with the same interface as the live EGL stage."""
    def __init__(self,stage,beat,t):
        self.parts={}
        self.plain=self.group(None)
        self.print_image=stage.print_image
        u=max(0,min(1,(t-beat["start"])/(beat["end"]-beat["start"])))
        self.view=scenes.capture(self,beat,t,u,beat["motion"]["variant"])

    @property
    def put(self):
        return self

    def group(self,name):
        rows=self.parts.setdefault(name,[])
        def emit(mesh,pos,size,color,spin=0,tilt=0,turn=(0,0,0,1)):
            rows.append((mesh,pos,size,color,spin,tilt,turn))
        return emit

    def __call__(self,*args):
        self.plain(*args)

    def capture(self,azimuth,elevation,width,target):
        return azimuth,elevation,width,target


def vector(a,b,q):
    return tuple(mix(x,y,q) for x,y in zip(a,b))


def turn(a,b,q):
    return a+((b-a+pi)%tau-pi)*q


def orientation(a,b,q):
    """Normalized blend of two quaternions along the shorter arc."""
    if sum(x*y for x,y in zip(a,b))<0:
        b=tuple(-v for v in b)
    v=vector(a,b,q)
    n=sum(x*x for x in v)**.5 or 1
    return tuple(x/n for x in v)


def move(stage,a,b,q,lift):
    mesh,pos,size,color,spin,tilt,quat=a
    x,y,z=vector(pos,b[1],q)
    stage.put(mesh,(x,y,z+lift),vector(size,b[2],q),vector(color,b[3],q),
              turn(spin,b[4],q),turn(tilt,b[5],q),orientation(quat,b[6],q))


def withdraw(stage,rows,q,raise_up):
    # Move tools up and away from the work surface. Retract scenery behind it.
    scale=1-q
    if scale<.001:
        return
    for mesh,(x,y,z),size,color,spin,tilt,quat in rows:
        stage.put(mesh,(x*scale,y*scale,z*scale+(6 if raise_up else -3)*q),
                  tuple(v*scale for v in size),color,spin,tilt,quat)


def bridge(stage,a,b,t,fraction):
    """Render one depth-tested scene with one camera and a single copy of each shared part."""
    source=Pose(stage,a,t)
    dest=Pose(stage,b,t)
    kind=b["join"]["kind"]
    q=ease(fraction)
    shared=set()
    for name,rows in source.parts.items():
        other=dest.parts.get(name,())
        if name is None and kind!="device":
            continue
        if len(rows)!=len(other) or any(x[0]!=y[0] for x,y in zip(rows,other)):
            continue
        shared.add(name)
        step=q
        lift=0
        if isinstance(name,tuple) and name[0]=="strip":
            # Keep each slice paired with its own image coordinates. The four
            # travel on slightly staggered paths, never swapping identities.
            step=ease((fraction-name[1]*.036)/.892)
            lift=(.41+.09*name[1])*sin(pi*step)
        for old,new in zip(rows,other):
            move(stage,old,new,step,lift)
    if not shared:
        raise ValueError("Connected Pulse shots have no shared parts")
    for pose,progress in ((source,fraction),(dest,1-fraction)):
        for name,rows in pose.parts.items():
            if name not in shared:
                withdraw(stage,rows,ease(progress/.68),name=="cooler" or kind=="socket")
    az,el,w,center=source.view
    az2,el2,w2,center2=dest.view
    # Pull back slightly to make space for the moving pieces.
    return stage.capture(mix(az,az2,q),mix(el,el2,q),mix(w,w2,q)*(1+.08*sin(pi*q)),
                         vector(center,center2,q))


def exposure(stage,a,b,t,count,fps):
    def draw(dt):
        clock=t+dt
        q=max(0,min(1,.5+.5*(clock-b["start"])/b["join"]["half"]))
        return bridge(stage,a,b,clock,q)
    return scenes.shutter(stage,count,fps,draw)
