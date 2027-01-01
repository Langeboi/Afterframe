"""Turn finished recordings and pictures into a 1080p video. Each scene is encoded once and reused after small edits."""
import math
from pathlib import Path
import re
import shutil
import subprocess

from PIL import Image, ImageDraw, ImageFont, ImageOps

import ambience
import longform as lf
from render import FF
import resources

FONT = str(Path(__file__).with_name("PatrickHand.ttf"))
SIZE, FPS, RATE = (1920, 1080), 30, 48000
INK, PAPER = (28, 24, 22), (250, 241, 219)


def add_label(im, text):
    draw, size = ImageDraw.Draw(im), 92
    while True:
        font = ImageFont.truetype(FONT, size)
        x0, y0, x1, y1 = draw.textbbox((0, 0), text, font=font)
        if x1-x0 < SIZE[0]-260 or size <= 40:
            break
        size -= 6
    w, h = x1-x0+76, y1-y0+48
    draw.rounded_rectangle((70, 64, 70+w, 64+h), 16, PAPER, INK, 7)
    draw.text((108-x0, 88-y0), text, INK, font=font)


def frame(source, label, target):
    with Image.open(source) as im:
        im = ImageOps.fit(im.convert("RGB"), SIZE, Image.LANCZOS)
    if label:
        add_label(im, label)
    im.save(target)


def run(args):
    subprocess.run(FF+[str(a) for a in args], check=True, stderr=subprocess.PIPE, timeout=1800)


def encode(still, frames, zoom, target, move=None, label=None):
    """One still for an exact number of frames, always with a key frame first so scenes can be joined without encoding again."""
    def attempt(encoder):
        device, codec = resources.encoder_args(encoder, resources.PROFILE.get("gpu_index", 0))
        filters = []
        if move:
            # Slow at both ends, so the camera settles on what it came for. The views of neighbouring lines meet exactly.
            (z0, x0, y0), (z1, x1, y1) = move
            ease = f"(on/{frames})*(on/{frames})*(3-2*on/{frames})"
            z, x, y = (f"({a:.5f}+({b-a:.5f})*{ease})" for a, b in ((z0, z1), (x0, x1), (y0, y1)))
            filters.append(f"scale=5760:-2:flags=bicubic,zoompan=z='{z}':x='iw*{x}-iw/zoom/2':y='ih*{y}-ih/zoom/2':d=1:s=1920x1080:fps={FPS}")
        elif zoom:
            # Zooming on a larger canvas hides the whole-pixel steps of zoompan.
            path = f"1+0.05*on/{frames}" if zoom > 0 else f"1.05-0.05*on/{frames}"
            filters.append(f"scale=5760:-2:flags=bicubic,zoompan=z='{path}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s=1920x1080:fps={FPS}")
        end = "format=nv12,hwupload" if device else "format=yuv420p"
        if label:
            # The camera moves under the label.
            graph = ["-loop", 1, "-framerate", FPS, "-i", label, "-filter_complex", f"[0:v]{','.join(filters)}[p];[p][1:v]overlay=0:0,{end}"]
        else:
            graph = ["-vf", ",".join([*filters, end])]
        run([*device, "-loop", 1, "-framerate", FPS, "-i", still, *graph, "-frames:v", frames, *codec,
             "-g", FPS*4, "-bf", 0, "-an", "-video_track_timescale", 15360, target])
    encoder = resources.PROFILE.get("encoder", "x264")
    try:
        attempt(encoder)
    except subprocess.CalledProcessError:
        if encoder == "x264":
            raise
        attempt("x264")


CLOSE = 1.45     # The pictures are 1664 pixels wide, so a closer view would look soft.
AREAS = {"left": (.34, .5), "middle": (.5, .52), "right": (.66, .5)}


def view(focus, take, size):
    """Where the camera looks: how close, and the centre as shares of the picture."""
    if focus in AREAS:
        return CLOSE, *AREAS[focus]
    spot = lf.SPOT.fullmatch(focus)
    if spot:
        return CLOSE, float(spot[1]), float(spot[2])
    box = next((f["box"] for f in take.get("faces") or () if f["id"] == focus and f["score"] is not None), None)
    if not box:
        return 1, .5, .5     # The whole picture, also when a face was not found.
    x, y, w, h = box
    return min(CLOSE, max(1.15, .4*size[1]/h)), (x+w/2)/size[0], (y+h*.8)/size[1]


def inside(seen):
    zoom, x, y = seen
    edge = .5/zoom
    return zoom, min(1-edge, max(edge, x)), min(1-edge, max(edge, y))


def moves(story, scenes, folder):
    """For every line the view at its start and at its end, or a plain zoom for a picture that belongs to one line."""
    still = story["settings"]["motion"] == "off"
    result = {}
    for group in lf.groups(story):
        take, before = lf.chosen(group[0]), None
        for item in group:
            if item["id"] not in scenes:
                before = None
                continue
            if len(group) == 1 and not item["focus"]:
                result[item["id"]] = None
                continue
            if before is None:
                with Image.open(folder/take["file"]) as im:
                    size = im.size
            there = inside(view(item["focus"], take, size))
            if still:
                result[item["id"]] = there, there
            else:
                start = before or (1, .5, .5)
                if before and abs(there[0]-before[0]) < .12 and max(abs(a-b) for a, b in zip(there[1:], before[1:])) < .08 or there == start:
                    there = inside((min(1.55, start[0]*1.05), *there[1:]))     # Already there, so it only comes a little closer.
                result[item["id"]] = start, there
            before = result[item["id"]][1]
    return result


def recording(path, speed, frames):
    """One recording at the chosen speed, padded with silence to exactly its number of frames."""
    filters = ["-af", f"atempo={speed}"] if speed != 1 else []
    out = subprocess.run(FF+["-i", str(path), *filters, "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"], check=True, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, timeout=120).stdout
    size = frames*RATE//FPS*2
    return out[:size]+bytes(max(0, size-len(out)))


def clock(seconds):
    ms = round(seconds*1000)
    return f"{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}"


def subtitles(rows):
    """Split each line into readable captions and share its time by length."""
    result = []
    for start, end, line in rows:
        parts = [""]
        for word in line.split():
            if parts[-1] and len(parts[-1])+len(word) > 78:
                parts.append("")
            parts[-1] = (parts[-1]+" "+word).strip()
        total, at = sum(map(len, parts)), start
        for part in parts:
            stop = at+(end-start)*len(part)/total
            result.append(f"{len(result)+1}\n{clock(at)} --> {clock(stop)}\n{part}\n")
            at = stop
    return "\n".join(result)


def file_name(title):
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s,'()-]", "", title)).strip()[:80] or "Story"


def build(state, out, sid, kind, chosen, note, check):
    """Join the chosen scenes, or all of them. kind is test or full."""
    folder = lf.folder(state, sid)
    story = lf.load(state, sid)
    scenes = [s for s in story["scenes"] if not chosen or s["id"] in chosen]
    for n, item in enumerate(story["scenes"], 1):
        if item in scenes and (not item["audio"] or not lf.lead(story, item)["takes"]):
            raise ValueError(f"Scene {n} has no {'recording' if not item['audio'] else 'picture'} yet.")
    settings = story["settings"]
    own = {s["id"]: g[0] for g in lf.groups(story) for s in g}
    camera = moves(story, {s["id"] for s in scenes}, folder)
    cuts = folder/"cuts"
    cuts.mkdir(exist_ok=True)
    work = folder/"video.tmp"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir()
    try:
        at, rows, listed, used = 0, [], [], set()
        with open(work/"voice.raw", "wb") as sound:
            for n, item in enumerate(scenes, 1):
                check()
                note("Joining scenes", n-1, len(scenes))
                spoken = item["audio"]["seconds"]/settings["speed"]
                frames = max(FPS//2, math.ceil((spoken+lf.pause_after(story, item))*FPS))
                take, move = lf.chosen(own[item["id"]]), camera[item["id"]]
                zoom = 0 if settings["motion"] == "off" else 1 if n % 2 else -1
                cut = cuts/f"{lf.digest(take['file'], item['label'], frames, zoom if not move else move, resources.PROFILE.get('encoder', 'x264'))}.mp4"
                if not cut.exists():
                    frame(folder/take["file"], item["label"] if not move else "", work/"still.png")
                    label = None
                    if move and item["label"]:
                        label = work/"label.png"
                        clear = Image.new("RGBA", SIZE)
                        add_label(clear, item["label"])
                        clear.save(label)
                    encode(work/"still.png", frames, zoom, work/"cut.mp4", move, label)
                    (work/"cut.mp4").replace(cut)
                used.add(cut.name)
                listed.append(f"file '{cut}'\n")
                sound.write(recording(folder/item["audio"]["file"], settings["speed"], frames))
                rows.append((at/FPS, at/FPS+spoken, item["line"]))
                at += frames
        note("Mixing the sound", len(scenes), len(scenes))
        length = at/FPS
        (work/"list.txt").write_text("".join(listed))
        inputs = ["-f", "concat", "-safe", 0, "-i", work/"list.txt", "-f", "s16le", "-ar", RATE, "-ac", 1, "-i", work/"voice.raw"]
        mix = "[1:a]loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000[a]"
        if settings["music"] != "off":
            # The generated music repeats every few minutes in a long video. Fades keep the seams quiet.
            ambience.compose(work/"music.wav", dict(title=story["title"], start=0), min(length+1, 600), settings["music"])
            inputs += ["-stream_loop", -1, "-i", work/"music.wav"]
            mix = ("[1:a]loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000,asplit[v][key];[2:a]aresample=48000[m];"
                   "[m][key]sidechaincompress=threshold=0.03:ratio=4:attack=30:release=600[bed];[v][bed]amix=inputs=2:duration=first:normalize=0[a]")
        check()
        run([*inputs, "-filter_complex", mix, "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ac", 2, "-t", f"{length:.3f}",
             "-movflags", "+faststart", work/"video.mp4"])
        verify(work/"video.mp4", length)
        (work/"video.srt").write_text(subtitles(rows))
        name = "full" if kind == "full" else "test"
        # The subtitles go first, so a finished video never has older ones beside it.
        (work/"video.srt").replace(folder/f"{name}.srt")
        (work/"video.mp4").replace(folder/f"{name}.mp4")
        record = dict(made=round(folder.joinpath(name+".mp4").stat().st_mtime), seconds=round(length, 1), scenes=len(scenes),
                      size=(folder/f"{name}.mp4").stat().st_size, digest=lf.video_digest(story, scenes))
        if name == "full":
            shelf = out/"Long videos"
            shelf.mkdir(exist_ok=True)
            base = f"{file_name(story['title'])} {sid[-8:]}"
            for suffix in (".mp4", ".srt"):
                shutil.copyfile(folder/(name+suffix), shelf/(base+suffix+".part"))
                (shelf/(base+suffix+".part")).replace(shelf/(base+suffix))
            record["saved"] = base+".mp4"
            for old in cuts.glob("*.mp4"):
                if old.name not in used:
                    old.unlink()
        with lf.editing(state, sid) as story:
            story["videos"][name] = record
    finally:
        shutil.rmtree(work, ignore_errors=True)


def verify(path, length):
    from render import probe
    streams = {s["codec_type"]: s for s in probe(path)["streams"]}
    video, audio = streams.get("video", {}), streams.get("audio", {})
    if (video.get("codec_name"), video.get("width"), video.get("height"), audio.get("codec_name")) != ("h264", *SIZE, "aac"):
        raise ValueError("The finished video has the wrong format.")
    for stream in (video, audio):
        if abs(float(stream.get("duration", 0))-length) > .2:
            raise ValueError("The picture and sound of the finished video have different lengths.")
