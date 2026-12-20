"""One-off Solo maintenance process, run with both writers stopped by deploy.py."""
import os
from pathlib import Path
import re
import sys

from common import read, write
import media

KEY = r"[a-f0-9]{20}"
CLIP = r"(?:0[1-9]|10)-[\w-]*\.mp4"
WORK = {"request.json", "speech.flac", "words.json", "analysis-error.json", "plan.json",
        "render-progress.json", "runtime.json", "audio.json", "caption-plan.json", "done.json"}
STATE = {"pulse-status.json", "pulse-request.json", "media-release.json", "queue-skips.json", "queue-first.json", "redo-jobs.json",
         "controller.pulse", "dashboard.pulse"}
PULSE = {"episode.json", "pulse.json", "cover.jpg", "voice.wav", "pulse.mp4"}


def directory(path):
    if path.is_symlink() or not path.is_dir() or not os.access(path, os.W_OK | os.X_OK):
        raise ValueError(f"Expected a writable directory without links at {path}")
    return list(path.iterdir())


def plan(state, work, out):
    """Check all targets before deleting any. Never follow links or erase a whole mount."""
    files, folders = [], []

    def queue(path):
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Unexpected file type at {path}")
        files.append(path)

    def generated(folder, allowed, staging=False):
        for path in directory(folder):
            if path.name in allowed:
                queue(path)
            elif staging and re.fullmatch(r"tmp[\w-]{8}", path.name):
                generated(path, {"story.mkv"})
            else:
                raise ValueError(f"Unrecognized file in generated output. Move it before resetting: {path}")
        folders.append(folder)

    for folder in directory(out):
        if re.fullmatch(r"\.pulse-[\w-]{8}", folder.name):
            for item in directory(folder):
                if item.name != "ready":
                    raise ValueError(f"Unexpected Pulse file at {item}")
                generated(item, PULSE)
            folders.append(folder)
            continue
        if not re.fullmatch(r"\.?"+KEY, folder.name):
            continue
        entries = directory(folder)
        key = folder.name.lstrip(".")
        staging = folder.name.startswith(".")
        manifest = folder/"episode.json"
        if staging:
            if entries and not (state/f"{key}.json").is_file() and not (work/key/"plan.json").is_file():
                raise ValueError(f"Cannot identify staged job {folder}")
            allowed = {p.name for p in entries if re.fullmatch(CLIP,p.name) or re.fullmatch(r"(?:0[1-9]|10)-[\w-]*\.bleep\.mp4",p.name)} | {"episode.json"}
        elif entries:
            if manifest.is_symlink() or not manifest.is_file():
                raise ValueError(f"Missing Solo manifest in {folder}")
            clips = read(manifest)["clips"]
            allowed = {"episode.json"}
            for clip in clips:
                name = clip["file"]
                if name == "pulse.mp4":
                    allowed.update(PULSE)
                elif re.fullmatch(CLIP,name):
                    allowed.add(name)
                else:
                    raise ValueError(f"Unexpected clip name in {manifest}")
        else:
            allowed = set()
        generated(folder, allowed, staging)
    for path in directory(work):
        if re.fullmatch(KEY,path.name):
            generated(path, WORK)
        elif path.name == "processing.pause":
            queue(path)
    for path in directory(state):
        if (path.name in STATE or re.fullmatch(KEY+r"(?:\.error)?\.json", path.name)
                or re.fullmatch(r"(?:deleted|purge)-"+KEY+r"-(?:[1-9]|10)\.(?:json|failed)",path.name)):
            queue(path)
        elif path.name in ("thumbnails","drafts"):
            suffix = "jpg" if path.name=="thumbnails" else "json"
            for item in directory(path):
                if re.fullmatch(KEY+r"-(?:[0-9]|10)\."+suffix,item.name):
                    queue(item)
    return files, folders


def reset(state, work, out, inbox):
    files, folders = plan(state, work, out)
    print("Scanning source libraries before reset…", flush=True)
    index = media.discover(inbox)
    index["mounts"] = {k:str(v) for k,v in media.roots(inbox).items()}
    print("Library scan", index["roots"], flush=True)
    # Disarm publishing before releasing any old job or admitting the rebuilt queue.
    write(state/"autopilot.json", {})
    write(state/"media-index.json", index)
    # Keep manifests until their clips are gone so an interrupted reset can be rerun.
    for path in sorted(files, key=lambda p:p.name=="episode.json"):
        path.unlink()
    for path in folders:
        path.rmdir()
    print(f"Removed {sum(p.suffix=='.mp4' for p in files)} local Shorts including partial renders. "
          f"Found {len(index['items'])} source files. Auto-upload is off.")


if __name__ == "__main__":
    if sys.argv[1:] != ["--delete-shorts"]:
        sys.exit("Run python3 deploy.py reset --delete-shorts on the Solo host.")
    reset(*(Path(os.environ[k]) for k in ("STATE","EXCHANGE","OUTPUT","INBOX")))
