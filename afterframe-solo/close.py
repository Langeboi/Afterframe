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


@dataclass(frozen=True)
class Face:
    x: float
    width: float
    sharpness: float
    mouth_motion: float = 0
    profile: bool = False


def detect(detector, frame, gray, previous, speaking):
    """Compare small, face-relative patches to discount movement of the whole head."""
    import cv2
    height, width = gray.shape
    rows = detector.detect(frame)[1]
    faces, patches = [], []
    for row in ([] if rows is None else rows):
        x, y, w, h = map(int, row[:4])
        area = gray[max(y, 0):min(y+h, height), max(x, 0):min(x+w, width)]
        if min(w, h) < 14 or area.size < w*h*.5:
            continue
        sharp = float(cv2.Laplacian(area, cv2.CV_32F).var())
        cx, size = (x+w/2)/width, w/width
        motion = 0
        if w >= 42:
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
    if faces:
        # Ignore tiny extras and severely defocused foreground/background faces.
        largest = max(f.width for f in faces)
        faces = [f for f in faces if f.width >= largest*.4]
        best = max(f.sharpness for f in faces)
        faces = [f for f in faces if f.sharpness >= min(55, best*.24)]
    return sorted(faces, key=lambda f: f.x), patches


def fit(faces, ratio):
    """Prefer a fixed 1080x1200 crop, then 1080x720, then original width."""
    left = min(f.x - f.width*.50 for f in faces)
    right = max(f.x + f.width*.50 for f in faces)
    target = median(f.x for f in faces)
    for height in (1200, 720):
        width = 1080/height/ratio
        if width >= 1:
            break
        if right-left <= width:
            half = width/2
            x = max(right-half, min(left+half, target))
            return height, max(half, min(1-half, x))
    return None


def framing(groups, ratio):
    visible = [g for g in groups if g]
    if not visible:
        # Keep inserts legible without forcing a portrait crop on an unknown subject.
        return (720, .5) if ratio > 1.5 else None
    if len(visible) < max(2, ceil(len(groups)*.45)):
        return None
    faces = [f for group in visible for f in group]
    # A small off-centre profile often looks at something across the frame.
    if all(len(g)==1 for g in visible) and sum(
            f.profile and f.width < .2 and abs(f.x-.5) > .16 for f in faces) > len(faces)*.65:
        return None
    together = fit(faces, ratio)
    if together and together[0] == 1200:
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
            return fit(sides[winner], ratio)
    return together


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


def analyze(source, clip, ratio):
    import cv2
    import numpy as np
    cv2.setNumThreads(2)
    width, height = 576, max(64, round(288/ratio)*2)
    detector = cv2.FaceDetectorYN.create(str(MODEL), "", (width, height), .78)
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
                    faces, previous = detect(detector, frame, gray, previous, speaking)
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
            choice = framing([g for _,g in part], ratio)
            if choice:
                height, x = choice
                (tight if height == 1200 else medium).append((start/FPS, stop/FPS, x))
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
