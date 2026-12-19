"""Small orthographic product illustrations for Pulse. Dimensions are illustrative."""
from functools import lru_cache
import hashlib
from math import cos, sin, tau, radians, hypot
import re

INK = "#09121F"
STEEL = "#7992A6"
LIGHT = "#C3D7E1"
EDGE = "#E8F7FF"
WHITE = "#F5FCFF"
DARK = "#203549"
GRAPHITE = "#354C62"
PCB = "#106263"
TRACE = "#3A9192"
GOLD = "#F1BA5D"
COPPER = "#CC713E"
AQUA = "#62F0EF"
MINT = "#C4FA75"

# Keep the six original scene keys readable in existing storyboards.
SUBJECTS = {
    "gpu": "graphics card with cooling fans, fin stack, output bracket and gold PCIe edge",
    "vram": "bare graphics board showing a central silicon die surrounded by memory packages",
    "chip": "heat spreader and green CPU package over a socket with retention hardware",
    "memory": "desktop memory module with notched edge contacts and black memory chips",
    "ssd": "M.2 solid state drive with NAND packages, controller and mounting cutout",
    "stack": "rack servers with removable drive trays, perforated grilles and activity lights",
    "microphone": "studio microphone with woven metal grille and swivel yoke",
    "clock": "mechanical stopwatch with knurled crown, dial and sweeping second hand",
    "phone": "smartphone with a raised multi-lens camera island and side buttons",
    "laptop": "open notebook computer with keyboard, trackpad and display",
    "camera": "layered optical lens assembly with aperture blades and coated glass",
    "battery": "battery pack cutaway with cylindrical cells, terminals and bus bars",
    "network": "Ethernet switch with sockets, contacts and link lights",
    "signal": "audio waveform on an oscilloscope with control dials",
}

# The art direction can be refined by the actual scene copy. Prefer technical
# subjects over a generic cue, but do not switch to unrelated parts for variety.
HINTS = {
    "vram":r"vram|graphics memory|video memory|gddr\d*",
    "memory":r"ram|ddr\d*|dimm|system memory",
    "gpu":r"gpu[s]?|geforce|rtx|radeon|graphics cards?",
    "chip":r"cpu[s]?|processors?|chips?|ryzen|cores?|silicon",
    "ssd":r"ssd[s]?|storage|nvme|flash memory|nand",
    "microphone":r"microphones?|narrat\w*|speech|voices?|podcast\w*",
    "camera":r"cameras?|optics|lens\w*|aperture",
    "phone":r"smartphones?|phones?|iphone\w*|android|ios|handsets?",
    "laptop":r"laptops?|computers?|macbook\w*|notebooks?|keyboards?",
    "network":r"ethernet|bandwidth|wi-fi|networks?|routers?|internet",
    "battery":r"batter\w+|charg\w+|lithium|energy storage",
    "clock":r"stopwatch|time|timing|benchmark\w*|latency|seconds",
    "stack":r"cloud|servers?|data cent\w+|compute cluster\w*",
    "signal":r"audio|sound|signals?|frequency|waveform|music",
}


# Concrete physical nouns outweigh vague cues in a headline or model tag.
# Keep these specific. "Storage" can mean a cloud service, for example.
DEVICE_TERMS={
    "ssd":r"ssds?|solid[- ]state drives?|m\.2|nvme",
    "memory":r"ram|ddr[345]\w*|dimms?|memory sticks?",
    "vram":r"vram|gddr\w*|video memory",
    "gpu":r"gpus?|geforce|rtx|radeon|graphics cards?",
    "chip":r"cpus?|desktop processors?|ryzen",
    "network":r"ethernet (?:switch\w*|ports?|jacks?)|network switch\w*",
    "stack":r"servers?|server racks?|data cent(?:ers?|res?)",
    "battery":r"battery packs?|battery cells?|cylindrical cells?",
    "camera":r"camera lens(?:es)?|lens barrel",
    "phone":r"smartphones?|phones?|iphones?",
    "laptop":r"laptops?|macbooks?|notebooks?",
    "microphone":r"microphones?",
}


def device(line):
    for kind,pattern in DEVICE_TERMS.items():
        if re.search(r"\b(?:"+pattern+r")\b",line,re.I):
            return kind


def direct(beats):
    previous = None
    for beat in beats:
        scores = {beat["art"]: 3}
        for key, pattern in HINTS.items():
            for field, weight in (("label", 8), ("kicker", 7), ("line", 4)):
                if re.search(r"\b(?:"+pattern+r")\b", beat[field], re.I):
                    scores[key] = scores.get(key, 0) + weight
        if previous in scores:
            scores[previous] -= 2
        previous = beat["art"] = device(beat["line"]) or max(scores, key=scores.get)


@lru_cache(maxsize=256)
def shade(color, amount):
    return tuple(min(255,round(int(color[k:k+2],16)*amount)) for k in (1,3,5))


@lru_cache(maxsize=12)
def ring(n):
    return [(cos(tau*i/n),sin(tau*i/n)) for i in range(n)]


class View:
    """Project stacked parts in drawing order, with z pointing out of the board."""
    def __init__(self, canvas, t, u, variant, detail):
        from PIL import Image, ImageDraw
        self.t, self.u, self.variant = t, u, variant
        self.hi = detail
        self.aa = 3 if detail else 1
        self.image = Image.new("RGBA",(900*self.aa,700*self.aa))
        self.d = ImageDraw.Draw(self.image)
        self.s = self.aa
        self.lift = sin(u*tau/2)**2
        self.travel = -cos(u*tau/2)
        self.accent = (AQUA,MINT,"#76BEFF","#FFAC65")[variant%4]
        self.canvas = canvas

    def camera(self, angle, pitch, scale=1, y=0, sweep=11):
        a = radians(angle + sweep*self.travel*(-1 if self.variant%2 else 1))
        b = radians(pitch + 4*sin(tau*self.u))
        self.s = self.aa*scale
        self.ux,self.uy = self.s*cos(a),self.s*sin(a)*cos(b)
        self.vx,self.vy = -self.s*sin(a),self.s*cos(a)*cos(b)
        self.dz = self.s*sin(b)
        self.y0 = (350+y)*self.aa

    def project(self, points, z):
        x0,y0 = 450*self.aa,self.y0-z*self.dz
        return [(x0+x*self.ux+y*self.vx,y0+x*self.uy+y*self.vy) for x,y in points]

    def line(self, pts, z, ink, width=2):
        self.d.line(self.project(pts,z),ink,max(1,round(width*self.s)),joint="curve")

    def prism(self, pts, z, depth, color, edge=None, width=1.5):
        top = self.project(pts,z)
        if depth:
            dy=depth*self.dz
            for (x,y),(xx,yy) in zip(top,top[1:]+top[:1]):
                if xx<x:
                    light = round(.54+.24*(yy-y)/hypot(xx-x,yy-y),1)
                    self.d.polygon([(x,y),(xx,yy),(xx,yy+dy),(x,y+dy)],shade(color,light))
        self.d.polygon(top,fill=color,outline=edge,width=max(1,round(width*self.s)))

    def rect(self,x,y,w,h,z,color,depth=0,cut=0,edge=None):
        a,b,c,e=x-w/2,x+w/2,y-h/2,y+h/2
        r=min(cut,w/2,h/2)
        pts=([(a+r,c),(b-r,c),(b,c+r),(b,e-r),(b-r,e),(a+r,e),(a,e-r),(a,c+r)]
             if r else [(a,c),(b,c),(b,e),(a,e)])
        self.prism(pts,z,depth,color,edge)

    def disc(self,x,y,r,z,color,depth=0,edge=None):
        n = (80 if r>55 else 36) if r>9 else 14
        self.prism([(x+r*dx,y+r*dy) for dx,dy in ring(n)],z,depth,color,edge)

    def screw(self,x,y,z):
        self.disc(x,y,8,z,INK)
        self.disc(x,y,6,z+1,STEEL,1,LIGHT)
        self.line([(x-3,y-2),(x+3,y+2)],z+1,DARK,2)
        self.line([(x+2,y-3),(x-2,y+3)],z+1,DARK,2)

    def finish(self,cx,cy):
        from PIL import Image
        im=self.image
        if self.hi:
            im=im.resize((900,700),Image.Resampling.LANCZOS,reducing_gap=2)
        self.canvas.paste(im,(cx-450,cy-350),im)


def contacts(v,x,y,n,z=0,pitch=7):
    for i in range(n):
        pos=x+i*pitch
        v.rect(pos,y,.71*pitch,21,z,GOLD,cut=1)
        if v.hi:
            v.rect(pos,y-5,.56*pitch,5,z,"#FFE694")


def traces(v,x,y,n,z,direction=1):
    for i in range(n):
        a=x+6*i
        v.line([(a,y),(a,y+direction*(15+i*2)),(a+17,y+direction*(32+i*2)),
                (a+17,y+direction*56)],z,TRACE,1)
        v.disc(a+17,y+direction*56,1.8,z,GOLD)


def package(v,x,y,w,h,z):
    v.rect(x,y,w+4,h+4,z,INK,cut=4)
    v.rect(x,y,w,h,z+6,"#203044",6,4,"#52657B")
    v.disc(x-w/2+6,y-h/2+6,2,z+6,STEEL)
    if v.hi:
        for i,k in enumerate((.52,.41,.27)):
            v.rect(x-w*.25+w*k/2,y-5+i*5,w*k,1.6,z+6,"#57697A")


def fan(v,x,y,r,z):
    for scale,ink in ((1.04,INK),(1.01,STEEL),(.99,DARK),(.955,INK)):
        v.disc(x,y,r*scale,z,ink)
    for i in range(9):
        a=tau*i/9-v.t*2.15
        def polar(distance,angle):
            return x+r*distance*cos(a+angle),y+r*distance*sin(a+angle)
        blade=[polar(k,d) for k,d in ((.22,0),(.46,.13),(.77,.18),(.94,.13),(.93,.5),(.86,.61),(.62,.67),(.39,.61),(.19,.42))]
        v.prism(blade,z+4,3,"#38526B","#6D8BA1")
        v.prism([blade[k] for k in (0,1,2,3,6,7)],z+4,0,"#253C52")
        v.line(blade[2:5],z+4,LIGHT,1.6)
    for k,color in ((.294,INK),(.256,STEEL),(.234,DARK),(.145,v.accent),(.123,INK)):
        v.disc(x,y,r*k,z+7,color)
    v.line([(x-5,y-6),(x+4,y),(x-5,y+6)],z+7,WHITE,3)


def graphics(v,bare=False):
    v.camera(21 if bare else -18, 30 if bare else 33, .99, 22 if bare else 46, 7)
    v.rect(0,0,712,302,0,PCB,10,9,TRACE)
    for start,n in ((-298,11),(-204,71)):
        v.rect(start+(n-1)*3.5,162,7*n+2,32,0,PCB,9)
        contacts(v,start,163,n)
    for y in (-60,0,60):
        v.rect(-360,y,42,49,26,STEEL,25,4,EDGE)
        v.rect(-376,y,9,40,26,INK)
    v.rect(-380,4,15,375,57,LIGHT,75,3,EDGE)
    v.rect(-370,-189,35,16,57,STEEL,12,4,EDGE)
    v.rect(245,-138,104,34,32,INK,31,2,STEEL)
    for i in range(4):
        for j in range(2):
            v.rect(209+24*i,-146+14*j,17,11,33,GRAPHITE,edge=STEEL)
    if bare:
        for s in (-1,1):
            for x in (-282,-178,-54,34,155,240):
                traces(v,x,21*s,8,1,s)
            for x in (-299,-267,244,276,308):
                for i in range(4):
                    v.rect(x,s*(19+i*33),24,24,12,GRAPHITE,11,3,STEEL)
            for i in range(12):
                v.rect(-298+i*53,s*139,12,6,4,GOLD,3)
            for i in range(6):
                v.disc(204,s*(14+21*i),9,15,LIGHT,14,STEEL)
                v.line([(199,s*(14+21*i)),(209,s*(14+21*i))],15,DARK)
        for j,(x,y) in enumerate([(x,s*110) for s in (-1,1) for x in (-74,0,74)]
                                  +[(s*139,y) for s in (-1,1) for y in (-39,39)]):
            z=4+v.lift*(48+8*cos(j*.8+v.t*2))
            v.rect(x,y,64,59,1,"#164044",edge=GOLD)
            package(v,x,y,58,52,z)
            v.rect(x,y+20,42,3,z+6,v.accent)
        v.rect(0,0,175,155,15,"#15665B",14,5,GOLD)
        for side in (-1,1):
            for i in range(10):
                v.rect(i*14-63,side*66,8,5,16,LIGHT)
        v.rect(0,0,116,100,23,"#51B8CA",8,3,EDGE)
        v.prism([(-55,-47),(16,-47),(-30,47),(-55,47)],23,0,"#23778B")
        v.prism([(30,-47),(51,-47),(4,47),(-17,47)],23,0,"#A5F1EC")
        for i in (-1,1):
            for j in (-1,1):
                v.screw(i*95,j*85,5)
        return
    v.rect(0,0,688,282,37,STEEL,36,12)
    for x in range(-331,332,8):
        v.rect(x,0,4,274,38,GRAPHITE,33)
    for y in (135,146):
        v.line([(-255,y),(-188,y+12),(202,y+12),(264,y)],39,COPPER,10)
        v.line([(-255,y-2),(-188,y+10),(202,y+10),(264,y-2)],39,GOLD,2)
    z=61+v.lift*51
    v.rect(0,0,700,282,z,DARK,23,29,STEEL)
    for side in (-1,1):
        v.prism([(side*x,y) for x,y in ((0,-140),(84,-140),(11,1),(82,140),(0,140))],z,0,GRAPHITE)
        v.prism([(side*x,y) for x,y in ((346,-105),(306,-137),(231,-137),(303,0),(231,137),(311,137),(346,103))],z,0,STEEL)
        for k in range(5):
            v.line([(side*313,56-k*23),(side*338,37-k*23)],z,INK,9)
        for sy in (-1,1):
            v.screw(side*319,sy*109,z+1)
            v.line([(side*82,sy*134),(side*230,sy*134)],z+1,v.accent,6)
    count=3 if v.variant%3==2 else 2
    for i in range(count):
        fan(v,(i-(count-1)/2)*(213 if count==3 else 321),0,99 if count==3 else 125,z+2)


def processor(v):
    v.camera(-37,49,1,43,12)
    v.rect(0,0,475,442,0,PCB,12,27,TRACE)
    for side in (-1,1):
        for x in (-166,-67,32,128):
            traces(v,x,side*163,7,1,side)
        for i in range(12):
            y=i*29-159
            v.rect(side*211,y,18,18,8,STEEL,7,2)
            v.rect(side*211,y,9,19,8,COPPER)
    v.rect(0,0,373,371,22,GRAPHITE,20,16,STEEL)
    v.rect(0,0,344,345,27,INK,5,10,LIGHT)
    for a in (-1,1):
        for b in (-1,1):
            v.screw(a*171,b*170,24)
    for y in range(-137,140,12 if v.hi else 18):
        for x in range(-137,140,12 if v.hi else 18):
            if max(abs(x),abs(y))>42:
                v.disc(x,y,3,29,GOLD)
    v.line([(178,-144),(188,-123),(188,158),(173,181),(144,181)],32,LIGHT,8)
    z=42+v.lift*134
    v.rect(0,0,298,298,z,"#147264",12,5,GOLD)
    for a in (-1,1):
        for i in range(-110,119,15):
            v.rect(i,a*138,7,8,z+1,LIGHT)
            v.rect(a*138,i,7,8,z+1,GOLD)
    v.prism([(-144,-144),(-112,-144),(-144,-112)],z+1,0,GOLD)
    v.rect(0,0,252,252,z+18,STEEL,18,12,EDGE)
    v.rect(0,0,230,230,z+23,LIGHT,5,6,WHITE)
    v.prism([(-111,-108),(-5,-108),(-102,108),(-111,108)],z+23,0,"#DBE8EC")
    v.prism([(37,-108),(90,-108),(-7,108),(-60,108)],z+23,0,"#D3E5F0")
    for x in (-60,55):
        for y in (-55,55):
            v.rect(x,y,15,9,z+23,"#90A9B6",cut=3)
    for n,w in enumerate((72,101,47)):
        v.rect(w/2-50,18+n*9,w,3,z+23,STEEL)
    for i in range(3):
        v.line([(-47+i*16,-12),(-35+i*16,-36)],z+23,DARK,8)


def storage(v,ssd=False):
    v.camera(-18,24,1,6,9)
    for n in range(1 if ssd else 2):
        y=0 if ssd else (n-.5)*(214+v.lift*48)
        width=624 if ssd else 710
        v.rect(0,y,width,185,0,"#184355" if ssd else PCB,14,9,TRACE)
        if ssd:
            for start,n in ((-81,28),(61,5)):
                v.rect(-319,y+start+2.35*(n-1),39,n*4.7,0,PCB,11)
                for i in range(n):
                    v.rect(-321,y+start+4.7*i,30,3,0,GOLD)
            v.disc(310,y,20,1,GOLD)
            v.disc(310,y,14,2,INK)
        else:
            for start,count in ((-335,69),(-6,75)):
                v.rect(start+(count-1)*2.3,y+95,4.6*count+3,34,0,PCB,10)
                contacts(v,start,y+100,count,pitch=4.6)
            for x in (-336,336):
                v.rect(x,y-6,14,10,1,GOLD)
        for i in range(9):
            traces(v,-292+65*i,y+65,6,0,-1)
        for i in range(4 if ssd else 8):
            x=-221+i*145 if ssd else -280+i*80
            z=4+(v.lift*62 if ssd and i==0 else 0)
            package(v,x,y,114 if ssd else 63,117,z)
            for j in range(3):
                v.rect(x-14+j*14,y+74,9,6,2,LIGHT)
        if not ssd:
            v.rect(0,y-76,652,9,5,v.accent,4,3)


def rack(v,switch=False):
    v.camera(-8,24,.98,29,6)
    count=1 if switch else 3
    for i in range(count):
        y=(i-(count-1)/2)*(144+v.lift*38)
        z=55+(v.lift*93 if i==1 else 0)
        h=214 if switch else 126
        v.rect(0,y,699,h,z,DARK,z+44,10,STEEL)
        v.rect(0,y,677,h-17,z+6,GRAPHITE,6,6,LIGHT)
        v.rect(0,y,648,h-35,z+9,INK,4,6)
        for j in range(2):
            for k in range(6):
                x=-258+k*82
                cy=y+(j-.5)*(75 if switch else 42)
                if switch:
                    v.rect(x,cy,73,65,z+10,STEEL,2,4,EDGE)
                    v.rect(x,cy,58,43,z+12,INK,cut=2)
                    v.rect(x,cy+21,28,12,z+12,INK)
                    for pin in range(8):
                        v.rect(x-21+pin*6,cy-12,3,14,z+12,GOLD)
                else:
                    v.rect(x,cy,77,37,z+14,GRAPHITE,5,4,STEEL)
                    v.rect(x-3,cy,59,25,z+15,INK,cut=2)
                    for pin in range(6):
                        v.rect(x-22+pin*7,cy,3,16,z+16,STEEL)
                led=MINT if sin(v.t*4.3+3*k+6*i+j)>.1 else "#217F72"
                v.disc(x+31,cy-(26 if switch else 11),3,z+16,led)
        for j in (-1,1):
            v.screw(335*j,y,z+6)
        v.disc(275,y,19,z+15,GRAPHITE,4,v.accent)
        v.disc(275,y,7,z+17,v.accent)
        for a in range(5):
            for b in range(8):
                v.disc(200+a*8,y-28+8*b,2,z+12,STEEL)


def microphone(v):
    v.camera(13,11,1.04,8,7)
    v.rect(0,221,61,125,0,STEEL,29,6,EDGE)
    v.rect(0,238,93,46,16,DARK,14,6,STEEL)
    v.rect(0,285,237,19,3,GRAPHITE,20,8,STEEL)
    v.line([(-174,0),(-174,106),(-130,162),(130,162),(174,106),(174,0)],0,STEEL,30)
    v.line([(-174,0),(-174,106),(-130,162),(130,162),(174,106),(174,0)],3,DARK,18)
    for side in (-1,1):
        v.rect(164*side,0,82,56,18,STEEL,16,5,LIGHT)
        v.rect(196*side,0,29,89,29,GRAPHITE,25,6,STEEL)
        for i in range(10):
            v.rect(196*side,-34+i*8,22,2,30,LIGHT)
        for i in range(7):
            h=10+abs(sin(v.t*5+i*.8))*83*(1-i*.1)
            v.rect(side*(192+i*21),-123,9,h,0,v.accent,cut=4)
    v.disc(0,-145,124,29,GRAPHITE,20,LIGHT)
    v.rect(0,-90,248,157,30,GRAPHITE)
    v.disc(0,-145,115,31,DARK)
    v.rect(0,-86,230,123,31,DARK)
    for i in range(-14,15):
        x=i*8
        top=-145-(115**2-x*x)**.5
        col=STEEL if i<2 else "#52697A"
        v.line([(x,top),(x,-40)],32,col,3)
    for y in range(-256,-43,7):
        w=(115**2-min(0,y+145)**2)**.5
        v.line([(-w,y),(w,y)],33,STEEL,2)
    v.rect(-33,-154,12,206,34,LIGHT,cut=5)
    v.rect(0,38,245,179,39,GRAPHITE,14,28,STEEL)
    v.rect(-4,36,207,172,40,DARK,cut=21)
    v.rect(0,-43,259,21,41,v.accent,3,6,EDGE)
    v.disc(0,30,39,44,INK,2,STEEL)
    v.disc(0,30,31,49,GRAPHITE,4,LIGHT)
    v.line([(0,30),(10,9)],50,WHITE,4)
    v.disc(0,93,6,42,MINT)


def stopwatch(v):
    v.camera(11,21,1.05,27,9)
    for side in (-1,1):
        v.rect(side*133,-174,55,50,5,STEEL,24,8,LIGHT)
    v.rect(0,-210,36,77,5,DARK,24,6,STEEL)
    v.rect(0,-254+6*cos(v.t*3),96,47,16,STEEL,24,7,LIGHT)
    for i in range(-5,6):
        v.line([(i*8,-271+6*cos(v.t*3)),(i*8,-237+6*cos(v.t*3))],17,EDGE,2)
    v.disc(0,0,221,0,STEEL,54,EDGE)
    v.disc(0,0,210,7,GRAPHITE,7,WHITE)
    v.disc(0,0,195,9,INK,2,STEEL)
    for i in range(60):
        a=tau*i/60
        r=154 if i%5==0 else 171
        v.line([(r*cos(a),r*sin(a)),(184*cos(a),184*sin(a))],10,LIGHT,6 if i%5==0 else 2)
    a=v.t*tau/60-tau/4
    for i in range(-2,3):
        v.line([(i*18-4,102),(i*18+4,102)],11,v.accent if i<int(v.t*2)%6-2 else GRAPHITE,9)
    v.disc(0,-83,42,12,DARK,2,STEEL)
    v.line([(0,-83),(35*cos(60*a),-83+35*sin(60*a))],13,GOLD,4)
    v.line([(-44*cos(a),-44*sin(a)),(171*cos(a),171*sin(a))],14,v.accent,7)
    v.disc(0,0,15,19,LIGHT,5,STEEL)


def optics(v,x,y,r,z):
    for k,color in enumerate((INK,STEEL,GRAPHITE,INK,"#15607B","#122239")):
        v.disc(x,y,r*(1-k*.13),z+k*2,color,2)
    v.disc(x-r*.11,y-r*.12,r*.125,z+11,EDGE)
    v.disc(x+r*.16,y+r*.16,r*.07,z+11,AQUA)


def phone(v):
    v.camera(22,20,1,4,11)
    v.rect(5,0,369,583,13,STEEL,35,37,EDGE)
    v.rect(5,0,351,569,18,GRAPHITE,5,35,LIGHT)
    v.prism([(-162,238),(-162,8),(110,-276),(145,-276),(170,-244)],18,0,"#43627A")
    v.rect(194,-47,10,98,1,LIGHT,13,4)
    v.rect(-47,-144,212,220,35,DARK,16,24,STEEL)
    for k,(x,y) in enumerate(((-94,-197),(-94,-96),(5,-146))):
        optics(v,x,y,47,41+v.lift*(k+1)*9)
    v.disc(4,-217,14,36,"#F4DFB7",0,GOLD)
    v.disc(3,-67,9,36,INK)
    v.rect(0,239,58,5,18,v.accent)


def lens(v):
    v.camera(-17,41,1.03,89,14)
    v.disc(0,0,202,0,GRAPHITE,69,LIGHT)
    for i in range(36):
        a=tau*i/36
        if sin(a+radians(-17))>0:
            x,y=201*cos(a),201*sin(a)
            v.line([(x,y),(x,y+29)],0,STEEL,2)
    for k in range(3):
        z=20+k*(34+66*v.lift)
        v.disc(0,0,198-k*5,z,STEEL,17,LIGHT)
        v.disc(0,0,187-k*5,z+4,DARK,4)
        v.disc(0,0,171-k*5,z+6,"#174864",4,AQUA)
    for i in range(9):
        a=tau*i/9
        pts=[(r*cos(a+o),r*sin(a+o)) for r,o in [(152,0),(152,.72),(45+41*v.lift,1.11),(45+41*v.lift,.41)]]
        v.prism(pts,z+7,0,GRAPHITE,STEEL)
    optics(v,0,0,45+40*v.lift,z+8)


def scope(v):
    v.camera(-8,19,1,23,9)
    v.rect(0,0,681,433,23,STEEL,101,28,EDGE)
    v.rect(0,0,659,411,28,DARK,5,22,INK)
    v.rect(-69,0,470,344,30,INK,cut=12,edge=LIGHT)
    for i in range(-5,6):
        v.line([(-69+42*i,-147),(-69+42*i,147)],32,GRAPHITE,1)
    for i in range(-3,4):
        v.line([(-279,i*42),(141,i*42)],32,GRAPHITE,1)
    v.line([(x-69,81*sin(x*.047-v.t*3)+23*sin(x*.118+v.t*2)) for x in range(-213,214,3)],33,v.accent,6)
    for y in (-99,12,123):
        v.disc(243,y,40,52,STEEL,24,LIGHT)
        v.disc(243,y,31,53,DARK)
        v.line([(243,y),(255,y-25)],54,WHITE,4)


def laptop(v):
    v.camera(-10,22,1,0,6)
    v.rect(0,-105,614,378,18,GRAPHITE,18,18,LIGHT)
    v.rect(0,-106,585,334,20,INK,cut=6)
    v.disc(0,-284,4,21,STEEL)
    for row in range(10):
        for col in range(3):
            x=-251+col*167
            y=row*27-227
            w=(60+44*sin(row*3+col))*min(1,max(0,(v.t-row*.08)*3))
            if w:
                v.rect(x+w/2,y,w,8,21,(v.accent,STEEL,GOLD)[col],cut=3)
    v.prism([(-307,83),(307,83),(369,245),(-369,245)],21,13,STEEL,EDGE)
    for j in range(4):
        for i in range(14):
            v.rect((i-6.5)*(39+j),103+j*22,34,16,23,DARK,2,3,GRAPHITE)
    v.rect(0,211,182,45,22,LIGHT,cut=6,edge=GRAPHITE)


def battery(v):
    v.camera(24,43,1,33,12)
    v.rect(0,0,513,288,0,DARK,62,18,STEEL)
    for x in (-185,-62,62,185):
        for y in (-65,65):
            z=135+v.lift*(66 if x==62 else 0)
            v.disc(x,y,56,z,"#24978A",z,EDGE)
            v.disc(x,y,44,z+2,STEEL,3,LIGHT)
            v.disc(x,y,26,z+11,LIGHT,10,WHITE)
    for x in (-185,-62,62,185):
        z=154+v.lift*103
        v.rect(x,0,34,168,z,COPPER,5,7,GOLD)
        for y in (-65,65):
            v.screw(x,y,z)


DRAW = {"gpu":graphics,"vram":lambda v: graphics(v,True),"chip":processor,
        "memory":storage,"ssd":lambda v: storage(v,True),"network":lambda v: rack(v,True),
        "stack":rack,"microphone":microphone,"clock":stopwatch,"phone":phone,
        "camera":lens,"signal":scope,"laptop":laptop,"battery":battery}


def draw(canvas,beat,age,detail=True):
    duration=max(.01,beat["end"]-beat["start"])
    variant=hashlib.sha256((beat["label"]+beat["line"]).encode()).digest()[0]
    v=View(canvas,age,min(1,age/duration),variant,detail)
    DRAW[beat["art"]](v)
    v.finish(504,884)
