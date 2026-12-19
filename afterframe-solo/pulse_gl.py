"""Headless instanced renderer for the Blender kit in tools/make_pulse_meshes.py."""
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
uniform mat4 camera;
uniform mat4 light;
out vec3 N, P;
// Per-instance material IDs must stay exact at the printed-surface threshold.
flat out vec4 tint;
out vec4 shadow;
out vec2 printUV;
void main(){
    vec2 c=cos(angle), s=sin(angle);
    mat3 R=mat3(c.x,s.x,0, -s.x*c.y,c.x*c.y,s.y, s.x*s.y,-c.x*s.y,c.y);
    N=normalize(R*(normal/size));
    P=R*(position*size)+origin;
    tint=material;
    // Material channels 2 through 5 identify strips of the same printed image.
    printUV=vec2(position.x+.5,(material.w-2.+.5-position.y)*.25);
    gl_Position=camera*vec4(P,1);
    shadow=light*vec4(P,1);
}
"""
FRAGMENT = """
#version 330
in vec3 N,P;
flat in vec4 tint;
in vec4 shadow;
in vec2 printUV;
uniform sampler2D postcard;
uniform vec3 eye,lamp;
uniform sampler2DShadow occlusion;
out vec4 color;
void main(){
    vec3 n=normalize(N), v=normalize(eye-P), l=normalize(lamp);
    vec3 uvw=shadow.xyz*.5+.5;
    float sun=texture(occlusion,uvw-vec3(0,0,.0018));
    float spec=pow(max(0.,dot(n,normalize(v+l))),48.);
    vec3 r=reflect(-v,n);
    float bands=smoothstep(.82,.98,abs(dot(r,normalize(vec3(.2,.8,.55)))));
    float rim=pow(1.-clamp(dot(n,v),0.,1.),3.);
    vec3 ink=tint.rgb*(.44+.72*sun*max(0.,dot(n,l))+.15*n.z);
    ink+=vec3(.39,.58,.72)*spec*sun+vec3(.07,.15,.22)*bands;
    ink+=vec3(.18,.44,.55)*rim+vec3(.07,.22,.29)*max(0.,n.y);
    if(tint.w>=2.){
        vec3 paper=texture(postcard,printUV).rgb;
        ink=mix(ink,paper*(.82+.18*sun)+.12*spec,smoothstep(.86,.99,n.z));
    }else{
        ink=mix(ink,tint.rgb,tint.w);
    }
    color=vec4(ink,1.);
}
"""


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
    def __init__(self,ctx,detail):
        import numpy as np
        import moderngl as gl
        self.ctx=ctx
        self.batches={}
        self.program=ctx.program(vertex_shader=VERTEX,fragment_shader=FRAGMENT)
        self.depth=ctx.program(vertex_shader=VERTEX,fragment_shader="#version 330\nvoid main(){}")
        self.vaos={}
        with np.load(Path(__file__).with_name("pulse_meshes.npz"),allow_pickle=False) as kit:
            for name in kit.files:
                vertices=ctx.buffer(kit[name].tobytes())
                instances=ctx.buffer(reserve=2048*48,dynamic=True)
                def vao(program):
                    return ctx.vertex_array(program,[(vertices,"3f 3f","position","normal"),
                            (instances,"3f 3f 2f 4f /i","origin","size","angle","material")],skip_errors=True)
                self.vaos[name]=(instances,vao(self.depth),vao(self.program))
        self.size=(1080,824)
        self.target=ctx.simple_framebuffer(self.size,samples=min(ctx.max_samples,4) if detail else 0)
        self.resolved=ctx.simple_framebuffer(self.size) if detail else self.target
        tex=ctx.depth_texture((1536,1536) if detail else (768,768))
        tex.repeat_x=tex.repeat_y=False
        self.map=ctx.framebuffer(depth_attachment=tex)
        self.texture=tex
        self.light_sample(0,1)
        self.program["occlusion"]=0
        self.program["postcard"]=1
        self.print_texture=None
        ctx.enable(gl.DEPTH_TEST)
        self.renderer=ctx.info["GL_RENDERER"]
        self.hardware=not software(ctx)
        log.event("Loaded Pulse 3D kit",renderer=self.renderer,hardware=self.hardware,samples=self.target.samples)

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

    def put(self,mesh,pos,size,color,spin=0,tilt=0):
        self.batches.setdefault(mesh,[]).append((*pos,*size,spin,tilt,*color))

    def project(self,point):
        """Project a model anchor into the rendered layer for tracking labels."""
        x,y,_,w=self.vp@(*point,1)
        return round((1+x/w)*self.size[0]/2),round((1-y/w)*self.size[1]/2)

    def capture(self,azimuth,elevation,width,target=(0,0,0)):
        import numpy as np
        from PIL import Image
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
            self.vaos[name][0].write(np.asarray(rows,dtype="f4").tobytes())
        for i,program,fbo,matrix in ((1,self.depth,self.map,self.sun),(2,self.program,self.target,vp)):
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
        # MSAA resolves onto transparent black. RGBa is premultiplied in Pillow.
        raw=self.resolved.read(components=4)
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
