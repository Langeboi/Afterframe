import re
from pathlib import Path
import tempfile
import subprocess
import unittest
from unittest.mock import patch

from common import write, read
import resources
import pulse
from test_pipeline import dialogue, judge
import worker
import telemetry as t


class SoloTests(unittest.TestCase):
    def test_no_model_picks_respects_ranking_mode(self):
        with patch.dict(worker.PROFILE,llm="example"),patch.object(worker,"ollama_ready",return_value=True),\
             patch.object(worker,"ask",return_value=[]),patch.object(worker.urllib.request,"urlopen"),\
             patch.dict(worker.SETTINGS,ranking="auto",score=65):
            self.assertEqual(worker.rank(dialogue(),42)[0]["edit"]["editor"],"rules")
            worker.SETTINGS["ranking"]="ollama"
            with self.assertRaises(worker.NoClips):
                worker.rank(dialogue(),42)

    def test_strong_dialogue_is_not_rejected_above_100(self):
        rows=["Why did the officer touch the gun?!"]+[f"Where did witness number {n} go?!" for n in range(12)]
        rows+=["Is the evidence safe?","Yes!"]
        results=worker.lightweight(rows,[(0,len(rows)-1)],[.65])
        self.assertEqual(results[0]["score"],100)

    def test_rules_keep_looking_after_poor_pacing(self):
        words=dialogue()+[[a+50,b+50,text] for a,b,text in dialogue()]
        def ranked(rows,choices,*args):
            def pick(i):
                return dict(id=i,score=85,title="Example",description="Testing")
            return [pick(0),pick(len(choices)-1)]
        with patch.object(worker,"lightweight",side_effect=ranked),patch.object(worker,"pacing",side_effect=[None,4]):
            result=worker.select(words,92,worker.lightweight)
            self.assertGreater(result[0]["start"],40)

    def test_device_policy(self):
        tiny=resources.choose(2, 2000, 0)
        self.assertEqual((tiny["device"], tiny["speech"],tiny["llm"]), ("cpu","tiny",""))
        self.assertEqual(resources.choose(12,15000,0)["device"],"cpu")
        self.assertEqual(resources.choose(12,15000,0)["llm"],"qwen3:8b")
        self.assertEqual(resources.choose(24,26000,5400)["llm"],"qwen3:30b-a3b")
        self.assertEqual(resources.choose(24,18000,5400)["llm"],"qwen3:4b")
        self.assertEqual(resources.choose(8,7200,5200)["speech"],"small")
        self.assertEqual(resources.choose(8,7200,3000)["speech"],"small")
        self.assertEqual(resources.choose(8,7200,600)["device"],"cpu")

    @patch.dict("os.environ",CPU_ONLY="1")
    @patch.object(resources,"encoder_probe",return_value=True)
    @patch.object(resources,"nvidia",side_effect=AssertionError)
    def test_forced_cpu(self,nvidia,probe):
        with patch.dict(resources.PROFILE,clear=True):
            p=resources.configure()
            self.assertEqual(p["encoder"],"x264")
            self.assertEqual(p["device"],"cpu")
            self.assertGreaterEqual(p["threads"],1)
            nvidia.assert_not_called()

    @patch.dict("os.environ",CPU_ONLY="1",LLM_MODEL="qwen3:4b")
    @patch.object(resources,"encoder_probe",return_value=True)
    def test_automatic_keeps_the_configured_model(self,probe):
        # "Automatic" after a manual pick must return to the compose file's model, and the heartbeat says which.
        with patch.dict(resources.PROFILE,clear=True),patch.dict(resources.AUTOMATIC,clear=True):
            resources.configure()
            self.assertEqual(resources.AUTOMATIC["llm"],"qwen3:4b")
            self.assertEqual(resources.live()["automatic"]["llm"],"qwen3:4b")

    def test_automatic_pulse_writer(self):
        self.assertEqual(pulse.automatic_writer(9000),"qwen2.5:7b")
        self.assertEqual(pulse.automatic_writer(None),"qwen2.5:3b")

    @patch.dict("os.environ",RANKING="auto")
    @patch.object(worker,"ollama_ready",side_effect=ConnectionRefusedError)
    def test_lightweight_fallback(self,ready):
        plan=worker.rank(dialogue(),42)
        self.assertTrue(plan)
        self.assertGreaterEqual(plan[0]["description"].count("“"),2)
        for quote in re.findall("“(.+?)”",plan[0]["description"]):
            self.assertIn(quote," ".join(w[2] for w in plan[0]["words"]))

    @patch.dict("os.environ",RANKING="ollama")
    @patch.object(worker,"ollama_ready",return_value=False)
    def test_strict_ranking(self,ready):
        with self.assertRaises(RuntimeError):
            worker.rank(dialogue(),42)

    @patch.dict("os.environ",RANKING="auto")
    def test_ollama_release(self):
        with patch.dict(worker.PROFILE,llm="example"),patch.object(worker,"ollama_ready",return_value=True),\
             patch.object(worker,"ask",side_effect=judge),patch.object(worker.urllib.request,"urlopen") as post:
            plan=worker.rank(dialogue(),42)
            self.assertEqual(plan[0]["title"],"Then why is her photograph still hanging by the stairs?")
            self.assertEqual(plan[0]["edit"]["model"],"example")
            self.assertIn(b'"keep_alive": 0',post.call_args.args[1])

    @patch.dict("os.environ",RANKING="lightweight",CPU_ONLY="0")
    def test_retry_cuda_on_cpu_then_reuse_words(self):
        def transcribe(job,model,device):
            if device=="cuda":
                raise subprocess.CalledProcessError(-6,["speech"])
            self.assertEqual(model,"tiny")
            write(job/"words.json",dialogue())
        with tempfile.TemporaryDirectory() as tmp, patch.dict(worker.PROFILE,
             device="cuda",speech="turbo",cpu_model="tiny",speech_strikes=0),\
             patch.object(worker,"run_speech",side_effect=transcribe) as run:
            job=Path(tmp)
            write(job/"request.json",{"duration":42})
            worker.analyze(job)
            self.assertEqual(run.call_count,2)
            # One crash keeps the GPU for the next job. Repeated crashes settle on the CPU.
            self.assertEqual(worker.speech_plan(),("cuda","turbo"))
            worker.analyze(job)
            self.assertEqual(run.call_count,2)
            worker.PROFILE["speech_strikes"]=worker.GPU_SPEECH_STRIKES
            self.assertEqual(worker.speech_plan(),("cpu","tiny"))

    @patch.dict("os.environ",RANKING="lightweight",CPU_ONLY="0")
    def test_garbled_gpu_transcript_is_redone_on_cpu(self):
        self.assertEqual(worker.garbled(dialogue()),"")
        self.assertEqual(worker.garbled([[i,i+.5,"!"] for i in range(60)]),"symbols instead of words")
        self.assertEqual(worker.garbled([[i,i+.5,"you"] for i in range(60)]),"one word repeated")
        def transcribe(job,model,device):
            write(job/"words.json",[[i,i+.5,"!!"] for i in range(80)] if device=="cuda" else dialogue())
        with tempfile.TemporaryDirectory() as tmp, patch.dict(worker.PROFILE,
             device="cuda",speech="turbo",cpu_model="small",speech_strikes=0),\
             patch.object(worker,"run_speech",side_effect=transcribe) as run:
            job=Path(tmp)
            write(job/"request.json",{"duration":42})
            worker.analyze(job)
            self.assertEqual([c.args[1:] for c in run.call_args_list],[("turbo","cuda"),("small","cpu")])
            self.assertEqual(read(job/"words.json"),dialogue())
            self.assertEqual(worker.PROFILE["speech_strikes"],1)

    @patch.dict("os.environ",CPU_ONLY="0")
    def test_speech_moves_to_gpu_once_vram_frees(self):
        with patch.dict(worker.PROFILE,device="cpu",speech="small",cpu_model="small",threads=12,
                        gpu_name="RTX 2060",gpu_index=0,speech_strikes=0),\
             patch("resources.limits",return_value=(12,32000,20000)):
            with patch("resources.gpu_free",return_value=900):
                self.assertEqual(worker.speech_plan(),("cpu","small"))
            with patch("resources.gpu_free",return_value=5600):
                self.assertEqual(worker.speech_plan(),("cuda","small"))

    def test_helper_speech_prefers_gpu(self):
        import resources
        loads=[]
        class Model:
            def __init__(self,name,device,compute_type,**options):
                loads.append((device,compute_type))
                if device=="cuda" and fail:
                    raise RuntimeError("CUDA failed with error out of memory")
        fake=type("faster_whisper",(),{"WhisperModel":Model})
        with patch.dict("sys.modules",faster_whisper=fake):
            fail=False
            with patch.dict("os.environ",CPU_ONLY="0",AF_SPEECH_DEVICE="cuda"):
                resources.speech_engine("base")
                fail=True
                resources.speech_engine("base")
            with patch.dict("os.environ",CPU_ONLY="1",AF_SPEECH_DEVICE="cuda"):
                resources.speech_engine("base")
        self.assertEqual(loads,[("cuda","int8_float16"),("cuda","int8_float16"),("cpu","int8"),("cpu","int8")])

    def test_inference_heartbeat(self):
        with tempfile.TemporaryDirectory() as tmp, patch.multiple(t,root=Path(tmp),role="controller",
                current={"device":"cpu","stage":"Transcribing"},latest={"device":"cuda","memory":4096}):
            t.beat()
            pulse=read(Path(tmp)/"controller.pulse")
            self.assertEqual(pulse["device"],"cpu")
            self.assertEqual(pulse["memory"],4096)

    def test_duration_and_count_preferences(self):
        words=[[i*.5,i*.5+.4,"end." if i%8==7 else "word"] for i in range(5400)]
        with patch.dict(worker.SETTINGS,limit=3,minimum=42,maximum=53,score=60):
            plan=worker.select(words,2700,judge)
        self.assertEqual(len(plan),3)
        self.assertTrue(all(42 <= c["end"]-c["start"] <= 53.38 for c in plan))
