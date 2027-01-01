"""Pictures and speech for long videos, one job at a time.

POST /draw or /speak starts a job. GET /jobs/ID follows it, GET /jobs/ID/file fetches the result,
DELETE /jobs/ID stops it. POST /release ends the models, which frees the graphics card for Shorts.
The models also end on their own when nothing has asked for them for a while."""
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import queue
import re
import secrets
import subprocess
import tempfile
import threading
import time

from pictures import GRAPHS, Painter

VOICE_PYTHON = os.getenv("VOICE_PYTHON", "/opt/voices/bin/python")
IDLE = int(os.getenv("STUDIO_IDLE_SECONDS", "120"))
LIMIT = 60_000_000
FOLDER = Path(tempfile.mkdtemp(prefix="studio-"))


class Job:
    def __init__(self, kind, spec):
        self.id = secrets.token_hex(8)
        self.kind, self.spec = kind, spec
        self.state, self.note, self.detail = "waiting", "Waiting", {}
        self.stopped = False
        self.seen = time.monotonic()
        self.result = FOLDER/(self.id+(".png" if kind == "draw" else ".wav"))

    def say(self, note):
        self.note = note

    def check(self):
        # A controller that crashed or was stopped no longer asks about its job.
        if self.stopped or time.monotonic()-self.seen > IDLE:
            raise InterruptedError("Stopped")


class Speaker:
    def __init__(self):
        self.proc = None
        self.lines = None

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def stop(self):
        if self.proc is not None:
            self.proc.kill()
            self.proc.wait()
            self.proc = None

    def speak(self, job, spec):
        if not self.running():
            job.say("Starting the voice")
            self.proc = subprocess.Popen([VOICE_PYTHON, "voices.py"], cwd=Path(__file__).parent, text=True,
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            self.lines = queue.Queue()
            threading.Thread(target=self.listen, args=(self.proc, self.lines), daemon=True).start()
        self.proc.stdin.write(json.dumps(dict(spec, path=str(job.result)))+"\n")
        self.proc.stdin.flush()
        job.say("Speaking")
        while True:
            try:
                job.check()
            except InterruptedError:
                self.stop()
                raise
            try:
                line = self.lines.get(timeout=.5)
            except queue.Empty:
                continue
            if line is None:
                self.stop()
                raise RuntimeError("The voice stopped, probably out of memory")
            reply = json.loads(line)
            if "note" in reply:
                job.say(reply["note"])
            elif "error" in reply:
                raise RuntimeError(reply["error"])
            else:
                job.detail = {k: reply[k] for k in ("seconds", "device")}
                return

    @staticmethod
    def listen(proc, lines):
        for line in proc.stdout:
            lines.put(line)
        lines.put(None)


class Studio:
    def __init__(self):
        self.jobs = {}
        self.waiting = queue.Queue()
        self.painter, self.speaker = Painter(), Speaker()
        self.busy = threading.Lock()   # Held while a job runs or the models are being ended.
        self.used = time.monotonic()
        threading.Thread(target=self.work, daemon=True).start()

    def add(self, kind, spec):
        job = Job(kind, spec)
        for old in [j for j in self.jobs.values() if time.monotonic()-j.seen > 3600]:
            old.result.unlink(missing_ok=True)
            self.jobs.pop(old.id, None)
        self.jobs[job.id] = job
        self.waiting.put(job)
        return job

    def release(self):
        for job in list(self.jobs.values()):
            if job.state in ("waiting", "running"):
                job.stopped = True
        with self.busy:
            self.painter.stop()
            self.speaker.stop()

    def work(self):
        while True:
            try:
                job = self.waiting.get(timeout=5)
            except queue.Empty:
                if time.monotonic()-self.used > IDLE and (self.painter.running() or self.speaker.running()):
                    with self.busy:
                        self.painter.stop()
                        self.speaker.stop()
                continue
            with self.busy:
                try:
                    job.check()
                    job.state = "running"
                    # Both kinds need the whole card, so only one of them stays loaded.
                    if job.kind == "draw":
                        self.speaker.stop()
                        self.painter.draw(job, job.spec)
                    else:
                        self.painter.stop()
                        self.speaker.speak(job, job.spec)
                    job.state, job.note = "done", "Done"
                except InterruptedError:
                    job.state, job.note = "stopped", "Stopped"
                except Exception as exc:
                    print(type(exc).__name__, exc, flush=True)
                    job.state, job.note = "failed", str(exc)[:600] or type(exc).__name__
                finally:
                    self.used = time.monotonic()
                    job.spec = None


def drawing(data):
    family = str(data["model"]).partition("-")[0]
    if family not in GRAPHS or not isinstance(data["prompt"], str) or not 0 < len(data["prompt"]) <= 12000:
        raise ValueError("Invalid picture request")
    width, height, seed = int(data["width"]), int(data["height"]), int(data["seed"])
    if not (256 <= width <= 2048 and 256 <= height <= 2048 and width % 32 == 0 and height % 32 == 0 and 0 <= seed < 2**53):
        raise ValueError("Invalid picture size or seed")
    images = [base64.b64decode(x, validate=True) for x in data.get("images", [])]
    if family == "zimage" and images:
        raise ValueError("This model cannot copy from pictures")
    if len(images) > 3:
        raise ValueError("Use at most three reference pictures")
    return dict(model=data["model"], prompt=data["prompt"], width=width, height=height, seed=seed, images=images)


def speech(data):
    voice = data["voice"]
    if voice["engine"] not in ("kokoro", "qwen", "design") or not isinstance(data["text"], str) or not 0 < len(data["text"]) <= 1200:
        raise ValueError("Invalid speech request")
    return dict(voice={k: str(voice[k])[:600] for k in ("engine", "speaker", "description") if k in voice},
                text=data["text"], tone=str(data.get("tone", ""))[:600])


class Handler(BaseHTTPRequestHandler):
    studio = None

    def reply(self, status, data=None):
        body = json.dumps(data or {}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def job(self):
        match = re.fullmatch(r"/jobs/([0-9a-f]{16})(/file)?", self.path)
        job = self.studio.jobs.get(match[1]) if match else None
        if job:
            job.seen = time.monotonic()
        return job, bool(match and match[2])

    def do_GET(self):
        if self.path == "/health":
            return self.reply(200, dict(ready=True, loaded="pictures" if self.studio.painter.running() else "voice" if self.studio.speaker.running() else ""))
        job, file = self.job()
        if not job:
            return self.reply(404)
        if not file:
            return self.reply(200, dict(state=job.state, note=job.note, **job.detail))
        if job.state != "done" or not job.result.is_file():
            return self.reply(409)
        data = job.result.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 <= length <= LIMIT:
            return self.reply(413)
        raw = self.rfile.read(length)
        if self.path == "/release":
            self.studio.release()
            return self.reply(200)
        if self.path not in ("/draw", "/speak"):
            return self.reply(404)
        try:
            data = json.loads(raw)
            spec = drawing(data) if self.path == "/draw" else speech(data)
        except (KeyError, TypeError, ValueError) as exc:
            return self.reply(400, dict(error=str(exc)[:200]))
        self.reply(202, dict(id=self.studio.add(self.path[1:], spec).id))

    def do_DELETE(self):
        job, _ = self.job()
        if not job:
            return self.reply(404)
        job.stopped = True
        if job.state in ("done", "failed", "stopped"):
            job.result.unlink(missing_ok=True)
            self.studio.jobs.pop(job.id, None)
        self.reply(200)

    def log_message(self, *_):
        pass


def serve(port=8791):
    Handler.studio = Studio()
    return ThreadingHTTPServer(("", port), Handler)


if __name__ == "__main__":
    print("Studio ready", flush=True)
    serve().serve_forever()
