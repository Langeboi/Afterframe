"""Author the rigged Pulse assets in Blender and export them as glTF binaries.

Run from afterframe-solo with Blender 4.2 or newer:

    blender -b --factory-startup --python-exit-code 1 -P tools/make_pulse_assets.py

The bpy module from PyPI works too: python tools/make_pulse_assets.py

Each asset is an armature whose bones carry rigid parts. Every action is a
separate glTF animation. Named timing marks for each action are stored as JSON
in the armature's ``pulse_marks`` custom property, which the exporter writes to
the node's extras. pulse_assets.py reads the result without Blender.
"""
import json
from math import radians, tau
from pathlib import Path

import bpy

FPS = 30
OUT = Path(__file__).resolve().parents[1] / "assets"

# Pulse palette in display sRGB. Blender colours are linear.
PALETTE = {
    "body": ((.105, .18, .26), 0, .5, 0),
    "gun": ((.21, .31, .4), .5, .42, 0),
    "metal": ((.52, .64, .71), .85, .36, 0),
    "silver": ((.77, .86, .92), .85, .28, 0),
    "ink": ((.047, .082, .14), 0, .46, 0),
    "accent": ((.21, .94, 1.), 0, .4, 1),
    "warm": ((1., .43, .12), 0, .4, 1),
    "rubber": ((.03, .05, .08), 0, .8, 0),
}


def linear(c):
    return tuple(v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in c)


def material(name):
    if name in bpy.data.materials:
        return bpy.data.materials[name]
    color, metal, rough, glow = PALETTE[name]
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*linear(color), 1)
    bsdf.inputs["Metallic"].default_value = metal
    bsdf.inputs["Roughness"].default_value = rough
    if glow:
        bsdf.inputs["Emission Color"].default_value = (*linear(color), 1)
        bsdf.inputs["Emission Strength"].default_value = 1.0
    return mat


def finish(obj, mat, bevel=0., segments=2, smooth=False):
    obj.data.materials.append(material(mat))
    if bevel:
        mod = obj.modifiers.new("bevel", "BEVEL")
        mod.width = bevel
        mod.segments = segments
        mod.limit_method = "ANGLE"
    if smooth:
        for poly in obj.data.polygons:
            poly.use_smooth = True
    return obj


def cylinder(name, radius, depth, loc, mat, rot=(0, 0, 0), vertices=40, bevel=.02):
    bpy.ops.mesh.primitive_cylinder_add(vertices=vertices, radius=radius, depth=depth, location=loc, rotation=rot)
    obj = bpy.context.object
    obj.name = name
    return finish(obj, mat, bevel, smooth=True)


def box(name, size, loc, mat, bevel=.03, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc, rotation=rot)
    obj = bpy.context.object
    obj.name = name
    obj.scale = size
    bpy.ops.object.transform_apply(scale=True)
    return finish(obj, mat, bevel)


def ring(name, radius, minor, loc, mat, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_torus_add(major_radius=radius, minor_radius=minor, location=loc, rotation=rot,
                                     major_segments=48, minor_segments=10)
    obj = bpy.context.object
    obj.name = name
    return finish(obj, mat, smooth=True)


def attach(obj, rig, bone):
    """Parent a rigid part to a bone without moving it."""
    world = obj.matrix_world.copy()
    obj.parent = rig
    obj.parent_type = "BONE"
    obj.parent_bone = bone
    bpy.context.view_layer.update()
    obj.matrix_world = world


def key(rig, frame, pose):
    for bone, (axis, degrees) in pose.items():
        pb = rig.pose.bones[bone]
        if axis == "slide":
            pb.location = (degrees, 0, 0)
            pb.keyframe_insert("location", frame=frame)
            continue
        pb.rotation_mode = "XYZ"
        angles = [0, 0, 0]
        angles["xyz".index(axis)] = radians(degrees)
        pb.rotation_euler = angles
        pb.keyframe_insert("rotation_euler", frame=frame)


def action(rig, name, keys, marks):
    act = bpy.data.actions.new(name)
    act.use_fake_user = True
    rig.animation_data_create()
    rig.animation_data.action = act
    for frame, pose in keys:
        key(rig, frame, pose)
    rig.animation_data.action = None
    return {name: {mark: round(frame / FPS, 4) for mark, frame in marks.items()}}


def robot_arm():
    """A six-axis style pick-and-place arm. Proportions are illustrative."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps = FPS
    bpy.ops.object.armature_add(enter_editmode=True, location=(0, 0, 0))
    rig = bpy.context.object
    rig.name = "robot_arm"
    arm = rig.data
    arm.name = "robot_arm_rig"
    bones = arm.edit_bones
    bones.remove(bones[0])
    # Bones in the X-Z plane, so bends are rotations about each bone's local Z.
    layout = [("turret", None, (0, 0, .30), (0, 0, .62)),
              ("shoulder", "turret", (0, 0, .62), (0, 0, 2.02)),
              ("elbow", "shoulder", (0, 0, 2.02), (1.30, 0, 2.02)),
              ("wrist", "elbow", (1.30, 0, 2.02), (1.30, 0, 1.62)),
              ("finger_l", "wrist", (1.30, 0, 1.62), (1.30, 0, 1.30)),
              ("finger_r", "wrist", (1.30, 0, 1.62), (1.30, 0, 1.30))]
    for name, parent, head, tail in layout:
        b = bones.new(name)
        b.head, b.tail = head, tail
        b.roll = 0
        if parent:
            b.parent = bones[parent]
            b.use_connect = False
    bpy.ops.object.mode_set(mode="OBJECT")

    parts = []
    parts.append((cylinder("base_plate", .78, .12, (0, 0, .06), "gun", vertices=64), None))
    parts.append((ring("base_glow", .74, .022, (0, 0, .125), "accent"), None))
    parts.append((cylinder("base_column", .46, .22, (0, 0, .22), "body"), None))
    for i in range(8):
        from math import cos, sin
        a = i * tau / 8
        parts.append((cylinder(f"bolt_{i}", .045, .05, (.64 * cos(a), .64 * sin(a), .14), "silver", vertices=12, bevel=0), None))
    parts.append((cylinder("turret_drum", .40, .34, (0, 0, .47), "metal", vertices=64), "turret"))
    parts.append((ring("turret_glow", .405, .018, (0, 0, .6), "accent"), "turret"))
    parts.append((cylinder("shoulder_hub", .27, .62, (0, 0, .78), "gun", rot=(radians(90), 0, 0)), "turret"))
    parts.append((ring("shoulder_cap_glow", .2, .02, (0, -.32, .78), "accent", rot=(radians(90), 0, 0)), "turret"))
    parts.append((box("upper_arm", (.36, .30, 1.28), (0, 0, 1.40), "body", bevel=.06), "shoulder"))
    parts.append((box("upper_arm_stripe", (.05, .02, .8), (0, -.155, 1.40), "warm", bevel=.006), "shoulder"))
    parts.append((box("forearm_stripe", (.6, .02, .04), (.7, -.125, 2.02), "accent", bevel=.006), "elbow"))
    parts.append((cylinder("elbow_hub", .22, .5, (0, 0, 2.02), "gun", rot=(radians(90), 0, 0)), "shoulder"))
    parts.append((ring("elbow_glow", .16, .018, (0, -.26, 2.02), "accent", rot=(radians(90), 0, 0)), "shoulder"))
    parts.append((box("forearm", (1.08, .24, .24), (.66, 0, 2.02), "body", bevel=.05), "elbow"))
    parts.append((cylinder("forearm_motor", .13, .32, (.28, 0, 2.20), "metal", rot=(0, radians(90), 0)), "elbow"))
    parts.append((cylinder("wrist_hub", .14, .34, (1.30, 0, 2.02), "gun", rot=(radians(90), 0, 0)), "elbow"))
    parts.append((cylinder("wrist_flange", .17, .1, (1.30, 0, 1.80), "metal"), "wrist"))
    parts.append((box("gripper_body", (.42, .22, .14), (1.30, 0, 1.68), "gun", bevel=.03), "wrist"))
    parts.append((cylinder("camera_eye", .045, .06, (1.30, -.12, 1.68), "accent", rot=(radians(90), 0, 0), vertices=16, bevel=0), "wrist"))
    parts.append((box("finger_left", (.06, .16, .32), (1.18, 0, 1.46), "silver", bevel=.015), "finger_l"))
    parts.append((box("pad_left", (.02, .14, .12), (1.21, 0, 1.36), "rubber", bevel=.005), "finger_l"))
    parts.append((box("finger_right", (.06, .16, .32), (1.42, 0, 1.46), "silver", bevel=.015), "finger_r"))
    parts.append((box("pad_right", (.02, .14, .12), (1.39, 0, 1.36), "rubber", bevel=.005), "finger_r"))
    for obj, bone in parts:
        if bone:
            attach(obj, rig, bone)
        else:
            obj.parent = rig

    rest = {"turret": ("y", 0), "shoulder": ("z", 0), "elbow": ("z", 0), "wrist": ("z", 0),
            "finger_l": ("slide", 0), "finger_r": ("slide", 0)}

    def pose(**changes):
        result = dict(rest)
        for bone, value in changes.items():
            result[bone] = (rest[bone][0], value)
        return result

    open_hand = dict(finger_l=-.07, finger_r=.07)
    grip = dict(finger_l=.06, finger_r=-.06)
    up = dict(shoulder=-8, elbow=10, wrist=-2)
    down = dict(shoulder=-34, elbow=50, wrist=-16)
    marks = {}
    marks.update(action(rig, "pick_place", [
        (0, pose(turret=-83, **up, **open_hand)),
        (30, pose(turret=-83, **down, **open_hand)),
        (40, pose(turret=-83, **down, **open_hand)),
        (48, pose(turret=-83, **down, **grip)),
        (66, pose(turret=-83, **up, **grip)),
        (92, pose(turret=-183, **up, **grip)),
        (106, pose(turret=-183, **down, **grip)),
        (114, pose(turret=-183, **down, **open_hand)),
        (132, pose(turret=-183, **up, **open_hand)),
    ], {"reach": 30, "grip": 48, "carry": 79, "place": 110, "done": 132}))
    marks.update(action(rig, "inspect", [
        (0, pose(turret=-20, **up, **grip)),
        (24, pose(turret=0, shoulder=12, elbow=-30, wrist=18, **grip)),
        (60, pose(turret=24, shoulder=12, elbow=-30, wrist=-30, **grip)),
        (90, pose(turret=-10, shoulder=6, elbow=-18, wrist=10, **grip)),
    ], {"present": 24, "turn": 60, "done": 90}))
    rig["pulse_marks"] = json.dumps(marks, sort_keys=True)
    # The grip point is where carried parts attach; the fingers close on it.
    rig["pulse_anchors"] = json.dumps({"grip": ["wrist", [1.30, 0, 1.34]], "eye": ["wrist", [1.30, -.12, 1.68]]})
    rig.data.pose_position = "POSE"
    return rig


def export(name):
    OUT.mkdir(exist_ok=True)
    path = OUT / f"{name}.glb"
    bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB", export_yup=False,
                              export_apply=True, export_extras=True, export_animations=True,
                              export_animation_mode="ACTIONS", export_force_sampling=True,
                              export_frame_range=False, export_anim_single_armature=True,
                              export_materials="EXPORT", export_cameras=False, export_lights=False,
                              export_skins=False)
    print("wrote", path, path.stat().st_size)


robot_arm()
export("robot_arm")
