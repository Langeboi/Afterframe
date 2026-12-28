"""Long videos: the saved story, its small edits and its task list. Shared by the dashboard and the controller.

A story is a list of scenes. Each scene has one spoken line and one picture. Every recording and drawing remembers a
digest of what it was made from, so after an edit only the affected pieces are made again."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
from pathlib import Path
import re
import secrets
import shutil
import time

from common import read, write
from preferences import Invalid

ID = re.compile("story-[0-9a-f]{8}")
FILE = re.compile(r"(?:picture|voice|sheet|object)-[a-z0-9]+-[0-9a-f]{8}(?:-small)?\.(?:jpg|wav)|(?:test|full|part)\.(?:mp4|srt)")
WORDS_PER_MINUTE = 150
SCENE_LIMIT = 400
WIDTH, HEIGHT = 1664, 928

# The look Lange approved in the style tests. The figure stays the same in every story. Hair and clothes belong to the story.
LOOK = ("Style: richly detailed illustrated story, confident dark ink outlines with painterly gouache colour, soft shadows and warm cinematic light, "
        "a deep background full of carefully drawn period detail.")
FIGURE = ("a stick figure person: a round plain white head with two black dot eyes, small eyebrows and a clear mouth, thin black line arms and legs, "
          "and small round white hands. The hair, the hat and the clothes are drawn in full, with real fabric, folds, buttons and trim")
TONE = ("Speak like a warm, engaging documentary storyteller talking to one friend. Natural pace, varied intonation, "
        "a little suspense.")

PICTURES = {
    "qwen": ("Qwen-Image, quick", "20 billion parameters, 4 passes. About 29 GB to download once."),
    "qwen-full": ("Qwen-Image, full quality", "The same model with 40 double passes. Can take an hour for one picture."),
    "ming": ("Ming-Image 0.2", "Strong at reading long descriptions. About 24 GB to download once."),
    "klein": ("FLUX.2 klein 4B", "The fastest, with simpler pictures and more mistakes. About 12 GB to download once."),
}
VOICES = {
    "ryan": ("Ryan · energetic man", dict(engine="qwen", speaker="Ryan")),
    "aiden": ("Aiden · clear American man", dict(engine="qwen", speaker="Aiden")),
    "british": ("Calm British narrator", dict(engine="design", description="A mature British man with a deep, warm, slightly husky voice, like a classic nature and history documentary narrator. Calm, precise, quietly amused, natural pauses.")),
    "grandpa": ("Old storyteller", dict(engine="design", description="An old man in his seventies with a gravelly, gentle, crackling voice, telling a story by the fireplace. Slow, cosy, a little mischievous.")),
    "friend": ("Lively young man", dict(engine="design", description="A lively man in his late twenties with a clear, bright, natural American voice, like a popular YouTube explainer. Quick, curious, playful, conversational.")),
    "anchor": ("Warm woman", dict(engine="design", description="A woman in her thirties with a warm, smooth, confident American voice, like a podcast host. Relaxed, engaging, natural and conversational.")),
    "dry": ("Dry-humoured woman", dict(engine="design", description="A British woman in her forties with a low, clear, dry and witty voice. Deadpan humour, crisp consonants, unhurried.")),
    "michael": ("Michael · simple and fast, no graphics card", dict(engine="kokoro", speaker="am_michael")),
    "emma": ("Emma · simple and fast, no graphics card", dict(engine="kokoro", speaker="bf_emma")),
}
DEFAULTS = dict(minutes=12, picture="qwen", sheet="ming", takes=1, voice="ryan", tone=TONE, speed=1.0, pause=.35,
                motion="off", music="off", share="turns", writer="auto", lookup="on", look=LOOK, figure=FIGURE, world="")
WRITERS = {"auto": "Automatic", "qwen3:4b": "Qwen 3 · 4B, fast", "qwen3:8b": "Qwen 3 · 8B", "qwen3:14b": "Qwen 3 · 14B, partly in system memory",
           "qwen3:30b-a3b": "Qwen 3 · 30B MoE, needs about 20 GB of free memory"}
CHOICES = dict(writer=WRITERS, lookup=("on", "off"), picture=PICTURES, sheet=PICTURES, voice=VOICES, motion=("off", "slow"), music=("off", "ambient", "tension"), share=("turns", "first"))
RANGES = dict(minutes=(1, 25), takes=(1, 4), speed=(.8, 1.25), pause=(0, 3))
TASKS = {"script": "Writing the script", "rewrite": "Rewriting a line", "shots": "Planning pictures", "facts": "Checking facts",
         "cast": "Drawing the characters", "object": "Drawing an object", "voice": "Recording", "voices": "Comparing voices", "picture": "Drawing pictures", "change": "Changing a picture",
         "video": "Making the video", "test": "Test run", "full": "Full run"}


def root(state):
    return state/"stories"


def folder(state, sid):
    if not isinstance(sid, str) or not ID.fullmatch(sid):
        raise Invalid("Story not found.")
    path = root(state)/sid
    if path.is_symlink() or not (path/"story.json").is_file():
        raise Invalid("Story not found.")
    return path


@contextmanager
def locked(state):
    """The dashboard and the controller are separate processes that edit the same files."""
    base = root(state)
    base.mkdir(exist_ok=True)
    with open(base/".lock", "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def load(state, sid):
    return read(folder(state, sid)/"story.json")


@contextmanager
def editing(state, sid):
    """Read, change and save one story. Nothing is saved when the block raises."""
    with locked(state):
        path = folder(state, sid)/"story.json"
        story = read(path)
        yield story
        story["changed"] = time.time()
        write(path, story)


def text(value, limit, name, lines=False, required=False):
    if not isinstance(value, str):
        raise Invalid(f"Enter text for {name}.")
    value = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", value.replace("\r\n", "\n"))
    value = value.strip() if lines else " ".join(value.split())
    if len(value) > limit:
        raise Invalid(f"Keep {name} under {limit:,} characters.")
    if required and not value:
        raise Invalid(f"Enter {name}.")
    return value


def digest(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def next_id(story, prefix):
    story["count"] += 1
    return f"{prefix}{story['count']}"


def scene(story, line="", **fields):
    return dict(dict(id=next_id(story, "s"), chapter="", line=line, say="", pause=None, shot="", who=[], label="", doubt="",
                     ok=dict(line=False, voice=False, picture=False), audio=None, takes=[], pick=0), **fields)


def find(items, wanted, what="Scene"):
    for item in items:
        if item["id"] == wanted:
            return item
    raise Invalid(f"{what} not found. Refresh and try again.")


def pieces(script):
    """Split a pasted script into chapters and lines that each fit one picture."""
    chapter, result = "", []
    for block in script.split("\n"):
        block = block.strip()
        if not block:
            continue
        if block.startswith("#"):
            chapter = block.lstrip("# ").strip()[:80]
            continue
        current = ""
        for sentence in re.split(r"(?<=[.!?…])[\"”’]?\s+", block):
            if not sentence:
                continue
            words = len((current+" "+sentence).split())
            if current and (words > 24 or len(current.split()) >= 10):
                result.append((chapter, current))
                current = sentence
            else:
                current = (current+" "+sentence).strip()
        if current:
            result.append((chapter, current))
    return result


def create(state, data):
    if set(data)-{"title", "topic", "notes", "script", "minutes", "from"}:
        raise Invalid("Unexpected story fields.")
    settings = dict(DEFAULTS)
    if data.get("from"):
        # A new story can start with the voice, models and look of an earlier one.
        settings.update({k: v for k, v in load(state, data["from"])["settings"].items() if k in DEFAULTS and k != "world"})
    if data.get("minutes") is not None:
        settings = checked_settings({**settings, "minutes": data["minutes"]})
    topic = text(data.get("topic", ""), 600, "the topic")
    script = text(data.get("script", ""), 60000, "the script", lines=True)
    title = text(data.get("title", ""), 100, "the title") or topic[:80] or "Untitled story"
    if not topic and not script:
        raise Invalid("Enter a topic or paste a script.")
    story = dict(id="story-"+secrets.token_hex(4), created=time.time(), changed=time.time(), title=title, topic=topic,
                 notes=text(data.get("notes", ""), 60000, "the notes", lines=True), facts="", sources=[], settings=settings, cast=[],
                 sheets=[], sheet=0, scenes=[], samples={}, publish=dict(title="", description=""), videos={}, problem=None, draft=None, before=None, count=0)
    for chapter, line in pieces(script):
        story["scenes"].append(scene(story, text(line, 600, "each sentence"), chapter=chapter))
    if len(story["scenes"]) > SCENE_LIMIT:
        raise Invalid(f"This script needs more than {SCENE_LIMIT} pictures. Split it into two stories.")
    with locked(state):
        path = root(state)/story["id"]
        path.mkdir()
        write(path/"story.json", story)
    return story


def checked_settings(data):
    if not isinstance(data, dict) or data.keys() != DEFAULTS.keys():
        raise Invalid("Incomplete story settings.")
    for key, options in CHOICES.items():
        if data[key] not in options:
            raise Invalid(f"Choose a listed option for {key}.")
    for key, (low, high) in RANGES.items():
        if type(data[key]) not in (int, float) or not low <= data[key] <= high or (key in ("minutes", "takes") and type(data[key]) is not int):
            raise Invalid(f"Set {key} between {low} and {high}.")
    for key, limit in (("tone", 600), ("look", 1200), ("figure", 1200), ("world", 1200)):
        data[key] = text(data[key], limit, key, required=key in ("look", "figure"))
    return data


# What each piece is made from.
def voice_digest(story, item):
    settings = story["settings"]
    return digest(item["say"] or item["line"], settings["voice"], settings["tone"] if VOICES[settings["voice"]][1]["engine"] == "qwen" else "")


def people(story, item):
    return [c for c in story["cast"] if c["id"] in item["who"]]


def sheet_digest(story):
    settings = story["settings"]
    return digest([(c["name"], c["looks"]) for c in story["cast"] if c["kind"] == "person"], settings["look"], settings["figure"])


def chosen_sheet(story):
    if any(c["kind"] == "person" for c in story["cast"]):
        return story["sheets"][story["sheet"]]["file"] if story["sheets"] else None
    return ""


def object_state(member):
    """An object has its own reference picture, so a tulip root looks the same everywhere and never like a lamp."""
    if not member["picture"]:
        return "missing"
    return "ready" if member["picture"]["digest"] == digest(member["name"], member["looks"]) else "changed"


def references(story, item):
    """The pictures a scene copies from: the line-up when people are in it, and the first object with a picture."""
    cast = people(story, item)
    sheet = chosen_sheet(story) if any(c["kind"] == "person" for c in cast) else None
    thing = next((c for c in cast if c["kind"] == "thing" and c["picture"]), None)
    return sheet, thing


def picture_digest(story, item):
    settings = story["settings"]
    cast = people(story, item)
    sheet, thing = references(story, item)
    return digest(item["shot"], [(c["name"], c["looks"]) for c in cast], settings["look"], settings["figure"], settings["world"],
                  sheet, thing and thing["picture"]["file"])


def chosen(item):
    return item["takes"][item["pick"]] if item["takes"] else None


def voice_state(story, item):
    if not item["audio"]:
        return "missing"
    return "ready" if item["audio"]["digest"] == voice_digest(story, item) else "changed"


def picture_state(story, item):
    take = chosen(item)
    if not take:
        return "missing"
    return "ready" if take["digest"] == picture_digest(story, item) else "changed"


def needs_picture(story, item):
    """An approved picture is never replaced by a run. Ask for it by hand instead."""
    state = picture_state(story, item)
    return state == "missing" or (state == "changed" and not item["ok"]["picture"])


def video_digest(story, scenes):
    """Changes when anything seen or heard in these scenes changes."""
    settings = story["settings"]
    return digest([(s["line"], s["label"], s["audio"] and s["audio"]["file"], s["takes"] and chosen(s)["file"], pause_after(story, s)) for s in scenes],
                  settings["speed"], settings["motion"], settings["music"])


def pause_after(story, item):
    return story["settings"]["pause"] if item["pause"] is None else item["pause"]


def seconds(story, item):
    """Length of a scene: measured once it is recorded, estimated from the words before that."""
    speed = story["settings"]["speed"]
    spoken = item["audio"]["seconds"] if item["audio"] else len((item["say"] or item["line"]).split())*60/WORDS_PER_MINUTE
    return spoken/speed+pause_after(story, item)


# What a new script replaces, and what "Bring back the earlier script" restores.
KEPT = ("scenes", "cast", "sheets", "sheet", "publish")


# Small edits from the dashboard.
def edit_scene(story, sid, data):
    item = find(story["scenes"], sid)
    limits = dict(line=600, say=600, shot=1500, label=60, chapter=80)
    for key, value in data.items():
        if key in limits:
            value = text(value, limits[key], {"line": "the line", "say": "the pronunciation", "shot": "the picture description"}.get(key, "the "+key),
                         required=key == "line")
            if value != item[key]:
                item[key] = value
                if key == "line":
                    item["doubt"] = ""
                for part in dict(line=("line", "voice"), say=("voice",), shot=("picture",)).get(key, ()):
                    item["ok"][part] = False
        elif key == "who":
            known = {c["id"] for c in story["cast"]}
            if not isinstance(value, list) or not set(value) <= known:
                raise Invalid("Choose characters from this story.")
            if value != item["who"]:
                item["who"] = [c["id"] for c in story["cast"] if c["id"] in value]
                item["ok"]["picture"] = False
        elif key == "pause":
            if value is not None and (type(value) not in (int, float) or not 0 <= value <= 10):
                raise Invalid("Set the pause between 0 and 10 seconds.")
            item["pause"] = value
        elif key == "pick":
            if type(value) is not int or not 0 <= value < len(item["takes"]):
                raise Invalid("Choose one of the drawn pictures.")
            item["pick"] = value
        elif key == "ok":
            if not isinstance(value, dict) or not set(value) <= set(item["ok"]) or not all(type(v) is bool for v in value.values()):
                raise Invalid("Invalid review mark.")
            item["ok"].update(value)
        elif key == "doubt" and value == "":
            item["doubt"] = ""
        else:
            raise Invalid("Unexpected scene field.")


def approve(story, part, scenes):
    """Mark everything that is ready as reviewed in one go."""
    if part not in ("line", "voice", "picture") or not isinstance(scenes, list):
        raise Invalid("Invalid review mark.")
    for item in story["scenes"]:
        if item["id"] in scenes and (part == "line" or (item["audio"] if part == "voice" else item["takes"])):
            item["ok"][part] = True


def arrange(story, op, sid, data):
    """Insert, remove, move, split or join scenes. Finished recordings and pictures stay with their scene."""
    scenes = story["scenes"]
    n = scenes.index(find(scenes, sid)) if sid else len(scenes)-1
    if op in ("insert", "split") and len(scenes) >= SCENE_LIMIT:
        raise Invalid(f"A story can have at most {SCENE_LIMIT} scenes.")
    if op == "insert":
        scenes.insert(n+1, scene(story, text(data.get("line", ""), 600, "the line", required=True), chapter=scenes[n]["chapter"] if scenes else ""))
    elif op == "remove":
        if len(scenes) == 1:
            raise Invalid("Keep at least one scene.")
        scenes.pop(n)
    elif op == "move":
        by = data.get("by")
        if by not in (-1, 1) or not 0 <= n+by < len(scenes):
            raise Invalid("The scene cannot move further.")
        scenes[n], scenes[n+by] = scenes[n+by], scenes[n]
    elif op == "split":
        item, at = scenes[n], data.get("at")
        if type(at) is not int or not item["line"][:at].strip() or not item["line"][at:].strip():
            raise Invalid("Place the cursor inside the line where it should split.")
        tail = scene(story, item["line"][at:].strip(), chapter=item["chapter"], shot=item["shot"], who=list(item["who"]))
        edit_scene(story, sid, dict(line=item["line"][:at], say=""))
        scenes.insert(n+1, tail)
    elif op == "join":
        if n+1 >= len(scenes):
            raise Invalid("There is no next scene to join.")
        edit_scene(story, sid, dict(line=scenes[n]["line"]+" "+scenes[n+1]["line"], say=""))
        scenes.pop(n+1)


def edit_cast(story, op, cid, data):
    if op == "cast-add":
        if len(story["cast"]) >= 12:
            raise Invalid("A story can have at most 12 characters and objects.")
        kind = data.get("kind")
        if kind not in ("person", "thing"):
            raise Invalid("Choose a character or an object.")
        member = dict(id=next_id(story, "c"), kind=kind, name="", looks="", picture=None)
        story["cast"].append(member)
    else:
        member = find(story["cast"], cid, "Character")
    if op == "cast-remove":
        story["cast"].remove(member)
        for item in story["scenes"]:
            item["who"] = [x for x in item["who"] if x != cid]
        return
    name = text(data.get("name"), 40, "the name", required=True)
    if any(c is not member and c["name"].casefold() == name.casefold() for c in story["cast"]):
        raise Invalid("Another character already has that name.")
    member.update(name=name, looks=text(data.get("looks"), 600, "the looks", required=True))
    if member["kind"] == "person" and sum(c["kind"] == "person" for c in story["cast"]) > 6:
        raise Invalid("Draw at most 6 characters. Describe minor people in the picture text instead.")


def save(story, data):
    """Title, notes, publishing text and settings."""
    limits = dict(title=(100, False), topic=(600, False), notes=(60000, True), facts=(20000, True))
    for key, value in data.items():
        if key in limits:
            story[key] = text(value, limits[key][0], "the "+key, lines=limits[key][1], required=key == "title")
        elif key == "settings":
            story["settings"] = checked_settings({**story["settings"], **value} if isinstance(value, dict) else value)
        elif key == "publish":
            if not isinstance(value, dict) or set(value) != {"title", "description"}:
                raise Invalid("Incomplete video text.")
            story["publish"] = dict(title=text(value["title"], 100, "the video title"), description=text(value["description"], 4800, "the description", lines=True))
        elif key == "sheet":
            if type(value) is not int or not 0 <= value < len(story["sheets"]):
                raise Invalid("Choose one of the drawn line-ups.")
            story["sheet"] = value
        elif key == "sources":
            if not isinstance(value, list) or any(type(n) is not int or not 0 <= n < len(story["sources"]) for n in value):
                raise Invalid("Choose sources from the list.")
            story["sources"] = [s for n, s in enumerate(story["sources"]) if n in value]
        elif key in ("problem", "draft") and value is None:
            story[key] = None
        elif key == "restore" and value is True:
            if not story["before"]:
                raise Invalid("There is no earlier script to bring back.")
            story["before"], current = {k: story[k] for k in KEPT}, story["before"]
            story.update(current)
        else:
            raise Invalid("Unexpected story field.")


# Tasks the controller works through in order.
def tasks(state):
    path = root(state)/"queue.json"
    return read(path) if path.is_file() and not path.is_symlink() else []


def queue_tasks(state, items):
    write(root(state)/"queue.json", items)


def lengthy(task):
    """Work that can take hours. Shorts get their turn during it, and small fixes go first."""
    return task["kind"] == "full" or (task["kind"] in ("picture", "voice") and not task["scenes"])


def request(state, sid, data):
    kind = data.get("kind")
    if kind not in TASKS or set(data)-{"kind", "scenes", "note", "count", "object", "model"}:
        raise Invalid("Choose something to run.")
    count, note, scenes = data.get("count", 1), text(data.get("note", ""), 600, "the instruction"), data.get("scenes")
    if type(count) is not int or not 1 <= count <= 4:
        raise Invalid("Ask for 1 to 4 versions.")
    with editing(state, sid) as story:
        known = {item["id"] for item in story["scenes"]}
        if scenes is not None and (not isinstance(scenes, list) or not scenes or not all(isinstance(x, str) for x in scenes) or not set(scenes) <= known):
            raise Invalid("Choose scenes from this story.")
        if kind in ("rewrite", "change") and (not note or not scenes or len(scenes) != 1):
            raise Invalid("Say what to change.")
        if kind == "change" and not find(story["scenes"], scenes[0])["takes"]:
            raise Invalid("Draw the picture first.")
        if kind not in ("script", "full", "test") and not known:
            raise Invalid("Write or paste a script first.")
        if kind == "object":
            member = find(story["cast"], data.get("object"), "Object")
            if member["kind"] != "thing":
                raise Invalid("Choose an object.")
        if kind == "cast" and not any(c["kind"] == "person" for c in story["cast"]):
            raise Invalid("Add a character first.")
        waiting = tasks(state)
        same = [x for x in waiting if x["story"] == sid]
        if any(x["kind"] in ("full", "test", "script") for x in same) and kind in ("full", "test", "script"):
            raise Invalid("This story already has a run waiting or in progress.")
        if len(same) >= 40:
            raise Invalid("Wait for some of this story's tasks to finish first.")
        if kind == "voices" and (not scenes or len(scenes) != 1):
            raise Invalid("Choose one line to compare voices with.")
        if data.get("model") is not None and data["model"] not in PICTURES:
            raise Invalid("Choose a listed picture model.")
        task = dict(id=secrets.token_hex(6), story=sid, kind=kind, scenes=scenes, note=note, count=count, created=time.time())
        # Pictures and recordings asked for by hand are made even when the current one is fine.
        # Remember how many there were, so a restarted task does not make them twice.
        if kind == "picture" and scenes:
            task["want"] = {x: len(find(story["scenes"], x)["takes"])+count for x in scenes}
        if kind == "change":
            item = find(story["scenes"], scenes[0])
            task["want"], task["from"] = {scenes[0]: len(item["takes"])+count}, item["pick"]
        if kind == "cast":
            task["want"] = {"sheet": len(story["sheets"])+count}
        if data.get("model") and kind in ("picture", "change"):
            task["model"] = data["model"]
        if kind == "voices":
            story["samples"] = {}
        if kind == "object":
            task["object"] = member["id"]
            if member["picture"]:
                member["picture"]["digest"] = ""
        if kind == "voice" and scenes:
            for x in scenes:
                item = find(story["scenes"], x)
                if item["audio"]:
                    item["audio"]["digest"] = ""   # Still playable until the new one is there.
        story["problem"] = None
        # A small fix should not wait hours behind a full run.
        place = len(waiting)
        if not lengthy(task):
            place = next((n for n, x in enumerate(waiting) if lengthy(x)), place)
        waiting.insert(place, task)
        queue_tasks(state, waiting)
    return task


def stop(state, sid, tid=None):
    with locked(state):
        left = [x for x in tasks(state) if x["story"] != sid or (tid and x["id"] != tid)]
        queue_tasks(state, left)


def wanted(state, tid):
    return any(x["id"] == tid for x in tasks(state))


def finish(state, tid, problem=None):
    with locked(state):
        items = tasks(state)
        task = next((x for x in items if x["id"] == tid), None)
        queue_tasks(state, [x for x in items if x["id"] != tid])
    if task and problem:
        try:
            with editing(state, task["story"]) as story:
                story["problem"] = dict(problem, kind=task["kind"], when=time.time())
        except Invalid:
            pass   # The story was deleted.


def delete(state, sid):
    path = folder(state, sid)
    stop(state, sid)
    with locked(state):
        shutil.rmtree(path)


# Views for the dashboard.
def speeds(state):
    path = root(state)/"speeds.json"
    return read(path) if path.is_file() else {}


def measured(state, key, value):
    """Remember recent timings on this server, for honest estimates."""
    with locked(state):
        known = speeds(state)
        known[key] = (known.get(key, [])+[round(value, 2)])[-15:]
        write(root(state)/"speeds.json", known)


def typical(known, key):
    values = sorted(known.get(key, []))
    return values[len(values)//2] if values else None


def counts(story):
    scenes = story["scenes"]
    return dict(scenes=len(scenes), described=sum(bool(s["shot"]) for s in scenes),
                voice=sum(voice_state(story, s) == "ready" for s in scenes), picture=sum(picture_state(story, s) == "ready" for s in scenes),
                draw=sum(needs_picture(story, s) for s in scenes), kept=sum(picture_state(story, s) == "changed" and s["ok"]["picture"] for s in scenes),
                ok={k: sum(s["ok"][k] for s in scenes) for k in ("line", "voice", "picture")}, seconds=round(sum(seconds(story, s) for s in scenes), 1))


def chapters(story):
    """Chapter times for the YouTube description, measured where the narration exists."""
    at, result = 0, []
    for item in story["scenes"]:
        if item["chapter"] and (not result or result[-1][1] != item["chapter"]):
            result.append((f"{int(at)//60}:{int(at)%60:02}", item["chapter"]))
        at += seconds(story, item)
    return result


def cover(story):
    return next((chosen(s)["file"] for s in story["scenes"] if s["takes"]), None)


def listing(state):
    result = []
    for path in root(state).glob("story-*/story.json"):
        try:
            story = read(path)
            result.append(dict({k: story[k] for k in ("id", "title", "created", "changed", "problem")}, counts=counts(story), cover=cover(story),
                               videos=sorted(story["videos"]), minutes=story["settings"]["minutes"]))
        except (OSError, ValueError, KeyError):
            continue   # One damaged story should not hide the others.
    return sorted(result, key=lambda s: -s["changed"])


def detail(state, sid):
    story = load(state, sid)
    known = speeds(state)
    for item in story["scenes"]:
        item.update(voiceState=voice_state(story, item), pictureState=picture_state(story, item), seconds=round(seconds(story, item), 1))
    for member in story["cast"]:
        if member["kind"] == "thing":
            member["state"] = object_state(member)
    story["counts"] = counts(story)
    story["before"] = bool(story["before"])
    story["draft"] = bool(story["draft"])
    story["chapters"] = chapters(story)
    if "full" in story["videos"]:
        story["videos"]["full"]["changed"] = story["videos"]["full"]["digest"] != video_digest(story, story["scenes"])
    story["sheetState"] = ("none" if not any(c["kind"] == "person" for c in story["cast"]) else "missing" if not story["sheets"]
                           else "ready" if story["sheets"][story["sheet"]]["digest"] == sheet_digest(story) else "changed")
    story["tasks"] = [dict({k: x[k] for k in ("id", "kind", "scenes", "note", "created")}, name=TASKS[x["kind"]]) for x in tasks(state) if x["story"] == sid]
    story["speed"] = dict(picture=typical(known, "picture:"+story["settings"]["picture"]), voice=typical(known, "voice:"+story["settings"]["voice"]))
    return story


def options():
    return dict(pictures={k: dict(name=a, about=b) for k, (a, b) in PICTURES.items()}, voices={k: v[0] for k, v in VOICES.items()}, writers=WRITERS,
                defaults=DEFAULTS, ranges=RANGES, tasks=TASKS)


def asset(state, sid, name):
    if not isinstance(name, str) or not FILE.fullmatch(name):
        raise Invalid("File not found.")
    path = folder(state, sid)/name
    if path.is_symlink() or not path.is_file():
        raise Invalid("File not found.")
    return path
