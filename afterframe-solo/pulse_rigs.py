"""Shots built around rigged Blender assets. Units are illustrative, never measurements.

The asset supplies the motion: each joint follows the keyframed action from
tools/make_pulse_assets.py. Python only places the asset, maps scene progress
onto the action's named marks and attaches props to the asset's anchors, so a
carried part always sits in the gripper instead of on a hand-tuned path.
"""
import pulse_assets
from pulse_materials import AQUA, BODY, DIE, GOLD, GUN, INK, LIME, PCB, TEAL


def timeline(marks,length,u,cue=.45):
    """Map scene progress so the action's key moment lands on the spoken cue."""
    key=marks["grip"]
    if u<=cue:
        return key*u/cue
    return key+(length-key)*(u-cue)/(1-cue)


def package(p,x,y,z,glow=0.):
    """A small chip package carried by the arm. Pins face down."""
    p("case",(x,y,z),(.34,.34,.07),INK)
    p("case",(x,y,z+.042),(.22,.22,.016),DIE if glow<.5 else AQUA)
    p("box",(x,y,z-.044),(.3,.3,.018),GOLD)


def tray(p,x,y,top,lit,t):
    """A pedestal with an indicator that lights while it holds a part."""
    p("case",(x,y,top/2),(.62,.62,top),GUN)
    p("case",(x,y,top-.02),(.5,.5,.04),PCB)
    p("box",(x,y-.33,top-.06),(.36,.03,.05),LIME if lit else TEAL)


def robot(p,t,u):
    arm=pulse_assets.load("robot_arm")
    clip="pick_place"
    marks=arm.marks[clip]
    length=arm.duration(clip)
    seconds=timeline(marks,length,u)
    # Fixed pick and place points come from the rig itself at the grip and release marks.
    pick=arm.anchor("grip",clip,marks["grip"])
    drop=arm.anchor("grip",clip,marks["place"])
    floor=-.05
    p("case",(0,0,floor-.06),(5.2,3.0,.12),BODY)
    for i in range(5):
        p("box",(-1.8+i*.9,-1.36,floor+.005),(.5,.04,.012),AQUA if (i+int(t*3))%5==0 else TEAL)
    height=pick[2]-.08
    tray(p,pick[0],pick[1],height,seconds<marks["grip"],t)
    tray(p,drop[0],drop[1],height,seconds>=marks["place"],t)
    if seconds<marks["grip"]:
        where=pick
    elif seconds<marks["place"]:
        where=arm.anchor("grip",clip,seconds)
    else:
        where=drop
    package(p,where[0],where[1],where[2]+.0,glow=1. if marks["grip"]<=seconds<marks["place"] else 0.)
    # A queue of waiting parts beside the pick tray, and finished parts beside the drop.
    for i in range(3):
        if seconds<marks["grip"] or i<2:
            package(p,pick[0]+.5+.3*i,pick[1]+.1,floor+.06)
        package(p,drop[0]-.5-.3*i,drop[1]+.1,floor+.06)
    arm.draw(p,clip,seconds)
    return -8,26,5.3,(0,-.1,.95)


def gripper(t,u):
    """Tracking label anchor for the gripper during the robot shot."""
    arm=pulse_assets.load("robot_arm")
    clip="pick_place"
    return arm.anchor("grip",clip,timeline(arm.marks[clip],arm.duration(clip),u))
