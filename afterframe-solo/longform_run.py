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
import faces
import longform as lf
import longform_drama as drama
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
FACE_TRIES = 3               # New drawings of a scene before the best one is kept for review.
PORTRAIT = (960, 1216)
CAREFUL = 90                 # Faces at least this tall, in pixels, are finished with their marks. Smaller ones cannot show them.
SPOT = .42                   # The part of a picture, by its height, that is redrawn when one spot is repaired.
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
        limit = PIECE_LIMIT[kind]*(6 if str(body.get("model", "")).endswith(("-full", "-fine")) else 1)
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


def first_scenes(story):
    """Enough for a test: six lines, and more when they share fewer than three pictures."""
    chosen = []
    for n, group in enumerate(lf.groups(story)):
        if n >= 3 and len(chosen) >= TEST_SCENES:
            break
        chosen += [s["id"] for s in group]
    return chosen if any(s["hold"] for s in story["scenes"]) else chosen[:TEST_SCENES]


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


def marked(member):
    """Small marks get a sentence of their own. In the middle of a long description they are lost."""
    return f"Always clearly visible on {member['name']}: {member['marks'].rstrip('. ')}. " if member["marks"] else ""


def portrait_prompt(story, member):
    return (f"Casting portrait of one person, from the chest up, facing the camera with a neutral, relaxed face and both eyes open. {member['name']} is {member['face'].rstrip('. ')}, "
            f"an invented person, wearing {member['looks'].rstrip('. ')}. {marked(member)}Hair away from the face, even soft daylight, plain light grey background, the whole head in the picture. {story['settings']['look']}")


def place_prompt(story, member):
    return (f"An empty location without any people: {member['looks'].rstrip('. ')}. Wide shot at eye level that shows the whole place. {story['settings']['look']} "
            f"Setting: {story['settings']['world']}")


def drama_prompt(story, item, models):
    """Every face has a picture of its own, named by number, so the model never has to guess who is who."""
    settings, cast = story["settings"], lf.people(story, item)
    number = {c["id"]: n for n, c in enumerate(models, 1)}
    parts = [f"A new photograph. {item['shot']}"]
    for c in cast:
        at = number.get(c["id"])
        if c["kind"] == "person":
            parts.append(f"{c['name']} is {f'the person in Picture {at}, ' if at else ''}{c['face'].rstrip('. ')}, wearing {c['looks'].rstrip('. ')}."
                         +(f" Keep the face of {c['name']} exactly as in Picture {at}: the same features, age, skin and hairline." if at else "")
                         +(" "+marked(c).strip() if c["marks"] else ""))
        elif c["kind"] == "place":
            parts.append(f"{upper(c['name'])} is {c['looks'].rstrip('. ')}"+(f". It is the same place as in Picture {at}, seen from the angle that this shot needs." if at else "."))
        else:
            parts.append(f"The {c['name']} is {c['looks'].rstrip('. ')}"+(f", exactly like the object in Picture {at}." if at else "."))
    people = [c["name"] for c in cast if c["kind"] == "person"]
    if len(people) > 1:
        # A portrait looks into the camera. Without this the model copies that too, and nobody seems to notice anybody.
        parts.append(f"{' and '.join(people)} are together in one moment and react to each other. Their heads, bodies and eyes are turned exactly as described at the start, and otherwise to each other. "
                     "Copy only who they are from their pictures, not the direction of the head, the eyes or the pose.")
    elif people:
        parts.append("Copy only who the person is, not the direction of the head, the eyes or the pose.")
    if people:
        parts.append(f"Everyone is {settings['figure'].rstrip('. ')}. Hands are relaxed and natural, and anything held is the right way up with the fingers closed around it.")
    parts.append(settings["look"])
    if settings["world"]:
        parts.append("Setting: "+settings["world"])
    return " ".join(parts)


def mend_prompt(member):
    return (f"Edit Picture 1. Make the person in the middle of Picture 1 clearly the same person as in Picture 2: {member['face'].rstrip('. ')}. Take the facial features, age, skin and hairline from Picture 2. "
            f"{marked(member)}Keep the direction of the head, the eyes, the expression, the light, the colours, the focus and everything else exactly as in Picture 1. Natural skin.")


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
        (drama.script if self.drama() else writer.script)(self.state, self.sid, self.note, self.between)

    def describe(self, scenes=None):
        writer.describe(self.state, self.sid, self.note, self.between, scenes)

    def draw(self, model, prompt, images, prefix, size=(lf.WIDTH, lf.HEIGHT)):
        """Draw one picture and save it with a small copy for the page. Returns its record."""
        before = time.monotonic()
        working = {}

        def note(text):
            if text == "Drawing":
                working.setdefault("since", time.monotonic())
            self.note(text)

        seed = random.randrange(2**40)
        data, _ = studio.make("draw", dict(model=model, prompt=prompt, width=size[0], height=size[1], seed=seed, images=images), note, self.check)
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
        todo = [c["id"] for c in self.story()["cast"] if c["kind"] != "person" and (c["id"] == only if only else lf.object_state(c) != "ready")]

        def work(cid, attempt):
            story = self.story()
            member = lf.find(story["cast"], cid, "Object")
            made = lf.digest(member["name"], member["looks"])
            record = self.draw(story["settings"]["sheet"], (place_prompt if member["kind"] == "place" else object_prompt)(story, member), [], "object-"+cid)
            with lf.editing(self.state, self.sid) as story:
                lf.find(story["cast"], cid, "Object")["picture"] = dict(record, digest=made)
        self.pieces("Drawing the places and objects" if self.drama() else "Drawing the objects", todo, work)

    def drama(self):
        return self.story()["settings"]["kind"] == "drama"

    def portraits(self, want=None):
        """want: character to number of portraits, when asked for by hand. Otherwise only what is missing or outdated."""
        cast = [c for c in self.story()["cast"] if c["kind"] == "person"]
        todo = [(c["id"], n) for c in cast for n in range(len(c["portraits"]), want.get(c["id"], 0) if want else
                len(c["portraits"])+(lf.portrait_state(c) != "ready"))]

        def work(piece, attempt):
            story = self.story()
            member = lf.find(story["cast"], piece[0], "Character")
            if not member["face"]:
                raise lf.Invalid(f"Describe the face of {member['name']} first.")
            made = lf.portrait_digest(member)
            record = self.draw(story["settings"]["sheet"], portrait_prompt(story, member), [], "portrait-"+piece[0], PORTRAIT)
            try:
                found = sum(f[3] > PORTRAIT[1]*.1 for f in faces.find(faces.load(self.folder/record["file"])))
            except (OSError, faces.cv2.error) as exc:
                raise RuntimeError("The portrait could not be read.") from exc
            if found != 1:
                self.discard(record)
                raise RuntimeError(f"The portrait of {member['name']} shows {found} faces instead of one.")
            with lf.editing(self.state, self.sid) as story:
                member = lf.find(story["cast"], piece[0], "Character")
                member["portraits"].append(dict(record, digest=made))
                member["portrait"] = len(member["portraits"])-1
        self.pieces("Drawing the portraits", todo, work)
        self.lookalikes()

    def lookalikes(self):
        """Characters that look like each other are the first reason for mix-ups, so the page points them out."""
        people = {c["id"]: self.folder/lf.portrait(c)["file"] for c in self.story()["cast"] if c["kind"] == "person" and c["portraits"]}
        try:
            pairs = faces.alike(people)
        except (faces.Unavailable, ValueError) as exc:
            t.event("Faces not compared", level="warn", reason=str(exc)[:300])
            return
        with lf.editing(self.state, self.sid) as story:
            story["alike"] = pairs

    def discard(self, record):
        for name in (record["file"], record["file"].replace(".jpg", "-small.jpg")):
            (self.folder/name).unlink(missing_ok=True)

    def compare(self, story, item, file):
        """Score every face in a picture. None when there is nobody to check or the check is off or unavailable."""
        people = {c["id"]: self.folder/lf.portrait(c)["file"] for c in lf.people(story, item) if c["kind"] == "person" and c["portraits"]}
        if not people or lf.MATCHES[story["settings"]["match"]][1] is None:
            return None
        try:
            return faces.check(self.folder/file, people)
        except (faces.Unavailable, ValueError, faces.cv2.error) as exc:
            # Without the check the pictures are still worth having. The page marks them as not checked.
            t.event("Faces not compared", level="warn", reason=str(exc)[:300])
            return None

    def draw_scene(self, story, item, model):
        """Draw a realistic scene until every face matches its portrait, mending faces that are close but not right.

        Returns the best picture, after its unmended original when it was mended."""
        models = lf.models(story, item)
        images = [shrink(self.folder/lf.reference_file(c), 1344) for c in models]
        limit = lf.MATCHES[story["settings"]["match"]][1]
        before = set(self.folder.glob("picture-*.jpg"))
        try:
            return self.tries(story, item, model, models, images, limit)
        except BaseException:
            for path in set(self.folder.glob("picture-*.jpg"))-before:
                path.unlink(missing_ok=True)   # Half-finished attempts would never be shown.
            raise

    def tries(self, story, item, model, models, images, limit):
        best, spare = None, []

        def rank(record):
            """Passed faces first, then the face that fits worst. A hidden face says nothing."""
            scores = [f["score"]+(lf.TURNED if f["turned"] else 0) for f in record["faces"] or () if f["score"] is not None]
            return (sum(x < limit for x in scores) == 0, bool(scores), min(scores, default=0)) if limit else ()

        for n in range(FACE_TRIES):
            record = self.draw(model, drama_prompt(story, item, models), images, "picture-"+item["id"])
            record["faces"] = self.compare(story, item, record["file"])
            steps = [record]
            if record["faces"] and not rank(record)[0]:
                mended = self.mend(story, item, record, model, limit)
                if mended:
                    steps.append(mended)
            elif record["faces"]:
                # The faces are right. Draw those with a scar or the like once more, large, so the mark does not vanish.
                done = self.mend(story, item, record, model, limit, marks=True)
                if done and rank(done)[0] and rank(done)[2] >= rank(record)[2]-.05:
                    best, spare = [record, done], spare+(best or [])
                    break
                spare += [done] if done else []
            result = steps if len(steps) == 1 or rank(steps[1]) > rank(steps[0]) else steps[:1]
            spare += [x for x in steps if x not in result]
            if best is None or rank(result[-1]) > rank(best[-1]):
                spare += best or []
                best = result
            else:
                spare += result
            if not record["faces"] or rank(best[-1])[0]:
                break
            self.check()
        for record in spare:
            self.discard(record)
        for record in best:
            record["tries"] = n+1
            self.snapshots(record)
        for record in best[:-1]:
            record["extra"] = True
        return best

    def mend(self, story, item, record, model, limit, marks=False):
        """Redraw only the heads that do not match, one at a time and each from the original picture, because edits of edits drift."""
        file, done = record["file"], []
        for face in record["faces"]:
            if face["score"] is None:
                continue
            member = lf.find(story["cast"], face["id"], "Character")
            if not (member["marks"] and face["box"][3] >= CAREFUL) if marks else lf.passed(face, limit):
                continue
            self.check()
            self.note("Finishing a face" if marks else "Mending a face")
            source = base64.b64encode(faces.cut(self.folder/record["file"], face["box"])).decode()
            data, _ = studio.make("draw", dict(model=model, prompt=mend_prompt(member), width=faces.PATCH, height=faces.PATCH, seed=random.randrange(2**40),
                                               images=[source, shrink(self.folder/lf.portrait(member)["file"], 1216)]), self.note, self.check)
            name = f"picture-{item['id']}-{secrets.token_hex(4)}.jpg"
            faces.paste(self.folder/file, face["box"], data, self.folder/name)
            if file != record["file"]:
                (self.folder/file).unlink(missing_ok=True)
            file = name
            done.append(face["id"])
        if not done:
            return None
        with Image.open(self.folder/file) as im:
            ImageOps.contain(im, (640, 360)).save(self.folder/file.replace(".jpg", "-small.jpg"), quality=84)
        return dict(record, file=file, made=time.time(), mended=done, faces=self.compare(story, item, file))

    def snapshots(self, record):
        for face in record["faces"] or ():
            if face["score"] is not None:
                face["file"] = f"face-{face['id']}-{secrets.token_hex(4)}.jpg"
                faces.snapshot(self.folder/record["file"], face["box"], self.folder/face["file"])

    def recheck(self, scenes=None):
        """Score the chosen pictures again, for example after another portrait was picked."""
        todo = [s["id"] for s in lf.leads(self.story(), scenes) if s["takes"]]
        faces.reader()

        def work(sid, attempt):
            story = self.story()
            item = next((s for s in story["scenes"] if s["id"] == sid), None)
            if item is None:
                return
            file = lf.chosen(item)["file"]
            record = dict(file=file, faces=self.compare(story, item, file))
            self.snapshots(record)
            with lf.editing(self.state, self.sid) as story:
                for item in story["scenes"]:
                    for take in item["takes"] if item["id"] == sid else ():
                        if take["file"] == file:
                            for face in take.get("faces") or ():
                                if face.get("file"):
                                    (self.folder/face["file"]).unlink(missing_ok=True)
                            take["faces"] = record["faces"]
        self.pieces("Comparing the faces", todo, work)

    def sheet(self, versions=0):
        """versions: how many line-ups there should be afterwards. 0 draws one only when it is missing or outdated."""
        story = self.story()
        if self.drama():
            return self.portraits()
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
        # Voices that share a model follow each other. Loading a model for every other line would take longer than speaking.
        kind = {s["id"]: lf.voice_of(story, s)["engine"] for s in story["scenes"]}
        todo.sort(key=lambda x: kind[x])

        def work(sid, attempt):
            story = self.story()
            item = next((s for s in story["scenes"] if s["id"] == sid), None)
            if item is None:
                return   # Removed while the run was going.
            made, settings = lf.voice_digest(story, item), story["settings"]
            before = time.monotonic()
            data, info = studio.make("speak", dict(voice=lf.voice_of(story, item), text=item["say"] or item["line"], tone=settings["tone"]), self.note, self.check)
            name = f"voice-{sid}-{secrets.token_hex(4)}.wav"
            (self.folder/name).write_bytes(data)
            if not lf.speaking(story, item):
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
            todo = [(s["id"], n) for s in lf.leads(story) for n in range(lf.drawn(s), want.get(s["id"], 0))]
        else:
            todo = [(s["id"], n) for s in lf.leads(story, scenes) if lf.needs_picture(story, s) for n in range(story["settings"]["takes"])]

        def work(piece, attempt):
            story = self.story()
            item = next((s for s in story["scenes"] if s["id"] == piece[0]), None)
            if item is None or item["hold"]:
                return   # Removed, or it shares another picture by now.
            if not item["shot"]:
                raise lf.Invalid(f"Scene {story['scenes'].index(item)+1} has no picture description yet.")
            made = lf.picture_digest(story, item)
            # A run that was cut off halfway through the versions of a picture only draws the rest.
            if not want and sum(x["digest"] == made and not x.get("extra") for x in item["takes"]) > piece[1]:
                return
            model = self.task.get("model") or story["settings"]["picture"]
            if story["settings"]["kind"] == "drama":
                missing = next((c["name"] for c in lf.people(story, item) if c["kind"] == "person" and not c["portraits"]), None)
                if missing:
                    raise lf.Invalid(f"Draw a portrait of {missing} first.")
                return self.keep(piece[0], self.draw_scene(story, item, model), made)
            sheet, thing = lf.references(story, item)
            images = [shrink(self.folder/x, 1344) for x in (sheet, thing and thing["picture"]["file"]) if x]
            self.keep(piece[0], [self.draw(model, scene_prompt(story, item, sheet, thing), images, "picture-"+piece[0])], made)
        self.pieces("Drawing the pictures", todo, work)

    def keep(self, sid, records, made):
        with lf.editing(self.state, self.sid) as story:
            item = next((s for s in story["scenes"] if s["id"] == sid), None)
            if item:
                item["takes"] += [dict(x, digest=made) for x in records]
                item["pick"] = len(item["takes"])-1
                item["ok"]["picture"] = False

    def change(self):
        """Change part of a finished picture and leave the rest alone."""
        sid, note = self.task["scenes"][0], self.task["note"]
        have = lf.drawn(lf.find(self.story()["scenes"], sid))

        def work(n, attempt):
            story = self.story()
            item = lf.find(story["scenes"], sid)
            # The version on screen when it was asked for, not one that this task has just made.
            source = item["takes"][min(self.task["from"], len(item["takes"])-1)]
            prompt = f"Edit Picture 1. {upper(note)}. Keep everything else in Picture 1 exactly the same: the characters, their clothes, the place, the light and the {'faces' if story['settings']['kind'] == 'drama' else 'drawing style'}."
            model = self.task.get("model") or story["settings"]["picture"]
            record = self.repair(story, sid, source, model, note) if self.task.get("spot") else self.draw(model, prompt, [shrink(self.folder/source["file"], 1664)], "picture-"+sid)
            if story["settings"]["kind"] == "drama":
                record["faces"] = self.compare(story, item, record["file"])
                self.snapshots(record)
            self.keep(sid, [dict(record, change=note)], source["digest"])
        self.pieces("Changing the picture", list(range(have, self.task["want"][sid])), work)

    def repair(self, story, sid, source, model, note):
        """Redraw one spot, enlarged, and set it back. A hand gets as many pixels as a whole picture otherwise, and the rest stays as it is."""
        with Image.open(self.folder/source["file"]) as im:
            width, height = im.size
        size, (x, y) = height*SPOT/2.4, self.task["spot"]
        box = [x*width-size/2, y*height-size*.45, size, size]
        prompt = (f"Edit Picture 1, a detail of a larger picture. {upper(note)}. Keep everything else in Picture 1 exactly the same: the position, the size, the light, the colours, the focus and the edges of the picture. "
                  "Hands have five natural fingers.")
        before = time.monotonic()
        data, _ = studio.make("draw", dict(model=model, prompt=prompt, width=faces.PATCH, height=faces.PATCH, seed=random.randrange(2**40),
                                           images=[base64.b64encode(faces.cut(self.folder/source["file"], box)).decode()]), self.note, self.check)
        name = f"picture-{sid}-{secrets.token_hex(4)}.jpg"
        faces.paste(self.folder/source["file"], box, data, self.folder/name)
        with Image.open(self.folder/name) as im:
            ImageOps.contain(im, (640, 360)).save(self.folder/name.replace(".jpg", "-small.jpg"), quality=84)
        return dict(file=name, seed=source["seed"], model=model, seconds=round(time.monotonic()-before, 1), made=time.time())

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
        elif any(not s["shot"] for s in lf.leads(story, scenes)):
            self.describe()
        story = self.story()
        if kind == "test" and not scenes:
            scenes = first_scenes(story)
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
        elif kind == "plot":
            drama.plot(self.state, self.sid, self.note, self.between)
        elif kind == "rewrite":
            writer.rewrite(self.state, self.sid, scenes[0], task["note"], self.note)
        elif kind == "shots":
            self.describe(scenes)
        elif kind == "share":
            writer.share(self.state, self.sid, self.note, self.between)
        elif kind == "facts":
            writer.recheck(self.state, self.sid, self.note, self.between)
        elif kind == "cast":
            self.objects()
            self.sheet((task.get("want") or {}).get("sheet", 0))
        elif kind == "object":
            self.portraits(task["want"]) if task.get("want") else self.objects(task["object"])
        elif kind == "faces":
            self.recheck(scenes)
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
