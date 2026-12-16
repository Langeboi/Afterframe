"""HTTP tests use a temporary NAS and never connect to the real services."""
from contextlib import ExitStack
import json
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch
from tempfile import TemporaryDirectory
import time

from common import write
import telemetry as t
try:
    from starlette.testclient import TestClient
    import dashboard as d
except (ImportError,RuntimeError):
    TestClient = None


@skipUnless(TestClient, "Install Starlette and httpx for dashboard tests")
class Dashboard(TestCase):
    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        root=Path(stack.enter_context(TemporaryDirectory()))
        for name in ("STATE","EXCHANGE","INBOX","OUT"):
            path=root/name
            path.mkdir()
            stack.enter_context(patch.object(d,name,path))
        stack.enter_context(patch.object(d,"PASSWORD",root/"password"))
        stack.enter_context(patch.object(d,"PAUSES",{
            "processing":d.EXCHANGE/"processing.pause", "publishing":d.STATE/"publishing.pause"}))
        self.client=TestClient(d.app)
        self.addCleanup(self.client.close)
        self.password="only-for-testing-123456"
        d.PASSWORD.write_text(self.password)
        self.client.auth=("admin",self.password)
        self.client.headers["X-Afterframe"]="console"
        self.key="a"*20

    def test_auth(self):
        d.PASSWORD.unlink()
        self.assertEqual(self.client.get("/").status_code,503)
        d.PASSWORD.write_text(self.password)
        self.client.auth=None
        for path in ("/","/api/logs","/api/state","/diagnostics",f"/video/{self.key}/1"):
            self.assertEqual(self.client.get(path).status_code,401)
        self.assertEqual(self.client.post("/api/publishing/resume").status_code,401)

    def test_pause(self):
        for name,path in d.PAUSES.items():
            url=f"/api/{name}/pause"
            self.assertEqual(self.client.post(url,headers={"Sec-Fetch-Site":"cross-site"}).status_code,403)
            self.assertEqual(self.client.post(url).status_code,204)
            self.assertTrue(path.exists())
            self.assertTrue(self.client.get("/api/state").json()["paused"][name])
            self.assertEqual(self.client.post(f"/api/{name}/resume").status_code,204)
            self.assertFalse(path.exists())

    def test_retry(self):
        source=d.INBOX/"show.s01e02.mkv"
        source.touch()
        key=d.identity(source)
        job=d.EXCHANGE/key
        job.mkdir()
        write(job/"analysis-error.json","failure")
        write(job/"words.json",["transcript"])
        write(d.EXCHANGE/"worker.pulse",{"ts":time.time()-80})
        state=self.client.get("/api/state").json()
        self.assertEqual(state["jobs"][0]["stage"],"Failed")
        self.assertFalse(state["nodes"]["worker"]["online"])
        self.assertEqual(self.client.post("/api/retry/"+key).status_code,204)
        self.assertTrue((job/"words.json").exists())
        self.assertFalse((job/"analysis-error.json").exists())
        self.assertEqual(self.client.post("/api/retry/"+key).status_code,409)

    def test_log_export(self):
        row={"message":"Episode failed","ts":1,"job":self.key,"level":"error","detail":"secret /folder",
             "description":"example dialogue","token":"private"}
        (d.EXCHANGE/"worker.jsonl").write_text(json.dumps(row)+"\n{partial")
        (d.STATE/"controller.jsonl.1").write_text(json.dumps(dict(row,ts=2)))
        self.assertEqual([x["role"] for x in self.client.get("/api/logs").json()],["controller","worker"])
        export=self.client.get("/diagnostics")
        self.assertIn(self.key,export.text)
        for word in ("secret","dialogue","private"):
            self.assertNotIn(word,export.text)
        self.assertNotIn("sensitive",str(t.describe(ValueError("sensitive"))))

    def test_video_range(self):
        folder=d.OUT/self.key
        folder.mkdir()
        write(folder/"episode.json",{"clips":[{"file":"sample.mp4"},{"file":"../outside.mp4"}]})
        (folder/"sample.mp4").write_bytes(b"0123456789")
        (d.OUT/"outside.mp4").touch()
        url=f"/video/{self.key}/"
        part=self.client.get(url+"1",headers={"Range":"bytes=2-5"})
        self.assertEqual(part.status_code,206)
        self.assertEqual(part.content,b"2345")
        self.assertEqual(self.client.get(url+"2").status_code,404)

    def test_preview(self):
        folder=d.STATE/"thumbnails"
        folder.mkdir()
        (folder/f"{self.key}-1.jpg").write_bytes(b"jpeg")
        (folder/f"{self.key}-2.jpg").symlink_to(d.PASSWORD)
        url=f"/preview/{self.key}/"
        self.assertEqual(self.client.get(url+"1").content,b"jpeg")
        self.assertEqual(self.client.get(url+"2").status_code,404)
        self.client.auth=None
        self.assertEqual(self.client.get(url+"1").status_code,401)

    def test_split_hosts_have_independent_health_and_logs(self):
        for role, seconds in (("speech", 1), ("ranker", 80)):
            write(d.EXCHANGE/f"{role}.pulse",dict(ts=time.time()-seconds,stage="Idle"))
            (d.EXCHANGE/f"{role}.jsonl").write_text(json.dumps({"ts":seconds,"level":"info","message":role}))
        state = self.client.get("/api/state").json()
        self.assertEqual(set(state["nodes"]), {"controller","speech","ranker"})
        self.assertTrue(state["nodes"]["speech"]["online"])
        self.assertFalse(state["nodes"]["ranker"]["online"])
        data = self.client.get("/diagnostics").json()
        self.assertEqual([row["role"] for row in data["events"]],["ranker","speech"])
