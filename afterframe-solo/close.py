"""Plan Afterframe Close on the output frame clock, using only local video."""
from dataclasses import dataclass
from math import ceil
from pathlib import Path
from statistics import median
import subprocess
from threading import Timer
import time

import telemetry

FPS = 30
STEP = 6  # Test for cuts every frame, run YuNet five times per second.
MODEL = Path(__file__).with_name("yunet.onnx")
# Analysis width. Wide shots and groups have small faces, so detect at 768 pixels
# (was 576) and keep faces from 12 pixels up (was 14), about 1.6% of the frame width.
ANALYSIS_WIDTH = 768
MIN_FACE = 12


@dataclass(frozen=True)
class Face:
    x: float
    width: float
    sharpness: float
    mouth_motion: float = 0
    profile: bool = False


PROFILE_MODEL = "haarcascade_profileface.xml"


def side_faces(profiles, gray):
    """Faces seen from the side, which YuNet often misses: people facing each other
    across a table or a car. OpenCV's profile cascade finds faces turned one way, so
    it also runs on the mirrored picture. These carry no landmarks or mouth motion."""
    height, width = gray.shape
    found = []
    for mirrored in (False, True):
        image = gray[:, ::-1] if mirrored else gray
        boxes = profiles.detectMultiScale(image, 1.15, 6, minSize=(2*MIN_FACE, 2*MIN_FACE))
        for x, y, w, h in ([] if boxes is None else boxes):
            if mirrored:
                x = width-x-w
            box = (x, y, w, h)
            # One person found both ways counts once.
            if not any(abs(x-o[0]) < .5*w and abs(y-o[1]) < .5*h for o in found):
                found.append(box)
    import cv2
    faces = []
    for x, y, w, h in found:
        area = gray[y:y+h, x:x+w]
        faces.append(Face((x+w/2)/width, w/width, float(cv2.Laplacian(area, cv2.CV_32F).var()),
                          profile=True))
    return faces


def detect(detector, frame, gray, previous, speaking, profiles=None):
    """Compare small, face-relative patches to discount movement of the whole head.
    When YuNet finds nobody, look for side-on faces (see side_faces)."""
    import cv2
    height, width = gray.shape
    rows = detector.detect(frame)[1]
    faces, patches = [], []
    for row in ([] if rows is None else rows):
        x, y, w, h = map(int, row[:4])
        area = gray[max(y, 0):min(y+h, height), max(x, 0):min(x+w, width)]
        if min(w, h) < MIN_FACE or area.size < w*h*.5:
            continue
        sharp = float(cv2.Laplacian(area, cv2.CV_32F).var())
        cx, size = (x+w/2)/width, w/width
        motion = 0
        if w >= .073*width:
            # Mouth centre and nose tip from YuNet. No identity data is retained.
            mouth = (row[10:12]+row[12:14])/2
            def patch(point):
                crop = cv2.getRectSubPix(gray, (w//2, h//5), tuple(map(float, point)))
                return cv2.resize(crop, (20, 10), interpolation=cv2.INTER_AREA)
            lips, nose = patch(mouth), patch(row[8:10])
            patches.append((cx, size, lips, nose))
            if speaking and previous:
                px, pw, old_lips, old_nose = min(previous, key=lambda p: abs(p[0]-cx))
                if abs(px-cx) < .45*size and .75 < pw/size < 1.33:
                    motion = max(0., float(cv2.absdiff(lips, old_lips).mean()
                                           - cv2.absdiff(nose, old_nose).mean()))
        faces.append(Face(cx, size, sharp, motion, abs(row[6]-row[4]) < .32*w))
    if not faces and profiles is not None:
        faces = side_faces(profiles, gray)
    if faces:
        # Ignore tiny extras and severely defocused foreground/background faces.
        largest = max(f.width for f in faces)
        faces = [f for f in faces if f.width >= largest*.4]
        best = max(f.sharpness for f in faces)
        faces = [f for f in faces if f.sharpness >= min(55, best*.24)]
    return sorted(faces, key=lambda f: f.x), patches


FILL = 1920  # A full-height crop that fills the whole 9:16 frame.
# Crop heights per picture size: (tightest, usual, widest). Each crop is 1080 wide.
# Medium sits between the old letterboxed views and full screen.
SIZES = {"medium": (1140, 960, 760), "large": (FILL, 1200, 720)}


def levels(clip):
    return SIZES.get((clip or {}).get("framing", "medium"), SIZES["medium"])


def fit(faces, ratio, sizes=SIZES["large"]):
    """Use the tightest crop that holds every face with room around it, else the next size."""
    target = median(f.x for f in faces)
    for height in sizes:
        width = 1080/height/ratio
        if width >= 1:
            break
        # Tighter crops keep extra room around faces so heads never touch the edge.
        pad = .7 if height == FILL else .6 if height == sizes[0] else .5
        left = min(f.x - f.width*pad for f in faces)
        right = max(f.x + f.width*pad for f in faces)
        if right-left <= width:
            half = width/2
            x = max(right-half, min(left+half, target))
            return height, max(half, min(1-half, x))
    return None


EDGE = .5  # Half a face's width each side of its centre: the whole face stays inside.


def cover(faces, ratio, sizes=SIZES["large"]):
    """When a group is wider than the widest crop, place that crop over the most faces.

    Detections are pooled across a shot's samples, so people seen more often count more.
    Ties keep the larger faces, then whoever is talking, then the position closest to
    the group's centre."""
    height = sizes[2]
    width = 1080/height/ratio
    if width >= 1:
        return height, .5
    half = width/2
    target = median(f.x for f in faces)
    lefts = [f.x - f.width*EDGE for f in faces]
    rights = [f.x + f.width*EDGE for f in faces]
    options = {max(half, min(1-half, x)) for x in
               [l+half for l in lefts] + [r-half for r in rights] + [target]}
    def score(x):
        inside = [f for f, l, r in zip(faces, lefts, rights) if l >= x-half-1e-9 and r <= x+half+1e-9]
        return (len(inside), round(sum(f.width for f in inside), 4),
                sum(min(f.mouth_motion, 20) for f in inside), -abs(x-target))
    best = max(sorted(options), key=score)
    # Centre the window on the faces it holds so the margin is shared on both sides.
    held = [f for f, l, r in zip(faces, lefts, rights) if l >= best-half-1e-9 and r <= best+half+1e-9]
    if held:
        best = (min(f.x for f in held)+max(f.x for f in held))/2
    return height, round(max(half, min(1-half, best)), 4)


def lean(faces, ratio, sizes=SIZES["large"]):
    """The widest crop nearest the middle of the picture that still holds every face."""
    height = sizes[2]
    width = 1080/height/ratio
    if width >= 1:
        return height, .5
    half = width/2
    left = min(f.x - f.width*EDGE for f in faces)
    right = max(f.x + f.width*EDGE for f in faces)
    if right-left > width:
        return cover(faces, ratio, sizes)
    x = max(right-half, min(left+half, .5))
    return height, round(max(half, min(1-half, x)), 4)


def framing(groups, ratio, sizes=SIZES["large"]):
    visible = [g for g in groups if g]
    if not visible:
        # Keep inserts legible without forcing a portrait crop on an unknown subject.
        return (sizes[2], .5) if ratio > 1.5 else None
    # Faces in wide shots are small and the detector misses some samples, so a
    # third of the samples is enough evidence.
    if len(visible) < max(2, ceil(len(groups)*.3)):
        return None
    faces = [f for group in visible for f in group]
    # A small off-centre profile often looks at something across the frame, so show
    # the widest crop, as far toward the middle as still keeps the face whole.
    if all(len(g)==1 for g in visible) and sum(
            f.profile and f.width < .2 and abs(f.x-.5) > .16 for f in faces) > len(faces)*.65:
        return lean(faces, ratio, sizes)
    together = fit(faces, ratio, sizes)
    if together and together[0] >= sizes[1]:
        return together
    # Only prefer a speaker over a wide pair with repeated, clearly asymmetric
    # mouth movement during timed speech. Ambiguous reactions keep both actors.
    pairs = [g for g in visible if len(g)==2]
    if len(pairs) >= max(5, len(visible)*.8) and all(len(g)<=2 for g in visible):
        sides = list(zip(*pairs))
        scores = [sum(min(f.mouth_motion, 20) for f in side) for side in sides]
        winner = int(scores[1] > scores[0])
        if (scores[winner] > 3*scores[1-winner]
                and sum(f.mouth_motion > 6 for f in sides[winner]) >= 4
                and all(f.width >= .075 for pair in pairs for f in pair)):
            return fit(sides[winner], ratio, sizes)
    # A group wider than every crop: keep as many people as possible in the widest one,
    # instead of leaving the shot to a centred crop that can miss everyone.
    return together or cover(faces, ratio, sizes)


HOLD = 6     # Samples (1.2 s) a speaker must hold before the frame follows them.
PAN = .6     # Seconds for an eased reframe within the same shot.
SWING = .2   # Larger moves between speakers cut instead of panning.


@dataclass(frozen=True)
class Track:
    """A crop centre that follows the subject: ((seconds, x), ...) on the source clock,
    eased between keys so faces stay centred as people move."""
    keys: tuple

    def at(self, t):
        keys = self.keys
        if t <= keys[0][0]:
            return keys[0][1]
        for (t0, x0), (t1, x1) in zip(keys, keys[1:]):
            if t <= t1:
                u = (t-t0)/max(t1-t0, 1e-6)
                return x0+(x1-x0)*u*u*(3-2*u)
        return keys[-1][1]


DEADBAND = .025  # Ignore subject drift smaller than this share of the frame width.
MAX_KEYS = 14    # Bound the FFmpeg expression per span.


def track(samples, start, stop, x, height, ratio):
    """Follow the faces the crop was framed on, keeping their centre in the middle.

    samples are (frame, faces) inside [start, stop) frames. Returns a Track, or x when the
    subject barely moves. A short median ignores single-sample detection jitter."""
    width = 1080/height/ratio
    if width >= 1:
        return x
    half = width/2
    base = settled(x)
    points = []
    for n, faces in samples:
        if not start <= n < stop:
            continue
        inside = [f for f in faces if abs(f.x-base) <= half+f.width*.25]
        if inside:
            points.append((n, (min(f.x for f in inside)+max(f.x for f in inside))/2))
    if len(points) < 2:
        return x
    xs = [p for _, p in points]
    smooth = [median(xs[max(0, i-2):i+3]) for i in range(len(xs))]
    keys = [(start/FPS, smooth[0])]
    for (n, _), value in zip(points, smooth):
        if abs(value-keys[-1][1]) >= DEADBAND:
            keys.append((n/FPS, value))
    if len(keys) == 1 and abs(keys[0][1]-base) < DEADBAND:
        return x
    if len(keys) > MAX_KEYS:
        step = (len(keys)-1)/(MAX_KEYS-1)
        keys = [keys[round(i*step)] for i in range(MAX_KEYS)]
    keys = tuple((round(t, 3), round(max(half, min(1-half, v)), 4)) for t, v in keys)
    return Track(keys) if len(keys) > 1 else keys[0][1]


def settled(x):
    """A span's x is a centre, (from, to, seconds) for an eased move, or a Track."""
    if isinstance(x, Track):
        return x.keys[-1][1]
    return x[1] if isinstance(x, (tuple, list)) else x


def talker(group):
    """Return the side whose mouth clearly moves more, or None for a reaction."""
    if len(group) != 2:
        return None
    a, b = (min(f.mouth_motion, 20) for f in group)
    return 0 if a > 6 and a > 2*b else 1 if b > 6 and b > 2*a else None


def turns(samples, ratio, sizes=SIZES["large"]):
    """Split a two-person shot into speaker turns, as an editor cuts between singles.

    Returns [(first_sample, last_sample, choice)] or None when the shot is not a clear
    two-hander or nobody holds the floor long enough."""
    groups = [g for _,g in samples]
    pairs = [g for g in groups if len(g)==2]
    if (len(pairs) < max(HOLD, len(groups)*.8) or any(len(g)>2 for g in groups)
            or not all(f.width >= .075 for g in pairs for f in g)):
        return None
    together = fit([f for g in pairs for f in g], ratio, sizes)
    if together and together[0] == sizes[0]:
        return None  # Both already share the full screen.
    labels = [talker(g) for g in groups]
    # Majority over a one-second window ignores single-sample flicker.
    votes = []
    for i in range(len(labels)):
        near = [x for x in labels[max(0,i-2):i+3] if x is not None]
        side = max((0,1), key=near.count) if near else None
        votes.append(side if side is not None and near.count(side) >= 3 else None)
    runs = []
    for i, side in enumerate(votes):
        if runs and runs[-1][2] == side:
            runs[-1][1] = i
        else:
            runs.append([i, i, side])
    # Short runs join the run before them so the frame never chases a quick reply.
    merged = []
    for run in runs:
        if merged and (run[1]-run[0]+1 < HOLD or merged[-1][2] == run[2]):
            merged[-1][1] = run[1]
        else:
            merged.append(run)
    if merged and merged[0][1]-merged[0][0]+1 < HOLD and len(merged) > 1:
        merged[1][0] = merged[0][0]
        merged.pop(0)
    if sum(side is not None for _,_,side in merged) < 1 or len(merged) < 2:
        return None
    result = []
    for first, last, side in merged:
        part = [g for g in groups[first:last+1] if len(g)==2]
        faces = [g[side] for g in part] if side is not None else [f for g in part for f in g]
        choice = fit(faces, ratio, sizes) if faces else None
        if side is not None and (not choice or choice[0] < sizes[1]):
            choice = fit([f for g in part for f in g], ratio, sizes)
        result.append((first, last, choice))
    return result


def follow(samples, stop, ratio, sizes=SIZES["large"]):
    """Spans (start_s, end_s, height, x) for each turn, easing x between singles."""
    runs = turns(samples, ratio, sizes)
    if not runs:
        return None
    spans = []
    for k, (first, last, choice) in enumerate(runs):
        start = samples[first][0]
        end = samples[runs[k+1][0]][0] if k+1 < len(runs) else stop
        if not choice:
            spans.append(None)
            continue
        height, x = choice
        # A small reframe eases across; a change of speaker is a straight cut.
        if (spans and spans[-1] and spans[-1][2] == height
                and .01 < abs(settled(spans[-1][3])-x) <= SWING):
            x = (settled(spans[-1][3]), x, round(min(PAN, (end-start)/FPS*.4), 3))
        spans.append((start/FPS, end/FPS, height, x))
    return [s for s in spans if s]


def sections(samples, end):
    """Follow a sustained focus change once, ignoring isolated detection jumps."""
    for i in range(3, len(samples)-2):
        before, after = samples[i-3:i], samples[i:i+3]
        # During a focus pull both people may be visible on the transition frame.
        if len(after[0][1]) == 2 and all(len(g)==1 for _,g in after[1:]):
            target = after[1][1][0].x
            candidate = min(after[0][1], key=lambda f: abs(f.x-target))
            if abs(candidate.x-target) < .1:
                after = [(after[0][0], [candidate])] + after[1:]
        if all(len(group)==1 for _,group in before+after):
            a, b = [[g[0].x for _,g in part] for part in (before,after)]
            if abs(median(a)-median(b)) > .34 and max(a)-min(a)<.13 and max(b)-min(b)<.13:
                return [(samples[:i], samples[i][0]), (after+samples[i+3:], end)]
    return [(samples, end)]


def centre(x, t):
    """The crop centre at source second t for a fixed x, an eased move or a Track."""
    if isinstance(x, Track):
        return x.at(t)
    return settled(x)


ROOM = .15  # Share of a face's width kept inside the crop when checking a zoom.


def zoom_to(samples, a, b, x, height, ratio, sizes=SIZES["large"]):
    """The size the rhythm may cut to inside this span without cutting a face off.

    The rhythm swaps the two tighter sizes and punches the widest in to the usual size.
    A group framed wide must not be punched in past its outer faces, so the zoom goes
    to the usual target if the faces still fit there, else to another size that holds
    them, else nowhere (the span keeps its own height)."""
    default = {sizes[0]: sizes[1], sizes[1]: sizes[0], sizes[2]: sizes[1]}.get(height, sizes[1])
    half = 1080/height/ratio/2
    needs = []
    for n, faces in samples:
        if not a*FPS <= n < b*FPS:
            continue
        c = centre(x, n/FPS)
        inside = [f for f in faces if abs(f.x-c) <= half+f.width*.25]
        if inside:
            needs.append(max(max(f.x+f.width*ROOM for f in inside)-c,
                             c-min(f.x-f.width*ROOM for f in inside)))
    if not needs:
        return default
    need = sorted(needs)[min(len(needs)-1, int(len(needs)*.9))]
    def fits(h):
        return 1080/h/ratio >= 1 or 1080/h/ratio/2 >= need
    for h in (default, *sorted(set(sizes)-{height, default}, reverse=True)):
        if fits(h):
            return h
    return height


def keep(tight, medium, a, b, x, height, sizes=SIZES["large"], zoom=None):
    """The widest size goes to the medium list; tighter crops to the tight list, with their
    height and, when known, the size a zoom may cut to (see zoom_to)."""
    span = (a, b, x, height) if zoom is None else (a, b, x, height, zoom)
    if height == sizes[2]:
        medium.append(span)
    else:
        tight.append(span)


def analyze(source, clip, ratio):
    import cv2
    import numpy as np
    cv2.setNumThreads(2)
    sizes = levels(clip)
    width, height = ANALYSIS_WIDTH, max(64, round(ANALYSIS_WIDTH/2/ratio)*2)
    detector = cv2.FaceDetectorYN.create(str(MODEL), "", (width, height), .78)
    profiles = cv2.CascadeClassifier(cv2.data.haarcascades+PROFILE_MODEL)
    if profiles.empty():
        profiles = None
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-threads", "2", "-ss", str(clip["start"]),
           "-i", str(source), "-t", str(clip["end"]-clip["start"]), "-map", "0:V:0", "-an",
           "-vf", f"fps={FPS},scale={width}:{height}:flags=fast_bilinear,format=bgr24",
           "-f", "rawvideo", "pipe:1"]
    # Stream frames instead of holding a minute of uncompressed video in RAM.
    shots, samples, previous = [], [], []
    last = None
    n = 0
    size = width*height*3
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        watchdog = Timer(120, proc.kill)
        watchdog.start()
        try:
            while raw := proc.stdout.read(size):
                frame = np.frombuffer(raw, np.uint8).reshape((height, width, 3))
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                small = cv2.resize(gray, (96, 40), interpolation=cv2.INTER_AREA)
                if last is not None:
                    diff = cv2.absdiff(small, last)
                    if diff.mean() > 25 and (diff > 25).mean() > .33:
                        shots.append((samples, n))
                        samples, previous = [], []
                last = small
                if not samples or n-samples[-1][0] >= STEP:
                    t = clip["start"]+n/FPS
                    speaking = any(a <= t <= b for a,b,_ in clip.get("words", ()))
                    faces, previous = detect(detector, frame, gray, previous, speaking, profiles)
                    samples.append((n, faces))
                n += 1
            if proc.wait() or not samples:
                raise RuntimeError("Framing decode failed")
        finally:
            watchdog.cancel()
            if proc.poll() is None:
                proc.kill()
    shots.append((samples, n))
    tight, medium = [], []
    for samples, end in shots:
        for part, stop in sections(samples, end):
            start = part[0][0]
            if stop-start < 10:
                continue
            followed = follow(part, stop, ratio, sizes)
            if followed:
                for a, b, height, x in followed:
                    if not isinstance(x, tuple):  # An eased move between speakers stays as planned.
                        x = track(part, round(a*FPS), round(b*FPS), x, height, ratio)
                    keep(tight, medium, a, b, x, height, sizes,
                         zoom_to(part, a, b, x, height, ratio, sizes))
                continue
            choice = framing([g for _,g in part], ratio, sizes)
            if not choice or not any(g for _,g in part):
                # Nobody found, or too rarely to trust: people may still be there (side-on,
                # far away or turned from the camera), so show the widest centred crop and
                # never punch in to the middle, which can be just the table between them.
                keep(tight, medium, start/FPS, stop/FPS, .5, sizes[2], sizes, sizes[2])
            elif choice:
                height, x = choice
                x = track(part, start, stop, x, height, ratio)
                keep(tight, medium, start/FPS, stop/FPS, x, height, sizes,
                     zoom_to(part, start/FPS, stop/FPS, x, height, ratio, sizes))
    # Bound filter expression size on high-motion footage.
    if len(tight)+len(medium)>90:
        raise RuntimeError("Too many crop transitions")
    return tight, medium


def plan(source, clip, ratio):
    if ratio <= 1.03:
        return [], []
    start = time.monotonic()
    try:
        import cv2
        try:
            tight, medium = analyze(source, clip, ratio)
        except cv2.error as exc:
            raise RuntimeError("YuNet unavailable") from exc
    except (ImportError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        telemetry.event("Close using original framing", level="warn", error=type(exc).__name__)
        return [], []
    telemetry.event("Close framing complete", closeups=len(tight), medium=len(medium),
                    elapsed_s=round(time.monotonic()-start, 2))
    return tight, medium
