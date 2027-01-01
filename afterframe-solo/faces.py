"""Who is who in a drawn picture. Finds the faces, compares each with the approved portraits and mends single faces.

The comparison gives a number between -1 and 1. The same person usually lands above 0.36, the limit that the maker of the
model publishes for real photographs. Drawn people can behave differently, so the limits are settings and not truths."""
from functools import lru_cache
import io
from itertools import permutations
import os
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

FINDER = Path(__file__).with_name("yunet.onnx")
READER = ("opencv/face_recognition_sface", "face_recognition_sface_2021dec.onnx")   # Apache 2.0, 39 MB, runs on the processor.
ALIKE = .36     # Two characters above this are hard to tell apart.
SMALL = 40      # Shorter faces, in pixels, hold too little detail to judge.
PATCH = 1024    # A face is mended at this size, whatever its size in the picture.


class Unavailable(RuntimeError):
    """The model could not be fetched."""


@lru_cache(1)
def reader():
    from huggingface_hub import hf_hub_download
    try:
        try:
            path = hf_hub_download(*READER, local_files_only=True)
        except OSError:
            path = hf_hub_download(*READER)
        return cv2.FaceRecognizerSF.create(path, "")
    except Exception as exc:
        raise Unavailable(f"The face check could not be loaded: {str(exc)[:200]}") from exc


def load(path):
    with Image.open(path) as im:
        return cv2.cvtColor(np.asarray(im.convert("RGB")), cv2.COLOR_RGB2BGR)


def find(image):
    """Faces as rows of x, y, w, h, five points and a score, largest first. The finder misses very large faces, so it looks at a small copy too."""
    height, width = image.shape[:2]
    found = []
    for side in (1280, 480):
        scale = min(1, side/max(height, width))
        small = cv2.resize(image, (round(width*scale), round(height*scale)), interpolation=cv2.INTER_AREA)
        rows = cv2.FaceDetectorYN.create(str(FINDER), "", (small.shape[1], small.shape[0]), .7).detect(small)[1]
        for row in rows if rows is not None else ():
            row = row.copy()
            row[:14] /= scale
            x, y = row[0]+row[2]/2, row[1]+row[3]/2
            if not any(abs(x-f[0]-f[2]/2) < f[2]/2 and abs(y-f[1]-f[3]/2) < f[3]/2 for f in found):
                found.append(row)
    return sorted(found, key=lambda f: -f[2]*f[3])


def turned(face):
    """Whether the nose sits far to one side between the eyes."""
    eyes = sorted((face[4], face[6]))
    span = eyes[1]-eyes[0]
    return bool(span < face[2]*.25 or not .22 < (face[8]-eyes[0])/max(span, 1) < .78)


def signature(image, face):
    return reader().feature(reader().alignCrop(image, face)).copy()


def likeness(a, b):
    return float(np.dot(a.ravel(), b.ravel())/max(1e-9, np.linalg.norm(a)*np.linalg.norm(b)))


@lru_cache(64)
def portrait(path, made):
    """The signature of an approved portrait. made is its time stamp, so a replaced file is read again."""
    image = load(path)
    faces = find(image)
    if not faces:
        raise ValueError("No face was found in the portrait.")
    return signature(image, faces[0])


def known(path):
    return portrait(str(path), os.stat(path).st_mtime_ns)


def check(path, people):
    """Match the faces in a picture with the people who should be in it. people: id to portrait file.

    Gives one row for every person: score, box and turned, or score None when no face is left for them."""
    image = load(path)
    faces = [f for f in find(image) if f[3] >= SMALL][:8]
    marks = [signature(image, f) for f in faces]
    wanted = {who: known(file) for who, file in people.items()}
    ids = list(wanted)
    table = [[likeness(wanted[who], m) for m in marks] for who in ids]
    # Every person gets a different face, and the pairing with the best total wins. None stands for a hidden face.
    places = list(range(len(faces)))+[None]*max(0, len(ids)-len(faces))
    best = max(permutations(places, len(ids)), key=lambda p: sum(table[n][f] for n, f in enumerate(p) if f is not None), default=())
    result = []
    for who, place in zip(ids, best):
        face = None if place is None else faces[place]
        result.append(dict(id=who, score=None) if face is None else
                      dict(id=who, score=round(table[ids.index(who)][place], 3), box=[round(float(v)) for v in face[:4]], turned=turned(face)))
    return result


def alike(people):
    """Pairs of characters whose portraits look like one person."""
    marks = [(who, known(file)) for who, file in people.items()]
    return [[a, b, round(likeness(x, y), 3)] for n, (a, x) in enumerate(marks) for b, y in marks[n+1:] if likeness(x, y) > ALIKE]


def square(box, size):
    """The part of the picture that is redrawn to mend one face: the whole head with some room, kept inside the picture."""
    x, y, w, h = box
    side = min(round(max(w, h)*2.4), *size)
    left = min(max(0, round(x+w/2-side/2)), size[0]-side)
    top = min(max(0, round(y+h*.45-side/2)), size[1]-side)
    return left, top, left+side, top+side


def cut(path, box):
    """The patch around a face, enlarged, as PNG."""
    with Image.open(path) as im:
        patch = im.convert("RGB").crop(square(box, im.size)).resize((PATCH, PATCH), Image.LANCZOS)
    data = io.BytesIO()
    patch.save(data, "PNG")
    return data.getvalue()


def paste(path, box, data, target):
    """Put a mended patch back. Only the head changes. A soft edge hides the seam."""
    with Image.open(path) as im:
        im = im.convert("RGB")
    area = square(box, im.size)
    side = area[2]-area[0]
    with Image.open(io.BytesIO(data)) as patch:
        patch = patch.convert("RGB").resize((side, side), Image.LANCZOS)
    x, y, w, h = box
    middle, tall = (x+w/2-area[0], y+h*.42-area[1]), h*.86
    mask = Image.new("L", (side, side))
    ImageDraw.Draw(mask).ellipse((middle[0]-w*.82, middle[1]-tall, middle[0]+w*.82, middle[1]+tall), fill=255)
    soft = max(2, side//28)
    mask = mask.filter(ImageFilter.GaussianBlur(soft))
    # The patch must not touch its own border, where the model may have shifted things.
    edge = Image.new("L", (side, side))
    ImageDraw.Draw(edge).rectangle((soft*2, soft*2, side-soft*2, side-soft*2), fill=255)
    mask = Image.fromarray(np.minimum(np.asarray(mask), np.asarray(edge.filter(ImageFilter.GaussianBlur(soft)))))
    im.paste(patch, area[:2], mask)
    im.save(target, quality=95)


def snapshot(path, box, target):
    """A small square of one face, to compare a character across all pictures."""
    with Image.open(path) as im:
        im.convert("RGB").crop(square(box, im.size)).resize((240, 240), Image.LANCZOS).save(target, quality=86)
