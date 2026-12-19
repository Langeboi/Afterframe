"""Load rigged glTF assets authored in Blender and pose them for the Pulse renderer.

tools/make_pulse_assets.py builds each asset as an armature with rigid parts on
its bones and one glTF animation per action. This module reads the .glb with
NumPy only, evaluates an action at any time and emits one instance per mesh
primitive through the same ``put`` interface as the procedural shots.

Units match the procedural kit. Proportions are illustrative, never measured.
"""
from functools import lru_cache
from math import cos, sin
from pathlib import Path
import json
import struct

FOLDER=Path(__file__).with_name("assets")
COMPONENTS={"SCALAR":1,"VEC2":2,"VEC3":3,"VEC4":4,"MAT4":16}
TYPES={5126:"<f4",5125:"<u4",5123:"<u2",5121:"u1"}


def display(c):
    """glTF colours are linear. The Pulse palette and shader expect sRGB."""
    return tuple(12.92*v if v<=.0031308 else 1.055*v**(1/2.4)-.055 for v in c)


def quaternion(m):
    """Unit quaternion (x, y, z, w) from a rotation matrix."""
    import numpy as np
    t=m[0,0]+m[1,1]+m[2,2]
    if t>0:
        s=.5/np.sqrt(t+1)
        q=((m[2,1]-m[1,2])*s,(m[0,2]-m[2,0])*s,(m[1,0]-m[0,1])*s,.25/s)
    elif m[0,0]>m[1,1] and m[0,0]>m[2,2]:
        s=2*np.sqrt(1+m[0,0]-m[1,1]-m[2,2])
        q=(.25*s,(m[0,1]+m[1,0])/s,(m[0,2]+m[2,0])/s,(m[2,1]-m[1,2])/s)
    elif m[1,1]>m[2,2]:
        s=2*np.sqrt(1+m[1,1]-m[0,0]-m[2,2])
        q=((m[0,1]+m[1,0])/s,.25*s,(m[1,2]+m[2,1])/s,(m[0,2]-m[2,0])/s)
    else:
        s=2*np.sqrt(1+m[2,2]-m[0,0]-m[1,1])
        q=((m[0,2]+m[2,0])/s,(m[1,2]+m[2,1])/s,.25*s,(m[1,0]-m[0,1])/s)
    q=np.array(q,dtype=float)
    return q/np.linalg.norm(q)


def rotation(q):
    import numpy as np
    x,y,z,w=q
    return np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],
                     [2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],
                     [2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])


def compose(t,r,s):
    import numpy as np
    m=np.eye(4)
    m[:3,:3]=rotation(r)*np.asarray(s,dtype=float)
    m[:3,3]=t
    return m


def slerp(a,b,u):
    import numpy as np
    d=float(np.dot(a,b))
    if d<0:
        b,d=-b,-d
    if d>.9995:
        q=a+(b-a)*u
        return q/np.linalg.norm(q)
    angle=np.arccos(d)
    return (np.sin((1-u)*angle)*a+np.sin(u*angle)*b)/np.sin(angle)


class Asset:
    def __init__(self,name,path=None):
        import numpy as np
        self.name=name
        data=Path(path or FOLDER/f"{name}.glb").read_bytes()
        magic,version,_=struct.unpack_from("<4sII",data)
        if magic!=b"glTF" or version!=2:
            raise ValueError(f"{name} is not a glTF 2.0 binary")
        size,kind=struct.unpack_from("<I4s",data,12)
        doc=json.loads(data[20:20+size])
        rest=20+size
        blob=b""
        if rest<len(data):
            blob_size,_=struct.unpack_from("<I4s",data,rest)
            blob=data[rest+8:rest+8+blob_size]

        def read(index):
            acc=doc["accessors"][index]
            view=doc["bufferViews"][acc["bufferView"]]
            width=COMPONENTS[acc["type"]]
            dtype=np.dtype(TYPES[acc["componentType"]])
            start=view.get("byteOffset",0)+acc.get("byteOffset",0)
            stride=view.get("byteStride",0) or dtype.itemsize*width
            rows=np.lib.stride_tricks.as_strided(
                np.frombuffer(blob,dtype=dtype,count=(acc["count"]-1)*stride//dtype.itemsize+width,
                              offset=start),
                shape=(acc["count"],width),strides=(stride,dtype.itemsize))
            return np.array(rows,dtype=float if dtype.kind=="f" else int)

        materials=[]
        for mat in doc.get("materials",[]):
            pbr=mat.get("pbrMetallicRoughness",{})
            base=pbr.get("baseColorFactor",[.8,.8,.8,1])[:3]
            emissive=mat.get("emissiveFactor",[0,0,0])
            glow=max(emissive)>0
            color=display(emissive if glow else base)
            materials.append((*color,1. if glow else 0.,pbr.get("metallicFactor",1.),pbr.get("roughnessFactor",1.)))
        self.meshes={}
        self.primitives=[]
        for m,mesh in enumerate(doc.get("meshes",[])):
            parts=[]
            for p,prim in enumerate(mesh["primitives"]):
                if prim.get("mode",4)!=4:
                    continue
                position=read(prim["attributes"]["POSITION"])
                normal=read(prim["attributes"]["NORMAL"])
                order=read(prim["indices"]).ravel() if "indices" in prim else np.arange(len(position))
                key=f"{name}/{m}.{p}"
                self.meshes[key]=np.hstack([position[order],normal[order]]).astype("f4")
                material=materials[prim["material"]] if "material" in prim else (.6,.6,.6,0,0,.6)
                parts.append((key,material))
            self.primitives.append(parts)
        self.nodes=doc["nodes"]
        self.names={node.get("name"):i for i,node in enumerate(self.nodes)}
        self.parent={c:i for i,node in enumerate(self.nodes) for c in node.get("children",())}
        scene=doc["scenes"][doc.get("scene",0)]
        self.roots=scene["nodes"]
        self.rest=[(np.array(n.get("translation",(0,0,0)),dtype=float),
                    np.array(n.get("rotation",(0,0,0,1)),dtype=float),
                    np.array(n.get("scale",(1,1,1)),dtype=float)) for n in self.nodes]
        self.actions={}
        for anim in doc.get("animations",[]):
            channels=[]
            for ch in anim["channels"]:
                target=ch["target"]
                if target.get("path") not in ("translation","rotation","scale") or "node" not in target:
                    continue
                sampler=anim["samplers"][ch["sampler"]]
                times=read(sampler["input"]).ravel()
                values=read(sampler["output"])
                channels.append((target["node"],target["path"],times,values,sampler.get("interpolation","LINEAR")))
            self.actions[anim.get("name",f"action{len(self.actions)}")]=(
                channels,max((c[2][-1] for c in channels),default=0.))
        extras={}
        for node in self.nodes:
            extras.update(node.get("extras") or {})
        self.marks=json.loads(extras.get("pulse_marks","{}"))
        self.anchors=json.loads(extras.get("pulse_anchors","{}"))
        self._rest_world=self.world(None,0)

    def duration(self,action):
        return self.actions[action][1]

    def mark(self,action,name):
        return self.marks[action][name]

    def local(self,action,seconds):
        import numpy as np
        trs=[[t.copy(),r.copy(),s.copy()] for t,r,s in self.rest]
        if action is None:
            return trs
        channels,_=self.actions[action]
        slot={"translation":0,"rotation":1,"scale":2}
        for node,path,times,values,mode in channels:
            cubic=mode=="CUBICSPLINE"
            if cubic:
                values=values[1::3]
            t=min(max(seconds,times[0]),times[-1])
            i=int(np.searchsorted(times,t,side="right"))-1
            i=max(0,min(i,len(times)-1))
            if i>=len(times)-1 or mode=="STEP":
                value=values[i]
            else:
                u=(t-times[i])/max(1e-9,times[i+1]-times[i])
                a,b=values[i],values[i+1]
                value=slerp(a,b,u) if path=="rotation" else a+(b-a)*u
            trs[node][slot[path]]=np.array(value,dtype=float)
        return trs

    def world(self,action,seconds):
        trs=self.local(action,seconds)
        result=[None]*len(self.nodes)

        def visit(i,parent):
            m=compose(*trs[i])
            result[i]=m if parent is None else parent@m
            for c in self.nodes[i].get("children",()):
                visit(c,result[i])
        for root in self.roots:
            visit(root,None)
        return result

    def anchor(self,name,action,seconds,place=None):
        """World position of a named point that rides on a bone."""
        import numpy as np
        bone,point=self.anchors[name]
        i=self.names[bone]
        posed=self.world(action,seconds)[i]
        local=np.linalg.inv(self._rest_world[i])@np.array([*point,1.])
        p=posed@local
        if place is not None:
            p=place@p
        return tuple(float(v) for v in p[:3])

    def draw(self,put,action,seconds,place=None,colors=None):
        """Emit every rigid part at its posed transform.

        place is a 4x4 matrix that positions the whole asset in the shot. colors
        maps part names to replacement palette colours."""
        import numpy as np
        for i,m in enumerate(self.world(action,seconds)):
            node=self.nodes[i]
            if "mesh" not in node or m is None:
                continue
            if place is not None:
                m=place@m
            basis=m[:3,:3]
            scale=np.linalg.norm(basis,axis=0)
            q=quaternion(basis/np.where(scale>1e-9,scale,1))
            for key,material in self.primitives[node["mesh"]]:
                color=(colors or {}).get(node.get("name"),material)
                put(key,tuple(m[:3,3]),tuple(scale),color,0,0,tuple(q))


def placement(x=0.,y=0.,z=0.,turn=0.,scale=1.):
    import numpy as np
    m=np.eye(4)
    m[:3,:3]=np.array([[cos(turn),-sin(turn),0],[sin(turn),cos(turn),0],[0,0,1]])*scale
    m[:3,3]=(x,y,z)
    return m


@lru_cache(maxsize=None)
def load(name):
    return Asset(name)


def mesh(key):
    """Vertex rows for a mesh key such as robot_arm/3.0, for lazy GPU upload."""
    name=key.split("/",1)[0]
    return load(name).meshes[key]


def available():
    return sorted(p.stem for p in FOLDER.glob("*.glb"))
