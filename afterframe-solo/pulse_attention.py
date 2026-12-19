"""Attention-math shots: token pairs, tiles, round trips and running sums."""
from math import sin, cos, pi

from pulse_explain import ease
from pulse_materials import AQUA, BODY, DIE, GOLD, GUN, HOT, INK, LIME, PCB, TEAL, mix


def pairs(p,t,u):
    """Illustrative full attention, expanding one 4×4 quadrant into four."""
    grow=ease((u-.38)/.3)
    for i in range(8):
        for j in range(8):
            x=(i-1.5-grow*2)*.61
            y=(1.5-j+grow*2)*.61
            show=1 if max(i,j)<4 else ease((u-.39-.024*(max(i,j)-4)-.012*min(i,j))/.18)
            if show<=0:
                continue
            active=(int(t*4)-i-j)%10==0
            c=(LIME if active else TEAL) if max(i,j)<4 else (AQUA if active else DIE)
            z=show*(.16+.065*(1+sin(i+3*j+t*4)))
            p("case",(x,y,z/2),(.547*show,.547*show,z),c)
            p("box",(x,y,z+.01),(.325*show,.042,.016),AQUA if active else BODY)
    for i in range(8):
        if i>=4 and grow<.12:
            continue
        x=(i-1.5-2*grow)*.61
        y=(2.55+2*grow)*.61
        p("pin",(x,y,0),(.291,.291,.12),GOLD)
        p("pin",(-y,-x,0),(.291,.291,.12),GOLD)
    return (14*cos(pi*u),65+12*grow,6.8+3.61*grow,(0,0,.1))


def flow(p,t,u,kind):
    """Follow a table or a tile between the large store and a smaller workspace."""
    tiled=kind!="roundtrip"
    repeat=4 if tiled else 2
    step=min(repeat-1,int(repeat*u))
    q=repeat*u-step
    direction=-1 if not tiled and step==0 else 1
    for side in (-1,1):
        cx=2.23*side
        p("case",(cx,0,0),(3.22,3.55,.29),BODY)
        p("case",(cx,0,.16),(2.98,3.31,.072),PCB if side>0 else INK)
        for j in range(11):
            for edge in (-1,1):
                p("pin",(cx+1.49*edge,(j-5)*.291,.221),(.084,.084,.057),GOLD)
    for j in range(6):
        y=(j-2.5)*.365
        p("box",(0,y,.045),(1.32,.049,.024),GUN)
        p("box",(direction*((t*1.6+j*.11)%1-.5),y,.085),(.205,.063,.029),AQUA)
    for i in range(8):
        for j in range(8):
            x=(i-3.5)*.336
            y=(j-3.5)*.346
            selected=(i//4+2*(j//4))==step
            if tiled:
                p("case",(-2.23+x,y,.257),(.29,.29,.118),TEAL if selected else GUN)
            if tiled and not selected:
                continue
            f=ease((q-.09)/.69)
            lift=.886*sin(f*pi)
            cx=direction*mix(-2.23,2.23,f)
            px=x if not tiled else x-f*(step%2-.5)*1.344
            py=y if not tiled else y-f*(step//2-.5)*1.384
            color=GOLD if (i+j)%3 else HOT
            p("case",(cx+px,py,.437+lift),(.298,.298,.205),color if f<.98 else AQUA)
    if tiled:
        for i in range(8):
            active=i<8*u
            p("case",(2.23+(i-3.5)*.32,-1.31,.29),(.28,.276,.163),LIME if active else GUN)
            p("box",(2.23+(i-3.5)*.32,1.31,.26),(.24,.06,.058),AQUA if (i+step)%3==0 else TEAL)
    return (14*cos(u*pi),51+10*sin(u*pi),10.85,(0,0,.32))


def draw_math(image,kind,u,fit):
    from PIL import ImageDraw
    d=ImageDraw.Draw(image)
    def line(x,y,value,limit=850,color="#F0F6FF",size=38):
        d.text((x,y),value,font=fit(value,limit,size),anchor="mm",fill=color)
    if kind=="pairs":
        line(520,48,"Example  /  Full attention",color="#69F5ED",size=32)
        if u<.4:
            line(520,746,"4 tokens × 4 tokens = 16 scores")
        elif u<.68:
            line(520,746,"Double the input length")
        else:
            line(520,746,"8 tokens × 8 tokens = 64 scores",color="#C5FC74")
    elif kind=="accumulate":
        line(520,67,"Example  /  Running result",color="#69F5ED",size=32)
        line(520,746,"Adjust the weights" if u<.68 else "Keep the updated result",color="#C5FC74")
    else:
        line(275,103,"GPU memory",386,"#69F5ED")
        line(788,103,"On chip",320,"#69F5ED")
        if kind=="roundtrip":
            line(520,733,"Write all scores" if u<.5 else "Read them back")
        else:
            line(520,733,"One tile at a time" if kind=="tiles" else "Update the result",color="#C5FC74")


def accumulate(p,t,u):
    """Incoming rows contribute to a running weighted average."""
    from math import exp
    p("case",(0,0,-.12),(6.16,4.76,.22),BODY)
    p("case",(0,0,.03),(5.91,4.48,.094),INK)
    for i in range(8):
        x=(i-3.5)*.636
        mass=total=0
        for j in range(4):
            q=ease((u-.186*j)/.145)
            weight=exp(1.43*sin(i*1.27+j*2.88))*q
            total+=weight*(.88+.67*cos(i*.89+j*1.6))
            mass+=weight
            y=.163+j*.48
            p("case",(x,y,.15),(.546,.385,.137),TEAL if q==1 else GUN)
            if 0<q<1:
                p("case",(x,mix(y,-1.16,q),.476+sin(pi*q)*1.17),(.351,.285,.178),GOLD)
        h=.073+total/max(.335,mass)
        p("case",(x,-1.22,.119+h/2),(.508,.72,h),DIE)
        p("box",(x,-1.22,.132+h),(.496,.694,.029),LIME)
    return (27-54*u,49-24*u,9.52,(0,0,.46))
