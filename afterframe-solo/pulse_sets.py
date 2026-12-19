"""Fixed scenery and small practical lights for Pulse. Coordinates are in the 1080 x 1920 portrait frame."""
from functools import lru_cache
from hashlib import blake2s
from math import cos, sin, tau
from random import Random

from PIL import Image, ImageChops, ImageDraw, ImageFilter

NIGHT="#070f1e"
STEEL="#385672"
TEAL="#58d8db"
WARM="#ffb965"


def plan(beats,enabled,edition,motion=True):
    """Use a stable location across related shots, including camera changes."""
    seed=blake2s(edition.encode()).digest()[0]
    for b in beats:
        view=b["visual"]
        if view in ("macro","inspect","assembly","fit","steps","compare"):
            view=b["shot"]
        if not enabled or view=="phrase":
            name="plain"
        elif view in ("phone","camera","postcard","routes","resend","reassemble"):
            name="city"
        elif view in ("alert","access","flaw","patch","account"):
            name="vault"
        elif view in ("packets","records","price","match","context","laptop","microphone","signal"):
            name="desk"
        elif view in ("workers","queue","concurrent","warehouse","transfer","clock","battery"):
            name="factory"
        elif view in ("stack","network","traffic","gap","storage","update","roundtrip"):
            name="aisle"
        else:
            name="board"
        b["setting"]=name
        b["background_motion"]=motion and name!="plain"
        b["set_seed"]=seed
    return [b["setting"] for b in beats]


def dot(d,x,y,r,color):
    d.ellipse((x-r,y-r,x+r,y+r),fill=color)


def city(d,rng,lamps):
    # Three distances of rooflines, with a pair of aerials and a river below.
    for y in range(1190):
        k=max(0,1-abs(y-766)/620)**2
        d.line((0,y,1080,y),fill=(int(13+57*k),int(26+116*k),int(55+127*k)))
    for _ in range(90):
        dot(d,rng.randrange(1080),rng.randrange(610),rng.choice((1,2)),STEEL)
    for layer,color in enumerate(("#365f84","#173659","#0a1a31")):
        x=-75
        while x<1080:
            w=rng.randint(35,91)+layer*15
            top=rng.randint(500,876)+layer*90
            if layer==2 and (x<110 or x>868):
                top=rng.randint(342,581)
            elif layer==2 and (x<270 or x>741):
                top=612+top%70
            d.rectangle((x,top,x+w,1190),fill=color)
            d.rectangle((x+7,top-16,x+w-12,top),fill=color)
            d.rectangle((x,top,x+12,1190),fill="#10223e" if layer else STEEL)
            if w>90 or (layer==2 and top<690):
                d.line((x+32,top,x+32,top-99),fill=color,width=5)
                dot(d,x+32,top-99,4,"#804b39")
                if layer==2:
                    lamps.append((x+32,top-99,7,"#ff825e"))
                d.line((x+w-5,top+6,x+w-5,top+89),fill=TEAL,width=3)
            for y in range(top+15,1180,20):
                for i in range(x+21,x+w-8,15):
                    if rng.random()<.27:
                        light=rng.choice((STEEL,"#6bafcb",WARM))
                        d.rectangle((i,y,i+7,y+6),fill=light)
                        if layer==2 and (x+y+i)%23==0:
                            lamps.append((i+4,y+3,4,WARM if light==WARM else "#91defc"))
            x+=w+rng.randint(2,11)
    d.rectangle((0,1188,1080,1920),fill="#12304c")
    for x in range(0,1080,25):
        color=rng.choice((STEEL,"#458595","#9a7046","#224c69"))
        for j in range(rng.randint(6,42)):
            dx=x+rng.randint(-12,12)
            y=1190+j*8
            d.line((dx,y,dx+rng.randrange(7,38),y),fill=color,width=3)
    for x in (93,987):
        d.line((x,1460,x,1870),fill=NIGHT,width=25)
        for j in range(2):
            d.line((x-34,1485+j*25,x+34,1485+j*25),fill="#375067",width=7)
    d.rectangle((0,1700,1080,1920),fill=NIGHT)


def aisle(d,rng,lamps):
    # Perspective rails, overhead strip lights, drive caddies and status lamps.
    d.rectangle((0,0,1080,1920),fill="#112a43")
    def point(side,x,y,s):
        return 540+side*x*s,879+y*s
    scales=[.83**i for i in range(10)]
    for side in (-1,1):
        for x in (115,166,320,350):
            for y in (-1,1):
                d.line((point(side,x,y*1050,1.3),point(side,x,y*1050,.1)),fill=STEEL,width=9)
    for s in reversed(scales):
        d.line((540-188*s,879-999*s,540+188*s,879-999*s),fill="#9dcbe3",width=max(3,int(41*s)))
        d.line((540-371*s,879+980*s,540+371*s,879+980*s),fill="#426281",width=4)
        for side in (-1,1):
            def panel(x0,x1,y0,y1,color):
                d.polygon([point(side,400,y,x*s) for x,y in ((x0,y0),(x1,y0),(x1,y1),(x0,y1))],fill=color)
            panel(1,1.21,-970,970,NIGHT)
            panel(1,1.015,-969,969,STEEL)
            panel(1.015,1.033,-962,962,"#286078")
            for y in range(-918,919,84):
                panel(1.04,1.196,y,y+71,"#243955")
                for k in range(3):
                    panel(1.05,1.136,y+10+k*16,y+18+k*16,NIGHT)
                for k in range(2):
                    led=rng.choice((TEAL,WARM,STEEL,STEEL))
                    panel(1.155,1.18,y+13+24*k,y+25+24*k,led)
                    if led!=STEEL and s>=.65 and k==0:
                        lamps.append((*point(side,400,y+19,1.167*s),4,led))
            for y in (-966,955):
                panel(1,1.21,y,y+12,TEAL)


def board(d,rng,lamps):
    d.rectangle((0,0,1080,1920),fill="#0b303c")
    for side in (-1,1):
        for y in (170,630,1110,1580):
            for k in range(11):
                x=540+side*(542-19*k)
                z=y+12*k
                end=540+side*(202-12*k)
                color=rng.choice(("#277684","#265a69","#429098"))
                d.line([(x,z-188),(x,z),(end+side*94,z+156),(end,z+156)],fill=color,width=5)
                dot(d,end,z+156,8,"#63aea9")
                dot(d,end,z+156,4,NIGHT)
            x=540+side*rng.randint(315,512)
            for j in range(3):
                cx=x+side*(j-1)*56
                dot(d,cx,y+272,26,NIGHT)
                dot(d,cx,y+264,22,"#668398")
                d.line((cx-13,y+264,cx+13,y+264),fill="#203c51",width=4)
    for x,y,w in ((118,478,222),(968,175,310),(1100,1100,308),(234,1710,380),(990,1690,200)):
        for side in (-1,1):
            for i in range(-w//2+12,w//2-10,15):
                for a,b in ((1,0),(0,1)):
                    cx=x+a*w/2*side+b*i
                    cy=y+b*w/2*side+a*i
                    d.line((cx,cy,cx+a*side*31,cy+b*side*31),fill="#c9aa74",width=7)
        d.rounded_rectangle((x-w/2,y-w/2,x+w/2,y+w/2),13,fill=NIGHT,outline=STEEL,width=6)
        dot(d,x-w/2+27,y-w/2+27,8,STEEL)
        for k in range(3):
            cx,cy=x-w/2+28+22*k,y+w/2-26
            dot(d,cx,cy,5,"#206865")
            lamps.append((cx,cy,5,TEAL))
        for k in range(4):
            d.line((x-w*.25,y+15*k,x+w*.17,y+15*k),fill="#1e374e",width=6)


def vault(d,rng,lamps):
    # A recessed steel door, retaining bolts, rings and a central wheel.
    d.rectangle((0,0,1080,1920),fill="#102338")
    for x in range(38,1080,250):
        d.line((x,0,x,1920),fill=NIGHT,width=12)
        for y in range(46,1920,114):
            dot(d,x+25,y,9,STEEL)
    x,y=540,855
    for radius,color in ((738,NIGHT),(706,"#446785"),(693,"#182e49"),(612,NIGHT),
                         (600,"#446785"),(575,"#1b3853"),(545,"#102439"),(431,"#0e2035")):
        dot(d,x,y,radius,color)
    for i in range(48):
        a=tau*i/48
        cx,cy=x+650*cos(a),y+650*sin(a)
        dot(d,cx,cy,19,NIGHT)
        dot(d,cx,cy-4,14,"#52728c")
        d.line((cx-9,cy-4,cx+9,cy-4),fill=NIGHT,width=4)
        d.arc((x-569,y-569,x+569,y+569),7.5*i,7.5*i+5.9,fill=TEAL if i%4 else STEEL,width=9)
        if i in (4,20,28,44):
            lamps.append((x+565*cos(a),y+565*sin(a),5,TEAL))
        if i%6==0:
            d.line((x,y,x+428*cos(a),y+428*sin(a)),fill="#344965",width=41)
    dot(d,x,y,220,NIGHT)
    dot(d,x,y,195,STEEL)
    dot(d,x,y,178,NIGHT)


def desk(d,rng,lamps):
    d.rectangle((0,0,1080,1920),fill="#172940")
    for y in range(10,1920,42):
        d.line((0,y,1080,y),fill="#1e334a",width=2)
    d.rounded_rectangle((-71,-111,744,407),34,fill="#435a73",outline=NIGHT,width=12)
    for row in range(5):
        for col in range(10):
            x=col*75-46+16*(row%2)
            y=24+row*73
            d.rounded_rectangle((x,y,x+65,y+61),8,fill=NIGHT)
            d.line((x+17,y+18,x+30,y+18),fill=STEEL,width=5)
    dot(d,691,36,5,"#206865")
    lamps.append((691,36,5,TEAL))
    x,y=948,369
    d.rounded_rectangle((x-175,y-41,x-43,y+46),28,outline="#8fa0ad",width=23)
    for r,c in ((128,"#72869a"),(116,"#bacad4"),(101,"#7f5739"),(94,"#281d27")):
        dot(d,x,y,r,c)
    d.arc((x-80,y-80,x+80,y+80),10,98,fill="#ac7650",width=7)
    # Paper, paperclip and pencil. No synthetic text or invented numbers.
    for i in range(3):
        x,y=-230+30*i,1160+47*i
        d.polygon([(x,y),(x+544,y-119),(x+688,y+605),(x+144,y+724)],fill=("#785844","#405773","#647d95")[i])
    for j in range(11):
        y=1310+j*43
        d.line((0,y,rng.randint(225,380),y-70),fill="#364961",width=11)
    d.rounded_rectangle((150,1156,192,1280),18,outline="#afc7d2",width=7)
    d.line((759,1769,1047,1212),fill=NIGHT,width=58)
    d.line((750,1744,1038,1187),fill="#ba8751",width=40)
    d.line((779,1689,801,1648),fill="#afc7d2",width=41)


def factory(d,rng,lamps):
    d.rectangle((0,0,1080,1920),fill="#18354d")
    for x in range(0,1080,162):
        for y in range(170,867,192):
            d.rectangle((x,y,x+149,y+177),fill="#345c72" if rng.random()<.65 else "#2b475f")
            d.line((x+75,y,x+75,y+177),fill="#152840",width=6)
        for y in range(936,1820,196):
            d.rounded_rectangle((x,y,x+147,y+176),8,fill="#102139",outline="#426277",width=7)
            d.rectangle((x+25,y+31,x+68,y+62),fill="#7a755d")
    for x in (40,1016):
        d.line((x,0,x,1920),fill=NIGHT,width=70)
        for y in range(50,1920,112):
            d.line((x-32,y,x+32,y+86),fill="#415b6e",width=13)
    for y in (144,431,1495):
        for x in range(0,1080,220):
            d.line([(x,y),(x+110,y+96),(x+220,y)],fill=NIGHT,width=22)
        for z in (y,y+97):
            d.line((0,z,1080,z),fill=NIGHT,width=32)
            d.line((0,z-14,1080,z-14),fill="#405571",width=6)
    for x in (169,900):
        d.line((x,535,x,643),fill=NIGHT,width=11)
        d.polygon([(x-65,705),(x-22,637),(x+22,637),(x+65,705)],fill=NIGHT)
        d.line((x-52,706,x+52,706),fill=WARM,width=14)
        for j in range(3):
            dot(d,x-21+j*21,502,5,STEEL)
            lamps.append((x-21+j*21,502,5,WARM))


SETS={"city":city,"aisle":aisle,"board":board,"desk":desk,"vault":vault,"factory":factory}


@lru_cache(maxsize=1)
def visibility():
    """Soft light falloff around the subject, hook, captions and edge controls."""
    import numpy as np
    y,x=np.ogrid[:480,:270]
    x,y=x*4,y*4
    def pool(cx,cy,w,h):
        return np.exp(-((x-cx)/w)**2-((y-cy)/h)**2)
    a=.73-.51*pool(540,884,418,310)
    a*=1-.76*pool(504,336,624,157)-.88*pool(504,1380,640,159)
    a*=.46+.54*pool(520,847,1300,971)
    a*=np.clip((1930-y)/464,.12,1)
    return Image.fromarray((a*155).astype("uint8")).resize((1080,1920),Image.Resampling.BICUBIC)


def scenery(name,seed):
    """Draw a location once when the compositor needs a new backdrop."""
    base=Image.new("RGB",(1080,1920),NIGHT)
    lamps=[]
    rng=Random(seed)
    SETS[name](ImageDraw.Draw(base),rng,lamps)
    base=base.filter(ImageFilter.GaussianBlur(2.4))
    glow=base.reduce(8).filter(ImageFilter.GaussianBlur(3)).resize(base.size)
    art=ImageChops.screen(base,ImageChops.multiply(glow,Image.new("RGB",base.size,"#656565")))
    # The lamps sit on drawn objects. Keep the text bands clear, including
    # their outer glow. Fixed phases make retries and out-of-order frames match.
    lights=[(round(x),round(y),r,color,rng.uniform(2.8,6.2),rng.random())
            for x,y,r,color in lamps if 10<x<1070 and (x<52 or x>972 or y<160 or 490<y<1190 or y>1570)]
    return art,lights


@lru_cache(maxsize=64)
def halo(radius,power):
    mask=Image.new("L",(radius*12+1,)*2)
    d=ImageDraw.Draw(mask)
    for k in range(6*radius,0,-1):
        a=k/radius
        strength=.58*max(0,min(1,1.38-a))+.32*(1-a/6)**3
        dot(d,6*radius,6*radius,k,round(power*7*strength))
    return mask


def illuminate(frame,lamps,t):
    """Slow, independent pulses behind the action. Never flash the whole frame."""
    for x,y,r,color,period,phase in lamps:
        level=round(30*(.5+.5*cos(tau*(t/period+phase)))**4)
        if level:
            frame.paste(color,(x-6*r,y-6*r,x+6*r+1,y+6*r+1),halo(r,level))


def _river(d,t):
    # A distant commuter train and its broken reflection in the river.
    d.rectangle((0,1164,1080,1186),fill=(5,13,28,159))
    d.line((0,1166,1080,1166),fill=(93,135,170,77),width=3)
    for i in range(3):
        x=round((t*102)%1570)-459+i*147
        d.rounded_rectangle((x,1136,x+143,1163),7,fill=(16,32,55,219),outline=(81,118,148,106),width=2)
        for k in range(8):
            left=x+9+16*k
            d.rectangle((left,1144,left+10,1153),fill=(255,200,130,73 if k%3 else 37))
        if i==2:
            dot(d,x+138,1156,4,(197,234,255,140))
        for j in range(5):
            dx=round(14*sin(2*t+j))
            d.line((x+15+dx,1195+j*8,x+108-dx,1195+j*8),fill=(255,191,129,33-5*j),width=3)
    for j in range(28):
        x=round((j*197)%1080+12*sin(t+j))
        y=1197+(j*29)%49
        d.line((x,y,x+19,y),fill=(127,206,227,round(16+14*sin(1.7*t+j))),width=3)


def _steam(d,t):
    # Two thin, rising wisps above the coffee, outside the headline column.
    for i in range(2):
        for j in range(42):
            q=j/42
            a=t*1.35-8*q+3*i
            x=984+31*i+sin(a)*(9+11*q)
            y=361-224*q
            r=5+q*7
            opacity=round(29*sin(tau*q/2)**2*(.78+.22*cos(a)))
            dot(d,x,y,r,(189,213,225,opacity))


def _fans(d,t):
    # The nearest racks show the fan blades through a narrow front grille.
    for side in (-1,1):
        cx=540+side*447
        for j,cy in enumerate((603,693,1066)):
            d.ellipse((cx-26,cy-39,cx+26,cy+39),fill=(7,17,31,230),outline=(65,99,124,145),width=3)
            for k in range(6):
                a=t*(1.1+.11*j)+k*tau/6
                blade=[(cx+21*r*cos(a+b),cy+33*r*sin(a+b))
                       for r,b in ((.17,0),(.86,.12),(1,.46),(.8,.66),(.17,.3))]
                d.polygon(blade,fill=(96,166,182,89))
            dot(d,cx,cy,6,(69,115,137,208))


def _traces(d,t):
    for side in (-1,1):
        for k in (3,7):
            x=540+side*(542-19*k)
            z=630+12*k
            end=540+side*(202-12*k)
            path=((x,630),(x,z),(end+side*94,z+156),(end,z+156))
            # Follow the same bends as the copper traces, fading at each end.
            for j in range(15):
                f=((t*.19+.31*side+k*.12)%1)*1.24-.009*j
                if not 0<f<1:
                    continue
                seg=0 if f<.16 else 1 if f<.78 else 2
                q=(f-(0,.16,.78)[seg])/(.16,.62,.22)[seg]
                a,b=path[seg],path[seg+1]
                pos=[v+(w-v)*q for v,w in zip(a,b)]
                dot(d,*pos,4,(78,221,214,round(102*(1-j/15)*min(1,10*f,10*(1-f)))))


def _vault_glint(d,t):
    # A reflected highlight follows the bevel. The door stays shut.
    for side in (0,180):
        angle=side+26*sin(.57*t)
        for k in range(-10,11):
            a=(angle+k)*tau/360
            b=a+1.3*tau/360
            d.line((540+438*cos(a),855+438*sin(a),540+438*cos(b),855+438*sin(b)),
                   fill=(139,197,225,round(68*(1-abs(k)/10))),width=7)


def _hoist(d,t):
    # Short trolley travel, then a cable payout as the carriage slows.
    a=.49*t
    x=round(534+272*sin(a))
    y=round(688+48*sin(a)**4)
    d.rounded_rectangle((x-47,510,x+47,564),8,fill=(16,32,46,220),outline=(93,123,143,154),width=4)
    for sign in (-1,1):
        dot(d,x+sign*28,528,10,(90,129,145,143))
        d.line((x+sign*12,560,x+sign*6,y),fill=(4,13,22,209),width=5)
    d.rounded_rectangle((x-21,y-10,x+21,y+24),5,fill=(172,114,52,157))
    d.arc((x-16,y+14,x+16,y+55),-35,260,fill=(7,18,29,220),width=7)


# Restrict drawing and defocus to each moving region. None overlaps the captions.
MOVEMENT={
    "city":((0,1124,1080,1255),_river,1.3),
    "desk":((944,112,1080,392),_steam,6),
    "board":((0,611,1080,899),_traces,1.8),
    "factory":((180,488,880,820),_hoist,1.8),
    "vault":((70,553,1010,1157),_vault_glint,2),
    "aisle":((46,540,1034,1132),_fans,1.2),
}


def animate(frame,name,seed,t):
    """Use the edition clock so camera cuts and repeated shots keep their phase."""
    if name not in MOVEMENT:
        return
    region,draw,blur=MOVEMENT[name]
    # Draw against a transparent layer. Blur premultiplied colors for clean edges.
    layer=Image.new("RGBA",(region[2],region[3]))
    draw(ImageDraw.Draw(layer),t+seed*.137)
    # Large empty spaces between left and right props need no filtering.
    x0,y0,x1,y1=region
    halves=[(x0,540),(540,x1)] if name in ("board","aisle","vault") else [(x0,x1)]
    for left,right in halves:
        bounds=layer.crop((left,y0,right,y1)).getbbox()
        if not bounds:
            continue
        x,y,w,h=bounds
        pad=round(4*blur)
        area=(max(left,left+x-pad),max(y0,y0+y-pad),min(right,left+w+pad),min(y1,y0+h+pad))
        detail=layer.crop(area).convert("RGBa").filter(ImageFilter.GaussianBlur(blur)).convert("RGBA")
        frame.paste(detail,area,detail)
