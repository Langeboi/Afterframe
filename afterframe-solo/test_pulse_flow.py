"""Scene joins, shared object identity and narration timing."""
import os
import unittest
from unittest.mock import Mock

from PIL import ImageChops

import pulse_flow as flow
import pulse_gl
import pulse_video as video


def sequence(*names,subject="chip"):
    beats=[dict(start=6*i,end=6*i+6,visual=name,art=subject,label="Test",line="Test",
                shot=subject if name in ("macro","inspect","assembly") else name,
                set_seed=3,motion={"variant":i%8}) for i,name in enumerate(names)]
    flow.plan(beats)
    return beats


class Connections(unittest.TestCase):
    def test_same_subject_stays_on_screen_across_four_shots(self):
        beats=sequence("chip","chip","chip","chip")
        self.assertEqual(video.pulse_visuals.direct(beats,[]),["chip","macro","inspect","assembly"])
        self.assertEqual(flow.plan(beats),["device"]*3)

    def test_only_supported_handoffs_use_shared_geometry(self):
        beats=sequence("flaw","patch","clock","phrase","routes","gap")
        self.assertEqual([b["join"]["kind"] for b in beats[1:]],
                         ["socket","wipe","dissolve","dissolve","photo"])
        self.assertEqual(beats[0]["socket_variant"],beats[1]["socket_variant"])
        flow.plan(beats,{1:object(),5:object()})
        self.assertNotIn("socket_variant",beats[0])
        self.assertNotIn("leads_to",beats[4])
        self.assertNotIn("continues",beats[5])

    def test_no_missing_piece_at_receiver_until_resend(self):
        stage=Mock()
        beats=sequence("postcard","packets","routes","gap","resend","reassemble")
        self.assertEqual(flow.plan(beats),["photo"]*5)
        for i,t in ((2,17.92),(3,21),(4,24.01)):
            parts=flow.Pose(stage,beats[i],t).parts
            self.assertNotIn(("strip",2),parts)
            for k in (0,1,3):
                self.assertEqual(parts[("strip",k)][1][3][3],2+k)
        returned=flow.Pose(stage,beats[4],29.99).parts
        self.assertIn(("strip",2),returned)
        self.assertIn("sender",returned)
        self.assertIn("handset",returned)
        self.assertGreater(returned[("strip",2)][0][1][2],returned[("strip",1)][0][1][2])

    def test_each_connected_family_has_matching_parts(self):
        stage=Mock()
        for a,b in sorted(flow.PHOTO_EDITS)+[("flaw","patch"),("records","match"),
                ("match","records"),("queue","transfer"),("transfer","concurrent"),
                ("gpu","cooling"),("cooling","vram"),("vram","rebuild")]+[
                (kind,"macro") for kind in sorted(flow.DEVICES)]:
            with self.subTest(a=a,b=b):
                left,right=sequence(a,b,subject=a)
                stage.reset_mock()
                flow.bridge(stage,left,right,6,.5)
                stage.capture.assert_called_once()
                self.assertTrue(stage.put.called)
                if (a,b) in flow.PHOTO_EDITS:
                    ids=[call.args[3][3] for call in stage.put.call_args_list if call.args[3][3]>=2]
                    # The sender retains a separate original during retransmission.
                    originals=int("resend" in (a,b))
                    for n in (2,3,5):
                        self.assertEqual(ids.count(n),1+originals)
                    # Strip 2 can still be departing when packets cut straight to a gap.
                    absent=(a,b) in (("routes","gap"),("gap","resend"))
                    self.assertEqual(ids.count(4),int(not absent)+originals)

    def test_live_illustrations_are_seekable_and_captions_use_original_clock(self):
        beats=sequence("records","queue")
        self.assertEqual(flow.window(beats,1,6),(1,.5))
        self.assertIsNone(flow.window(beats,0,5))
        def render(t):
            return video.frame(beats,[[(0,5.7,"Opening")],[(6,7,"Next sentence")]],t,"Pulse")
        boundary=render(6)
        previous=render(5.99)
        self.assertIsNone(ImageChops.difference(render(6),boundary).getbbox())
        self.assertTrue(ImageChops.difference(boundary,previous).crop((0,1295,1080,1520)).getbbox())

    @unittest.skipUnless(os.getenv("SMOKE"),"set SMOKE=1 to run EGL")
    def test_continuous_3d_at_cut_and_shutter_edges(self):
        with pulse_gl.renderer(True,False) as stage:
            self.assertIsNotNone(stage)
            for pair in (("packets","routes"),("routes","gap"),("flaw","patch"),
                         ("gpu","cooling"),("network","macro"),("memory","inspect")):
                with self.subTest(pair=pair):
                    beats=sequence(*pair,subject=pair[0])
                    for t in (5.42,6,6.58):
                        a,b=[video.frame(beats,[],t+dt,"Pulse",stage=stage,samples=2)
                             for dt in (-.0001,.0001)]
                        delta=ImageChops.difference(a,b).convert("L")
                        self.assertLess(sum(delta.histogram()[25:]),1080*824*.025)
