"""Regression tests for the static layer and the animated foreground."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import ImageChops

import pulse
import pulse_sets
import pulse_video as video
from common import write


class Scenery(unittest.TestCase):
    def test_existing_installations_get_a_switch(self):
        with tempfile.TemporaryDirectory() as tmp:
            state=Path(tmp)
            old=dict(pulse.defaults(),brand="Custom brand",cinematic=False)
            del old["backgrounds"],old["backgroundMotion"]
            write(state/"pulse-settings.json",old)
            self.assertEqual(pulse.config(state),dict(old,backgrounds=True,backgroundMotion=True))
            write(state/"pulse-settings.json",dict(old,backgrounds=False))
            self.assertFalse(pulse.config(state)["backgrounds"])
            with self.assertRaises(pulse.preferences.Invalid):
                pulse.validate(dict(old,backgrounds="false",backgroundMotion=True))
            with self.assertRaises(pulse.preferences.Invalid):
                pulse.validate(dict(old,backgrounds=True,backgroundMotion="false"))

    def test_location_follows_action_and_survives_angle_changes(self):
        beats=[dict(visual=key,shot="gpu") for key in
               ("postcard","gap","patch","queue","records","gpu","macro","assembly","phrase")]
        self.assertEqual(pulse_sets.plan(beats,True,"daily"),
                         ["city","aisle","vault","factory","desk","board","board","board","plain"])
        self.assertEqual(pulse_sets.plan(beats,False,"daily"),["plain"]*len(beats))
        self.assertIs(video.scene_layers("plain",0)[0],video.backdrop())

    def test_caption_and_hook_contrast_on_all_sets(self):
        for name in pulse_sets.SETS:
            bg,lamps=video.scene_layers(name,90)
            self.assertTrue(lamps,name)
            self.assertIs(video.scene_layers(name,90)[0],bg)
            self.assertEqual(bg.size,(1080,1920))
            self.assertIsNotNone(ImageChops.difference(bg,video.backdrop()).getbbox())
            for y in (350,1380):
                # Bright background objects cannot wash out the text.
                self.assertLess(bg.crop((88,y-111,925,y+111)).convert("L").getextrema()[1],105,name)

    def test_lights_change_locally_and_replay_at_the_same_time(self):
        for name in ("city","aisle","vault","factory","board","desk"):
            base,lamps=video.scene_layers(name,90)
            _,_,_,_,period,phase=lamps[0]
            start=(1-phase)*period
            frames=[]
            for t in (start,start+period/2,start):
                frame=base.copy()
                pulse_sets.illuminate(frame,lamps,t)
                frames.append(frame)
            self.assertIsNone(ImageChops.difference(frames[0],frames[2]).getbbox())
            delta=ImageChops.difference(frames[0],frames[1]).convert("L")
            self.assertGreater(delta.getextrema()[1],25,name)
            self.assertLess(sum(delta.histogram()[12:]),1080*1920*.01,name)
            for y in (350,1380):
                self.assertIsNone(delta.crop((88,y-111,925,y+111)).getbbox(),name)

    def test_each_scene_moves_locally_outside_text_bands(self):
        self.assertEqual(pulse_sets.SETS.keys(),pulse_sets.MOVEMENT.keys())
        for name in pulse_sets.SETS:
            with self.subTest(setting=name):
                base,_=video.scene_layers(name,78)
                images=[]
                for t in (1,2.1,1):
                    img=base.copy()
                    pulse_sets.animate(img,name,78,t)
                    images.append(img)
                self.assertIsNone(ImageChops.difference(images[0],images[2]).getbbox())
                delta=ImageChops.difference(images[0],images[1]).convert("L")
                changed=sum(delta.histogram()[3:])
                self.assertGreater(changed,100)
                self.assertLess(changed,1080*1920*.04)
                for y in (350,1380):
                    self.assertIsNone(delta.crop((88,y-111,925,y+111)).getbbox())

    def test_background_motion_can_stop_independently(self):
        beats=[dict(visual="routes",shot="network",art="network",start=0,end=6,line="Two paths.")]
        pulse_sets.plan(beats,True,"daily",motion=False)
        self.assertEqual(beats[0]["setting"],"city")
        with patch.object(pulse_sets,"animate") as motion, patch.object(
                pulse_sets,"illuminate") as lights:
            video.frame(beats,[],1,"Pulse")
            motion.assert_not_called()
            lights.assert_not_called()

    def test_illustrated_fallback_keeps_the_set_still_and_cache_clean(self):
        beats=[dict(visual="routes",shot="network",art="network",start=0,end=6,line="Two paths.")]
        pulse_sets.plan(beats,True,"daily")
        key=beats[0]["set_seed"]
        before=video.scene_layers("city",key)[0].copy()
        a,b=[video.frame(beats,[],t,"Pulse",stage=None) for t in (1,3)]
        diff=ImageChops.difference(a,b)
        self.assertIsNone(diff.crop((100,200,920,460)).getbbox())
        self.assertTrue(diff.crop((0,470,1080,1294)).getbbox())
        self.assertIsNone(ImageChops.difference(before,video.scene_layers("city",key)[0]).getbbox())
        pulse_sets.plan(beats,False,"daily")
        flat=video.frame(beats,[],1,"Pulse",stage=None)
        self.assertIsNone(ImageChops.difference(flat,video.backdrop()).crop((0,0,1080,460)).getbbox())


class Hardware(unittest.TestCase):
    def test_explicit_parts_beat_generic_action_and_bad_headline_tags(self):
        lines=["An NVMe SSD adds storage.", "Each DIMM holds more memory.",
               "Ethernet ports carry traffic.", "The GPU costs more.",
               "A server rack houses the machines.", "Video memory connects to the chip."]
        beats=[dict(art="phone",label="Phone price",kicker="News",line=line) for line in lines]
        video.pulse_parts.direct(beats)
        self.assertEqual(video.pulse_visuals.direct(beats,[]),
                         ["ssd","memory","network","gpu","stack","vram"])

    def test_connectors_and_label_anchors(self):
        model=video.pulse_motion
        class Mesh:
            def __init__(self):
                self.parts=[]
            def __call__(self,name,xyz,size,color,*angles):
                self.parts.append((name,xyz,size,color))
            def capture(self,*args):
                return [(xyz,size) for mesh,xyz,size,c in self.parts if mesh=="box" and c==model.GOLD]
        for kind,n in (("network",64),("gpu",82),("ssd",33),("memory",288)):
            mesh=Mesh()
            mesh.put=mesh
            contacts=model.capture(mesh,kind,1.8,.3)
            if kind=="network":
                contacts=[(xyz,size) for xyz,size in contacts if xyz[1]==-1.63]
            elif kind=="gpu":
                contacts=[(xyz,size) for xyz,size in contacts if xyz[1]<-1.9]
            elif kind in ("ssd","memory"):
                contacts=[(xyz,size) for xyz,size in contacts if size[2]>.01]
            self.assertEqual(len(contacts),n,kind)
            self.assertIsNotNone(model.reference(kind,1.8,.3))
