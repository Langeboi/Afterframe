"""Rebuild the bundled geometry with blender -b --factory-startup -P tools/make_pulse_meshes.py."""
import bmesh
from math import cos, sin, tau
from pathlib import Path
import numpy as np

meshes = {}


def save(name, bm, bevel=0, smooth=False):
    if bevel:
        bmesh.ops.bevel(bm, geom=list(bm.edges), offset=bevel, segments=2,
                         affect="EDGES", clamp_overlap=True)
    bmesh.ops.triangulate(bm, faces=list(bm.faces))
    bm.normal_update()
    meshes[name] = np.asarray([(*v.co, *(v.normal if smooth else f.normal))
                               for f in bm.faces for v in f.verts], dtype="f4")
    bm.free()


def slab(name, outline, bevel):
    bm = bmesh.new()
    base = [bm.verts.new((x,y,-.5)) for x,y in outline]
    top = [bm.verts.new((x,y,.5)) for x,y in outline]
    bm.faces.new(base[::-1])
    bm.faces.new(top)
    for i in range(len(base)):
        bm.faces.new([base[i-1],base[i],top[i],top[i-1]])
    bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
    save(name,bm,bevel)


def arc(r,a):
    return r*cos(a),r*sin(a)


for name,bevel in (("box",0),("case",.035),("key",.105)):
    bm=bmesh.new()
    bmesh.ops.create_cube(bm,size=1)
    save(name,bm,bevel)

for name,segments in (("pin",12),("drum",56)):
    bm=bmesh.new()
    bmesh.ops.create_cone(bm,cap_ends=True,segments=segments,radius1=.5,radius2=.5,depth=1)
    save(name,bm)

# Twisted swept blades with individual leading and trailing edges.
bm=bmesh.new()
for j in range(11):
    rows=[]
    for i in range(9):
        u=i/8
        r=.115+.365*u
        a=j*tau/11+.43*u*u
        half=.22-.059*u
        row=[bm.verts.new((*arc(r,a+side*half),side*(.14+.26*u)+z))
             for side,z in ((-1,-.065),(1,-.065),(1,.065),(-1,.065))]
        if rows:
            for n in range(4):
                bm.faces.new([rows[-1][n-1],rows[-1][n],row[n],row[n-1]])
        rows.append(row)
    bm.faces.new(rows[0])
    bm.faces.new(rows[-1][::-1])
bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
save("impeller",bm)

for name,r in (("rim",.454),("trim",.49)):
    bm=bmesh.new()
    rings=[[bm.verts.new((*arc(radius,i*tau/72),z)) for i in range(72)]
           for radius,z in ((.5,-.5),(.5,.5),(r,.5),(r,-.5))]
    for j in range(4):
        for i in range(72):
            bm.faces.new([rings[j-1][i-1],rings[j-1][i],rings[j][i],rings[j][i-1]])
    bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
    save(name,bm)

slab("armor",[(-.5,-.3),(-.39,-.5),(.32,-.5),(.5,-.29),(.5,.29),
              (.39,.5),(-.32,.5),(-.5,.29)],.02)
slab("stripe",[(-.5,-.5),(.28,-.5),(.5,.5),(-.28,.5)],.01)
bm=bmesh.new()
bmesh.ops.create_icosphere(bm,subdivisions=2,radius=.5)
save("orb",bm,smooth=True)
np.savez_compressed(Path(__file__).resolve().parents[1]/"pulse_meshes.npz",**meshes)
