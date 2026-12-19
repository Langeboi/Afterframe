"""Physical analogies for Pulse. Dimensions, counts and speeds are illustrative."""
import hashlib
import time
from math import atan2, cos, hypot, pi, sin, tau

import pulse_motion
import pulse_visuals
from pulse_motion import (AQUA, BODY, COPPER, DIE, GOLD, GUN, HOT, INK, LIME, METAL,
                          PCB, SILVER, TEAL, disk, ease, mix, screw)

PACKETS=pulse_visuals.PACKET|{"postcard"}
MECHANISMS={"access","account","alert","flaw","patch","update","match","records",
            "storage","transfer","concurrent","queue","price"}
ORANGE=(1.,.34,.08,0)
CERAMIC=(.72,.8,.86,0)


def phase(u,a,b):
    return ease((u-a)/(b-a))


def rail(p,a,b,z,w,h,color):
    x,y=a
    dx,dy=b[0]-x,b[1]-y
    p("case",(x+dx/2,y+dy/2,z),(hypot(dx,dy),w,h),color,atan2(dy,dx))


def strip(p,i,x,y,z,width,angle=0):
    # A true surface on a depth-tested object. Adjacent strips share their UV edge.
    p=pulse_motion.part(p,("strip",i))
    h=width*116/640
    p("case",(x,y,z),(width+.018,h+.01,.115),BODY,angle)
    p("box",(x,y,z+.064),(width,h,.018),(*SILVER[:3],2+i),angle)


def handset(p,x,y,w,t):
    p=pulse_motion.part(p,"handset" if x>=0 else "sender")
    h=w*.725
    p("key",(x,y,-.19),(w+.79,h+.53,.39),METAL)
    p("key",(x,y,.005),(w+.74,h+.48,.098),INK)
    p("case",(x,y,.052),(w+.03,h+.04,.02),BODY)
    p("key",(x-w/2-.155,y,.075),(.11,.76,.03),GUN)
    disk(p,x-w/2-.155,y+.25,.1,.063,.029,AQUA)
    for k in (-1,1):
        p("case",(x+k*.47,y+h/2+.295,-.12),(.72,.07,.17),SILVER)
    for i in range(7):
        p("pin",(x+w/2+.388,y+(i-3)*.125,-.166),(.067,.067,.042),INK,pi/2,pi/2)
    p("box",(x+w/2+.17,y,.061),(.035,.65+.16*sin(2*t),.016),SILVER)


def parcel(p,i,x,y,z,w):
    p("armor",(x,y,z),(w+.18,w*.22+.29,.18),GOLD if i==2 else TEAL)
    strip(p,i,x,y,z+.11,w)
    for j in range(4):
        p("box",(x+(j-1.5)*.11,y-w*.107-.068,z+.103),(.077,.047,.03),LIME if i==j else INK)


def route_map(p,t,u,variant,lose=False):
    height=(1.68,2.1,1.87)[variant%3]
    for side in (-1,1):
        y=height*side
        path=[(-3.45,0),(-1.75,y),(1.75,y),(3.45,0)]
        for a,b in zip(path,path[1:]):
            rail(p,a,b,.02,.28,.14,GUN)
            rail(p,a,b,.102,.056,.04,TEAL)
        for x,_ in path[1:-1]:
            disk(p,x,y,.07,1.08,.32,INK)
            disk(p,x,y,.23,.95,.07,METAL)
            disk(p,x,y,.28,.78,.08,BODY)
            for k in range(8):
                a=tau*k/8
                p("box",(x+.34*cos(a),y+.34*sin(a),.33),(.088,.064,.033),
                  AQUA if (k-int(t*7))%8<3 else DIE,a)
            disk(p,x,y,.33,.31,.05,GOLD)
    for x in (-3.46,3.46):
        p("case",(x,0,.1),(1.24,2.6,.27),INK)
        for j in range(4):
            p("case",(x,(1.5-j)*.57,.246),(1.11,.5,.042),GUN)
    for i in range(4):
        direction=(-1)**(i+variant)
        start=(.025,.11,.29,.41)[i]
        f=phase(u,start,(.78,.61,.985,.90)[i])
        y0=(1.5-i)*.57
        y=mix(y0,direction*height,phase(f,0,.3)*(1-phase(f,.7,1)))
        x=mix(-3.46,3.46,f)
        if lose and i==2:
            # Drop this parcel in transit. It never arrives at the receiver.
            drop=phase(f,.51,.73)
            if drop>=1:
                continue
            y+=drop*1.6*direction
            z=.38+.53*sin(pi*f)-6*drop
        else:
            z=.38+.53*sin(pi*f)
        parcel(p,i,x,y,z,.93)
    return (-10+22*u,57+13*sin(pi*u),11.2,(0,0,.33))


def photo(p,t,u,kind,variant,missing,previous=None,following=None):
    if kind=="routes":
        return route_map(p,t,u,variant,following=="gap")
    if kind=="resend":
        # Sender retains a copy. A second strip travels across the gap.
        for x in (-2.32,2.32):
            handset(p,x,0,3.15,t)
            for i in range(4):
                if x<0:
                    # Keep the original in the sender. Only its copy travels.
                    strip(pulse_motion.part(p,"sender"),i,x,(1.5-i)*.571,.134,3.15)
                elif i!=2:
                    strip(p,i,x,(1.5-i)*.571,.134,3.15)
        q=phase(u,.36,.91)
        for j in range(2,17):
            v=j/18
            p("orb",(-2.32+4.64*v,-.285+1.57*sin(pi*v),.27+1.13*sin(pi*v)),(.078,)*3,
              AQUA if q>=v else GUN)
        if q>0:
            # Leave the replacement just above its slot for the final snap.
            hover=.48*q if following=="reassemble" else 0
            strip(p,2,4.64*q-2.32,-.285+1.57*sin(pi*q),.134+hover+1.47*sin(pi*q),
                  3.15,.22*sin(tau*q))
        return (15-29*u,52+19*u,11.28,(0,.28,.47))
    w=5.28
    h=w*116/640
    if kind in {"postcard","reassemble"}:
        handset(p,0,0,w,t)
    if kind=="packets":
        # A carriage scans the sheet before the individual parcels fan out.
        for side in (-1,1):
            p("case",(0,2.26*side,-.11),(6.37,.19,.19),METAL)
        x=mix(-3.03,3.03,phase(u,.02,.45))
        lift=phase(u,.43,.69)
        for side in (-1,1):
            p("case",(x,2.26*side,.19),(.5,.4,.61),BODY)
            screw(p,x,2.26*side,.51)
        p("case",(x,0,.56),(.22,4.7,.26),GUN)
        p("box",(x,0,.695),(.066,4.38,.014),AQUA)
        if not lift:
            p("box",(x+.14,0,.234),(.058,3.91,.04),LIME)
    for i in range(4):
        y=(1.5-i)*h
        x=angle=0
        z=.135
        if kind=="postcard":
            if missing and i in (1,2):
                q=phase(u,.029,.35)*(1-phase(u,.66,.97))
                x=(-1)**i*q*1.63
                z+=q*1.21
                y+=q*(1.5-i)*1.32
                angle=(-1)**i*.29*q
            elif not missing:
                z+=.36*sin(pi*u)**2
        elif kind=="packets":
            q=phase(u,.42+i*.046,.82+i*.048)
            x=(-1)**i*.62*q
            y*=1+.33*q
            z+=.4*q
            angle=.059*q*(-1)**i
        elif kind=="gap":
            y*=1.24
            if i==2:
                p("case",(0,y,-.12),(w,h,.24),BODY)
                for side in (-1,1):
                    p("box",(0,y+side*.42,.015),(w,.045,.02),HOT)
                for k in range(3):
                    disk(p,(k-1)*.39,y,.029,.162,.04,HOT if int(4*t)%3==k else COPPER)
                continue
            q=0 if previous=="routes" else 1-phase(u,.015+.124*i,.36+.14*i)
            x+=q*(-1)**i*2.15
            z+=q*1.58
            angle=q*.23
        elif previous=="resend":
            # The three delivered strips stay put while the last one seats.
            if i==2:
                q=1-phase(u,.1,.56)
                z+=q*.81
                angle=.083*sin(pi*q)
        else:
            q=1-phase(u,.035+.126*(2,0,3,1)[i],.52+.128*(2,0,3,1)[i])
            x+=q*(-1)**i*.89
            y*=1+q*.17
            z+=q*(.93+.26*i)
            angle=q*.18*(-1)**i
        strip(p,i,x,y,z,w,angle)
    if kind=="reassemble":
        return (24*(1-u),38+43*ease(u),10.28-2.32*ease(u),(0,0,.72*(1-u)))
    return (14-27*u,65-17*sin(pi*u),9.2 if kind!="gap" else 10.1,(0,0,.47))


def conveyor(p,x,y,length,t):
    p=pulse_motion.part(p,("belt",y))
    for side in (-1,1):
        p("case",(x,y+.44*side,0),(length,.091,.22),GUN)
        p("box",(x,y+.44*side,.127),(length,.031,.034),TEAL)
    n=29
    for j in range(n):
        pos=x+length*((j+.5)/n-.5)
        p("pin",(pos,y,.035),(.188,.188,.8),METAL if j%3 else GUN,0,pi/2)
        if (j-int(t*9))%7==0:
            p("box",(pos,y-.5,.07),(.13,.027,.064),AQUA)


def cartridge(p,x,y,z,color,spin=0):
    p("key",(x,y,z),(.78,.68,.39),color,spin)
    p("case",(x,y,z+.203),(.48,.39,.026),INK,spin)
    for i in range(3):
        q=(i-1)*.113
        p("box",(x-q*sin(spin),y+q*cos(spin),z+.23),(.29,.048,.03),GOLD if i==1 else SILVER,spin)


def press(p,x,y,t,h):
    for side in (-1,1):
        p("case",(x,y+side*.55,.85),(.115,.145,1.7),METAL)
        p("box",(x,y+side*.55,.91),(.142,.158,.15),GOLD)
    p("armor",(x,y,1.73),(.73,1.44,.32),BODY)
    disk(p,x,y,1.94,.5,.15,SILVER)
    disk(p,x,y,1.72-h/2,.27,h,GUN)
    p("case",(x,y,1.64-h),(.81,.77,.18),TEAL)
    for j in range(5):
        p("box",(x+(j-2)*.105,y-.729,1.73),(.073,.021,.129),AQUA if (int(t*9)-j)%5<2 else DIE)


def production(p,t,u,kind,variant):
    if kind=="queue":
        conveyor(p,0,0,7.88,t)
        # One item at the gate. Successive items stay behind it until it lifts.
        for j in range(5):
            travel=max(0,(u-.32)*6.7)-j
            x=travel*(.82 if travel<0 else 3.52)
            if x<3.6:
                cartridge(p,x,0,.355,TEAL if j%2 else ORANGE)
        rise=phase(u,.17,.33)
        for side in (-1,1):
            p("case",(.53,.58*side,.91),(.22,.19,1.74),METAL)
        p("case",(.53,0,.41+rise*1.17),(.21,1.24,.23),GOLD)
        for j in range(5):
            p("box",(.41,(j-2)*.217,.41+rise*1.17),(.037,.099,.2),AQUA if rise>.95 else HOT)
        return (-35+56*u,25+26*u,10.6-1.24*sin(pi*u),(0,0,.36))
    for j in range(3):
        y=(j-1)*1.59
        conveyor(p,0,y,7.16,t)
        if kind=="concurrent":
            v=(u*2+.036*(j if variant%2 else 0))%1
            q=phase(v,.02,.36)+phase(v,.62,.97)
            press(p,0,y,t,.23+.69*phase(v,.33,.46)*(1-phase(v,.53,.64)))
            cartridge(p,mix(-3.1,3.1,q/2),y,.368,TEAL if v<.5 else GOLD)
        else:
            for k in range(2):
                q=(u*.98+.47*k+j*.16)%1
                cartridge(p,mix(-3.15,3.15,q),y,.364,(TEAL,GOLD,DIE)[j])
    return (-22+43*u,45+17*sin(pi*u),10.37,(0,0,.57))


CAMERAS=("orbit","crane","overhead","push","reverse","reveal","tracking","low")
# Change both elevation and direction at a new angle, preserving scene time.
SEQUENCES=((0,2,7),(1,4,3),(2,7,0),(3,5,6),(4,1,2),(5,3,7),(6,2,4),(7,0,5))


def cuts_for(beat):
    if "cuts" in beat:
        return beat["cuts"]
    return [beat["cut_at"]] if beat.get("cut_at") is not None else []


def camera_moves(cuts,duration):
    """Keep the saved cut times as narration cues. Travel for up to 2.2 seconds."""
    bounds=[0,*cuts,1]
    for left,cue,right in zip(bounds,bounds[1:],bounds[2:]):
        half=min(1.1/duration,.48*(cue-left),.48*(right-cue))
        yield cue-half,cue,cue+half


def camera_offsets(variant,index,q,el):
    sweep=sin(pi*q)
    # Pan and tilt are relative to the component's own animated camera.
    return (
        (-30+54*q,9*sweep,1.08-.15*q,0),
        (16-27*q,-19+39*q,.91+.19*q,.022*sweep),
        (-17+31*q,78-el+6*sweep,1.1-.18*q,0),
        (19-31*q,10-17*q,1.13-.29*q,.04*(1-q)),
        (31-58*q,9-20*q,1+.11*sweep,0),
        (-24+32*q,-12+23*q,.84+.29*q,-.041*(1-q)),
        (9-20*q,-7+17*sweep,1.02-.14*sweep,.063*(2*q-1)),
        (-27+36*q,24-el+10*q,1.03-.11*q,.035*sweep),
    )[SEQUENCES[variant][index]]


def camera(params,variant,u,cuts,focus=0,duration=6):
    az,el,width,target=params
    bounds=[0,*cuts,1]
    def pose(i):
        return camera_offsets(variant,i,phase(u,bounds[i],bounds[i+1]),el)

    # Both paths use the same live subject pose. Ease the camera offsets in
    # 3D so the moving parts, lighting and focus keep advancing through a cue.
    for i,(start,cue,end) in enumerate(camera_moves(cuts,duration)):
        if start<u<end:
            weight=phase(u,start,end)
            offsets=tuple(mix(a,b,weight) for a,b in zip(pose(i),pose(i+1)))
            break
    else:
        offsets=pose(sum(u>=mark for mark in cuts))
    pan,rise,zoom,travel=offsets
    x,y,z=target
    offset=(travel+.085*focus)*width
    return az+pan,max(13,min(86,el+rise)),width*zoom,(x+offset,y,z)


def focus_offset(view,action):
    """Pan partway with the moving subject, keeping its destination in frame."""
    if view=="resend":
        return 2*phase(action,.36,.91)-1
    if view=="routes":
        return 2*phase(action,.2,.86)-1
    if view=="packets":
        return (2*phase(action,.02,.45)-1)*(1-phase(action,.45,.72))
    if view in ("flaw","patch","account","queue","match","access"):
        return (2*phase(action,.06,.65)-1)*(1-phase(action,.65,.95))
    return 0


def position(view,u):
    return {"macro":.36+.24*u,"assembly":.5+.5*ease(u),"inspect":.21+.08*u}.get(view,u)


def capture(stage,beat,t,u,variant):
    view=beat["visual"]
    action=pulse_visuals.progress(beat,u)
    def rig(params):
        az,el,width,target=camera(params,variant,u,cuts_for(beat),focus_offset(view,action),
                                  beat["end"]-beat["start"])
        # A top view hides front-panel connectors and turns a screen edge-on.
        if beat.get("shot") in ("network","stack","laptop","microphone","signal") and view in (
                beat["shot"],"macro","assembly"):
            az=max(-49,min(49,az))
            el=min(38,el)
        if view in ("postcard","records","gpu","reassemble"):
            width*=1.08
        return az,el,width,target
    if view in PACKETS:
        stage.print_image(pulse_visuals.landscape())
        params=photo(stage.put,t,action,view,variant,beat.get("missing"),
                     beat.get("continues"),beat.get("leads_to"))
    elif view in {"queue","transfer","concurrent"}:
        params=production(stage.put,t,action,view,variant)
    elif view in MECHANISMS:
        params=mechanism(stage.put,t,action,view,beat.get("socket_variant",variant))
    else:
        return pulse_motion.capture(stage,beat["shot"],t,position(view,u),view,rig)
    return stage.capture(*rig(params))


def framing(samples):
    """Reward movement within the safe area. Penalize clipped and empty shots."""
    import numpy as np
    images=np.array([np.asarray(img) for img in samples],dtype=float)/255
    alpha=images[:,:,:,3]
    border=alpha.copy()
    border[:,4:-4,5:-5]=0
    size=alpha.mean(axis=(1,2))
    movement=np.abs(np.diff(images,axis=0)).mean(axis=(1,2,3))
    return float(1-abs(size-.31).mean()-5*border.mean(axis=(1,2)).max()
                 -max(0,.12-size.min())*3+np.minimum(movement,.085).mean()*1.7)


def sample_count(seconds,frames,deadline):
    if not deadline:
        return 9
    remaining=deadline-time.monotonic()-240
    cost=max(.001,seconds)*max(1,frames)*1.3
    return max(1,min(9,int(remaining/cost)))


def prepare(stage,beats,edition,deadline,frames,detail):
    """Audition complete angles at scene landmarks before encoding the final take."""
    stats=dict(scenes=0,previews=0,moves=0,samples=1)
    for beat in beats:
        beat.pop("motion",None)
    if stage is None:
        return stats
    start=time.monotonic()
    recent=[]
    for beat in beats:
        visual=beat["visual"]
        if visual not in PACKETS|MECHANISMS:
            kind=beat["shot"]
            if visual not in (kind,"macro","assembly","inspect") or (
                kind not in pulse_motion.SCENES and kind not in ("gpu","cooling","vram","rebuild")):
                continue
        length=beat["end"]-beat["start"]
        cuts=cuts_for(beat)
        moves=list(camera_moves(cuts,length))
        # Check framing along the path, including the intermediate angle.
        marks=sorted({.04,.24,.5,.76,.96,beat.get("action_at",.42)}
                     |{u for move in moves for u in move})
        seed=hashlib.blake2s((edition+beat["line"]).encode()).digest()
        candidates=[]
        for variant in sorted(range(len(CAMERAS)),key=seed.__getitem__):
            elapsed=time.monotonic()-start
            cost=elapsed/max(1,stats["previews"])
            if deadline and time.monotonic()+240+cost*frames*1.3>=deadline:
                break
            samples=[]
            for u in marks:
                img=capture(stage,beat,beat["start"]+length*u,u,variant)
                samples.append(img.resize((80,61),2))
                stats["previews"]+=1
            score=framing(samples)+.09*seed[variant]/255
            if variant in recent[-3:]:
                score-=.14
            candidates.append((score,variant))
        score,variant=max(candidates,default=(None,seed[0]%4))
        beat["motion"]=dict(variant=variant,score=round(score,3) if score is not None else None,
                            cameras=[CAMERAS[k] for k in SEQUENCES[variant][:1+len(cuts)]],
                            move_windows_s=[[round(beat["start"]+u*length,3) for u in move]
                                            for move in moves],
                            previews=len(candidates)*len(marks))
        recent.append(variant)
        stats["scenes"]+=1
        stats["moves"]+=len(moves)
    if detail and stats["previews"]:
        stats["samples"]=sample_count((time.monotonic()-start)/stats["previews"],frames,deadline)
    return stats


def shutter(stage,count,fps,draw):
    """Sample a single geometry layer, leaving text and scenery sharp."""
    from PIL import Image
    if count==1:
        return draw(0)
    if getattr(stage,"accumulates",False) is True:
        # Sum the samples in linear HDR on the GPU and read back once.
        stage.begin(count)
        try:
            for i in range(count):
                stage.light_sample(i,count)
                draw((i/(count-1)-.5)*.42/fps)
        finally:
            stage.light_sample(0,1)
        return stage.finish()
    result=None
    for i in range(count):
        dt=(i/(count-1)-.5)*.42/fps
        stage.light_sample(i,count)
        image=draw(dt).convert("RGBa")
        result=image if i==0 else Image.blend(result,image,1/(i+1))
    stage.light_sample(0,1)
    return result.convert("RGBA")


def exposure(stage,beat,t,u,count,fps):
    length=beat["end"]-beat["start"]
    variant=beat["motion"]["variant"]
    def draw(dt):
        q=max(0,min(1,u+dt/length))
        return capture(stage,beat,t+(q-u)*length,q,variant)
    return shutter(stage,count,fps,draw)


def sockets(p,t,u,kind,variant):
    # The scanner locates a vacant socket. Only the patch sequence fills it.
    tools=p
    if kind in ("flaw","patch"):
        p=pulse_motion.part(p,"sockets")
    target=7+variant%2
    tx=1.2*(target%5-2)
    p("key",(0,0,-.21),(6.79,4.17,.43),PCB)
    for side in (-1,1):
        for x in (-3.15,3.15):
            screw(p,x,side*1.83,.05)
        for k in range(25):
            x=(k-12)*.215
            p("box",(x,side*1.93,.017),(.11,.29,.033),GOLD)
    for j in range(15):
        x,y=(j%5-2)*1.2,(j//5-1)*1.16
        p("case",(x,y,.062),(1.05,.96,.123),INK)
        for side in (-1,1):
            for i in range(-2,3):
                p("box",(x+i*.155,y+side*.424,.13),(.082,.154,.07),METAL)
        if j==target and kind!="storage":
            for k in range(4):
                a=k*pi/2
                p("box",(x+.416*sin(a),y+.416*cos(a),.18),(.798,.045,.066),
                  HOT if kind=="patch" or u>.45 else GUN,-a)
        elif kind=="storage":
            q=phase(u,j*.041,.37+j*.041)
            if q>0:
                cartridge(p,x,y,.33+(1-q)*2.67,TEAL if j<10 else GOLD,(1-q)*pi/2)
        else:
            cartridge(p,x,y,.33,BODY)
    p=tools
    if kind=="flaw":
        x=mix(-3.13,tx,phase(u,.03,.45))+1.68*phase(u,.46,.64)
        for side in (-1,1):
            p("case",(x,side*2.08,.42),(.54,.44,.89),METAL)
        p("case",(x,0,.91),(.25,4.51,.19),GUN)
        p("box",(x,0,1.016),(.076,4.36,.017),AQUA if u<.45 else HOT)
        if u>.43:
            d=1.37+.69*phase(u,.43,.98)
            p("trim",(tx,0,1.11),(d,d,.047),HOT)
    elif kind=="patch":
        reach=phase(u,0,.38)
        placed=phase(u,.36,.67)
        opening=phase(u,.64,.78)
        x=mix(-2.39,tx,reach)
        z=1.72-1.39*placed
        cartridge(p,x,0,z,TEAL)
        arm=z+.46+1.68*phase(u,.74,.98)
        p("case",(x,0,arm),(1.18,.49,.21),SILVER)
        disk(p,x,0,arm+.37,.27,.68,GUN)
        for side in (-1,1):
            p("case",(x+side*(.446+.12*opening),0,arm-.246),(.105,.44,.54),GUN)
        for i in range(6):
            p("box",(x+(i-2.5)*.136,-.255,arm),(.096,.018,.062),AQUA if i<6*placed else INK)
        if opening:
            # Release the gripper and ripple the status indicators outwards.
            for j in range(15):
                dx,dy=(j%5-2)*1.2-tx,(j//5-1)*1.16
                if phase(u,.67,.98)*4.2>=hypot(dx,dy):
                    p("box",(tx+dx,dy,.578),(.32,.048,.03),AQUA)
    return (-24+42*u,47+18*u,10.45-1.37*sin(pi*u),(0,0,.56))


def documents(p,t,u,kind,variant):
    if kind=="account":
        # A badge feeds through a reader, revealing masked credential dots.
        y=mix(-.83,.31,phase(u,.04,.56))
        p("key",(0,y,0),(6,3.56,.24),BODY)
        p("key",(-1.6,y,.144),(2.14,2.72,.1),DIE)
        disk(p,-1.6,y+.37,.245,.87,.19,SILVER)
        p("key",(-1.6,y-.57,.256),(1.62,.73,.19),SILVER)
        for j in range(3):
            p("case",(1,y+.91-.43*j,.15),(2.77-.37*j,.133,.071),METAL)
        for j in range(7):
            disk(p,-.17+.39*j,y-.76,.185,.21,.115,GOLD if u>.45+j*.06 else INK)
        x=mix(-3.14,3.14,phase(u,.02,.78))
        p("key",(x,0,.62),(.21,4.64,.21),GUN)
        p("box",(x,0,.738),(.068,4.41,.03),AQUA)
        return (-22+31*u,56+15*u,9.52,(0,0,.15))
    search=kind=="match"
    for j in range(15 if search else 4):
        if search:
            x,y,z=(j%5-2)*1.37,(j//5-1)*1.69,0
            w=1.09
        else:
            q=phase(u,.1*j,.56+.1*j)
            x,y,z=(j-1.5)*1.52*q,.58*q*cos(j),.25*j
            w=3.12
        selected=(j==8 and u>.55) if search else j==3
        # The top sheet rises clear as the file opens. Hold it for the payoff.
        rise=phase(u,.54,.91) if selected and not search else 0
        z+=rise*.88
        angle=0 if search else (j-1.5)*.11*sin(pi*u)-rise*.16
        sheet=pulse_motion.part(p,"document") if j==(8 if search else 3) else p
        def page(dx,dy,dz):
            return x+dx*cos(angle)-dy*sin(angle),y+dx*sin(angle)+dy*cos(angle),z+dz
        sheet("case",page(0,0,0),(w,w*1.31,.119),CERAMIC if selected else GUN,angle)
        sheet("box",page(-w*.2,w*.435,.071),(w*.43,w*.098,.029),TEAL if selected else GOLD,angle)
        for k in range(6):
            sheet("box",page(0,(.194-k*.123)*w,.07),(w*(.76-.1*((j+k)%3)),w*.047,.026),BODY,angle)
    if search:
        q=phase(u,.01,.68)
        x,y=-2.74+4.11*q,1.57*sin(tau*q)
        p("rim",(x,y,.45),(2.05,2.05,.235),GOLD)
        rail(p,(x+.66,y-.66),(x+1.69,y-1.69),.45,.29,.25,METAL)
        p("trim",(x,y,.59),(1.93,1.93,.04),AQUA)
    else:
        p("key",(0,-.21,-.19),(6.8,4.85,.18),COPPER)
        p("case",(-1.96,2.24,-.19),(2.36,.66,.17),GOLD)
    return (18-31*u,63+9*u,10.94,(0,0,.36))


def mechanism(p,t,u,kind,variant):
    if kind in {"flaw","patch","storage"}:
        return sockets(p,t,u,kind,variant)
    if kind in {"records","match","account"}:
        return documents(p,t,u,kind,variant)
    if kind=="access":
        # Keep the lock closed. A credentials story need not imply successful entry.
        p("rim",(1.16,.83,.03),(2.63,2.63,.37),METAL)
        p("key",(1.16,-.51,0),(3.8,2.9,.61),TEAL)
        p("key",(1.16,-.51,.31),(3.63,2.68,.047),BODY)
        disk(p,1.16,-.37,.35,1.22,.079,GOLD)
        disk(p,1.16,-.37,.4,.52,.057,INK)
        p("box",(1.16,-.69,.404),(.25,.68,.061),INK)
        x=-3.27+1.62*phase(u,.07,.87)
        y=-1.52+1.11*phase(u,.04,.46)
        p("rim",(x,y,.63),(1.49,1.49,.27),GOLD)
        p("case",(x+1.59,y,.63),(1.96,.28,.21),GOLD)
        for dx in (1.83,2.39):
            p("box",(x+dx,y-.18,.63),(.25,.51,.21),GOLD)
        return (26-48*u,46+22*u,10.34,(0,0,.27))
    if kind=="alert":
        vertices=[(0,2.42),(-2.91,-2.14),(2.91,-2.14),(0,2.42)]
        for i,(a,b) in enumerate(zip(vertices,vertices[1:])):
            rail(p,a,b,0,.48,.26,GUN)
            for k in range(16):
                q=(k+.5)/16
                disk(p,mix(a[0],b[0],q),mix(a[1],b[1],q),.19,.243,.122,HOT if q+i<3.3*u else INK)
        z=.26+.5*sin(pi*u)**2
        p("key",(0,.14,z),(.49,1.81,.41),ORANGE)
        disk(p,0,-1.28,z,.51,.41,GOLD)
        return (-26+48*u,49+27*u,9.27,(0,0,.27))
    if kind=="update":
        for i in range(3):
            z=i*.244-.52
            p("key",(0,0,z),(4.9,3.91,.21),GUN if i==1 else BODY)
            for k in range(11):
                p("box",((k-5)*.31,-1.962,z),(.22,.038,.071),AQUA if k<10*u else INK)
        for i in range(42):
            a=pi/2-tau*i/42
            p("box",(1.67*cos(a),1.67*sin(a),.15),(.183,.168,.184),AQUA if i<42*u else TEAL,a)
        z=.41+1.31*(1-phase(u,.19,.81))
        p("case",(0,.38,z),(.37,1.62,.28),SILVER)
        for side in (-1,1):
            rail(p,(0,-.99),(.78*side,-.23),z,.35,.28,SILVER)
        return (27-48*u,34+37*u,8.48,(0,0,.36))
    # Price without asserting currency, scale, or direction of change.
    angle=.58*sin(3*pi*u)*(1-.83*u)
    def tag(x,y,z):
        return x*cos(angle)-y*sin(angle),2.18+y*cos(angle)+x*sin(angle),z
    p("key",tag(0,-2.68,0),(3.41,4.23,.26),GOLD,angle)
    disk(p,*tag(0,-1.08,.14),.57,.119,BODY)
    for k in range(19):
        p("box",tag((k-9)*.138,-3.23,.14),(.034+.024*(k*k%5),1.63,.051),INK,angle)
    p("case",tag(0,-.48,.33),(.149,1.26,.14),METAL,angle)
    disk(p,0,2.18,.36,.41,.19,SILVER)
    return (25-46*u,49+22*u,9.26,(0,0,.16))
