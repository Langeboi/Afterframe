"""Turn one Twitch clip into one Short.

A clip is already the highlight, so nothing is ranked. The whole clip is kept, the tightest
framing change lands on its loudest moment, and the streamer is credited on screen and in the
description. Framing, captions, speech checks, bleeps and export are the TV and movie ones.
"""
from bisect import bisect_right
import re
import subprocess

import audio_cues
from common import clean
from resources import FF
import short_metadata
import story_arc
import telemetry as t

SHORTEST = 5
MAIN_STREAM = {"", "just chatting", "irl", "talk shows & podcasts", "music", "asmr", "special events"}

TASK = """Write the text for one short vertical video made from a Twitch clip. dialogue is what is said in it.
It is live speech, so it can contain mistakes. clip_title was written by a viewer and is often an inside joke.
Write title: a specific hook that makes someone who does not know the streamer want to watch, at most 60
characters. Name the streamer or the game when it helps. Do not give away how it ends.
Write headline: the text shown on screen during the video, 2 to 6 words and at most 36 characters, different from the title.
Write description: one or two plain sentences about what happens, at most 200 characters.
Use only what the input supports. Never invent events, names, quotes or numbers.
No hashtags, links, emoji or calls to action."""
FIELDS = story_arc.schema(title=dict(type="string", maxLength=60), headline=dict(type="string", maxLength=36),
                          description=dict(type="string", maxLength=240))


def is_game(source):
    return source.get("game", "").casefold() not in MAIN_STREAM


def loudest(path, duration):
    """The second with the biggest reaction, away from both ends. None without usable sound."""
    levels = audio_cues.measure(path, 0, timeout=60)
    window = 8
    first, last = int(duration*.2*audio_cues.RATE), int((duration-1.5)*audio_cues.RATE)
    totals = [(sum(levels[i:i+window]), i) for i in range(first, min(last, len(levels)-window))]
    if not totals:
        return None
    best, at = max(totals)
    return at/audio_cues.RATE if best/window > -50 else None


def wording(source, words, writer):
    """Title, headline and description, from the local model when it is available."""
    platform = source.get("platform", "Twitch")
    fallback = source.get("title") or source["streamer"]+" on "+platform
    result = dict(title=fallback[:64], description=f"{source['streamer']} on {platform}"
                  + (f", playing {source['game']}." if is_game(source) else "."))
    if not writer:
        return result
    dialogue = clean(" ".join(w[2] for w in words), 1500)
    facts = " ".join([dialogue, source.get("title", ""), source["streamer"], source.get("login", ""), source.get("game", "")])
    try:
        draft = writer(TASK.replace("Twitch", platform), dict(streamer=source["streamer"], game=source.get("game", ""), clip_title=source.get("title", ""),
                                  dialogue=dialogue), FIELDS)
        title, headline, body = (clean(draft[k], 300) for k in ("title", "headline", "description"))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        t.event("Clip text writer unavailable, using the source title", level="warn", error=type(exc).__name__)
        return result
    if 8 <= len(title) <= 64 and short_metadata.supported(title, facts):
        result["title"] = title
    if 2 <= len(headline.split()) <= 6 and len(headline) <= 36 and short_metadata.supported(headline, facts):
        result["hook"] = headline
    if 20 <= len(body) <= 240 and short_metadata.supported(body, facts):
        result["description"] = body
    return result


def plan(path, info, words, writer=None):
    """The edit plan for the whole clip, in the format controller.validate expects."""
    source = info["twitch"]
    duration = info["duration"]
    words = [w for w in words if 0 <= w[0] < w[1] <= duration]
    try:
        peak = loudest(path, duration)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        t.event("Skipping the reaction check", level="warn", **t.describe(exc))
        peak = None
    turn = round(peak if peak is not None else duration*.6, 3)
    payoff = words[-1][0] if words and words[-1][0] > turn else duration-1
    edit = dict(turn=turn, payoff=round(payoff, 3), tail=round(max(0, duration-words[-1][1]) if words else 0, 3),
                turn_word=max(0, bisect_right([w[0] for w in words], turn)-1), tone="urgent", editor="clip")
    game = source.get("game", "")
    platform = source.get("platform", "Twitch")
    credit = ("twitch.tv/"+(source.get("login") or source["streamer"]) if platform == "Twitch"
              else platform+" · "+source["streamer"])
    return [dict(start=0, end=duration, words=words, edit=edit, genre="Gaming" if is_game(source) else "Entertainment",
                 tags=[x for x in (source["streamer"], game, platform+" clips") if x],
                 credit=credit,
                 topics=[x for x in (game,) if x], twitch=dict(source, platform=platform),
                 **wording(source, words, writer))]


# Facecam layout

CAM = (1080, 640)        # The streamer, on top.
GAME = (1080, 760)       # The game, below.
TOP = 330                # Leaves room for the headline.
SEAM = TOP+CAM[1]+10     # Captions sit where the two meet, clear of the face and the crosshair.
SAMPLES = 24


def faces(path, duration, ratio):
    """Sampled greyscale frames and the faces YuNet finds in them, in frame fractions."""
    import cv2
    import numpy as np
    from close import MODEL
    width, height = 960, max(64, round(480/ratio)*2)
    raw = subprocess.run(FF+["-i", str(path), "-map", "0:V:0", "-an", "-vf",
                         f"fps={SAMPLES/duration:.5f},scale={width}:{height},format=bgr24", "-frames:v", str(SAMPLES),
                         "-f", "rawvideo", "pipe:1"], check=True, capture_output=True, timeout=120).stdout
    frames = np.frombuffer(raw, np.uint8).reshape((-1, height, width, 3))
    detector = cv2.FaceDetectorYN.create(str(MODEL), "", (width, height), .7)
    found = []
    for frame in frames:
        _, boxes = detector.detect(frame)
        found.append([((x+w/2)/width, (y+h/2)/height, w/width) for x, y, w, h in ([] if boxes is None else boxes[:, :4])])
    return np.stack([cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in frames]) if len(frames) else frames, found


def steady_face(found):
    """The small face that stays in one place off to the side, which is a facecam."""
    from statistics import median
    best = []
    for x, y, w in (box for group in found for box in group):
        near = [min(group, key=lambda b: abs(b[0]-x)+abs(b[1]-y)) for group in found if group]
        near = [b for b in near if abs(b[0]-x) < 1.2*w and abs(b[1]-y) < 2*w]
        if len(near) > len(best):
            best = near
    if len(best) < max(4, .55*len(found)):
        return None
    x, y, w = (median(b[i] for b in best) for i in range(3))
    # A large or central face is the main picture, which Close already frames well.
    return (x, y, w) if .015 <= w <= .15 and (abs(x-.5) > .2 or abs(y-.5) > .28) else None


def border(profile, inner, outer, floor):
    """Position of the strongest unmoving edge between two offsets, or None."""
    a, b = sorted((int(inner), int(outer)))
    part = profile[max(0, a):max(0, b)]
    if not len(part) or part.max() < floor:
        return None
    return max(0, a)+int(part.argmax())


def camera(frames, face, ratio):
    """Crop around the streamer as (x, y, width, height) fractions.

    The edge of a webcam overlay stays still while the game moves, so the median gradient
    over time shows where it ends. The crop stays inside those edges when they are clear."""
    import numpy as np
    _, height, width = frames.shape
    x, y, w = face[0]*width, face[1]*height, face[2]*width
    data = frames.astype(np.int16)
    rows = slice(int(max(0, y-1.2*w)), int(min(height, y+1.2*w)))
    cols = slice(int(max(0, x-1.2*w)), int(min(width, x+1.2*w)))
    across = np.median(np.abs(np.diff(data[:, rows, :], axis=2)), axis=0).mean(axis=0)
    down = np.median(np.abs(np.diff(data[:, :, cols], axis=1)), axis=0).mean(axis=1)
    left, right = border(across, x-5*w, x-.9*w, 14), border(across, x+.9*w, x+5*w, 14)
    top, bottom = border(down, y-3.5*w, y-.8*w, 14), border(down, y+.9*w, y+3.5*w, 14)
    left, top = (0 if v is None else v+2 for v in (left, top))
    right = width if right is None else right-1
    bottom = height if bottom is None else bottom-1
    shape = CAM[0]/CAM[1]
    crop_h = min(2.9*w, bottom-top, (right-left)/shape)
    if crop_h < 1.5*w:
        return None
    crop_w = crop_h*shape
    cx = min(max(x, left+crop_w/2), right-crop_w/2)
    cy = min(max(y+.25*w, top+crop_h/2), bottom-crop_h/2)
    return tuple(round(float(v), 4) for v in ((cx-crop_w/2)/width, (cy-crop_h/2)/height, crop_w/width, crop_h/height))


def facecam(path, duration, ratio):
    """Where the streamer's camera sits in a gameplay clip, or None to use the normal framing."""
    if ratio < 1.5:
        return None
    try:
        import cv2
        try:
            frames, found = faces(path, duration, ratio)
            face = steady_face(found)
            box = camera(frames, face, ratio) if face else None
        except cv2.error as exc:
            raise RuntimeError("Face detector unavailable") from exc
    except (ImportError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        t.event("Facecam check unavailable", level="warn", error=type(exc).__name__)
        return None
    t.event("Facecam found" if box else "No facecam found")
    return box


def stacked(ratio, box, zooms=()):
    """Facecam above gameplay on a blurred background. The game punches in during zooms."""
    x, y, w, h = box
    shape = GAME[0]/GAME[1]
    wide = min(1, shape/ratio)
    active = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in zooms) or "0"
    def game(scale):
        return (f"crop=w='iw*{wide/scale:.5f}':h='ih/{scale}':x='(iw-ow)/2':y='(ih-oh)/2',"
                f"scale={GAME[0]}:{GAME[1]},setsar=1")
    return ("[0:V:0]fps=30,scale=trunc(ih*dar/2)*2:ih,setsar=1,split=4[bg][cam][game][close];"
            "[bg]scale=108:192:force_original_aspect_ratio=increase,crop=108:192,gblur=sigma=8,"
            "eq=brightness=-0.12:contrast=0.56:saturation=0.72,scale=1080:1920,setsar=1[matte];"
            f"[cam]crop=w='iw*{w}':h='ih*{h}':x='iw*{x}':y='ih*{y}',scale={CAM[0]}:{CAM[1]}:flags=lanczos,setsar=1[top];"
            f"[game]{game(1)}[wide];[close]{game(1.25)}[tight];"
            f"[matte][top]overlay=0:{TOP}:shortest=1[one];[one][wide]overlay=0:{TOP+CAM[1]}:shortest=1[two];"
            f"[two][tight]overlay=0:{TOP+CAM[1]}:shortest=1:enable='{active}',ass=cue.ass,")


def zooms(clip):
    """Punch in on the loudest moment and hold briefly."""
    length = clip["end"]-clip["start"]
    at = (clip.get("edit") or {}).get("turn", length*.6)
    return [(max(0, at-.15), min(length, at+2.4))]


def credit(clip):
    source = clip["twitch"]
    platform = source.get("platform", "Twitch")
    lines = [f"Clip from {source['streamer']} on {platform}" + (f" · {source['game']}" if source.get("game") else ""), source["url"]]
    if platform == "Twitch" and source.get("login"):
        lines.append("https://www.twitch.tv/"+source["login"])
    if source.get("clipper"):
        lines.append("Clipped by "+source["clipper"])
    return "\n".join(lines)


def publication(clip):
    """YouTube title, description and tags, with the streamer credited first."""
    source = clip["twitch"]
    title = clip["title"]
    if source["streamer"].casefold() not in title.casefold() and len(title)+3+len(source["streamer"]) <= 100:
        title += " | "+source["streamer"]
    tags = []
    for item in (source["streamer"], source.get("game", ""), source.get("platform","Twitch")+"Clips"):
        tag = "".join(w[:1].upper()+w[1:] for w in re.findall(r"[^\W_]+", item))
        if 2 <= len(tag) <= 32 and not tag.isdigit() and tag.casefold() not in {x.casefold() for x in tags}:
            tags.append(tag)
    return dict(title=title, description=clip["description"]+"\n\n"+credit(clip)+"\n\n"+" ".join("#"+x for x in tags)+"\n#Shorts #Afterframe",
                tags=clip["tags"])
