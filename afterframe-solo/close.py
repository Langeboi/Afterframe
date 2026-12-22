"""Plan Afterframe Close on the output frame clock, using only local video."""
from collections import Counter, deque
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
    # Very short shots only have one or two samples.
    if len(visible) < max(min(2, len(groups)), ceil(len(groups)*.3)):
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
    """A crop centre that follows the subject: ((seconds, x), ...) on the source clock.

    The camera moves at a constant speed between keys and changes speed gradually over
    2*SOFT seconds around each one, so a long walk is one smooth pan, not a stop and
    start at every key. focus.position writes the same curve as an FFmpeg expression."""
    keys: tuple

    def corners(self):
        """(seconds, change of speed) at every key. The camera rests before and after."""
        speeds = [(x1-x0)/max(t1-t0, 1e-6) for (t0, x0), (t1, x1) in zip(self.keys, self.keys[1:])]
        return [(t, after-before) for (t, _), before, after
                in zip(self.keys, [0, *speeds], [*speeds, 0])]

    def at(self, t):
        x = self.keys[0][1]
        for key, change in self.corners():
            near = max(0, min(2*SOFT, t-key+SOFT))
            x += change*(near*near/(4*SOFT)+max(0, t-key-SOFT))
        return x


SOFT = .3        # Seconds either side of a key over which the camera changes speed.
STILL = .12      # Share of the crop width a subject may drift while the camera stays put.
STRAY = .25      # A brief lean may go this far without moving the camera.
MAX_KEYS = 14    # Bound the FFmpeg expression per span.


def subject(samples, base, half):
    """[(frame, centre)] of what the crop was framed on.

    A missed or extra detection changes the middle of a group, which used to swing the
    camera, so only samples showing everybody in the shot count. One person is
    linked from sample to sample instead, so they are still followed out of the
    original crop, and never swapped for somebody who walks past."""
    inside = [(n, [f for f in faces if abs(f.x-base) <= half+f.width*.25]) for n, faces in samples]
    counts = Counter(len(faces) for _, faces in inside if faces)
    if not counts:
        return []
    # Somebody turned away is only found now and then, but still belongs in the picture.
    enough = max(2, counts.total()*.12)
    usual = max((c for c in counts if counts[c] >= enough), default=max(counts, key=counts.get))
    if usual == 1:
        anchor = min((i for i, (_, faces) in enumerate(inside) if faces),
                     key=lambda i: min(abs(f.x-base) for f in inside[i][1]))
        first = min(inside[anchor][1], key=lambda f: abs(f.x-base))
        points = {samples[anchor][0]: first.x}
        for order in (samples[anchor+1:], samples[:anchor][::-1]):
            last, seen = first, samples[anchor][0]
            for n, faces in order:
                reach = max(.05, last.width*.8)*min(3, max(1, abs(n-seen)/STEP))
                near = [f for f in faces if abs(f.x-last.x) <= reach and .5 < f.width/last.width < 2]
                if near:
                    last, seen = min(near, key=lambda f: abs(f.x-last.x)), n
                    points[n] = last.x
        if len(points) >= counts.total()*.5:
            return sorted(points.items())
    return [(n, (min(f.x for f in faces)+max(f.x for f in faces))/2)
            for n, faces in inside if len(faces) == usual]


def simplify(points, tolerance):
    """The fewest of these points that a straight line stays within tolerance of."""
    (t0, x0), (t1, x1) = points[0], points[-1]
    gaps = [abs(x-(x0+(x1-x0)*(t-t0)/max(t1-t0, 1e-6))) for t, x in points]
    worst = max(range(len(points)), key=gaps.__getitem__)
    if gaps[worst] <= tolerance:
        return [points[0], points[-1]]
    return simplify(points[:worst+1], tolerance)[:-1]+simplify(points[worst:], tolerance)


def track(samples, start, stop, x, height, ratio):
    """Keep the framed faces centred with as little camera movement as possible.

    samples are (frame, faces) inside [start, stop) frames. The whole shot is known, so
    the crop is right from its first frame. It stays completely still unless the subject
    really moves across the picture, and then one smooth pan goes along with them.
    Returns a Track, or a fixed centre."""
    width = 1080/height/ratio
    if width >= 1:
        return x
    half = width/2
    base = settled(x)
    points = subject([s for s in samples if start <= s[0] < stop], base, half)
    if len(points) < 2:
        return x
    def clamp(v):
        return round(max(half, min(1-half, v)), 4)
    xs = [p for _, p in points]
    # Ignore single-sample jitter, then average evenly around each sample so the path
    # neither lags behind the subject nor runs ahead.
    calm = [median(xs[max(0, i-2):i+3]) for i in range(len(xs))]
    smooth = []
    for i in range(len(calm)):
        reach = min(3, i, len(calm)-1-i)
        near = calm[i-reach:i+reach+1]
        smooth.append(sum(near)/len(near))
    middle = median(smooth)
    drift = sorted(abs(v-middle) for v in smooth)
    if drift[int((len(drift)-1)*.85)] <= STILL*width and drift[-1] <= STRAY*width:
        return x if abs(middle-base) < .03*width else clamp(middle)
    path = [(n/FPS, v) for (n, _), v in zip(points, smooth)]
    tolerance = .08*width
    while len(keys := simplify(path, tolerance)) > MAX_KEYS:
        tolerance *= 1.4
    keys = tuple((round(t, 3), clamp(v)) for t, v in keys)
    return Track(keys) if len({v for _, v in keys}) > 1 else keys[0][1]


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


def onsets(clip):
    """Frames where somebody starts to speak: after a sentence or a short pause."""
    words = clip.get("words", ())
    return [round((word[0]-clip["start"])*FPS) for i, word in enumerate(words)
            if not i or word[0]-words[i-1][1] > .2 or words[i-1][2].endswith((".", "!", "?"))]


def turn_start(n, starts):
    """Mouth movement shows a few samples into a line, so cut to a speaker on the first
    word of the line instead."""
    near = [s for s in starts if n-18 <= s <= n+STEP]
    return min(near, key=lambda s: abs(s-(n-STEP))) if near else n


def follow(samples, stop, ratio, sizes=SIZES["large"], starts=()):
    """Spans (start_s, end_s, height, x) for each turn, easing x between singles."""
    runs = turns(samples, ratio, sizes)
    if not runs:
        return None
    edges = [samples[0][0]]
    for first, *_ in runs[1:]:
        edges.append(max(edges[-1]+STEP, turn_start(samples[first][0], starts)))
    edges.append(stop)
    spans = []
    for k, (*_, choice) in enumerate(runs):
        start, end = edges[k], edges[k+1]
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


# A cut stands out from the frames around it and the picture does not come back after it.
# The old fixed threshold took fast movement for cuts and missed cuts between dim,
# similar shots, where the crop then slid over to the new person.
AROUND = 3       # Frames before and after to compare with.
MIN_CHANGE = 2.5 # Mean change (0-255) below which a frame is never a cut.


def likeness(a, b):
    """Correlation of two small grey pictures, unaffected by brightness and contrast."""
    a, b = (v.astype("float32").ravel() for v in (a, b))
    a, b = a-a.mean(), b-b.mean()
    size = float((a@a)*(b@b))**.5
    return float(a@b)/size if size > 1e-3 else 0.


def is_cut(before, change, after, previous, current, later):
    """before and after are the changes of the neighbouring frames, change is this one's.
    previous, current and later are small grey pictures: the last frame of the old shot,
    this frame and one two frames on, which tells a cut from a flash."""
    # The second largest neighbour allows for a cut just next to this one.
    usual = max([.5, *sorted([*before, *after])[-2:-1]])
    return (change >= MIN_CHANGE and change > 2*usual
            and likeness(previous, current) < .8 and likeness(previous, later) < .85)


def switch(a, b, changes):
    """The frame in (a, b] where the picture changed most, and whether it stands out."""
    window = changes[a+1:b+1]
    if not window:
        return b, False
    n = max(range(a+1, a+1+len(window)), key=changes.__getitem__)
    around = median(changes[max(0, a-STEP):b+STEP+1])
    clear = changes[n] >= MIN_CHANGE and changes[n] > 2*max(around, .5)
    return (n if clear else b), clear


def sections(samples, end, changes=()):
    """Follow a sustained focus change or a dissolve, ignoring isolated detection jumps.

    Faces are sampled every STEP frames. changes holds how much each frame differs from
    the one before, which places the switch on the exact frame."""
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
            jump = abs(median(a)-median(b))
            if jump > .15 and max(a)-min(a)<.13 and max(b)-min(b)<.13:
                frame, clear = switch(samples[i-1][0], samples[i][0], changes)
                if jump > .34 or clear:
                    rest = [(frame, after[0][1])]+after[1:]+samples[i+3:]
                    return [(samples[:i], frame)]+sections(rest, end, changes)
    return [(samples, end)]


def centre(x, t):
    """The crop centre at source second t for a fixed x, an eased move or a Track."""
    if isinstance(x, Track):
        return x.at(t)
    return settled(x)


ROOM = .15  # Share of a face's width kept inside the crop when checking a wider zoom.
SNUG = .5   # The same for a tighter one, which can last for a whole shot.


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
            needs.append([max(max(f.x+f.width*room for f in inside)-c,
                              c-min(f.x-f.width*room for f in inside)) for room in (ROOM, SNUG)])
    if not needs:
        return default
    loose, snug = (sorted(need)[min(len(needs)-1, int(len(needs)*.9))] for need in zip(*needs))
    def fits(h):
        return 1080/h/ratio >= 1 or 1080/h/ratio/2 >= (snug if h > height else loose)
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
    # Stream frames instead of holding a minute of uncompressed video in RAM. A frame is
    # handled once the AROUND frames after it have arrived, to tell cuts from movement.
    shots, samples, previous = [], [], []
    waiting, thumbs, changes = deque(), {}, []
    n = 0
    size = width*height*3

    def handle(frame):
        nonlocal n, samples, previous
        after = changes[n+1:n+1+AROUND]
        if n and len(after) == AROUND and is_cut(
                changes[max(1, n-AROUND):n], changes[n], after, thumbs[n-1], thumbs[n], thumbs[n+2]):
            shots.append((samples, n))
            samples, previous = [], []
        if not samples or n-samples[-1][0] >= STEP:
            t = clip["start"]+n/FPS
            speaking = any(a <= t <= b for a,b,_ in clip.get("words", ()))
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            faces, previous = detect(detector, frame, gray, previous, speaking, profiles)
            samples.append((n, faces))
        thumbs.pop(n-1, None)
        n += 1

    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        watchdog = Timer(120, proc.kill)
        watchdog.start()
        last = None
        try:
            while raw := proc.stdout.read(size):
                frame = np.frombuffer(raw, np.uint8).reshape((height, width, 3))
                small = cv2.resize(frame, (96, 40), interpolation=cv2.INTER_AREA)
                changes.append(0. if last is None else float(cv2.absdiff(small, last).mean()))
                thumbs[len(changes)-1] = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
                last = small
                waiting.append(frame)
                if len(waiting) > AROUND:
                    handle(waiting.popleft())
            while waiting:
                handle(waiting.popleft())
            if proc.wait() or not samples:
                raise RuntimeError("Framing decode failed")
        finally:
            watchdog.cancel()
            if proc.poll() is None:
                proc.kill()
    shots.append((samples, n))
    tight, medium = [], []
    starts = onsets(clip)
    for samples, end in shots:
        for part, stop in sections(samples, end, changes):
            # Every shot gets its own framing, however short, so no shot opens on the
            # position of the one before it.
            start = part[0][0]
            followed = follow(part, stop, ratio, sizes, starts)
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
