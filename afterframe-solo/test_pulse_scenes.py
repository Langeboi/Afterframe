"""Offline director, budget, fallback, and physical animation checks."""
import os
import unittest
from unittest.mock import patch

from PIL import Image,ImageChops,ImageDraw

import pulse_gl
import pulse_scenes as scenes
import pulse_visuals as visuals


class Director(unittest.TestCase):
    def test_camera_move_centers_on_spoken_boundary(self):
        beat=dict(art="network",line="Packets can disappear. TCP can resend them.",start=2,end=8)
        words=[(a,a+.3,w) for a,w in zip([2,2.4,3,4.7,5.4,6,6.6],beat["line"].split())]
        visuals.direct([beat],words)
        self.assertEqual(beat["cut_at"],.45)
        beat.update(end=5)
        visuals.direct([beat],words)
        self.assertNotIn("cut_at",beat)

    def test_two_moves_require_separated_narration_cues(self):
        words="A file arrives. The scanner checks it. The patch follows.".split()
        speech=[(i,i+1,w) for i,w in enumerate(words)]
        self.assertEqual(visuals.camera_cuts(words,speech,0,10),[.3,.7])
        self.assertEqual(visuals.camera_cuts(["word"]*10,speech,0,10),[])
        speech[5]=(5,5.7,"word")
        self.assertEqual(visuals.camera_cuts(["word"]*10,speech,0,10),[.6])

    def test_angled_passes_are_distinct_and_keep_the_same_pose_time(self):
        params=(0,35,10,(0,0,0))
        paths=set()
        for v in range(len(scenes.CAMERAS)):
            poses=tuple(scenes.camera(params,v,u,[.3,.7]) for u in (.05,.22,.33,.68,.74,.98))
            self.assertEqual(len(set(poses)),6)
            self.assertTrue(all(13<=el<=86 and w>0 for _,el,w,_ in poses))
            paths.add(poses)
        self.assertEqual(len(paths),8)

    def test_smooth_camera_position_and_speed_at_each_cue_and_edge(self):
        params=(12,35,10,(1,2,3))
        for duration,cues in ((4.5,[.4]),(6.5,[.32,.61]),(12,[.24,.75])):
            moves=list(scenes.camera_moves(cues,duration))
            self.assertEqual(len(moves),len(cues))
            previous=0
            for start,cue,end in moves:
                self.assertGreater(start,previous)
                self.assertLess(end,1)
                self.assertAlmostEqual((start+end)/2,cue)
                self.assertLessEqual((end-start)*duration,2.201)
                previous=end
                for variant in range(len(scenes.CAMERAS)):
                    def pose(u):
                        az,el,w,target=scenes.camera(params,variant,u,cues,duration=duration)
                        return az,el,w,*target
                    for mark in (start,cue,end):
                        step=.00001/duration
                        for a,b,c in zip(pose(mark-step),pose(mark),pose(mark+step)):
                            self.assertLess(abs(c-a),.002)
                            self.assertLess(abs((c-b)-(b-a))/.00001,.01)

    def test_budget_degrades_to_single_pass(self):
        with patch.object(scenes.time,"monotonic",return_value=1000):
            self.assertEqual(scenes.sample_count(.5,1000,15000),9)
            self.assertEqual(scenes.sample_count(.5,1000,2900),2)
            self.assertEqual(scenes.sample_count(.5,1000,1200),1)
            beat=dict(visual="patch",start=0,end=6,line="A patch.")
            with patch.object(scenes,"capture") as render:
                stats=scenes.prepare(object(),[beat],"edition",1210,1250,True)
                render.assert_not_called()
            self.assertEqual(stats["previews"],0)
            self.assertEqual(stats["samples"],1)
            self.assertIn("motion",beat)
            scenes.prepare(None,[beat],"edition",1210,1250,True)
            self.assertNotIn("motion",beat)

    def test_score_prefers_visible_framing(self):
        blank=Image.new("RGBA",(80,61))
        clipped=Image.new("RGBA",(80,61),"red")
        contained=blank.copy()
        ImageDraw.Draw(contained).rectangle((20,14,60,46),fill="red")
        for poor in (clipped,blank):
            self.assertGreater(scenes.framing([contained]*4),scenes.framing([poor]*4))

    def test_shutter_advances_across_legacy_and_multiple_cues(self):
        beat=dict(motion={"variant":1},start=1,end=6,cut_at=.4)
        for cue in (.4,.7):
            if cue==.7:
                beat["cuts"]=[.4,.7]
            with patch.object(scenes,"capture",return_value=Image.new("RGBA",(4,3))) as draw:
                scenes.exposure(unittest.mock.Mock(),beat,1+5*cue,cue,9,30)
            self.assertEqual(draw.call_count,9)
            for i,call in enumerate(draw.call_args_list):
                t,u=call.args[2:4]
                self.assertAlmostEqual(t,1+5*cue+(i/8-.5)*.42/30)
                self.assertAlmostEqual(t,1+5*u)

    @unittest.skipUnless(os.getenv("SMOKE"),"set SMOKE=1 to run EGL")
    def test_rendered_camera_moves_do_not_jump(self):
        with pulse_gl.renderer(True,False) as stage:
            for variant in range(len(scenes.CAMERAS)):
                beat=dict(visual="postcard",start=0,end=7,cuts=[.33,.67],motion={"variant":variant})
                for cue in beat["cuts"]:
                    a,b=[scenes.exposure(stage,beat,u*7,u,1,30) for u in (cue-.00001,cue+.00001)]
                    delta=ImageChops.difference(a,b).convert("L")
                    self.assertLess(sum(delta.histogram()[25:]),a.width*a.height*.01)

    def test_varied_repeatable_camera_selection(self):
        beats=[dict(line="Same topic",start=6*i,end=6*i+6,visual="patch") for i in range(4)]
        beats.append(dict(line="Word window",start=24,end=30,visual="context",shot="chip"))
        with patch.object(scenes,"capture",return_value=Image.new("RGBA",(30,24))):
            def plan(edition):
                stats=scenes.prepare(object(),beats,edition,None,900,False)
                self.assertEqual(stats["previews"],192)
                self.assertNotIn("motion",beats[-1])
                return [b["motion"]["variant"] for b in beats[:-1]]
            variants=plan("first")
            self.assertEqual(len(set(variants[:3])),3)
            self.assertEqual(variants,plan("first"))
            self.assertTrue(any(variants!=plan(str(i)) for i in range(6)))

    def test_preview_and_report_use_the_same_camera_times(self):
        beat=dict(line="A patch.",start=6,end=12,visual="patch",cuts=[.5])
        with patch.object(scenes,"capture",return_value=Image.new("RGBA",(30,24))) as render:
            stats=scenes.prepare(object(),[beat],"edition",None,900,False)
        self.assertEqual(stats["moves"],1)
        self.assertEqual(beat["motion"]["move_windows_s"],[[7.9,9,10.1]])
        for mark in beat["motion"]["move_windows_s"][0]:
            self.assertEqual(sum(round(call.args[2],3)==mark for call in render.call_args_list),8)

    @unittest.skipUnless(os.getenv("SMOKE"),"set SMOKE=1 to run EGL")
    def test_every_physical_analogy_has_visible_motion(self):
        with pulse_gl.renderer(True,False) as stage:
            self.assertIsNotNone(stage)
            for key in sorted(scenes.PACKETS|scenes.MECHANISMS):
                with self.subTest(key=key):
                    beat=dict(visual=key,missing=True,shot="chip",start=0,end=6)
                    a,b=[scenes.capture(stage,beat,6*u,u,2) for u in (.15,.79)]
                    for img in (a,b):
                        self.assertTrue(img.getchannel("A").getbbox())
                    self.assertTrue(ImageChops.difference(a.convert("RGB"),b.convert("RGB")).getbbox())
        with pulse_gl.renderer(True,True) as stage:
            beat=dict(visual="postcard",start=0,end=6,line="What if your picture disappears?",missing=True)
            stats=scenes.prepare(stage,[beat],"",None,900,True)
            self.assertEqual(stats["previews"],48)
            img=scenes.exposure(stage,beat,2,.333,stats["samples"],30)
            self.assertTrue(img.getbbox())
