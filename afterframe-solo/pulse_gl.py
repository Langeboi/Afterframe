"""Headless instanced renderer for the Blender kit in tools/make_pulse_meshes.py.

Each sample draws a shadow map, a linear HDR pass with physically based shading
and studio lighting, and a screen-space ambient occlusion pass. Samples for
motion blur and soft shadows accumulate on the GPU in floating point. One
finishing pass adds bloom from emissive parts, tone maps and returns a single
premultiplied RGBA layer.
"""
from contextlib import contextmanager
from math import sin, cos, radians
from pathlib import Path
import os

import telemetry as log


VERTEX = """
#version 330
in vec3 position;
in vec3 normal;
in vec3 origin;
in vec3 size;
in vec2 angle;
in vec4 material;
in vec2 surface;
in vec4 turn;
uniform mat4 camera;
uniform mat4 light;
out vec3 N, P;
// Per-instance material IDs must stay exact at the printed-surface threshold.
flat out vec4 tint;
flat out vec2 finish;
out vec4 shadow;
out vec2 printUV;
// Rigged assets carry a full orientation as a unit quaternion (x, y, z, w).
vec3 orient(vec4 q,vec3 v){
    return v+2.*cross(q.xyz,cross(q.xyz,v)+q.w*v);
}
void main(){
    vec2 c=cos(angle), s=sin(angle);
    mat3 R=mat3(c.x,s.x,0, -s.x*c.y,c.x*c.y,s.y, s.x*s.y,-c.x*s.y,c.y);
    N=normalize(orient(turn,R*(normal/size)));
    P=orient(turn,R*(position*size))+origin;
    tint=material;
    finish=surface;
    // Material channels 2 through 5 identify strips of the same printed image.
    printUV=vec2(position.x+.5,(material.w-2.+.5-position.y)*.25);
    gl_Position=camera*vec4(P,1);
    shadow=light*vec4(P,1);
}
"""

# Metal/roughness shading with a key light and an analytic studio environment.
# Colours stay in the brand palette: the environment is a dim navy room with a
# cool overhead softbox, a teal side strip and a pale rim from behind.
FRAGMENT = """
#version 330
in vec3 N,P;
flat in vec4 tint;
flat in vec2 finish;
in vec4 shadow;
in vec2 printUV;
uniform sampler2D postcard;
uniform vec3 eye,lamp;
uniform sampler2DShadow occlusion;
uniform float texel;
out vec4 color;
const float PI=3.14159265;
vec3 linear(vec3 c){return pow(max(c,0.),vec3(2.2));}
float panel(vec3 d,vec3 axis,float size,float blur){
    return smoothstep(cos(size+blur),cos(max(0.,size-blur*.35)),dot(d,normalize(axis)));
}
vec3 room(vec3 d,float rough){
    float blur=.03+1.25*rough*rough;
    vec3 c=mix(vec3(.05,.07,.10),vec3(.16,.22,.30),smoothstep(-.7,.9,d.z));
    c+=vec3(1.7,1.85,2.0)*panel(d,vec3(-.35,-.45,1.),.62,blur);
    c+=vec3(.25,1.05,1.15)*panel(d,vec3(1.,-.35,.35),.34,blur)*.8;
    c+=vec3(.65,.80,1.05)*panel(d,vec3(-.25,1.,.35),.40,blur)*.6;
    c+=vec3(1.0,.66,.36)*panel(d,vec3(-1.,-.2,.3),.30,blur)*.35;
    return c;
}
vec3 irradiance(vec3 n){
    return room(n,1.)*.8+vec3(.03,.045,.07);
}
float visible(vec3 uvw){
    float sum=0.;
    for(int i=0;i<4;i++){
        vec2 o=vec2((i&1)*2-1,(i>>1)*2-1)*.75*texel;
        sum+=texture(occlusion,uvw+vec3(o,0.));
    }
    return sum*.25;
}
void main(){
    vec3 n=normalize(N), v=normalize(eye-P), l=normalize(lamp);
    if(!gl_FrontFacing) n=-n;
    vec3 uvw=shadow.xyz*.5+.5;
    float sun=visible(uvw-vec3(0,0,.0018));
    vec3 albedo=linear(tint.rgb);
    float metal=clamp(finish.x,0.,1.), rough=clamp(finish.y,.06,1.);
    float glow=0.;
    if(tint.w>=2.){
        vec3 paper=linear(texture(postcard,printUV).rgb);
        float top=smoothstep(.86,.99,n.z);
        albedo=mix(albedo,paper,top);
        rough=mix(rough,.55,top);
        metal*=1.-top;
    }else{
        glow=tint.w;
    }
    vec3 h=normalize(v+l);
    float nl=max(0.,dot(n,l)), nv=max(1e-4,dot(n,v)), nh=max(0.,dot(n,h)), vh=max(0.,dot(v,h));
    vec3 f0=mix(vec3(.04),albedo,metal);
    float a=rough*rough, a2=a*a;
    float d=a2/(PI*pow(nh*nh*(a2-1.)+1.,2.));
    float k=(rough+1.)*(rough+1.)/8.;
    float g=nl/(nl*(1.-k)+k)*nv/(nv*(1.-k)+k);
    vec3 f=f0+(1.-f0)*pow(1.-vh,5.);
    vec3 key=vec3(3.1,3.0,2.85)*sun*nl;
    vec3 lit=((1.-f)*(1.-metal)*albedo/PI+d*g*f/max(4.*nl*nv,1e-4))*key;
    // Split-sum approximation for the environment (Karis, mobile).
    vec4 c0=vec4(-1.,-.0275,-.572,.022), c1=vec4(1.,.0425,1.04,-.04);
    vec4 r=rough*c0+c1;
    float a004=min(r.x*r.x,exp2(-9.28*nv))*r.x+r.y;
    vec2 ab=vec2(-1.04,1.04)*a004+r.zw;
    float cavity=.55+.45*sun;
    lit+=(1.-metal)*albedo*irradiance(n)*.95;
    lit+=room(reflect(-v,n),rough)*(f0*ab.x+ab.y)*mix(.6,1.,cavity);
    lit=mix(lit,albedo*3.2,glow);
    color=vec4(lit,1.);
}
"""

QUAD = """
#version 330
out vec2 uv;
void main(){
    vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2);
    uv=p;
    gl_Position=vec4(p*2.-1.,0,1);
}
"""

# Scalable ambient obscurance from the camera depth at half resolution.
AMBIENT = """
#version 330
in vec2 uv;
uniform sampler2D depth;
uniform mat4 unproject;
uniform vec2 pixel;
uniform float radius;
out float shade;
vec3 place(vec2 p){
    vec4 q=unproject*vec4(p*2.-1.,texture(depth,p).r*2.-1.,1.);
    return q.xyz/q.w;
}
void main(){
    float z=texture(depth,uv).r;
    if(z>=1.){shade=1.;return;}
    vec3 c=place(uv);
    vec3 dx1=place(uv+vec2(pixel.x,0))-c, dx2=c-place(uv-vec2(pixel.x,0));
    vec3 dy1=place(uv+vec2(0,pixel.y))-c, dy2=c-place(uv-vec2(0,pixel.y));
    vec3 n=normalize(cross(abs(dx1.z)<abs(dx2.z)?dx1:dx2,abs(dy1.z)<abs(dy2.z)?dy1:dy2));
    float spin=fract(52.9829189*fract(dot(gl_FragCoord.xy,vec2(.06711056,.00583715))))*6.2832;
    float projected=radius*.5/max(.2,-c.z)*1.6;
    float sum=0.;
    for(int i=0;i<12;i++){
        float t=(float(i)+.5)/12.;
        float a=spin+float(i)*2.3999632;
        vec2 o=vec2(cos(a),sin(a))*projected*sqrt(t);
        vec3 s=place(uv+o)-c;
        float dist2=dot(s,s);
        float dn=dot(s,n);
        sum+=max(0.,dn-.002*-c.z)/(dist2+.01)*max(0.,1.-dist2/(radius*radius));
    }
    shade=clamp(1.-1.6*sum/12.*radius,0.,1.);
}
"""

# Weight one HDR sample into the floating point accumulator.
GATHER = """
#version 330
in vec2 uv;
uniform sampler2D hdr;
uniform sampler2D ambient;
uniform vec2 pixel;
out vec4 color;
void main(){
    vec4 c=texture(hdr,uv);
    float ao=0.;
    for(int y=-1;y<=1;y++) for(int x=-1;x<=1;x++) ao+=texture(ambient,uv+vec2(x,y)*pixel).r;
    ao/=9.;
    float bright=max(c.r,max(c.g,c.b))/max(c.a,1e-4);
    color=vec4(c.rgb*mix(ao,1.,smoothstep(1.4,2.6,bright)),c.a);
}
"""

DOWN = """
#version 330
in vec2 uv;
uniform sampler2D source;
uniform vec2 pixel;
uniform float threshold;
uniform float scale;
out vec4 color;
void main(){
    vec3 c=vec3(0);
    for(int i=0;i<4;i++){
        vec2 o=vec2((i&1)*2-1,(i>>1)*2-1)*pixel;
        c+=texture(source,uv+o).rgb;
    }
    c*=.25*scale;
    if(threshold>0.){
        float peak=max(c.r,max(c.g,c.b));
        c*=max(0.,peak-threshold)/max(peak,1e-4);
    }
    color=vec4(c,1);
}
"""

UP = """
#version 330
in vec2 uv;
uniform sampler2D source;
uniform vec2 pixel;
out vec4 color;
void main(){
    vec3 c=vec3(0);
    for(int y=-1;y<=1;y++) for(int x=-1;x<=1;x++)
        c+=texture(source,uv+vec2(x,y)*pixel).rgb*float((2-abs(x))*(2-abs(y)));
    color=vec4(c/16.,1);
}
"""

# Khronos PBR Neutral keeps the brand hues while rolling off highlights.
FINISH = """
#version 330
in vec2 uv;
uniform sampler2D scene;
uniform sampler2D glow;
uniform vec2 pixel;
uniform float weight;
uniform float exposure;
uniform float bloom;
out vec4 color;
vec3 neutral(vec3 c){
    float x=min(c.r,min(c.g,c.b));
    float offset=x<.08?x-6.25*x*x:.04;
    c-=offset;
    float peak=max(c.r,max(c.g,c.b));
    if(peak<.8) return c;
    float d=.2, top=1.-d*d/(peak+d-.8);
    c*=top/peak;
    float g=1.-1./(.15*(peak-top)+1.);
    return mix(c,vec3(top),g);
}
vec3 display(vec3 c){
    c=clamp(c,0.,1.);
    return mix(c*12.92,1.055*pow(c,vec3(1./2.4))-.055,step(.0031308,c));
}
void main(){
    vec4 s=vec4(0);
    for(int i=0;i<4;i++){
        vec2 o=vec2((i&1)*2-1,(i>>1)*2-1)*.25*pixel;
        s+=texture(scene,uv+o);
    }
    s*=.25*weight;
    float a=clamp(s.a,0.,1.);
    vec3 halo=texture(glow,uv).rgb*bloom;
    vec3 body=display(neutral((s.rgb/max(a,1e-4)+halo)*exposure));
    vec3 light=display(neutral(halo*exposure));
    float spill=max(light.r,max(light.g,light.b));
    color=vec4(body*a+light*(1.-a),a+spill*(1.-a));
}
"""

# Default metalness and roughness by palette colour, so existing scenes gain
# believable finishes without listing them at every call. Unknown colours are
# matte painted plastic.
DEFAULT_FINISH=(0.,.58)


def _finishes():
    from pulse_materials import FINISH
    return {tuple(round(v,3) for v in color):value for color,value in FINISH.items()}


FINISHES=_finishes()


def finish(color):
    if len(color)>=6:
        return color[4],color[5]
    return FINISHES.get(tuple(round(v,3) for v in color[:4]),DEFAULT_FINISH)


def view(eye,target):
    import numpy as np
    z=eye-target
    z/=np.linalg.norm(z)
    x=np.cross([0,0,1],z)
    x/=np.linalg.norm(x)
    matrix=np.eye(4)
    matrix[:3,:3]=np.stack([x,np.cross(z,x),z])
    matrix[:3,3]=-matrix[:3,:3]@eye
    return matrix


class Stage:
    accumulates=True
    exposure=1.45
    bloom=.5

    def __init__(self,ctx,detail):
        import numpy as np
        import moderngl as gl
        self.ctx=ctx
        self.gl=gl
        self.batches={}
        self.renderer=ctx.info["GL_RENDERER"]
        self.hardware=not software(ctx)
        self.program=ctx.program(vertex_shader=VERTEX,fragment_shader=FRAGMENT)
        self.depth=ctx.program(vertex_shader=VERTEX,fragment_shader="#version 330\nvoid main(){}")
        self.vaos={}
        with np.load(Path(__file__).with_name("pulse_meshes.npz"),allow_pickle=False) as kit:
            for name in kit.files:
                vertices=ctx.buffer(kit[name].tobytes())
                self._register(name,kit[name])
        self.size=(1080,824)
        # Supersample on a GPU in high detail. A CPU renderer keeps native size.
        scale=1.5 if detail and self.hardware else 1
        inner=(round(self.size[0]*scale),round(self.size[1]*scale))
        self.inner=inner
        samples=min(ctx.max_samples,4) if detail else 0
        self.samples=samples
        self.hdr=ctx.texture(inner,4,dtype="f2")
        self.hdr.filter=(gl.LINEAR,gl.LINEAR)
        self.hdr.repeat_x=self.hdr.repeat_y=False
        if samples:
            self.target=ctx.framebuffer(ctx.renderbuffer(inner,4,samples=samples,dtype="f2"),
                                        ctx.depth_renderbuffer(inner,samples=samples))
            self.resolved=ctx.framebuffer(self.hdr)
        else:
            self.target=self.resolved=ctx.framebuffer(self.hdr,ctx.depth_renderbuffer(inner))
        half=(inner[0]//2,inner[1]//2)
        self.half=half
        self.near=ctx.depth_texture(half)
        self.near.compare_func=""
        self.near.repeat_x=self.near.repeat_y=False
        self.near_fbo=ctx.framebuffer(depth_attachment=self.near)
        self.ambient=ctx.texture(half,1,dtype="f1")
        self.ambient.filter=(gl.LINEAR,gl.LINEAR)
        self.ambient.repeat_x=self.ambient.repeat_y=False
        self.ambient_fbo=ctx.framebuffer(self.ambient)
        self.sum=ctx.texture(inner,4,dtype="f4")
        self.sum.filter=(gl.LINEAR,gl.LINEAR)
        self.sum.repeat_x=self.sum.repeat_y=False
        self.sum_fbo=ctx.framebuffer(self.sum)
        self.chain=[]
        w,h=inner
        for _ in range(5):
            w,h=max(1,w//2),max(1,h//2)
            tex=ctx.texture((w,h),4,dtype="f2")
            tex.filter=(gl.LINEAR,gl.LINEAR)
            tex.repeat_x=tex.repeat_y=False
            self.chain.append((tex,ctx.framebuffer(tex)))
        self.output=ctx.framebuffer(ctx.renderbuffer(self.size,4))
        tex=ctx.depth_texture((2048,2048) if detail else (1024,1024))
        tex.repeat_x=tex.repeat_y=False
        self.map=ctx.framebuffer(depth_attachment=tex)
        self.texture=tex
        self.passes={name:ctx.program(vertex_shader=QUAD,fragment_shader=source)
                     for name,source in (("ambient",AMBIENT),("gather",GATHER),("down",DOWN),
                                         ("up",UP),("finish",FINISH))}
        self.quads={name:ctx.vertex_array(program,[]) for name,program in self.passes.items()}
        self.program["occlusion"]=0
        self.program["postcard"]=1
        self.program["texel"]=1/tex.size[0]
        self.light_sample(0,1)
        self.print_texture=None
        self.taken=0
        self.pending=False
        log.event("Loaded Pulse 3D kit",renderer=self.renderer,hardware=self.hardware,samples=samples,
                  supersample=scale)

    def _vao(self,program,vertices,instances):
        return self.ctx.vertex_array(program,[(vertices,"3f 3f","position","normal"),
                (instances,"3f 3f 2f 4f 2f 4f /i","origin","size","angle","material","surface","turn")],
                skip_errors=True)

    def _register(self,name,rows):
        vertices=self.ctx.buffer(rows.astype("f4").tobytes())
        instances=self.ctx.buffer(reserve=256*72,dynamic=True)
        self.vaos[name]=[instances,self._vao(self.depth,vertices,instances),
                         self._vao(self.program,vertices,instances),vertices]

    def light_sample(self,index,count):
        import numpy as np
        # A fixed disk of light directions gives softer shadows without flicker.
        radius=0 if count==1 else 1.18*((index+.5)/count)**.5
        a=index*2.39996323
        lamp=np.array([-4.+radius*cos(a),-5.+radius*sin(a),9.])
        sun=np.diag([1/6,1/6,-1/16,1.])@view(lamp,np.zeros(3))
        sun[2,3]=0
        self.sun=sun
        self.program["light"].write(sun.T.astype("f4").tobytes())
        self.program["lamp"].value=tuple(lamp)

    def print_image(self,image):
        if self.print_texture is None:
            self.print_texture=self.ctx.texture(image.size,3,image.tobytes())
            self.print_texture.repeat_x=self.print_texture.repeat_y=False
            self.print_texture.build_mipmaps()
        self.print_texture.use(1)

    def put(self,mesh,pos,size,color,spin=0,tilt=0,turn=(0,0,0,1)):
        if mesh not in self.vaos:
            # Parts of Blender assets upload on first use, e.g. robot_arm/3.0.
            import pulse_assets
            self._register(mesh,pulse_assets.mesh(mesh))
        self.batches.setdefault(mesh,[]).append((*pos,*size,spin,tilt,*color[:4],*finish(color),*turn))

    def project(self,point):
        """Project a model anchor into the rendered layer for tracking labels."""
        x,y,_,w=self.vp@(*point,1)
        return round((1+x/w)*self.size[0]/2),round((1-y/w)*self.size[1]/2)

    def begin(self,count=None):
        """Start one exposure. Every capture until finish() adds an equal-weight sample."""
        self.sum_fbo.use()
        self.sum_fbo.clear()
        self.taken=0
        self.pending=True

    def _quad(self,name,fbo,**uniforms):
        program=self.passes[name]
        for key,value in uniforms.items():
            if key in program:
                program[key].value=value
        fbo.use()
        self.quads[name].render(self.gl.TRIANGLES,vertices=3)

    def capture(self,azimuth,elevation,width,target=(0,0,0)):
        import numpy as np
        gl=self.gl
        single=not self.pending
        if single:
            self.begin()
        a,e=radians(azimuth),radians(elevation)
        target=np.array(target,dtype=float)
        distance=width*1.52
        eye=target+distance*np.array([sin(a)*cos(e),-cos(a)*cos(e),sin(e)])
        projection=np.array([[3.04,0,0,0],[0,3.04*1080/824,0,0],
                             [0,0,-1.005,-.2005],[0,0,-1,0]])
        vp=projection@view(eye,target)
        self.vp=vp
        self.program["eye"].value=tuple(eye)
        for name,rows in self.batches.items():
            data=np.asarray(rows,dtype="f4").tobytes()
            buffer=self.vaos[name][0]
            if len(data)>buffer.size:
                buffer.orphan(len(data)*2)
            buffer.write(data)
        self.ctx.enable_only(gl.DEPTH_TEST)
        for i,program,fbo,matrix in ((1,self.depth,self.map,self.sun),(1,self.depth,self.near_fbo,vp),
                                     (2,self.program,self.target,vp)):
            fbo.use()
            fbo.clear()
            if i==2:
                self.texture.use(0)
            program["camera"].write(matrix.T.astype("f4").tobytes())
            for name,rows in self.batches.items():
                self.vaos[name][i].render(instances=len(rows))
        self.batches.clear()
        if self.resolved!=self.target:
            self.ctx.copy_framebuffer(self.resolved,self.target)
        self.ctx.enable_only(0)
        self.near.use(0)
        self.passes["ambient"]["unproject"].write(np.linalg.inv(projection).T.astype("f4").tobytes())
        self._quad("ambient",self.ambient_fbo,depth=0,pixel=(1/self.half[0],1/self.half[1]),
                   radius=.42*width/4)
        self.hdr.use(0)
        self.ambient.use(1)
        self.ctx.enable_only(gl.BLEND)
        self.ctx.blend_func=gl.ONE,gl.ONE
        self._quad("gather",self.sum_fbo,hdr=0,ambient=1,pixel=(1/self.half[0],1/self.half[1]))
        self.ctx.enable_only(0)
        self.taken+=1
        if single:
            return self.finish()
        return True

    def finish(self):
        """Add bloom, tone map and read back the accumulated exposure."""
        from PIL import Image
        gl=self.gl
        self.pending=False
        if not self.taken:
            return None
        weight=1/self.taken
        self.ctx.enable_only(0)
        source=self.sum
        for level,(tex,fbo) in enumerate(self.chain):
            source.use(0)
            self._quad("down",fbo,source=0,pixel=(.5/source.width,.5/source.height),
                       threshold=2.4 if level==0 else 0.,scale=weight if level==0 else 1.)
            source=tex
        self.ctx.enable_only(gl.BLEND)
        self.ctx.blend_func=gl.ONE,gl.ONE
        for (small,_),(tex,fbo) in zip(self.chain[:0:-1],self.chain[-2::-1]):
            small.use(0)
            self._quad("up",fbo,source=0,pixel=(1/small.width,1/small.height))
        self.ctx.enable_only(0)
        self.sum.use(0)
        self.chain[0][0].use(1)
        self._quad("finish",self.output,scene=0,glow=1,pixel=(1/self.inner[0],1/self.inner[1]),
                   weight=weight,exposure=self.exposure,bloom=self.bloom)
        self.ctx.enable_only(gl.DEPTH_TEST)
        raw=self.output.read(components=4)
        return Image.frombytes("RGBa",self.size,raw,"raw","RGBa",0,-1).convert("RGBA")


SOFTWARE=("llvmpipe","softpipe","swrast","lavapipe","software rasterizer")


def software(ctx):
    return any(name in ctx.info["GL_RENDERER"].lower() for name in SOFTWARE)


def open_context():
    """Prefer a hardware EGL device over Mesa's CPU renderer.

    glvnd lists every vendor's devices, so device 0 can be llvmpipe even when the
    NVIDIA EGL library is present. PULSE_GL_DEVICE pins an index for debugging."""
    import moderngl
    os.environ.setdefault("LP_NUM_THREADS","4")
    forced=os.getenv("PULSE_GL_DEVICE","").strip()
    if forced:
        return moderngl.create_standalone_context(backend="egl",device_index=int(forced))
    fallback=None
    for index in range(8):
        try:
            ctx=moderngl.create_standalone_context(backend="egl",device_index=index)
        except Exception:
            if index==0:
                # Older EGL stacks without device enumeration still offer a default display.
                return moderngl.create_standalone_context(backend="egl")
            break
        if not software(ctx):
            if fallback is not None:
                fallback.release()
            return ctx
        if fallback is None:
            fallback=ctx
        else:
            ctx.release()
    if fallback is None:
        raise RuntimeError("No EGL device")
    if Path("/dev/nvidia0").exists():
        log.event("Pulse 3D is drawing on the CPU although an NVIDIA GPU is present",level="warn",
                  renderer=fallback.info["GL_RENDERER"],
                  fix="Add graphics to NVIDIA_DRIVER_CAPABILITIES and recreate the controller container")
    return fallback


@contextmanager
def renderer(enabled,detail):
    ctx=stage=None
    try:
        if enabled:
            try:
                ctx=open_context()
                stage=Stage(ctx,detail)
            except Exception as exc:
                log.event("3D unavailable, using illustrated animation",level="warn",error=type(exc).__name__)
        yield stage
    finally:
        if ctx is not None:
            ctx.release()
