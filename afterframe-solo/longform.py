"""Long videos: the saved story, its small edits and its task list. Shared by the dashboard and the controller.

A story is a list of scenes. Each scene has one spoken line. It opens a new picture, or holds the picture of the line before
while the camera moves to another part of it. Every recording and drawing remembers a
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
FILE = re.compile(r"(?:picture|voice|sheet|object|portrait|face)-[a-z0-9]+-[0-9a-f]{8}(?:-small)?\.(?:jpg|wav)|(?:test|full|part)\.(?:mp4|srt)")
WORDS_PER_MINUTE = 150
SCENE_LIMIT = 900
WIDTH, HEIGHT = 1664, 928

# The look Lange approved in the style tests. The figure stays the same in every story. Hair and clothes belong to the story.
LOOK = ("Style: richly detailed illustrated story, confident dark ink outlines with painterly gouache colour, soft shadows and warm cinematic light, "
        "a deep background full of carefully drawn period detail.")
FIGURE = ("a stick figure person: a round plain white head with two black dot eyes, small eyebrows and a clear mouth, thin black line arms and legs, "
          "and small round white hands. The hair, the hat and the clothes are drawn in full, with real fabric, folds, buttons and trim")
TONE = ("Speak like a warm, engaging documentary storyteller talking to one friend. Natural pace, varied intonation, "
        "a little suspense.")

# Realistic stories show invented adults. The words "photograph" and "skin" do more for realism than long lists of camera terms.
DRAMA_LOOK = ("A photograph from a modern film drama. Natural skin with pores and small flaws, real fabric, soft practical light, 35 mm lens, shallow depth of field, "
              "restrained colours. Nobody looks at the camera. No text.")
DRAMA_FIGURE = "a real, fully dressed adult with natural proportions and a believable, subtle expression"

PICTURES = {
    "qwen": ("Qwen-Image, quick", "20 billion parameters, 4 passes. About 29 GB to download once."),
    "qwen-fine": ("Qwen-Image, fine", "The same model with 20 double passes and no shortcut, so hands and small things can come out better. About ten times as long for each picture."),
    "qwen-full": ("Qwen-Image, full quality", "The same model with 40 double passes. Can take an hour for one picture."),
    "ming": ("Ming-Image 0.2", "Strong at reading long descriptions. About 24 GB to download once."),
    "klein": ("FLUX.2 klein 4B", "The fastest, with simpler pictures and more mistakes. About 12 GB to download once."),
    "zimage": ("Z-Image Turbo", "Realistic portraits and places. It cannot copy a face, so it does not draw scenes. About 15 GB to download once."),
}
TURNED = .12
SCENE_PICTURES = {k: v for k, v in PICTURES.items() if k != "zimage"}
KINDS = {"illustrated": "Illustrated, true stories", "drama": "Realistic drama"}
TELLING = {"narrator": "One narrator tells everything", "both": "A narrator, and the characters speak their own lines", "voices": "Only the characters speak"}
# How closely a face must resemble its portrait. See faces.py.
MATCHES = {"normal": ("Normal", .42), "strict": ("Strict", .52), "off": ("Do not check faces", None)}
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
                motion="off", music="off", share="turns", writer="auto", lookup="on", look=LOOK, figure=FIGURE, world="",
                kind="illustrated", match="normal", telling="narrator", hold=0)
PRESETS = {"illustrated": dict(kind="illustrated", look=LOOK, figure=FIGURE, sheet="ming", motion="off", lookup="on"),
           "drama": dict(kind="drama", look=DRAMA_LOOK, figure=DRAMA_FIGURE, sheet="zimage", picture="qwen", voice="anchor", motion="slow", lookup="off", telling="both", minutes=30, hold=20)}
WRITERS = {"auto": "Automatic", "qwen3:4b": "Qwen 3 · 4B, fast", "qwen3:8b": "Qwen 3 · 8B", "qwen3:14b": "Qwen 3 · 14B, partly in system memory",
           "qwen3:30b-a3b": "Qwen 3 · 30B MoE, needs about 20 GB of free memory"}
CHOICES = dict(writer=WRITERS, lookup=("on", "off"), picture=SCENE_PICTURES, sheet=PICTURES, voice=VOICES, motion=("off", "slow"), music=("off", "ambient", "tension"), share=("turns", "first"), kind=KINDS, match=MATCHES, telling=TELLING)
RANGES = dict(minutes=(1, 60), takes=(1, 4), speed=(.8, 1.25), pause=(0, 3), hold=(0, 60))
TASKS = {"plot": "Planning the plot", "script": "Writing the script", "rewrite": "Rewriting a line", "shots": "Planning pictures", "share": "Sharing pictures between lines", "facts": "Checking facts",
         "cast": "Drawing the characters", "object": "Drawing a reference", "faces": "Comparing faces", "voice": "Recording", "voices": "Comparing voices", "picture": "Drawing pictures", "change": "Changing a picture",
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


def upgraded(story):
    """Stories from before an update lack the newer settings."""
    story["settings"] = {**DEFAULTS, **story["settings"]}
    story.setdefault("alike", [])
    story.setdefault("plot", None)
    story.setdefault("narrator", "")
    for item in story["scenes"]:
        item.setdefault("by", "")
        item.setdefault("hold", False)
        item.setdefault("focus", "")
    for member in story["cast"]:
        member.setdefault("face", "")
        member.setdefault("marks", "")
        member.setdefault("portraits", [])
        member.setdefault("portrait", 0)
        member.setdefault("voice", "own")
        member.setdefault("speech", "")
    return story


def load(state, sid):
    return upgraded(read(folder(state, sid)/"story.json"))


@contextmanager
def editing(state, sid):
    """Read, change and save one story. Nothing is saved when the block raises."""
    with locked(state):
        path = folder(state, sid)/"story.json"
        story = upgraded(read(path))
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
    return dict(dict(id=next_id(story, "s"), chapter="", line=line, say="", pause=None, shot="", who=[], label="", doubt="", by="", hold=False, focus="",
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
    if set(data)-{"title", "topic", "notes", "script", "minutes", "from", "kind", "sample"}:
        raise Invalid("Unexpected story fields.")
    settings = dict(DEFAULTS)
    if data.get("from"):
        # A new story can start with the voice, models and look of an earlier one.
        settings.update({k: v for k, v in load(state, data["from"])["settings"].items() if k in DEFAULTS and k != "world"})
    sample = None
    if data.get("sample") is not None:
        import longform_samples
        sample = longform_samples.SAMPLES.get(data["sample"]) if isinstance(data["sample"], str) else None
        if sample is None:
            raise Invalid("Choose a listed example.")
        data = {**data, "kind": sample["kind"], "title": sample["title"], "topic": sample["topic"], "script": ""}
    kind = data.get("kind") or settings["kind"]
    if not isinstance(kind, str) or kind not in KINDS:
        raise Invalid("Choose a listed kind of story.")
    if kind != settings["kind"]:
        settings.update(PRESETS[kind])
    if data.get("minutes") is not None:
        settings = checked_settings({**settings, "minutes": data["minutes"]})
    topic = text(data.get("topic", ""), 600, "the topic")
    script = text(data.get("script", ""), 60000, "the script", lines=True)
    title = text(data.get("title", ""), 100, "the title") or topic[:80] or "Untitled story"
    if not topic and not script:
        raise Invalid("Enter a topic or paste a script.")
    story = dict(id="story-"+secrets.token_hex(4), created=time.time(), changed=time.time(), title=title, topic=topic,
                 notes=text(data.get("notes", ""), 60000, "the notes", lines=True), facts="", sources=[], settings=settings, cast=[],
                 sheets=[], sheet=0, scenes=[], samples={}, publish=dict(title="", description=""), videos={}, problem=None, draft=None, before=None, alike=[], plot=None, narrator="", count=0)
    for chapter, line in pieces(script):
        story["scenes"].append(scene(story, text(line, 600, "each sentence"), chapter=chapter))
    if sample:
        fill(story, sample)
    if len(story["scenes"]) > SCENE_LIMIT:
        raise Invalid(f"This script needs more than {SCENE_LIMIT} pictures. Split it into two stories.")
    with locked(state):
        path = root(state)/story["id"]
        path.mkdir()
        write(path/"story.json", story)
    return story


def member(story, kind, name, looks, face="", speech="", marks=""):
    return dict(id=next_id(story, "c"), kind=kind, name=name, looks=looks, face=face, marks=marks, picture=None, portraits=[], portrait=0, voice="own", speech=speech)


def fill(story, sample):
    """Copy a ready example into a new story."""
    story["settings"]["world"] = sample["world"]
    for entry in sample["cast"]:
        story["cast"].append(member(story, *entry))
    ids = {c["name"]: c["id"] for c in story["cast"]}
    story["narrator"] = ids[sample["narrator"]]
    for chapter, by, line, focus, shot, who in sample["scenes"]:
        story["scenes"].append(scene(story, line, chapter=chapter, by=ids.get(by, ""), hold=not shot, focus=ids.get(focus, focus), shot=shot, who=[c["id"] for c in story["cast"] if c["id"] in [ids[w] for w in who]]))


def checked_settings(data):
    if not isinstance(data, dict) or data.keys() != DEFAULTS.keys():
        raise Invalid("Incomplete story settings.")
    for key, options in CHOICES.items():
        if data[key] not in options:
            raise Invalid(f"Choose a listed option for {key}.")
    for key, (low, high) in RANGES.items():
        if type(data[key]) not in (int, float) or not low <= data[key] <= high or (key in ("minutes", "takes", "hold") and type(data[key]) is not int):
            raise Invalid(f"Set {key} between {low} and {high}.")
    for key, limit in (("tone", 600), ("look", 1200), ("figure", 1200), ("world", 1200)):
        data[key] = text(data[key], limit, key, required=key in ("look", "figure"))
    return data


def text_list(values, limit, most, name):
    if not isinstance(values, list) or len(values) > most:
        raise Invalid(f"Keep {name} to at most {most}.")
    return [x for x in (text(v, limit, name) for v in values) if x]


def checked_plot(data):
    """The plan of a drama: what is true, who hides what, the twists, and one card for every scene."""
    shape = dict(logline=(400, False), truth=(1500, True), ending=(900, True), narrator=(40, False))
    if not isinstance(data, dict) or set(data) != {*shape, "people", "twists", "cards", "ok"} or type(data["ok"]) is not bool:
        raise Invalid("Incomplete plot.")
    plot = {k: text(data[k], limit, "the "+k, lines=lines) for k, (limit, lines) in shape.items()}
    rows = dict(people=(6, dict(name=40, role=160, wants=300, hides=300)), twists=(6, dict(reveal=400)), cards=(60, dict(title=80, place=80, happens=700)))
    for key, (most, limits) in rows.items():
        if not isinstance(data[key], list) or len(data[key]) > most or not all(isinstance(x, dict) for x in data[key]):
            raise Invalid(f"Keep the {key} to at most {most}.")
        plot[key] = [{k: text(x.get(k), limit, "the "+k) for k, limit in limits.items()} for x in data[key]]
    for new, old in zip(plot["twists"], data["twists"]):
        new["clues"] = text_list(old.get("clues"), 250, 4, "the clues")
    for new, old in zip(plot["cards"], data["cards"]):
        new.update(people=text_list(old.get("people"), 40, 6, "the people"), clues=text_list(old.get("clues"), 250, 12, "the clues"), reveals=text_list(old.get("reveals"), 400, 4, "the reveals"))
    return dict(plot, ok=data["ok"])


# Which lines share a picture.
AREAS = ("", "left", "middle", "right")     # Where the camera looks. Nothing means the whole picture. A character's id means their face.
SPOT = re.compile(r"at:(0(?:\.\d{1,3})?|1),(0(?:\.\d{1,3})?|1)")


def groups(story):
    """Lists of scenes that are told over one picture. The first scene of each holds the picture and its description."""
    result = []
    for item in story["scenes"]:
        if item["hold"] and result:
            result[-1].append(item)
        else:
            result.append([item])
    return result


def leads(story, chosen=None):
    """The scenes that hold a picture, or those needed for the chosen scenes."""
    return [g[0] for g in groups(story) if not chosen or any(s["id"] in chosen for s in g)]


def lead(story, item):
    return next(g[0] for g in groups(story) if any(s["id"] == item["id"] for s in g))


def share(story):
    """Spread the lines of every chapter evenly over pictures that each stay for about the chosen time."""
    target, at = story["settings"]["hold"], 0
    while at < len(story["scenes"]):
        end = at
        while end < len(story["scenes"]) and story["scenes"][end]["chapter"] == story["scenes"][at]["chapter"]:
            end += 1
        part = story["scenes"][at:end]
        lengths = [seconds(story, s) for s in part]
        amount = max(1, round(sum(lengths)/target)) if target else len(part)
        spent, before = 0, None
        for item, length in zip(part, lengths):
            slot = min(amount-1, int((spent+length/2)*amount/sum(lengths))) if target and sum(lengths) else item["id"]
            item.update(hold=slot == before, focus="")
            spent, before = spent+length, slot
        at = end


# What each piece is made from.
def speaking(story, item):
    """The character who says a line, or who narrates it. None means the voice chosen for the story."""
    wanted = item["by"] if item["by"] and story["settings"]["telling"] != "narrator" else story["narrator"]
    person = next((c for c in story["cast"] if c["id"] == wanted), None)
    return person if person and (person["voice"] != "own" or person["speech"]) else None


def voice_of(story, item):
    person = speaking(story, item)
    if person and person["voice"] == "own":
        return dict(engine="design", description=person["speech"])
    return VOICES[person["voice"] if person else story["settings"]["voice"]][1]


def voice_digest(story, item):
    settings, person = story["settings"], speaking(story, item)
    name = settings["voice"] if not person else person["voice"] if person["voice"] != "own" else "own "+person["speech"]
    return digest(item["say"] or item["line"], name, settings["tone"] if voice_of(story, item)["engine"] == "qwen" else "")


def people(story, item):
    return [c for c in story["cast"] if c["id"] in item["who"]]


def sheet_digest(story):
    settings = story["settings"]
    return digest([(c["name"], c["looks"]) for c in story["cast"] if c["kind"] == "person"], settings["look"], settings["figure"])


def chosen_sheet(story):
    if any(c["kind"] == "person" for c in story["cast"]):
        return story["sheets"][story["sheet"]]["file"] if story["sheets"] else None
    return ""


def portrait(member):
    """The approved portrait of a character in a realistic story."""
    return member["portraits"][member["portrait"]] if member["portraits"] else None


def portrait_digest(member):
    """Only a new description of the face makes a portrait outdated. Every picture depends on it, so other edits leave it alone."""
    return digest(member["face"], *([member["marks"]] if member["marks"] else []))


def portrait_state(member):
    take = portrait(member)
    return "missing" if not take else "ready" if take["digest"] == portrait_digest(member) else "changed"


def models(story, item):
    """What a realistic scene copies from, at most three pictures: first the faces, then the place, then an object."""
    cast = people(story, item)
    faces = [c for c in cast if c["kind"] == "person" and c["portraits"]][:3]
    rest = [c for kind in ("place", "thing") for c in cast if c["kind"] == kind and c["picture"]]
    return faces+rest[:3-len(faces)]


def reference_file(member):
    return portrait(member)["file"] if member["kind"] == "person" else member["picture"]["file"]


def face_state(story, item):
    """Whether the people in the chosen picture look like their portraits: good, check, hidden, unchecked or none."""
    limit = MATCHES[story["settings"]["match"]][1]
    take = None if item["hold"] else chosen(item)
    if story["settings"]["kind"] != "drama" or limit is None or not take or not any(c["kind"] == "person" for c in people(story, item)):
        return "none"
    if take.get("faces") is None:
        return "unchecked"
    if not all(passed(f, limit) for f in take["faces"] if f["score"] is not None):
        return "check"
    return "hidden" if any(f["score"] is None for f in take["faces"]) else "good"


def passed(face, limit):
    """A face seen from the side looks less like its portrait, so it gets some leeway."""
    return face["score"] >= limit-(TURNED if face["turned"] else 0)


def drawn(item):
    """Versions that were asked for. A picture from before its faces were mended is kept beside them but not counted."""
    return sum(not x.get("extra") for x in item["takes"])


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
    if settings["kind"] == "drama":
        return digest("drama", item["shot"], [(c["name"], c["looks"], c["face"], *([c["marks"]] if c["marks"] else [])) for c in cast], settings["look"], settings["figure"], settings["world"],
                      [reference_file(c) for c in models(story, item)])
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
    if item["hold"]:
        return "shared"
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
    own = {s["id"]: g[0] for g in groups(story) for s in g}
    seen = [(s["line"], s["label"], s["audio"] and s["audio"]["file"], own[s["id"]]["takes"] and chosen(own[s["id"]])["file"], pause_after(story, s)) for s in scenes]
    camera = [[s["hold"], s["focus"]] for s in scenes]
    return digest(seen, settings["speed"], settings["motion"], settings["music"], *([camera] if any(h or f for h, f in camera) else []))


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
        elif key == "by":
            if value != "" and value not in [c["id"] for c in story["cast"] if c["kind"] == "person"]:
                raise Invalid("Choose a character from this story.")
            if value != item["by"]:
                item["by"], item["ok"]["voice"] = value, False
        elif key == "hold":
            if type(value) is not bool or (value and item is story["scenes"][0]):
                raise Invalid("The first line needs a picture of its own.")
            item["hold"] = value
        elif key == "focus":
            if not isinstance(value, str) or (value not in AREAS and not SPOT.fullmatch(value) and value not in [c["id"] for c in story["cast"] if c["kind"] == "person"]):
                raise Invalid("Choose where the camera looks.")
            item["focus"] = value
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


# What belongs to the picture and not to the line.
PICTURE = ("hold", "shot", "who", "takes", "pick")


def hand_over(source, target):
    """Give a picture with its description and its mark to another line."""
    target.update({k: source[k] for k in PICTURE})
    target["ok"]["picture"] = source["ok"]["picture"]


def drop(scenes, n):
    """Take out a line. When others share its picture, the next one keeps it."""
    gone = scenes.pop(n)
    if not gone["hold"] and n < len(scenes) and scenes[n]["hold"]:
        hand_over(gone, scenes[n])


def arrange(story, op, sid, data):
    """Insert, remove, move, split or join scenes. Finished recordings and pictures stay with their scene."""
    scenes = story["scenes"]
    n = scenes.index(find(scenes, sid)) if sid else len(scenes)-1
    if op in ("insert", "split") and len(scenes) >= SCENE_LIMIT:
        raise Invalid(f"A story can have at most {SCENE_LIMIT} scenes.")
    if op == "insert":
        shared = bool(scenes) and (bool(story["settings"]["hold"]) or n+1 < len(scenes) and scenes[n+1]["hold"])
        scenes.insert(n+1, scene(story, text(data.get("line", ""), 600, "the line", required=True), chapter=scenes[n]["chapter"] if scenes else "", hold=shared))
    elif op == "remove":
        if len(scenes) == 1:
            raise Invalid("Keep at least one scene.")
        drop(scenes, n)
    elif op == "move":
        by = data.get("by")
        if by not in (-1, 1) or not 0 <= n+by < len(scenes):
            raise Invalid("The scene cannot move further.")
        first, second = scenes[min(n, n+by)], scenes[max(n, n+by)]
        if second["hold"] and not first["hold"]:
            # Both are told over one picture. It stays with whichever line comes first.
            kept = {k: second[k] for k in PICTURE}
            hand_over(first, second)
            first.update(kept)
            first["ok"]["picture"] = False
        scenes[n], scenes[n+by] = scenes[n+by], scenes[n]
    elif op == "split":
        item, at = scenes[n], data.get("at")
        if type(at) is not int or not item["line"][:at].strip() or not item["line"][at:].strip():
            raise Invalid("Place the cursor inside the line where it should split.")
        tail = scene(story, item["line"][at:].strip(), chapter=item["chapter"], **(dict(hold=True) if item["hold"] or story["settings"]["hold"] else dict(shot=item["shot"], who=list(item["who"]))))
        edit_scene(story, sid, dict(line=item["line"][:at], say=""))
        scenes.insert(n+1, tail)
    elif op == "join":
        if n+1 >= len(scenes):
            raise Invalid("There is no next scene to join.")
        edit_scene(story, sid, dict(line=scenes[n]["line"]+" "+scenes[n+1]["line"], say=""))
        drop(scenes, n+1)


def edit_cast(story, op, cid, data):
    if op == "cast-add":
        if len(story["cast"]) >= 12:
            raise Invalid("A story can have at most 12 characters and objects.")
        kind = data.get("kind")
        if kind not in ("person", "thing", "place") or (kind == "place" and story["settings"]["kind"] != "drama"):
            raise Invalid("Choose a character or an object.")
        one = member(story, kind, "", "")
        story["cast"].append(one)
    else:
        one = find(story["cast"], cid, "Character")
    if op == "cast-remove":
        story["cast"].remove(one)
        for item in story["scenes"]:
            item["who"] = [x for x in item["who"] if x != cid]
            item["by"] = "" if item["by"] == cid else item["by"]
            item["focus"] = "" if item["focus"] == cid else item["focus"]
        story["narrator"] = "" if story["narrator"] == cid else story["narrator"]
        return
    name = text(data.get("name"), 40, "the name", required=True)
    if any(c is not one and c["name"].casefold() == name.casefold() for c in story["cast"]):
        raise Invalid("Another character already has that name.")
    one.update(name=name, looks=text(data.get("looks"), 600, "the looks", required=True),
               face=text(data.get("face", one["face"]), 600, "the face"))
    one["marks"] = text(data.get("marks", one["marks"]), 200, "the marks")
    one["speech"] = text(data.get("speech", one["speech"]), 500, "the voice")
    if "voice" in data:
        if data["voice"] != "own" and data["voice"] not in VOICES:
            raise Invalid("Choose a listed voice.")
        one["voice"] = data["voice"]
    if "portrait" in data:
        if type(data["portrait"]) is not int or not 0 <= data["portrait"] < len(one["portraits"]):
            raise Invalid("Choose one of the drawn portraits.")
        one["portrait"] = data["portrait"]
    if one["kind"] == "person" and sum(c["kind"] == "person" for c in story["cast"]) > 6:
        raise Invalid("Draw at most 6 characters. Describe minor people in the picture text instead.")


def save(story, data):
    """Title, notes, publishing text and settings."""
    limits = dict(title=(100, False), topic=(600, False), notes=(60000, True), facts=(20000, True))
    for key, value in data.items():
        if key in limits:
            story[key] = text(value, limits[key][0], "the "+key, lines=limits[key][1], required=key == "title")
        elif key == "settings":
            if isinstance(value, dict) and value.get("kind", story["settings"]["kind"]) != story["settings"]["kind"]:
                raise Invalid("Start a new story to change its kind.")
            story["settings"] = checked_settings({**story["settings"], **value} if isinstance(value, dict) else value)
        elif key == "plot":
            story["plot"] = checked_plot(value)
        elif key == "narrator":
            if value != "" and value not in [c["id"] for c in story["cast"] if c["kind"] == "person"]:
                raise Invalid("Choose a character from this story.")
            story["narrator"] = value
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
    if kind not in TASKS or set(data)-{"kind", "scenes", "note", "count", "object", "model", "spot"}:
        raise Invalid("Choose something to run.")
    count, note, scenes = data.get("count", 1), text(data.get("note", ""), 600, "the instruction"), data.get("scenes")
    if type(count) is not int or not 1 <= count <= 4:
        raise Invalid("Ask for 1 to 4 versions.")
    with editing(state, sid) as story:
        known = {item["id"] for item in story["scenes"]}
        drama = story["settings"]["kind"] == "drama"
        if scenes is not None and (not isinstance(scenes, list) or not scenes or not all(isinstance(x, str) for x in scenes) or not set(scenes) <= known):
            raise Invalid("Choose scenes from this story.")
        if kind in ("picture", "change", "shots", "faces") and scenes:
            scenes = [s["id"] for s in leads(story, scenes)]
        if kind in ("rewrite", "change") and (not note or not scenes or len(scenes) != 1):
            raise Invalid("Say what to change.")
        if kind == "change" and not find(story["scenes"], scenes[0])["takes"]:
            raise Invalid("Draw the picture first.")
        if kind not in ("plot", "script", "full", "test") and not known:
            raise Invalid("Write or paste a script first.")
        if kind == "object":
            one = find(story["cast"], data.get("object"), "Object")
            if one["kind"] == "person" and not drama:
                raise Invalid("Choose an object.")
        if drama and (kind == "script" or (kind in ("full", "test") and not known)) and not (story["plot"] and story["plot"]["ok"] and story["plot"]["cards"]):
            raise Invalid("Plan the plot and approve it first. The script is written from it.")
        if kind == "plot" and not drama:
            raise Invalid("Only dramas have a plot.")
        if kind == "faces" and not drama:
            raise Invalid("Faces are only compared in realistic stories.")
        if kind == "cast" and not any(c["kind"] == "person" for c in story["cast"]):
            raise Invalid("Add a character first.")
        waiting = tasks(state)
        same = [x for x in waiting if x["story"] == sid]
        if any(x["kind"] in ("full", "test", "script", "plot", "share") for x in same) and kind in ("full", "test", "script", "plot", "share"):
            raise Invalid("This story already has a run waiting or in progress.")
        if len(same) >= 40:
            raise Invalid("Wait for some of this story's tasks to finish first.")
        if kind == "voices" and (not scenes or len(scenes) != 1):
            raise Invalid("Choose one line to compare voices with.")
        if data.get("model") is not None and data["model"] not in SCENE_PICTURES:
            raise Invalid("Choose a listed picture model.")
        if kind == "share":
            # The earlier pictures and descriptions can be brought back.
            story["before"] = json.loads(json.dumps({k: story[k] for k in KEPT}))
        spot = data.get("spot")
        if spot is not None and (kind != "change" or not isinstance(spot, list) or len(spot) != 2 or not all(type(v) in (int, float) and 0 <= v <= 1 for v in spot)):
            raise Invalid("Tap a place in the picture.")
        task = dict(id=secrets.token_hex(6), story=sid, kind=kind, scenes=scenes, note=note, count=count, created=time.time())
        # Pictures and recordings asked for by hand are made even when the current one is fine.
        # Remember how many there were, so a restarted task does not make them twice.
        if kind == "picture" and scenes:
            task["want"] = {x: drawn(find(story["scenes"], x))+count for x in scenes}
        if kind == "change":
            item = find(story["scenes"], scenes[0])
            task["want"], task["from"] = {scenes[0]: drawn(item)+count}, item["pick"]
        if kind == "cast" and not drama:
            task["want"] = {"sheet": len(story["sheets"])+count}
        if spot:
            task["spot"] = spot
        if data.get("model") and kind in ("picture", "change"):
            task["model"] = data["model"]
        if kind == "voices":
            story["samples"] = {}
        if kind == "object":
            task["object"] = one["id"]
            if one["kind"] == "person":
                task["want"] = {one["id"]: len(one["portraits"])+count}
            elif one["picture"]:
                one["picture"]["digest"] = ""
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
    scenes, pictures = story["scenes"], leads(story)
    return dict(scenes=len(scenes), pictures=len(pictures), described=sum(bool(s["shot"]) for s in pictures),
                voice=sum(voice_state(story, s) == "ready" for s in scenes), picture=sum(picture_state(story, s) == "ready" for s in pictures),
                draw=sum(needs_picture(story, s) for s in pictures), kept=sum(picture_state(story, s) == "changed" and s["ok"]["picture"] for s in pictures),
                ok={k: sum(s["ok"][k] for s in (pictures if k == "picture" else scenes)) for k in ("line", "voice", "picture")}, seconds=round(sum(seconds(story, s) for s in scenes), 1),
                faces={k: sum(face_state(story, s) == k for s in scenes) for k in ("good", "check", "hidden", "unchecked")})


def chapters(story):
    """Chapter times for the YouTube description, measured where the narration exists."""
    at, result = 0, []
    for item in story["scenes"]:
        if item["chapter"] and (not result or result[-1][1] != item["chapter"]):
            result.append((f"{int(at)//60}:{int(at)%60:02}", item["chapter"]))
        at += seconds(story, item)
    return result


def cover(story):
    return next((chosen(s)["file"] for s in leads(story) if s["takes"]), None)


def listing(state):
    result = []
    for path in root(state).glob("story-*/story.json"):
        try:
            story = upgraded(read(path))
            result.append(dict({k: story[k] for k in ("id", "title", "created", "changed", "problem")}, counts=counts(story), cover=cover(story),
                               videos=sorted(story["videos"]), minutes=story["settings"]["minutes"]))
        except (OSError, ValueError, KeyError):
            continue   # One damaged story should not hide the others.
    return sorted(result, key=lambda s: -s["changed"])


def detail(state, sid):
    story = load(state, sid)
    known = speeds(state)
    drama = story["settings"]["kind"] == "drama"
    for item in story["scenes"]:
        item.update(voiceState=voice_state(story, item), pictureState=picture_state(story, item), faceState=face_state(story, item), seconds=round(seconds(story, item), 1))
    for member in story["cast"]:
        member["state"] = object_state(member) if member["kind"] != "person" else portrait_state(member) if drama else ""
    story["counts"] = counts(story)
    story["before"] = bool(story["before"])
    story["draft"] = bool(story["draft"])
    story["chapters"] = chapters(story)
    if "full" in story["videos"]:
        story["videos"]["full"]["changed"] = story["videos"]["full"]["digest"] != video_digest(story, story["scenes"])
    people_states = [c["state"] for c in story["cast"] if c["kind"] == "person"]
    story["sheetState"] = (next((x for x in ("missing", "changed") if x in people_states), "ready" if people_states else "none") if drama else
                           "none" if not any(c["kind"] == "person" for c in story["cast"]) else "missing" if not story["sheets"]
                           else "ready" if story["sheets"][story["sheet"]]["digest"] == sheet_digest(story) else "changed")
    story["tasks"] = [dict({k: x[k] for k in ("id", "kind", "scenes", "note", "created")}, name=TASKS[x["kind"]]) for x in tasks(state) if x["story"] == sid]
    story["speed"] = dict(picture=typical(known, "picture:"+story["settings"]["picture"]), voice=typical(known, "voice:"+story["settings"]["voice"]))
    return story


def options():
    return dict(pictures={k: dict(name=a, about=b) for k, (a, b) in PICTURES.items()}, voices={k: v[0] for k, v in VOICES.items()}, writers=WRITERS,
                scenePictures=list(SCENE_PICTURES), kinds=KINDS, telling=TELLING, matches={k: v[0] for k, v in MATCHES.items()}, limits={k: v[1] for k, v in MATCHES.items()}, turned=TURNED, presets=PRESETS,
                defaults=DEFAULTS, ranges=RANGES, tasks=TASKS)


def asset(state, sid, name):
    if not isinstance(name, str) or not FILE.fullmatch(name):
        raise Invalid("File not found.")
    path = folder(state, sid)/name
    if path.is_symlink() or not path.is_file():
        raise Invalid("File not found.")
    return path
