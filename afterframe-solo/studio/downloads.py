"""Fetch models once, with progress in the job note."""
import os
from pathlib import Path
import shutil
import threading

ROOT = Path(os.getenv("HF_HOME", "/models"))
KNOWN = {}


def fetch(job, repo, name):
    from huggingface_hub import get_hf_file_metadata, hf_hub_download, hf_hub_url
    if (repo, name) in KNOWN and Path(KNOWN[repo, name]).exists():
        return KNOWN[repo, name]
    try:
        KNOWN[repo, name] = hf_hub_download(repo, name, local_files_only=True)
        return KNOWN[repo, name]
    except OSError:
        pass
    label = Path(name).name
    job.say(f"Downloading {label}")
    size = get_hf_file_metadata(hf_hub_url(repo, name)).size or 0
    free = shutil.disk_usage(ROOT).free
    if free < size+2e9:
        raise RuntimeError(f"{label} needs {size/1e9:.0f} GB and only {free/1e9:.0f} GB is free.")
    outcome = {}

    def run():
        try:
            outcome["path"] = hf_hub_download(repo, name)
        except Exception as exc:
            outcome["error"] = exc

    before = free
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    while thread.is_alive():
        thread.join(3)
        job.check()   # A stopped job leaves the download running. It is kept for the next one.
        done = max(0, before-shutil.disk_usage(ROOT).free)
        if size:
            job.say(f"Downloading {label} · {min(99, 100*done//size)}% of {size/1e9:.1f} GB")
    if "error" in outcome:
        raise RuntimeError(f"Could not download {label}: {str(outcome['error'])[:200]}")
    KNOWN[repo, name] = outcome["path"]
    return outcome["path"]
