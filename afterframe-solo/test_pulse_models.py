import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

import pulse_flow
import pulse_models as models
import pulse_motion as motion
import pulse_news as news
import pulse_visuals

EXAMPLES=json.loads(Path(__file__).with_name("tools").joinpath("story_models.json").read_text())
LINES=["Can a battery stop catching fire?","Today's cells use a flammable liquid inside.",
       "The new design swaps it for a thin ceramic layer.","Tests kept the cell stable after a thousand cycles.",
       "It still costs more to make at scale.","Safer cells could reach cars within years."]


def beats(lines=LINES):
    return [dict(line=line,art="battery",label="Cell",start=6*i,end=6*i+6) for i,line in enumerate(lines)]


class Validation(unittest.TestCase):
    def test_examples_are_valid_and_unchanged(self):
        for name,spec in EXAMPLES.items():
            with self.subTest(name=name):
                clean=models.validate(spec)
                self.assertEqual([p["name"] for p in clean["parts"]],[p["name"] for p in spec["parts"]])
                self.assertEqual(clean["scenes"],spec["scenes"])

    def test_cleans_untrusted_values(self):
        spec=dict(subject="x"*200,label="",focus="nope",parts=[
            dict(name="Base!!",shape="block",size="huge",color="purple",on="ground",side="top",count=99,arrange="row"),
            dict(name="a",shape="slab",on="b"),dict(name="b",shape="slab",on="a"),
            dict(name="laser",shape="death ray"),dict(name="a",shape="chip")],
            scenes=[dict(scene="mechanism",action="flow",part="a",target="a"),
                    dict(scene="evidence",action="teleport",part="a"),
                    dict(scene="limits",action="glow",part="a",target="ignored"),
                    dict(scene="limits",action="spin",part="b")])
        clean=models.validate(spec)
        self.assertEqual([p["name"] for p in clean["parts"]],["base","a","b"])
        base=clean["parts"][0]
        self.assertEqual((base["size"],base["color"],base["count"]),("medium","body",12))
        # A cycle between a and b is broken by attaching to the ground.
        self.assertTrue(any(p["on"]=="ground" for p in clean["parts"][1:]))
        self.assertEqual(clean["scenes"],[dict(scene="limits",action="glow",part="a",target="")])
        self.assertEqual(len(clean["subject"]),models.LIMITS["subject"])
        self.assertIn(clean["focus"],{"a","b","base"})

    def test_part_named_ground_does_not_recurse(self):
        # A writer once named its floor part "ground", which made the layout
        # place it on itself forever (RecursionError while aligning captions).
        spec=dict(parts=[dict(name="Ground",shape="slab",on="ground"),dict(name="case",shape="block",on="ground"),
                         dict(name="lid",shape="slab",on="ground",side="top"),
                         dict(name="chip",shape="chip",on="case")],
                  scenes=[dict(scene="mechanism",action="glow",part="chip",target="")])
        clean=models.validate(spec)
        self.assertNotIn("ground",[p["name"] for p in clean["parts"]])
        self.assertEqual(len(models.Model(clean).copies),3)

    def test_layout_skips_self_and_circular_parents(self):
        parts=[dict(name=n,shape="block",size="medium",color="body",on=on,side="top",count=1,arrange="single")
               for n,on in (("base","ground"),("a","base"),("b","a"),("c","c"))]
        parts[1]["on"]="b"  # a and b sit on each other
        parts.append(dict(parts[0],name="top",on="base"))
        model=models.Model(dict(parts=parts,scenes=[]))
        self.assertEqual([c["name"] for c in model.copies],["base","top"])

    def test_rejects_unusable_descriptions(self):
        for spec in (None,[],dict(parts=[dict(name="a",shape="block")]),
                     dict(parts=[dict(name=n,shape="block") for n in "abc"],scenes=[])):
            with self.assertRaises(models.Invalid):
                models.validate(spec)
        crowded=dict(parts=[dict(name="a",shape="block",count=12),dict(name="b",shape="chip",on="a",count=12),
                            dict(name="c",shape="pin" if False else "light",on="b",count=12)],
                     scenes=[dict(scene="context",action="glow",part="a")])
        with self.assertRaises(models.Invalid):
            models.validate(crowded)

    def test_schema_limits_values_to_the_kit(self):
        schema=models.design_schema()
        piece=schema["properties"]["parts"]["items"]["properties"]
        self.assertEqual(set(piece["shape"]["enum"]),set(models.SHAPES))
        self.assertEqual(set(schema["properties"]["scenes"]["items"]["properties"]["action"]["enum"]),set(models.ACTIONS))


class Layout(unittest.TestCase):
    def test_parts_sit_on_the_ground_and_fit_the_frame(self):
        for name,spec in EXAMPLES.items():
            model=models.build(models.validate(spec))
            with self.subTest(name=name):
                for c in model.copies:
                    self.assertGreaterEqual(c["center"][2]-c["size"][2]/2,-1e-6)
                self.assertLessEqual(model.hi[0]-model.lo[0],4.7)
                az,el,width,target=model.view()
                self.assertGreater(width,model.hi[0]-model.lo[0])

    def test_children_rest_on_their_parent(self):
        model=models.build(models.validate(EXAMPLES["stacked memory"]))
        board=next(c for c in model.copies if c["name"]=="interposer")
        top=board["center"][2]+board["size"][2]/2
        for c in model.copies:
            if c["name"] in ("processor","base die"):
                self.assertAlmostEqual(c["center"][2]-c["size"][2]/2,top,places=5)
        dies=sorted(c["center"][2] for c in model.copies if c["name"]=="memory die")
        self.assertEqual(len(dies),8)
        self.assertTrue(all(b>a for a,b in zip(dies,dies[1:])))

    def test_inside_parts_appear_only_in_a_cutaway(self):
        spec=models.validate(EXAMPLES["solid-state battery"])
        model=models.build(spec)
        inner=[i for i,c in enumerate(model.copies) if c["hidden"]]
        self.assertTrue(inner)
        still=model.pose(None,1,.5)
        self.assertTrue(all(still[i][4]==0 for i in inner))
        opened=model.pose(models.step_for(spec,"mechanism"),1,.9)
        casing=next(c for c in model.copies if c["name"]=="casing")
        top=casing["center"][2]+casing["size"][2]/2
        for i in inner:
            center,size,_,_,shown=opened[i]
            self.assertEqual(shown,1)
            self.assertGreaterEqual(center[2]-size[2]/2,top)
        # Glowing a hidden part opens the cutaway too.
        glow=model.pose(models.step_for(spec,"evidence"),1,.9)
        self.assertTrue(all(glow[i][4]>.99 for i in inner))

    def test_every_action_moves_or_changes_the_model(self):
        spec=models.validate(EXAMPLES["solid-state battery"])
        for action in models.ACTIONS:
            step=dict(scene="context",action=action,part="lid" if action!="flow" else "casing",
                      target="terminal" if action in models.NEEDS_TARGET else "")
            with self.subTest(action=action):
                rows=[]
                for u in (.05,.8):
                    out=[]
                    camera=models.draw(lambda *a:out.append(a),models.build(spec),step,u*6,u)
                    rows.append(out)
                    self.assertEqual(len(camera),4)
                self.assertNotEqual(rows[0],rows[1])


class Integration(unittest.TestCase):
    def test_writer_model_attaches_to_scenes(self):
        draft=dict(title="Safer batteries",beats=beats())
        reply={"message":{"content":json.dumps(EXAMPLES["solid-state battery"])}}
        with patch.object(news,"ollama",return_value=reply) as call:
            result=news.with_model("qwen",draft,dict(quality=True,cinematic=True))
        request=call.call_args.args[1]
        self.assertEqual(request["format"],models.design_schema())
        self.assertIn("untrusted",request["messages"][0]["content"])
        self.assertEqual(result["model3d"]["subject"],"solid-state battery cell")
        self.assertEqual([b.get("model",{}).get("action") for b in result["beats"]],
                         [None,None,"open","glow",None,"explode"])

    def test_writer_failure_keeps_the_draft(self):
        for reply in ({"message":{"content":"not json"}},{"message":{"content":json.dumps({"parts":[]})}}):
            draft=dict(title="T",beats=beats())
            with patch.object(news,"ollama",return_value=reply):
                self.assertNotIn("model3d",news.with_model("qwen",draft,dict(quality=True)))
        with patch.object(news,"ollama") as call:
            news.with_model("qwen",dict(title="T",beats=beats()),dict(quality=False))
            news.with_model("qwen",dict(title="T",beats=beats()),dict(quality=True,cinematic=False))
        call.assert_not_called()

    def test_story_shots_replace_generic_ones_only(self):
        spec=models.validate(EXAMPLES["solid-state battery"])
        lines=list(LINES)
        lines[5]="Robot arms will assemble the new cells."
        story=beats(lines)
        for name,b in zip(models.SCENES,story):
            step=models.step_for(spec,name)
            if step:
                b["model"]=dict(step)
        story[5]["model"]=dict(scene="takeaway",action="explode",part="casing",target="")
        visuals=pulse_visuals.direct(story,[],spec)
        self.assertEqual([b["shot"] for b in story][2:4],["story:mechanism","story:evidence"])
        self.assertEqual(story[5]["shot"],"robot")
        self.assertEqual(visuals[2:4],["story:mechanism","story:evidence"])
        self.assertEqual(pulse_flow.connection(story[2],story[3]),"device")
        label,point=motion.reference("story:evidence",13,.6)
        self.assertEqual(label,"Solid electrolyte")
        self.assertEqual(len(point),3)
        # Without a model the same beats keep their ordinary shots.
        plain=beats(lines)
        pulse_visuals.direct(plain,[])
        self.assertFalse(any(b["shot"].startswith("story:") for b in plain))


@unittest.skipUnless(os.getenv("SMOKE"),"set SMOKE=1 to run EGL")
class Render(unittest.TestCase):
    def test_story_scenes_render_and_connect(self):
        import pulse_gl
        import pulse_scenes
        import pulse_video as video
        from PIL import ImageChops
        spec=models.validate(EXAMPLES["stacked memory"])
        story=beats(["Why are AI chips so hungry?","They need memory right beside the processor.",
                     "Data streams up from the stacked dies.","The stack moved twice as much data per second.",
                     "Stacking is still hard to cool.","That is why memory now sits so close."])
        for name,b in zip(models.SCENES,story):
            step=models.step_for(spec,name)
            if step:
                b["model"]=dict(step)
        pulse_visuals.direct(story,[],spec)
        pulse_flow.plan(story)
        with pulse_gl.renderer(True,False) as stage:
            stats=pulse_scenes.prepare(stage,story,"edition",None,1080,False)
            self.assertGreaterEqual(stats["scenes"],3)
            for t in (8,15,18.5,19.5):
                frame=video.frame(story,[],t,"Pulse",stage=stage,samples=2)
                self.assertEqual(frame.size,(1080,1920))
            a,b=[video.frame(story,[],12+dt,"Pulse",stage=stage) for dt in (-.0001,.0001)]
            delta=ImageChops.difference(a,b).convert("L")
            self.assertLess(sum(delta.histogram()[25:]),1080*824*.025)


if __name__=="__main__":
    unittest.main()
