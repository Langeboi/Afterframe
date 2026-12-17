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


def shot(beat):
    line=beat["line"].lower()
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
    for i,b in enumerate(beats):
        b["shot"]=shot(b)
        if b["shot"]=="gpu" and i==len(beats)-1 and beats[0]["shot"]=="gpu":
            b["shot"]="rebuild"


def disk(p,x,y,z,d,h,c):
    p("drum",(x,y,z),(d,d,h),c)


def screw(p,x,y,z):
    p("pin",(x,y,z),(.13,.13,.06),METAL)
    for a in (.37,1.94):
        p("box",(x,y,z+.031),(.084,.019,.01),INK,a)


def electronics(p,t,lift,zoom):
    p("case",(0,0,0),(7.54,3.54,.12),PCB)
    p("box",(0,0,-.078),(7.46,3.46,.04),GOLD)
    p("case",(-3.85,0,.03),(.13,3.84,.93),METAL)
    for i in range(4):
        p("case",(-3.6,-1.23+i*.81,.24),(.48,.62,.34),SILVER)
    for x,n in ((-3.1,14),(-2.01,53)):
        p("box",(x+.032*(n-1),-1.91,0),(.064*n+.08,.34,.1),PCB)
        for j in range(n):
            p("box",(x+.064*j,-1.935,0),(.041,.27,.11),GOLD)
    p("key",(2.83,1.62,.23),(1.2,.46,.38),INK)
    for j in range(8):
        p("box",(2.35+.138*j,1.62,.43),(.09,.24,.02),GUN)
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
        p("case",(x,y,.08),(.76,.67,.03),GOLD)
        p("case",(x,y,z),(.71,.63,.126),INK)
        p("box",(x,y-.224,z+.066),(.53,.04,.008),AQUA if i==1 else TEAL)
        for j in range(3):
            p("box",(x-.08,y+.12-j*.05,z+.066),(.31-.06*j,.014,.009),GUN)
        for j in range(6):
            p("box",(x-.24+j*.098,y,z-.073),(.045,.65,.045),GOLD)
    p("case",(0,0,.161),(1.77,1.59,.18),PCB)
    p("case",(0,0,.26),(1.39,1.28,.08),SILVER)
    p("case",(0,0,.31),(1.32,1.21,.046),DIE)
    for j in range(6):
        for i in range(6):
            c=AQUA if (i+j+int(t*6))%9==0 else TEAL if i%2 else PCB
            p("box",((i-2.5)*.205,(j-2.5)*.187,.336),(.186,.168,.01),c)


def cooler(p,t,h,f,heat):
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
                        p("orb",(s*x,y,h+.16),(.31,.14,.12),HOT)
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
            screw(p,side*.35,k*1.435,f+.23)
            p("case",(side*1.75,1.685*k,f), (2.67,.058,.068),AQUA)
    for i in range(4):
        p("stripe",(0,.54-i*.36,f+.19),(.201,.26,.06),GUN)


def card(p,kind,t,u):
    if kind=="vram":
        lift=ease(u*3.1)
        focus=ease((u-.32)/.68)
        electronics(p,t,lift,focus)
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
        gap=.34*sin(pi*u)**2
        away=0
        a=mix(-33,26,ease(u))
    electronics(p,t,0,0)
    cooler(p,t,.66+1.38*gap+6*away,1.21+2.94*gap+8*away,kind=="cooling")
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
    width=10.27+1.08*gap-.66*sin(pi*u)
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
            crate(p,mix(-3.25,x,ease(q/.16)),mix(-1.32,1.17,ease((q-.27)/.17)),
                  mix(.504,z,ease((q-.165)/.105)),(TEAL,GOLD,TEAL,DIE)[j%4])
    return (mix(12,-28,reveal)+51*u,mix(65,24,reveal),mix(1.7,10.36,reveal)-.64*u,
            (0,-1.32*(1-reveal),mix(2.35,1.24,reveal)))


def traffic(p,t,u):
    p("case",(0,0,0),(7.9,3.4,.15),INK)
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
            for s in (-1,1):
                p("box",(x-direction*.68,y+s*.137,.22),(.56,.03,.021),AQUA if j%2 else HOT)
    return (24-54*u,58+14*sin(pi*u),10.55-3.7*sin(pi*u)**2,(0,0,.15))


def capture(stage,kind,t,u):
    p=stage.put
    if kind in ("gpu","cooling","vram","rebuild"):
        params=card(p,kind,t,u)
    else:
        fn=SCENES.get(kind)
        if fn is None:
            return None
        params=fn(p,t,u)
    return stage.capture(*params)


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
    for j in range(16):
        for k in range(16):
            p("box",((j-7.5)*.216,(k-7.5)*.216,.535),(.124,.124,.088),GOLD)
    z=.69+.89*lift
    p("case",(0,0,z),(3.63,3.63,.19),PCB)
    p("case",(0,0,z+.11),(3.3,3.3,.048),INK)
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
        p("case",(0,y,0),(7.7,1.74,.116),BODY if ssd else PCB)
        if ssd:
            p("rim",(3.62,y,.07),(.4,.4,.036),GOLD)
        for i in range(88):
            if ssd:
                if i%5==1:
                    p("box",(-3.78,y+(i//5-8)*.081,.022),(.4,.048,.12),GOLD)
            elif i not in (37,38):
                p("box",((i-43.5)*.084,y-.82,.05),(.057,.29,.042),GOLD)
        n=5 if ssd else 8
        for i in range(n):
            x=(i-(n-1)/2)*(6.55/n)
            z=.18+sin(pi*u)**2*(.68+.37*sin(3*t-i+k))
            w=5.81/n
            p("case",(x,y,.081),(w,1.09,.038),GOLD)
            p("case",(x,y,z),(w,1.07,.145),INK)
            for j in range(5):
                p("box",(x,y-.31+j*.149,z+.079),(w*.63,.054,.013),
                  AQUA if (int(t*6)+j-i)%7==0 else GUN)
            p("box",(x,y+.685,.09),(w,.072,.036),LIME if (int(8*t)-i)%n==0 else TEAL)
    return (-26+45*u,49,10.12-.88*sin(pi*u),(0,0,.3))


def glass(p,x,y,z,d,t):
    for i,c in enumerate([METAL,INK,GUN,DIE,INK,TEAL,DIE,INK]):
        disk(p,x,y,z+i*.021,d*(1-i*.104),.075,c)
    p("orb",(x+.146*d*cos(t),y+.146*d*sin(t),z+.201),(.086*d,.086*d,.022),AQUA)


def camera(p,t,u):
    gap=sin(pi*u)**2
    for i in range(4):
        z=i*(.47+gap*.97)
        disk(p,0,0,z,3.73,.384,BODY)
        for j in range(56):
            a=tau*j/56+t*.19*(-1)**i
            p("box",(1.86*cos(a),1.86*sin(a),z),(.057,.088,.32),GUN,a)
        p("trim",(0,0,z+.21),(3.69,3.69,.048),GOLD if i==1 else SILVER)
        glass(p,0,0,z+.198,3.24,t+i)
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
    p("case",(1.416,.484,.033),(.044,1.16,.117),SILVER)
    p("box",(0,-2.36,.231),(.88,.046,.023),TEAL)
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
            z=.169-.051*max(0,sin(t*11-j*3-i))**6
            p("key",((i-6)*.422,j*.4-.32,z),(.371,.348,.112),INK)
    p("case",(0,-1.233,.131),(1.92,.999,.029),BODY)
    a=mix(.14,1.79,ease(.26+u*1.72))
    def panel(x,y,z,w,h,d,color):
        p("case",(x,1.89-y*cos(a)-z*sin(a),.22+y*sin(a)-z*cos(a)),(w,h,d),color,-pi,a)
    panel(0,1.87,0,6,3.78,.154,METAL)
    panel(0,1.87,.084,5.83,3.59,.05,INK)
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
        for i in range(9):
            x=(i-4)*.68
            q=(.5+.5*cos(t*3+i+j))**8
            y=-1.52 if switch else -1.52-1.04*q
            p("case",(x,y+.32,z),(.59,.78,.586),INK)
            for k in range(5):
                p("box",(x+(k-2)*.08,y-.085,z-.052),(.037,.034,.217),GOLD if switch else GUN)
            p("box",(x,y-.091,z+.188),(.27,.044,.072),LIME if q>.12 else TEAL)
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
