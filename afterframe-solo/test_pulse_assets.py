import os
from math import dist
import unittest

import numpy as np

import pulse_assets
import pulse_flow
import pulse_motion as motion
import pulse_rigs
import pulse_visuals


class RiggedAssets(unittest.TestCase):
    def setUp(self):
        self.arm=pulse_assets.load("robot_arm")

    def test_bundled_asset_has_named_parts_and_actions(self):
        self.assertIn("robot_arm",pulse_assets.available())
        self.assertEqual(set(self.arm.actions),{"pick_place","inspect"})
        for name in ("turret","shoulder","elbow","wrist","finger_l","finger_r","gripper_body","forearm"):
            self.assertIn(name,self.arm.names)
        self.assertLess(self.arm.mark("pick_place","grip"),self.arm.mark("pick_place","place"))
        self.assertAlmostEqual(self.arm.duration("pick_place"),self.arm.mark("pick_place","done"),places=2)
        for rows in self.arm.meshes.values():
            self.assertEqual(rows.shape[1],6)
            self.assertEqual(len(rows)%3,0)

    def test_materials_carry_finish_and_glow(self):
        materials={m for parts in self.arm.primitives for _,m in parts}
        self.assertTrue(any(m[3]==1 for m in materials),"emissive accents")
        self.assertTrue(any(m[4]>.5 and m[3]==0 for m in materials),"metal parts")
        for m in materials:
            self.assertEqual(len(m),6)
            self.assertTrue(all(0<=v<=1 for v in m[:3]))

    def test_action_moves_joints_and_parts(self):
        clip="pick_place"
        start=self.arm.world(clip,0)
        grip=self.arm.world(clip,self.arm.mark(clip,"grip"))
        hand=self.arm.names["gripper_body"]
        self.assertGreater(np.linalg.norm(start[hand][:3,3]-grip[hand][:3,3]),.2)
        # Fingers close at the grip mark.
        left,right=self.arm.names["finger_left"],self.arm.names["finger_right"]
        gap=lambda world:np.linalg.norm(world[left][:3,3]-world[right][:3,3])
        self.assertLess(gap(grip),gap(self.arm.world(clip,self.arm.mark(clip,"reach"))))
        # Rotations stay rigid: each part's basis remains orthonormal.
        for m in grip:
            basis=m[:3,:3]/np.linalg.norm(m[:3,:3],axis=0)
            self.assertTrue(np.allclose(basis.T@basis,np.eye(3),atol=1e-4))

    def test_carried_part_follows_the_gripper(self):
        clip="pick_place"
        marks=self.arm.marks[clip]
        pick=self.arm.anchor("grip",clip,marks["grip"])
        drop=self.arm.anchor("grip",clip,marks["place"])
        self.assertGreater(dist(pick,drop),1.5)
        self.assertAlmostEqual(pick[2],drop[2],places=2)
        rows=[]
        put=lambda *a:rows.append(a)
        for u,where in ((.1,pick),(.98,drop)):
            rows.clear()
            pulse_rigs.robot(put,u*5,u)
            carried=[r for r in rows if r[0]=="case" and r[2]==(.34,.34,.07)]
            self.assertTrue(any(dist(r[1][:2],where[:2])<1e-6 for r in carried),u)
        # The grip lands on the spoken cue.
        self.assertAlmostEqual(pulse_rigs.timeline(marks,self.arm.duration(clip),.45),marks["grip"])

    def test_draw_emits_quaternions(self):
        rows=[]
        self.arm.draw(lambda *a:rows.append(a),"inspect",1.2)
        self.assertEqual(len(rows),sum(len(self.arm.primitives[n["mesh"]]) for n in self.arm.nodes if "mesh" in n))
        for row in rows:
            self.assertAlmostEqual(float(np.linalg.norm(row[6])),1,places=5)
            self.assertTrue(row[0].startswith("robot_arm/"))

    def test_quaternion_round_trip(self):
        for q in ((0,0,0,1),(.5,.5,.5,.5),(0,.6,0,.8),(.1,-.7,.2,.677)):
            q=np.array(q)/np.linalg.norm(q)
            back=pulse_assets.quaternion(pulse_assets.rotation(q))
            self.assertTrue(np.allclose(back,q,atol=1e-6) or np.allclose(back,-q,atol=1e-6))

    def test_robot_lines_choose_the_rig(self):
        for line in ("Robot arms now sort chips on the line.","The humanoid learned the task.",
                     "An automated factory runs overnight."):
            self.assertEqual(motion.shot(dict(art="chip",line=line)),"robot")
        self.assertIn("robot",pulse_visuals.TECHNICAL)
        self.assertEqual(motion.reference("robot",1,.45)[0],"Gripper")

    def test_flow_pose_records_orientation(self):
        rows=[]
        stage=type("S",(),{"put":lambda self,*a:rows.append(a)})()
        a=("robot_arm/0.0",(0,0,0),(1,1,1),(.1,.2,.3,0),0,0,(0,0,0,1))
        b=("robot_arm/0.0",(1,0,0),(1,1,1),(.1,.2,.3,0),0,0,(0,0,.7071068,.7071068))
        pulse_flow.move(stage,a,b,.5,0)
        q=rows[0][6]
        self.assertAlmostEqual(np.linalg.norm(q),1,places=6)
        self.assertAlmostEqual(q[2],np.sin(np.pi/8),places=5)


@unittest.skipUnless(os.getenv("SMOKE"),"set SMOKE=1 to run EGL")
class RiggedRender(unittest.TestCase):
    def test_robot_renders_and_moves(self):
        import pulse_gl
        from PIL import ImageChops
        with pulse_gl.renderer(True,False) as stage:
            frames=[motion.capture(stage,"robot",u*5,u) for u in (.1,.45,.8)]
            for img in frames:
                self.assertTrue(img.getchannel("A").getbbox())
            for a,b in zip(frames,frames[1:]):
                self.assertTrue(ImageChops.difference(a.convert("RGB"),b.convert("RGB")).getbbox())
            x,y=stage.project(pulse_rigs.gripper(4,.8))
            self.assertTrue(0<x<1080 and 0<y<824)


if __name__=="__main__":
    unittest.main()
