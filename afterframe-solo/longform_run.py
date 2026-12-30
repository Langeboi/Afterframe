"""Do the work of a long video inside the controller: one task at a time, saved piece by piece.

Shorts and long videos share one graphics card. The controller itself switches between them at safe points, and nothing
stops a container, so Shorts continue after every kind of ending: finished, failed, stopped or restarted."""
import base64
import json
import os
import random
import secrets
import time
import urllib.error
import urllib.request

from PIL import Image, ImageOps

from common import EXCHANGE
import longform as lf
import longform_video as video
import longform_writer as writer
import resources
import telemetry as t

STUDIO = os.getenv("STUDIO_URL", "http://studio:8791").rstrip("/")
TURN_SECONDS = 3600          # Story work before one TV or movie title gets its turn.
SILENT_SECONDS = 180         # The studio may be restarting. After this long without an answer the task fails.
TEST_SCENES = 6
PIECE_LIMIT = {"draw": 45*60, "speak": 30*60}
POSITIONS = ("First", "Second", "Third", "Fourth", "Fifth", "Sixth")
NUMBERS = ("no", "One", "Two", "Three", "Four", "Five", "Six")


class Stopped(Exception):
    """The task was stopped, paused or has to make room. Finished pieces stay."""


class Turns:
    spent = 0.0       # Seconds of story work since Shorts last had a turn.
    shorts = False    # Shorts are having their turn.
    begun = set()     # Tasks this process has started. Others were cut off by a restart.


def paused():
    return (EXCHANGE/"processing.pause").exists()


def pending(state):
    """The next task, or None. A damaged queue must never hold up Shorts."""
    try:
        items = lf.tasks(state)
        return items[0] if items and isinstance(items[0]["kind"], str) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def due(state):
    """Whether Shorts should make room at their next safe point."""
    task = pending(state)
    return bool(task) and not paused() and not (Turns.shorts and lf.lengthy(task))


def shorts_done(state, finished):
    """Called after each pass over the TV and movie queue. The turn ends when a title finished or there was nothing to do."""
    if Turns.shorts and (finished or not due(state)):
        Turns.shorts, Turns.spent = False, 0.0


class Studio:
    """The picture and voice service."""
    def call(self, method, path, body=None, timeout=60):
        req = urllib.request.Request(STUDIO+path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"}, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()

    def patient(self, check, method, path, body=None):
        since = time.monotonic()
        while True:
            try:
                return self.call(method, path, body)
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    raise RuntimeError("The picture and voice service restarted during this piece.") from None
                raise RuntimeError(f"The picture and voice service refused the request ({exc.code}).") from None
            except OSError as exc:
                if time.monotonic()-since > SILENT_SECONDS:
                    raise Unavailable("The picture and voice service does not answer. Check that the studio container is running on the server.") from exc
                check()
                time.sleep(3)

    def make(self, kind, body, note, check):
        """Run one drawing or recording. Returns (bytes, details)."""
        job = json.loads(self.patient(check, "POST", "/"+kind, body))["id"]
        started = None
        limit = PIECE_LIMIT[kind]*(6 if str(body.get("model", "")).endswith("-full") else 1)
        try:
            while True:
                check()
                info = json.loads(self.patient(check, "GET", "/jobs/"+job))
                if info["state"] == "done":
                    return self.patient(check, "GET", f"/jobs/{job}/file"), info
                if info["state"] in ("failed", "stopped"):
                    raise RuntimeError(info["note"])
                note(info["note"])
                # Downloads take as long as they take. The clock starts with the real work.
                if info["note"] in ("Drawing", "Speaking"):
                    started = started or time.monotonic()
                    if time.monotonic()-started > limit:
                        raise RuntimeError(f"One piece took longer than {limit//60} minutes.")
                time.sleep(1)
        finally:
            try:
                self.call("DELETE", "/jobs/"+job, timeout=10)
            except OSError:
                pass

    def release(self):
        try:
            self.call("POST", "/release", {}, timeout=60)
        except OSError:
            pass   # When it is not running, it holds nothing. Otherwise it lets go by itself after two idle minutes.


class Unavailable(RuntimeError):
    """No use trying the next piece."""


studio = Studio()


def upper(text):
    return text[:1].upper()+text[1:]


def sheet_prompt(story):
    people = [c for c in story["cast"] if c["kind"] == "person"]
    settings = story["settings"]
    amount = NUMBERS[len(people)]
    row = ". ".join(f"{place}, the {c['name']}, with {c['looks'].rstrip('. ')}" for place, c in zip(POSITIONS, people))
    each = "Every one of them is" if len(people) > 1 else "The character is"
    return (f"Character line-up for an illustrated story. {amount} {'different characters stand side by side in a row with space between them' if len(people) > 1 else 'character stands in the middle'}, "
            f"full body, facing forward, on a plain cream background. {'From left to right: ' if len(people) > 1 else ''}{row}. {each} {settings['figure'].rstrip('. ')}. "
            f"All of them smile with a visible mouth. {settings['look']} Clothes and hair are right for this period: {settings['world']}")


def object_prompt(story, member):
    return (f"A single object in the centre of a plain cream background: one {member['name']}, {member['looks'].rstrip('. ')}. "
            f"It is matte, ordinary and not glowing. {story['settings']['look']}")


def scene_prompt(story, item, sheet, thing):
    """The scene first, then who and what is in it, then the style. The order was tuned in the style tests."""
    settings, cast = story["settings"], lf.people(story, item)
    people = [c for c in cast if c["kind"] == "person"]
    parts = [f"A new scene with characters from Picture 1. {item['shot']}" if sheet else f"A new scene. {item['shot']}"]
    parts += [f"The {c['name']} has {c['looks'].rstrip('. ')}." for c in people]
    if people and sheet:
        parts.append("They keep the hair, clothes and body they have in Picture 1.")
    for c in cast:
        if c["kind"] == "thing":
            same = f", exactly like the object in Picture {2 if sheet else 1}" if c is thing else ""
            parts.append(f"The {c['name']} is {c['looks'].rstrip('. ')}{same}.")
    parts += [f"Everyone in the picture is {settings['figure'].rstrip('. ')}.", settings["look"]]
    if settings["world"]:
        parts.append("Setting: "+settings["world"])
    return " ".join(parts)


def shrink(source, width):
    """A smaller PNG copy to send as reference."""
    import io
    with Image.open(source) as im:
        im = im.convert("RGB")
        im.thumbnail((width, width))
        data = io.BytesIO()
        im.save(data, "PNG")
    return base64.b64encode(data.getvalue()).decode()


class Run:
    def __init__(self, state, out, task):
        self.state, self.out, self.task, self.sid = state, out, task, task["story"]
        self.folder = lf.folder(state, self.sid)
        self.started = time.monotonic()
        self.problems = []

    def note(self, text, done=None, total=None):
        data = dict(phase=text)
        if total:
            data.update(done=done, total=total)
        t.current.update(data)
        t.beat()

    def check(self):
        if paused() or not lf.wanted(self.state, self.task["id"]):
            raise Stopped()
        first = pending(self.state)
        if first and first["id"] != self.task["id"]:
            raise Stopped()   # A small fix was asked for during a long run.

    def between(self):
        """Between two pieces, where nothing is lost when Shorts take over."""
        self.check()
        if lf.lengthy(self.task) and Turns.spent+time.monotonic()-self.started > TURN_SECONDS and self.story()["settings"]["share"] == "turns":
            Turns.shorts = True
            raise Stopped()

    def survived(self):
        """A finished piece shows that the task gets somewhere, so earlier restarts no longer count against it."""
        if self.task.get("tries"):
            self.task["tries"] = 0
            with lf.locked(self.state):
                items = lf.tasks(self.state)
                for x in items:
                    if x["id"] == self.task["id"]:
                        x["tries"] = 0
                lf.queue_tasks(self.state, items)

    def story(self):
        return lf.load(self.state, self.sid)

    def pieces(self, label, todo, work):
        """Work through pieces, trying each twice more. One bad piece does not end the run, three in a row do."""
        row = 0
        for n, piece in enumerate(todo):
            for attempt in range(3):
                self.between()
                self.note(label, n, len(todo))
                try:
                    work(piece, attempt)
                    row = 0
                    self.survived()
                    break
                except (Stopped, Unavailable, lf.Invalid):
                    raise
                except (RuntimeError, OSError) as exc:
                    reason = str(exc)[:300] or type(exc).__name__
                    t.event("Story piece failed", level="warn", piece=str(piece), attempt=attempt+1, reason=reason)
            else:
                row += 1
                self.problems.append(reason)
                if row == 3:
                    raise RuntimeError(f"Three pieces in a row failed. {reason}")

    # Steps
    def script(self):
        writer.script(self.state, self.sid, self.note, self.between)

    def describe(self, scenes=None):
        writer.describe(self.state, self.sid, self.note, self.between, scenes)

    def draw(self, model, prompt, images, prefix):
        """Draw one picture and save it with a small copy for the page. Returns its record."""
        before = time.monotonic()
        working = {}

        def note(text):
            if text == "Drawing":
                working.setdefault("since", time.monotonic())
            self.note(text)

        seed = random.randrange(2**40)
        data, _ = studio.make("draw", dict(model=model, prompt=prompt, width=lf.WIDTH, height=lf.HEIGHT, seed=seed, images=images), note, self.check)
        spent = time.monotonic()-working.get("since", before)
        lf.measured(self.state, "picture:"+model, spent)
        name = f"{prefix}-{secrets.token_hex(4)}"
        temp = self.folder/"drawing.part"
        temp.write_bytes(data)
        try:
            with Image.open(temp) as im:
                im = im.convert("RGB")
            im.save(self.folder/f"{name}.jpg", quality=95)
            ImageOps.contain(im, (640, 360)).save(self.folder/f"{name}-small.jpg", quality=84)
        finally:
            temp.unlink(missing_ok=True)
        return dict(file=name+".jpg", seed=seed, model=model, seconds=round(spent, 1), made=time.time())

    def objects(self, only=None):
        todo = [c["id"] for c in self.story()["cast"] if c["kind"] == "thing" and (c["id"] == only if only else lf.object_state(c) != "ready")]

        def work(cid, attempt):
            story = self.story()
            member = lf.find(story["cast"], cid, "Object")
            made = lf.digest(member["name"], member["looks"])
            record = self.draw(story["settings"]["sheet"], object_prompt(story, member), [], "object-"+cid)
            with lf.editing(self.state, self.sid) as story:
                lf.find(story["cast"], cid, "Object")["picture"] = dict(record, digest=made)
        self.pieces("Drawing the objects", todo, work)

    def sheet(self, versions=0):
        """versions: how many line-ups there should be afterwards. 0 draws one only when it is missing or outdated."""
        story = self.story()
        if not any(c["kind"] == "person" for c in story["cast"]):
            return
        if not versions:
            current = story["sheets"] and story["sheets"][story["sheet"]]["digest"] == lf.sheet_digest(story)
            versions = len(story["sheets"])+(not current)

        def work(n, attempt):
            story = self.story()
            made = lf.sheet_digest(story)
            record = self.draw(story["settings"]["sheet"], sheet_prompt(story), [], "sheet-all")
            with lf.editing(self.state, self.sid) as story:
                story["sheets"].append(dict(record, digest=made))
                story["sheet"] = len(story["sheets"])-1
        self.pieces("Drawing the characters", list(range(len(story["sheets"]), versions)), work)

    def voice(self, scenes=None):
        story = self.story()
        todo = [s["id"] for s in story["scenes"] if (not scenes or s["id"] in scenes) and lf.voice_state(story, s) != "ready"]

        def work(sid, attempt):
            story = self.story()
            item = next((s for s in story["scenes"] if s["id"] == sid), None)
            if item is None:
                return   # Removed while the run was going.
            made, settings = lf.voice_digest(story, item), story["settings"]
            before = time.monotonic()
            data, info = studio.make("speak", dict(voice=lf.VOICES[settings["voice"]][1], text=item["say"] or item["line"], tone=settings["tone"]), self.note, self.check)
            name = f"voice-{sid}-{secrets.token_hex(4)}.wav"
            (self.folder/name).write_bytes(data)
            lf.measured(self.state, "voice:"+settings["voice"], (time.monotonic()-before)/max(1, info["seconds"]))
            with lf.editing(self.state, self.sid) as story:
                item = next((s for s in story["scenes"] if s["id"] == sid), None)
                old = item and item["audio"]
                if item:
                    item["audio"] = dict(file=name, seconds=round(info["seconds"], 3), digest=made)
                    item["ok"]["voice"] = False
            if old:
                (self.folder/old["file"]).unlink(missing_ok=True)
        self.pieces("Recording the narration", todo, work)

    def voices(self):
        """The same line in every voice, to choose by ear without touching the narration."""
        line = lf.find(self.story()["scenes"], self.task["scenes"][0])
        text = line["say"] or line["line"]

        def work(voice, attempt):
            tone = self.story()["settings"]["tone"]
            data, _ = studio.make("speak", dict(voice=lf.VOICES[voice][1], text=text, tone=tone), self.note, self.check)
            name = f"voice-{voice}-{secrets.token_hex(4)}.wav"
            (self.folder/name).write_bytes(data)
            with lf.editing(self.state, self.sid) as story:
                story["samples"][voice] = dict(file=name, text=text)
        # Voices that use the same model follow each other, so each model is loaded once.
        have = self.story()["samples"]
        self.pieces("Comparing voices", sorted((v for v in lf.VOICES if v not in have), key=lambda v: lf.VOICES[v][1]["engine"]), work)

    def pictures(self, scenes=None, want=None):
        """want: scene to number of versions, for pictures asked for by hand."""
        story = self.story()
        if want:
            todo = [(s["id"], n) for s in story["scenes"] for n in range(len(s["takes"]), want.get(s["id"], 0))]
        else:
            todo = [(s["id"], n) for s in story["scenes"] if (not scenes or s["id"] in scenes) and lf.needs_picture(story, s) for n in range(story["settings"]["takes"])]

        def work(piece, attempt):
            story = self.story()
            item = next((s for s in story["scenes"] if s["id"] == piece[0]), None)
            if item is None:
                return
            if not item["shot"]:
                raise lf.Invalid(f"Scene {story['scenes'].index(item)+1} has no picture description yet.")
            made = lf.picture_digest(story, item)
            # A run that was cut off halfway through the versions of a picture only draws the rest.
            if not want and sum(x["digest"] == made for x in item["takes"]) > piece[1]:
                return
            sheet, thing = lf.references(story, item)
            images = [shrink(self.folder/x, 1344) for x in (sheet, thing and thing["picture"]["file"]) if x]
            self.keep(piece[0], self.draw(self.task.get("model") or story["settings"]["picture"], scene_prompt(story, item, sheet, thing), images, "picture-"+piece[0]), made)
        self.pieces("Drawing the pictures", todo, work)

    def keep(self, sid, record, made):
        with lf.editing(self.state, self.sid) as story:
            item = next((s for s in story["scenes"] if s["id"] == sid), None)
            if item:
                item["takes"].append(dict(record, digest=made))
                item["pick"] = len(item["takes"])-1
                item["ok"]["picture"] = False

    def change(self):
        """Change part of a finished picture and leave the rest alone."""
        sid, note = self.task["scenes"][0], self.task["note"]
        have = len(lf.find(self.story()["scenes"], sid)["takes"])

        def work(n, attempt):
            story = self.story()
            item = lf.find(story["scenes"], sid)
            # The version on screen when it was asked for, not one that this task has just made.
            source = item["takes"][min(self.task["from"], len(item["takes"])-1)]
            prompt = f"Edit Picture 1. {upper(note)}. Keep everything else in Picture 1 exactly the same: the characters, their clothes, the place, the light and the drawing style."
            record = self.draw(self.task.get("model") or story["settings"]["picture"], prompt, [shrink(self.folder/source["file"], 1664)], "picture-"+sid)
            self.keep(sid, dict(record, change=note), source["digest"])
        self.pieces("Changing the picture", list(range(have, self.task["want"][sid])), work)

    def join(self, kind, scenes=None):
        # Pieces that failed are listed instead of leaving silent holes in the video.
        if self.problems:
            raise RuntimeError(f"{len(self.problems)} pieces could not be made. {self.problems[-1]}")
        self.between()
        video.build(self.state, self.out, self.sid, kind, scenes, self.note, self.check)

    def everything(self, kind, scenes=None):
        story = self.story()
        if not story["scenes"] or story["draft"]:
            self.script()
        elif any(not s["shot"] for s in story["scenes"] if not scenes or s["id"] in scenes):
            self.describe()
        story = self.story()
        if kind == "test" and not scenes:
            scenes = [s["id"] for s in story["scenes"][:TEST_SCENES]]
        writer.release(writer.model(story))
        # Speech first: it is quick, and every scene knows its length from then on.
        self.voice(scenes)
        self.objects()
        self.sheet()
        self.pictures(scenes)
        self.join(kind, scenes)

    def go(self):
        task, kind, scenes = self.task, self.task["kind"], self.task["scenes"]
        if kind in ("cast", "object", "voice", "voices", "picture", "change", "test", "full"):
            writer.release(resources.PROFILE.get("llm"))   # Shorts may have left theirs in memory.
            writer.release(writer.model(self.story()))
        if kind == "script":
            self.script()
        elif kind == "rewrite":
            writer.rewrite(self.state, self.sid, scenes[0], task["note"], self.note)
        elif kind == "shots":
            self.describe(scenes)
        elif kind == "facts":
            writer.recheck(self.state, self.sid, self.note, self.between)
        elif kind == "cast":
            self.objects()
            self.sheet(task["want"]["sheet"])
        elif kind == "object":
            self.objects(task["object"])
        elif kind == "voice":
            self.voice(scenes)
        elif kind == "voices":
            self.voices()
        elif kind == "picture":
            self.objects()
            self.sheet()
            self.pictures(scenes, task.get("want"))
        elif kind == "change":
            self.change()
        elif kind == "video":
            self.join("full")
        else:
            self.everything(kind, scenes)
        if self.problems:
            raise RuntimeError(f"{len(self.problems)} pieces could not be made. {self.problems[-1]}")


def begin(state, task):
    """Count starts, so a task that takes the whole controller down with it cannot do so forever."""
    if task["id"] in Turns.begun:
        return True
    Turns.begun.add(task["id"])
    with lf.locked(state):
        items = lf.tasks(state)
        for x in items:
            if x["id"] == task["id"]:
                x["tries"] = task["tries"] = x.get("tries", 0)+1
        lf.queue_tasks(state, items)
    return task["tries"] <= 3


def work(state, out):
    """Do waiting story tasks until there are none, processing is paused or Shorts are due."""
    worked = False
    try:
        while True:
            task = pending(state)
            if not task or paused() or (Turns.shorts and lf.lengthy(task)):
                return
            worked = True
            since = time.monotonic()
            problem = None
            t.current.clear()
            try:
                title = lf.load(state, task["story"])["title"]
                t.stage("Long video", story=task["story"], task=task["id"], label=title, step=lf.TASKS[task["kind"]], started=time.time())
                if not begin(state, task):
                    raise RuntimeError("Afterframe restarted three times during this task, so it was set aside. The server may be running out of memory.")
                Run(state, out, task).go()
                t.event("Story task finished", story=task["story"], kind=task["kind"], elapsed_s=round(time.monotonic()-since))
            except Stopped:
                if lf.wanted(state, task["id"]):
                    continue   # It stays in the list and goes on later.
                t.event("Story task stopped", story=task["story"], kind=task["kind"])
            except Exception as exc:
                if not lf.wanted(state, task["id"]):
                    continue   # Stopped or deleted while a piece was being saved.
                known = isinstance(exc, (RuntimeError, ValueError))
                problem = dict(reason=str(exc)[:500] if known and str(exc) else f"Unexpected error ({type(exc).__name__}). See Activity for details.")
                t.failure("Story task failed", exc, story=task["story"], kind=task["kind"])
            finally:
                Turns.spent += time.monotonic()-since
            lf.finish(state, task["id"], problem)
    finally:
        if worked:
            studio.release()
            for name in {writer.used.pop() for _ in range(len(writer.used))}:
                writer.release(name)
            t.stage("Idle")
