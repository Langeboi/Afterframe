"""Local settings and independent, editable metadata for each rendered short."""
import os
import re
import short_metadata
from common import read, write

CATEGORIES = {"28":"Science & Technology", "24":"Entertainment", "1":"Film & Animation", "23":"Comedy",
              "22":"People & Blogs", "27":"Education", "10":"Music", "20":"Gaming"}
DEFAULTS = {"privacy":"private", "audience":"", "category":"auto", "tags":"",
            "language":"", "license":"youtube", "notify":False, "footer":"#Shorts #Afterframe"}
OPTIONS = {"privacy":("private","unlisted","public"), "category":CATEGORIES,
           "audience":("","kids","general"), "license":("youtube","creativeCommon")}
# qwen3:14b and qwen3:30b-a3b exceed 6 GB of GPU memory and run partly from system RAM (common.LARGE_MODELS).
MODELS = ("auto","qwen2.5:1.5b","qwen2.5:3b","qwen2.5:7b","qwen3:1.7b","qwen3:4b","qwen3:8b","qwen3:14b","qwen3:30b-a3b")
SPEECH = ("auto","tiny","base","small","medium","turbo","large-v3")


class Invalid(ValueError):
    pass


def options():
    return dict(episodeOrder="chronological", ranking=os.getenv("RANKING","auto"), score=int(os.getenv("MIN_SCORE","65")),
                speech=os.getenv("WHISPER_MODEL") or "auto", model=os.getenv("LLM_MODEL") or "auto",
                pull=os.getenv("AUTO_PULL","1")=="1", limit=10, minimum=30, maximum=59, contextMax=90, storyMax=150, storyClips=1, storyShorts=False, audio=True, vision="auto",
                brand="AF   /   AFTERFRAME", profanity=True, captions=True, captionLead=160, style="close", fade="1.25", soundtrack="auto", mirror="always", framing="medium", deleteUploaded=False)


def validate_pipeline(data):
    if not isinstance(data,dict) or data.keys()!=options().keys():
        raise Invalid("Incomplete processing settings.")
    for key, values in (("fade",("off","1","1.25","1.5")),
                        ("soundtrack",("auto","ambient","tension","off")),("mirror",("always","alternate","off")),("framing",("medium","large")),
                        ("episodeOrder",("chronological","newest")),("vision",("auto","off","moondream:latest")),("style",("close","focus","poster")),("ranking",("auto","ollama","lightweight")),("speech",SPEECH),("model",MODELS)):
        if data[key] not in values:
            raise Invalid("Select a supported model and ranking method.")
    for key,low,high in (("captionLead",0,200),("score",0,100),("minimum",30,58),("maximum",31,59),("contextMax",59,120),("storyMax",60,175),("storyClips",0,9),("limit",1,10)):
        if type(data[key]) is not int or not low<=data[key]<=high:
            raise Invalid(f"Set {key} between {low} and {high}.")
    if data["minimum"]>=data["maximum"]:
        raise Invalid("The maximum duration must exceed the minimum.")
    if any(type(data[k]) is not bool for k in ("pull","captions","storyShorts","audio","profanity","deleteUploaded")):
        raise Invalid("Invalid switch value.")
    if not isinstance(data["brand"],str) or not re.fullmatch(r"[^{}\\<>\x00-\x1f]{1,24}",data["brand"]) or not data["brand"].strip():
        raise Invalid("Enter a label of 1–24 characters without markup.")
    return data


def stored(file, defaults):
    if file.is_symlink():
        raise Invalid("Unexpected settings link.")
    if file.exists():
        return read(file)
    return defaults.copy() if isinstance(defaults,dict) else defaults


def pipeline(state):
    saved=stored(state/"processing.json", {})
    # Retire the scene filter. Migrate its former 90 ms default once, keeping custom leads.
    if "blood" in saved or "profanity" not in saved:
        saved.pop("blood",None)
        if saved.get("captionLead")==90:
            saved.pop("captionLead")
    # Story Shorts were switched off by default after real episodes came out as loose
    # montages. Drop the old switch so every install returns to separate Shorts.
    saved.pop("stories",None)
    return {**options(), **saved}


def defaults(state):
    return stored(state/"youtube.json", DEFAULTS)


def validate(data, clip=False):
    fields=set(DEFAULTS)
    if clip:
        fields.remove("footer")
        fields.update(("title","description"))
    if not isinstance(data,dict) or data.keys()!=fields:
        raise Invalid("Incomplete YouTube settings.")
    if type(data["notify"]) is not bool:
        raise Invalid("Invalid notification setting.")
    for key in fields-{"notify"}:
        value=data[key]
        if not isinstance(value,str) or re.search(r"[<>\x00-\x08\x0b-\x1f]",value):
            raise Invalid(f"Remove markup or control characters from {key}.")
        data[key]=value.strip()
        if not clip and key=="category" and data[key]=="auto":
            continue
        if key in OPTIONS and data[key] not in OPTIONS[key]:
            raise Invalid(f"Select a valid {key}.")
    if data["language"] and not re.fullmatch("[a-z]{2,3}(-[A-Z]{2})?",data["language"]):
        raise Invalid("Use a language code like en, en-US or da.")
    tags=list(dict.fromkeys(x.strip() for x in data["tags"].split(",") if x.strip()))
    if sum(len(tag)+2*(" " in tag) for tag in tags)+max(0,len(tags)-1)>500 or "\n" in data["tags"]:
        raise Invalid("Shorten tags to fit YouTube’s 500 character limit.")
    data["tags"]=", ".join(tags)
    if clip:
        if not 1<=len(data["title"])<=100 or "\n" in data["title"]:
            raise Invalid("Enter a single-line title of 1–100 characters.")
        if len(data["description"].encode())>5000:
            raise Invalid("The description exceeds 5,000 UTF-8 bytes.")
    elif len(data["footer"].encode())>1500:
        raise Invalid("The description footer exceeds 1,500 UTF-8 bytes.")
    return data


def draft_path(state,key,n):
    folder=state/"drafts"
    if folder.is_symlink():
        raise Invalid("Unexpected drafts link.")
    return folder/f"{key}-{n}.json"


def draft(state,key,n,clip):
    base=defaults(state)
    footer=base.pop("footer")
    genre=clip.get("genre","Entertainment")
    if base["category"]=="auto":
        base["category"]="28" if clip.get("kind")=="news" else "1" if clip.get("kind")=="movie" else {"Comedy":"23","Animation":"1","Gaming":"20"}.get(genre,"24")
    tags=[x.strip() for x in base["tags"].split(",") if x.strip()]
    series=re.split(r"(?i)\bS\d+E\d+\b",clip.get("series",""))[0].strip()
    for tag in [series,genre,*clip.get("tags",[])]:
        if not isinstance(tag,str) or not tag or tag.casefold() in {t.casefold() for t in tags}:
            continue
        if re.search(r"[,<>\x00-\x1f]",tag):
            continue
        if sum(len(t)+2*(" " in t) for t in tags+[tag])+len(tags)<=500:
            tags.append(tag)
    base["tags"]=", ".join(tags)
    base.update(title=clip["title"],description=short_metadata.description(clip["description"],footer))
    return stored(draft_path(state,key,n),base)


def save_draft(state,key,n,data):
    path=draft_path(state,key,n)
    path.parent.mkdir(exist_ok=True)
    write(path,validate(data,clip=True))
