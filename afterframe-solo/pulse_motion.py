"""Procedural technical shots. Units are illustrative, never benchmark measurements."""
from math import sin, cos, pi, tau
import re

from pulse_explain import ease

# The last material channel is self illumination.
INK=(.047,.082,.14,0)
BODY=(.105,.18,.26,0)
GUN=(.21,.31,.4,0)
METAL=(.52,.64,.71,0)
SILVER=(.77,.86,.92,0)
COPPER=(.91,.37,.13,0)
GOLD=(.97,.64,.21,0)
PCB=(.029,.30,.29,0)
TEAL=(.035,.52,.57,0)
DIE=(.025,.42,.56,0)
AQUA=(.21,.94,1,1)
LIME=(.75,1,.31,1)
HOT=(1,.43,.12,1)


def mix(a,b,u):
    return a+(b-a)*u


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


def plan(beats):
    attention=any(ATTENTION.search(b["line"]) for b in beats)
    for i,b in enumerate(beats):
        b["shot"]=shot(b,attention)
        if b["shot"]=="gpu" and i==len(beats)-1 and beats[0]["shot"]=="gpu":
            b["shot"]="rebuild"


def disk(p,x,y,z,d,h,c):
    p("drum",(x,y,z),(d,d,h),c)


def screw(p,x,y,z):
    p("pin",(x,y,z),(.13,.13,.06),METAL)
    for a in (.37,1.94):
        p("box",(x,y,z+.031),(.084,.019,.01),INK,a)


def memory_die(p,t,x,y,z,open_amount):
    """Expose the package substrate, bond pads, and banks below a sliding lid."""
    p("case",(x,y,z),(.71,.63,.091),BODY)
    p("case",(x,y,z+.046),(.665,.585,.011),GOLD)
    p("case",(x,y,z+.054),(.608,.524,.014),PCB)
    for i in range(12):
        for side in (-1,1):
            p("box",(x+(i-5.5)*.045,y+side*.263,z+.063),(.022,.048,.009),GOLD)
    for i in range(8):
        for j in range(6):
            a=(i-3.5)*.068
            b=(j-2.5)*.074
            q=(t*3+i*.24+j*.052)%2
            p("box",(x+a,y+b,z+.069),(.059,.064,.017),AQUA if q<.24 else DIE if i%2 else TEAL)
    p("box",(x,y,z+.081),(.56,.008,.015),LIME)
    p("case",(x+open_amount*1.25,y,z+.106+open_amount*.15),(.714,.63,.044),INK)


def footprint(p,x,y,w,h):
    """Illustrative solder lands under a lifted surface-mount package."""
    p("case",(x,y,.081),(w,h,.038),PCB)
    for i in range(8):
        for j in range(10):
            if 1<i<6 and 2<j<7:
                continue
            p("box",(x+(i-3.5)*w/9,y+(j-4.5)*h/11,.103),
              (.056*w,.049*h,.009),GOLD)


def electronics(p,t,lift,zoom):
    p("case",(0,0,0),(7.54,3.54,.12),PCB)
    p("box",(0,0,-.078),(7.46,3.46,.04),GOLD)
    p("case",(-3.85,0,.03),(.13,3.84,.93),METAL)
    for i in range(4):
        p("case",(-3.6,-1.23+i*.81,.24),(.48,.62,.34),SILVER)
    # PCIe x16 edge, 11 contacts before the key and 71 after it (one face).
    for x,n in ((-3.10,11),(-2.26,71)):
        p("box",(x+.032*(n-1),-1.91,0),(.064*n+.08,.34,.1),PCB)
        for j in range(n):
            p("box",(x+.064*j,-1.935,0),(.041,.27,.11),GOLD)
    p("key",(2.83,1.62,.23),(1.2,.46,.38),INK)
    for row in (-1,1):
        for j in range(4):
            x=2.83+(j-1.5)*.27
            p("box",(x,1.62+row*.103,.423),(.218,.16,.022),GUN)
            p("box",(x,1.62+row*.103,.437),(.156,.114,.014),INK)
    for side in (-1,1):
        for j in range(14):
            y=(j-6.5)*.216
            p("box",(side*2.08,y,.067),(2.93,.017,.01),TEAL)
            q=(t*.63+.41*j)%1
            p("box",(side*(.83+2.35*q),y,.08),(.175,.023,.013),AQUA)
        for x in (2.43,2.81,3.19):
            for j in range(7):
                y=-1.24+j*.4
                p("case",(side*x,y,.14),(.29,.32,.15),BODY)
                p("box",(side*x,y,.22),(.19,.035,.01),METAL)
        for j in range(9):
            y=(j-4)*.35
            p("pin",(side*2.07,y,.18),(.25,.25,.24),GUN)
            p("pin",(side*2.07,y,.306),(.23,.23,.02),SILVER)
            p("box",(side*2.07,y,.32),(.14,.02,.01),INK)
        for x in (-1,1):
            screw(p,x*.983,side*.874,.11)
    for i,(x,y) in enumerate([(x,s*1.32) for s in (-1,1) for x in (-.81,0,.81)]+
                             [(s*1.48,y) for s in (-1,1) for y in (-.41,.41)]):
        z=.155+lift*(.29+.08*cos(4*t+i*.72))+(zoom*1.18 if i==1 else 0)
        footprint(p,x,y,.76,.67)
        lid=ease((zoom-.52)/.38) if i==1 else 0
        if i==1:
            memory_die(p,t,x,y,z,lid)
            top=z+.13+.15*lid
        else:
            p("case",(x,y,z),(.71,.63,.126),INK)
            top=z+.066
        p("box",(x+1.25*lid,y-.224,top),(.53,.04,.008),AQUA if i==1 else TEAL)
        for j in range(3):
            p("box",(x+1.25*lid-.08,y+.12-j*.05,top),(.31-.06*j,.014,.009),GUN)
    p("case",(0,0,.161),(1.77,1.59,.18),PCB)
    p("case",(0,0,.26),(1.39,1.28,.08),SILVER)
    p("case",(0,0,.31),(1.32,1.21,.046),DIE)
    for j in range(6):
        for i in range(6):
            c=AQUA if (i+j+int(t*6))%9==0 else TEAL if i%2 else PCB
            p("box",((i-2.5)*.205,(j-2.5)*.187,.336),(.186,.168,.01),c)


def cooler(p,t,h,f,heat,gap):
    particles=p
    p=part(p,"cooler")
    p("case",(0,0,h-.19),(1.96,1.67,.24),COPPER)
    for k in (-1,1):
        for j in range(39):
            p("box",(k*(.12+j*.086),0,h+.1),(.045,3.05,.51),METAL if j%4 else GUN)
        for i in range(2):
            y=k*(1.55+i*.129)
            p("case",(0,y,h+.12),(5.7,.115,.118),COPPER)
            for s in (-1,1):
                p("case",(s*2.88,y*.81,h+.12),(.119,.68,.119),COPPER)
                if heat:
                    for m in range(3):
                        x=((t*.57+m/3+i*.16)%1)*2.8
                        particles("orb",(s*x,y,h+.16),(.31,.14,.12),HOT)
    p("armor",(0,0,f),(7.22,3.41,.29),BODY)
    for side in (-1,1):
        x=side*1.746
        p("armor",(x,0,f+.15),(3.36,3.34,.09),GUN)
        disk(p,x,0,f+.215,3.11,.065,INK)
        p("rim",(x,0,f+.31),(3.13,3.13,.185),BODY)
        p("trim",(x,0,f+.413),(3.065,3.065,.017),AQUA)
        spin=t*3.48+side*.18
        p("impeller",(x,0,f+.385),(2.945,2.945,.29),GUN,spin)
        disk(p,x,0,f+.395,.84,.21,INK)
        disk(p,x,0,f+.51,.72,.05,METAL)
        disk(p,x,0,f+.545,.61,.038,BODY)
        for j in range(3):
            a=spin+.36
            p("stripe",(x+.092*(j-1)*cos(a),.092*(j-1)*sin(a),f+.569),(.075,.22,.02),
              LIME if j==2 else AQUA,a)
        for k in (-1,1):
            for i in range(3):
                p("stripe",(side*(3.28-i*.116),k*1.13,f+.23),(.08,.51,.048),METAL,side*k*.59)
            # Captive fasteners turn and rise ahead of the shroud.
            for x in (side*.35,side*3.085):
                y=k*1.391
                turn=ease(gap*2.7)
                height=f+.264+.562*turn
                p("pin",(x,y,f+.211),(.183,.183,.034),INK)
                p("pin",(x,y,height-.126),(.069,.069,.271),GUN)
                p("pin",(x,y,height),(.158,.158,.085),SILVER)
                for angle in (.25,1.82):
                    p("box",(x,y,height+.045),(.118,.027,.009),INK,angle+turn*6.28)
            p("case",(side*1.75,1.685*k,f), (2.67,.058,.068),AQUA)
    for i in range(4):
        p("stripe",(0,.54-i*.36,f+.19),(.201,.26,.06),GUN)


def part(p,name):
    """Mark the same assembly in two shots when recording a transition."""
    return p.group(name) if hasattr(p,"group") else p


def card(p,kind,t,u):
    if kind=="vram":
        lift=ease(u*3.1)
        focus=ease((u-.32)/.68)
        electronics(part(p,"pcb"),t,lift,focus)
        return (mix(-26,12,u),mix(27,65,ease(u*2)),mix(11.35,1.56,focus),(0,-1.32*focus,.17+1.47*focus))
    if kind=="rebuild":
        gap=1-ease((u-.2)/.54)
        away=1-ease(u/.39)
        a=mix(-34,29,u)
    elif kind=="cooling":
        gap=ease(u/.49)
        away=ease((u-.72)/.28)
        a=mix(26,-26,u)
    else:
        gap=.52*sin(pi*u)**2
        away=0
        a=mix(-33,26,ease(u))
    electronics(part(p,"pcb"),t,0,0)
    cooler(p,t,.66+1.38*gap+6*away,1.21+2.94*gap+8*away,kind=="cooling",gap)
    if kind=="cooling" and gap>.12 and away<.6:
        # Rising pulses connect the hot die to the detached cooling assembly.
        for j in range(24):
            q=(t*.9+j*.579)%1
            r=(.04+.026*sin(pi*q))*gap*(1-away)
            p("orb",(.43*sin(2.4*j),.43*cos(2.4*j),.38+q*(1.38*gap)),
              (r,r,2.4*r),HOT if j%2 else GOLD)
        for j in range(36):
            q=(t*.99+j*.257)%1
            r=.046*gap*(1-away)
            p("orb",((j%2-.5)*3.48+cos(j*1.6),sin(j*1.6),1.08+1.38*gap+q*1.375*gap),
              (r,r,r*3.3),AQUA)
    width=10.27+1.6*gap-.66*sin(pi*u)
    return (a,46-24*gap+5*away+2*sin(u*tau),width,(0,0,.67+1.23*gap-1.73*away))


def crate(p,x,y,z,c):
    p("key",(x,y,z),(.81,.8,.68),c)
    for side in (-1,1):
        p("box",(x+side*.255,y,z),(.071,.81,.69),BODY)
    p("box",(x,y-.413,z),(.32,.021,.17),INK)
    p("box",(x,y-.432,z),(.21,.02,.055),LIME)


def warehouse(p,t,u):
    p("case",(0,0,-.25),(7.4,4.6,.25),BODY)
    for k in range(5):
        x=1.05*(k-2)
        for y in (.63,1.69):
            p("case",(x,y,1.52),(.109,.13,3.37),GUN)
            p("box",(x,y-.066,1.52),(.036,.012,3.24),AQUA)
    for level in range(4):
        p("case",(0,1.17,level*1.03),(4.54,1.34,.11),METAL)
        p("box",(0,.493,level*1.03),(4.54,.053,.041),GOLD)
    # Scanner gantry and three independent optical heads above the conveyor.
    for side in (-1,1):
        p("case",(-2.87,-1.32+.59*side,.81),(.141,.141,1.53),METAL)
    p("key",(-2.87,-1.32,1.64),(.49,1.53,.39),GUN)
    for j in range(3):
        p("box",(-2.87+(j-1)*.119,-2.093,1.65),(.067,.029,.16),AQUA if j==int(6*t)%3 else TEAL)
    for i in range(9):
        x=-2.87+.124*sin(t*12)
        p("box",(x,-1.32+(i-4)*.1,.88),(.012,.012,1.07),AQUA)
    for rail in (-1.83,-.82):
        p("case",(0,rail,.06),(7.2,.086,.2),METAL)
    for j in range(28):
        p("pin",((j-13.5)*.25,-1.32,.04),(.188,.188,1),GUN,0,pi/2)
        p("box",((j-13.5)*.25,-1.882,.08),(.092,.025,.048),LIME if (int(18*t)-j)%8<2 else GUN)
    reveal=ease(u/.275)
    for j in range(12):
        # The first package opens the shot. Later crates enter in shelf order.
        q=u*1.48-j*.092
        if q<0:
            continue
        x=(1.5-j%4)*1.05
        z=.46+1.03*(j//4)
        if j==0:
            progress=ease((u-.12)/.245)
            crate(p,progress*x,mix(-1.32,1.17,progress),mix(2.35,z,progress),TEAL)
        else:
            height=mix(.504,z,ease((q-.165)/.105))
            depth=mix(-1.32,1.17,ease((q-.27)/.17))
            if .14<q<.45:
                platform=ease((q-.14)/.025)*(1-ease((q-.42)/.03))
                for side in (-1,1):
                    p("box",(x+side*.26,depth,height-.362),(.117,.887*platform,.065),GOLD)
                p("box",(x,-1.32,height/2-.13),(.24,.24,max(.01,height-.42)),METAL)
            crate(p,mix(-3.25,x,ease(q/.16)),depth,height,(TEAL,GOLD,TEAL,DIE)[j%4])
    return (mix(12,-28,reveal)+51*u,mix(65,24,reveal),mix(1.7,10.36,reveal)-.64*u,
            (0,-1.32*(1-reveal),mix(2.35,1.24,reveal)))


def traffic(p,t,u):
    p("case",(0,0,0),(7.9,3.4,.15),INK)
    for side in (-1,1):
        x=side*3.58
        for y in (-1.7,1.7):
            p("box",(x,y,.6),(.26,.143,1.19),GUN)
        p("case",(x,0,1.26),(.31,3.72,.23),METAL)
        for j in range(4):
            p("box",(x,(j-1.5)*.82,1.394),(.159,.58,.051),LIME if (2*t-j*.38)%1<.63 else HOT)
    for j in range(4):
        y=(j-1.5)*.82
        direction=(-1)**j
        for k in (-1,1):
            p("box",(0,y+k*.373,.097),(7.8,.028,.02),METAL)
        for k in range(12):
            p("box",((k-5.5)*.59,y,.11),(.26,.021,.01),GUN)
        for k in range(3):
            x=direction*(7.04*((t*(.26-.029*j)+k/3+j*.26)%1)-3.52)
            p("key",(x,y,.32),(.83,.51,.41),TEAL if j%2 else GOLD)
            p("case",(x+.246*direction,y,.551),(.208,.43,.14),BODY)
            p("box",(x+.416*direction,y,.36),(.02,.35,.08),AQUA)
            for i in range(4):
                p("box",(x-.155*direction+(i-1.5)*.094,y,.547),(.042,.43,.031),GUN)
            for sx in (-1,1):
                for sy in (-1,1):
                    p("pin",(x+sx*.255,y+sy*.233,.21),(.192,.192,.094),INK,0,pi/2)
                    p("pin",(x+sx*.255,y+sy*.286,.21),(.104,.104,.018),METAL,0,pi/2)
            for s in (-1,1):
                p("box",(x-direction*.68,y+s*.137,.22),(.56,.03,.021),AQUA if j%2 else HOT)
    return (24-54*u,58+14*sin(pi*u),10.55-3.7*sin(pi*u)**2,(0,0,.15))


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


SCENES={"warehouse":warehouse,"traffic":traffic}


def chip(p,t,u):
    lift=sin(pi*u)**2
    p("case",(0,0,0),(4.9,4.9,.26),PCB)
    p("case",(0,0,.2),(4.6,4.6,.15),BODY)
    p("case",(0,0,.34),(4.32,4.32,.19),METAL)
    p("case",(0,0,.456),(3.85,3.85,.1),INK)
    for i in (-1,1):
        for j in (-1,1):
            screw(p,2*i,2*j,.45)
    # Spring contacts around the central keep-out, hinged load plate and lever.
    for j in range(28):
        for k in range(28):
            if max(abs(j-13.5),abs(k-13.5))>4:
                p("box",((j-13.5)*.124,(k-13.5)*.124,.535),(.076,.076,.088),GOLD,.32)
    for i in range(-2,3):
        for j in range(-1,2):
            p("case",(i*.19,j*.238,.546),(.127,.178,.057),GUN)
    p("pin",(0,2.24,.47),(.19,.19,2.94),GUN,pi/2,pi/2)
    p("pin",(2.26,0,.49),(.105,.105,4.27),SILVER,0,pi/2)
    p("pin",(2.04,-2.14,.49),(.105,.105,.48),SILVER,pi/2,pi/2)
    z=.69+.89*lift
    p("case",(0,0,z),(3.63,3.63,.19),PCB)
    p("case",(0,0,z+.11),(3.3,3.3,.048),INK)
    p("box",(-1.69,-1.69,z+.103),(.125,.125,.02),GOLD,.785)
    for i in range(5):
        for j in range(5):
            x,y=(i-2)*.61,(j-2)*.61
            hot=(i*3+j+int(t*7))%7
            p("case",(x,y,z+.23),(.563,.563,.144),DIE if hot>1 else TEAL)
            for k in range(4):
                p("box",(x,y+.089*k-.14,z+.307),(.42,.035,.01),AQUA if hot==0 else GUN)
    top=z+.456+1.93*lift
    p("armor",(0,0,top),(3.52,3.52,.23),SILVER)
    for i in (-1,0,1):
        p("stripe",(i*.33,0,top+.12),(.285,1.04,.02),GUN)
    return (-42+78*u,55-35*lift,10.48,(0,0,.55+1.18*lift))


def workers(p,t,u):
    # Parallel stations operate independently rather than promising a speedup.
    for i in range(3):
        x=(i-1)*2.12
        q=(t*.48+i*.34)%1
        p("case",(x,0,0),(1.86,4.1,.19),BODY)
        for k in range(15):
            p("pin",(x,(k-7)*.25,.102),(.178,.178,1.52),GUN,pi/2,pi/2)
        for side in (-1,1):
            p("case",(x+side*.78,0,1.28),(.18,.39,2.52),METAL)
        p("case",(x,0,2.52),(1.87,.94,.33),GUN)
        lower=ease((q-.3)/.13)*(1-ease((q-.55)/.13))
        p("pin",(x,0,2-.48*lower),(.4,.4,.73+.96*lower),GOLD)
        p("case",(x,0,1.67-.64*lower),(1.16,.94,.21),TEAL)
        p("box",(x,-.48,2.52),(.75,.033,.08),LIME if lower>.85 else AQUA)
        y=1.69*(1-ease(q/.29)-ease((q-.69)/.31))
        crate(p,x,y,.54,GOLD if q<.49 else TEAL)
    return (-24+48*u,28,10.5,(0,0,1.05))


def modules(p,t,u,ssd=False):
    for k in range(1 if ssd else 2):
        y=0 if ssd else (k-.5)*(2.01+.7*sin(pi*u))
        # M.2 2280 card (80 x 22 mm) or a desktop DIMM (about 133 x 31 mm).
        if ssd:
            p("case",(0,y,0),(7.54,2.20,.094),BODY)
            # M-key splits the connector into two fingers. A plated mounting
            # relief sits at the opposite end of the card.
            for start,n in ((-.96,5),(-.49,28)):
                p("box",(-3.865,start+.027*(n-1),0),(.27,.054*n,.094),PCB)
                for i in range(n):
                    p("box",(-3.876,start+.054*i,.053),(.24,.034,.018),GOLD)
            p("rim",(3.701,0,.07),(.478,.478,.036),GOLD)
            disk(p,3.701,0,.092,.322,.03,INK)
            packages=[(-2.95,1.08,SILVER),(-1.83,.77,INK),
                      (-.57,1.43,INK),(1.04,1.43,INK),(2.65,1.43,INK)]
        else:
            p("case",(0,y+.105,0),(7.7,1.55,.116),PCB)
            # A keyed 288-contact DIMM has 144 gold fingers on each face.
            for start,n in ((-3.68,69),(-.13,75)):
                p("box",(start+.025*(n-1),y-.765,0),(.05*n,.257,.108),PCB)
                for i in range(n):
                    p("box",(start+i*.05,y-.782,.061),(.033,.204,.023),GOLD)
            packages=[((i-3.5)*.877,.764,INK) for i in range(8)]
        for i,(x,w,color) in enumerate(packages):
            z=.18+sin(pi*u)**2*(.68+.37*sin(3*t-i+k))
            h=1.48 if ssd and i>=2 else 1.07
            footprint(p,x,y,w,h)
            p("case",(x,y,z),(w,h,.145),color)
            disk(p,x-w*.36,y+h*.34,z+.081,.063,.015,TEAL)
            for j in range(3):
                p("box",(x,y-.17+j*.119,z+.079),(w*(.63-j*.095),.041,.013),GUN)
            for j in range(4):
                cx=x+(.2*j-.3)*w
                p("box",(cx,y+h/2+.143,.091),(.077,.126,.055),METAL)
                p("box",(cx,y+h/2+.143,.126),(.074,.076,.026),TEAL if j else COPPER)
    return (-26+45*u,49,10.12-.88*sin(pi*u),(0,0,.3))


def glass(p,x,y,z,d,t):
    for i,c in enumerate([METAL,INK,GUN,INK,(.09,.24,.31,0),(.06,.14,.24,0),INK]):
        disk(p,x,y,z+i*.021,d*(1-i*.091),.075,c)
    # Off-axis glass reflections and an iris around a dark central opening.
    for j in range(8):
        a=tau*j/8
        p("box",(x+.193*d*cos(a),y+.193*d*sin(a),z+.168),
          (.084*d,.165*d,.012),(.085,.136,.171,0),a+.29)
    for side in (-1,1):
        p("orb",(x+.19*d*side,y+.082*d*side+.03*d*cos(t),z+.19),
          (.056*d,.115*d,.017),(.33,.64,.76,0) if side==1 else DIE,.57)


def camera(p,t,u):
    gap=sin(pi*u)**2
    for i in range(4):
        z=i*(.62+gap*.77)
        diameter=(2.88,3.36,3.5,3.73)[i]
        disk(p,0,0,z,diameter,.405,BODY)
        if i in (1,3):
            for j in range(72):
                a=tau*j/72+t*.19*(-1)**i
                p("box",(diameter*.5*cos(a),diameter*.5*sin(a),z),(.057,.088,.32),GUN,a)
        p("trim",(0,0,z+.21),(diameter,diameter,.048),GOLD if i==1 else SILVER)
        glass(p,0,0,z+.198,diameter*.87,t+i)
    return (-30+67*u,48-28*gap,8.95,(0,0,.95+1.56*gap))


def phone(p,t,u):
    gap=sin(pi*u)**2
    p("key",(0,0,0),(2.81,5.51,.29),METAL)
    p("key",(0,0,.143),(2.73,5.42,.157),BODY)
    p("key",(-.41,1.62,.26),(1.69,1.72,.23),GUN)
    for j,(x,y) in enumerate([(-.797,2.013),(-.797,1.221),(-.038,1.62)]):
        h=.4+gap*(.77+.28*cos(t+j))
        disk(p,x,y,.394,.722,.06,INK)
        glass(p,x,y,h,.713,t)
    disk(p,-.023,2.19,.4,.274,.091,SILVER)
    disk(p,-.023,2.19,.455,.198,.032,GOLD)
    disk(p,-.023,1.04,.39,.093,.074,INK)
    p("case",(1.416,.484,.033),(.044,1.16,.117),SILVER)
    p("key",(0,-2.76,.02),(.58,.027,.123),INK)
    for side in (-1,1):
        for i in range(5):
            p("pin",(side*(.56+.101*i),-2.755,.019),(.055,.055,.044),INK,0,pi/2)
    return (28-59*u,44+24*u,9.4-3.52*gap,(-.42*gap,1.49*gap,.21+.55*gap))


def battery(p,t,u):
    lift=sin(pi*u)**2
    p("case",(0,0,0),(5.63,2.98,.56),BODY)
    for k in range(8):
        x=(k%4-1.5)*1.25
        y=(k//4-.5)*1.25
        z=.96+lift*(.41+.34*sin(t*3+k))
        disk(p,x,y,z,1.135,1.97,TEAL if k%2 else DIE)
        disk(p,x,y,z+1,.977,.131,SILVER)
        disk(p,x,y,z+1.104,.44,.144,GOLD)
        p("trim",(x,y,z+1.084),(.84,.84,.03),LIME if (t*3-k)%8<1.6 else INK)
        if k<4:
            p("case",(x,0,2.21+1.38*lift),(.36,1.87,.1),COPPER)
    return (34-66*u,39,9.62,(0,0,1.28))


def laptop(p,t,u):
    p("key",(0,0,0),(6,3.85,.24),GUN)
    for j in range(5):
        for i in range(13):
            if j==0 and 4<=i<=8:
                continue
            z=.169-.051*max(0,sin(t*11-j*3-i))**6
            p("key",((i-6)*.422,j*.4-.32,z),(.371,.348,.112),INK)
    p("key",(0,-.32,.169),(2.06,.348,.112),INK)
    for side in (-1,1):
        p("pin",(side*2.08,1.834,.184),(.223,.223,.812),METAL,pi/2,pi/2)
    p("case",(0,-1.233,.131),(1.92,.999,.029),BODY)
    a=mix(.14,1.79,ease(.26+u*1.72))
    def panel(x,y,z,w,h,d,color):
        p("case",(x,1.89-y*cos(a)-z*sin(a),.22+y*sin(a)-z*cos(a)),(w,h,d),color,-pi,a)
    panel(0,1.87,0,6,3.78,.154,METAL)
    panel(0,1.87,.084,5.83,3.59,.05,INK)
    panel(0,3.697,.096,.088,.063,.029,INK)
    for i in range(27):
        h=.27+1.73*(.51+.49*sin(t*3+i*.72))*(.8+.2*cos(i*4))
        panel((i-13)*.177,.71+h/2,.132,.115,h,.021,TEAL if i%4 else AQUA)
    for i in range(3):
        panel(-1.7,3.13-i*.19,.135,1.36-i*.29,.064,.03,LIME if i==0 else GUN)
    return (-19+44*u,33-18*u,10.32,(0,.37,1.17))


def rack(p,t,u,switch=False):
    for j in range(1 if switch else 3):
        z=0 if switch else (j-1)*(1.12+.58*sin(pi*u)**2)
        p("case",(0,0,z),(6.7,2.81,1.02),GUN)
        p("case",(0,-1.39,z),(6.54,.18,.88),BODY)
        for i in range(8):
            x=(i-3.5)*.779
            q=(.5+.5*cos(t*3+i+j))**8
            if switch:
                # A row of shielded 8P8C jacks. Show all eight spring contacts.
                p("case",(x,-1.519,z),(.736,.149,.654),METAL)
                p("box",(x,-1.604,z-.022),(.616,.045,.399),INK)
                p("box",(x,-1.604,z-.23),(.259,.045,.11),INK)
                for k in range(8):
                    p("box",(x+(k-3.5)*.069,-1.63,z+.071),(.024,.022,.184),GOLD)
                for side in (-1,1):
                    p("box",(x+side*.231,-1.607,z+.246),(.103,.035,.057),
                      LIME if side==1 and q>.12 else TEAL)
            else:
                y=-1.52-1.04*q
                p("case",(x,y+.32,z),(.678,.78,.586),INK)
                p("case",(x,y-.074,z-.04),(.58,.036,.34),GUN)
                for k in range(6):
                    p("box",(x+(k-2.5)*.08,y-.098,z-.052),(.037,.034,.217),INK)
                p("box",(x,y-.091,z+.188),(.27,.044,.072),LIME if q>.12 else TEAL)
        for side in (-1,1):
            p("case",(side*3.427,-1.394,z),(.23,.081,.94),METAL)
            for dy in (-.29,.29):
                p("pin",(side*3.427,-1.445,z+dy),(.126,.126,.022),INK,0,pi/2)
    if switch:
        # A plug approaches the labelled jack, then the link indicator comes on.
        x=-1.1685
        plug=ease((u-.17)/.54)
        y=-3.43+1.79*plug
        p("case",(x,y-.235,.01),(.55,.48,.325),METAL)
        for i in range(8):
            p("box",(x+(i-3.5)*.062,y-.133,.179),(.033,.237,.016),GOLD)
        p("case",(x,y-.57,0),(.57,.343,.412),TEAL)
        for j in range(4):
            p("case",(x,y-.802-.085*j,0),(.45-.04*j,.063,.315-.03*j),TEAL)
        p("pin",(x,y-2.87,0),(.183,.183,3.8),DIE,0,pi/2)
        p("box",(x-.231,-1.64,.246),(.111,.04,.063),LIME if plug>.99 else TEAL)
    return (-23+43*u,24+9*cos(t),(9.8 if switch else 11.14),(0,-.55,0))


def clock(p,t,u):
    disk(p,0,0,0,4.34,.61,METAL)
    disk(p,0,0,.311,4.13,.14,INK)
    p("rim",(0,0,.392),(4.29,4.29,.131),GUN)
    p("pin",(0,2.28,0),(.635,.635,.37),METAL,0,pi/2)
    for i in range(60):
        a=tau*i/60
        p("box",(1.76*cos(a),1.76*sin(a),.41),(.24 if i%5==0 else .109,.038,.06),
          AQUA if i%5==0 else SILVER,a)
    for i in range(2):
        a=pi/2-tau*t/(1 if i==0 else 60)
        p("case",(.624*cos(a),.624*sin(a),.486+.065*i),(1.952,.061,.041),HOT if i==0 else LIME,a)
    disk(p,0,0,.558,.254,.082,METAL)
    return (11*sin(t*.71),44+30*u,7.36,(0,0,.28))


def sound(p,t,u,mic=False):
    if mic:
        disk(p,0,0,-1.86,2.67,.24,GUN)
        disk(p,0,0,-1.41,.4,.84,METAL)
        disk(p,0,0,-.29,1.94,1.78,BODY)
        disk(p,0,0,1.17,1.93,1.3,INK)
        for i in range(10):
            p("rim",(0,0,.667+i*.134),(1.98,1.98,.047),GUN)
        for i in range(36):
            a=i*tau/36
            p("box",(.965*cos(a),.965*sin(a),1.22),(.055,.032,1.42),GUN,a)
        disk(p,0,0,.56,2.026,.117,AQUA)
        disk(p,0,0,1.91,1.956,.185,GUN)
        p("drum",(0,-.98,-.21),(.655,.655,.24),METAL,0,pi/2)
    else:
        p("case",(0,0,0),(6.48,1.58,3.97),GUN)
        p("case",(0,-.84,0),(6.12,.17,3.47),INK)
    for j in range(39):
        if mic and abs(j-19)<8:
            continue
        x=(j-19)*.145
        h=.09+abs(1.11*sin(t*7+j*.39)+.69*sin(t*4.3-j*.17))
        p("key",(x,0 if mic else -.99,0),(.093,.093,h),AQUA if h<1.42 else LIME)
    return (18*cos(u*pi),19,8.94,(0,0,0))


SCENES.update(chip=chip, workers=workers, memory=modules, ssd=lambda *a:modules(*a,ssd=True),
              camera=camera,phone=phone,battery=battery,laptop=laptop,stack=rack,
              network=lambda *a:rack(*a,switch=True),clock=clock,signal=sound,
              microphone=lambda *a:sound(*a,mic=True))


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


SCENES.update(pairs=pairs,accumulate=accumulate,
              roundtrip=lambda p,t,u:flow(p,t,u,"roundtrip"),
              tiles=lambda p,t,u:flow(p,t,u,"tiles"))
