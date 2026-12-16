"""One channel per installation. This module and credentials stay off the worker."""
import os
from pathlib import Path
import time
import telemetry as t

from common import read, write

SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube.readonly"]


def authorize():
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    flow = InstalledAppFlow.from_client_secrets_file("client_secret.json", SCOPES)
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    if not creds.refresh_token:
        raise RuntimeError("Missing refresh token")
    api = build("youtube", "v3", credentials=creds)
    for channel in api.channels().list(part="snippet", mine=True).execute()["items"]:
        print(channel["id"], channel["snippet"]["title"])
    with open("token.json", "x") as f:
        os.chmod(f.name, 0o600)
        f.write(creds.to_json())


def service(channel):
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    credentials = Credentials.from_authorized_user_file(os.getenv("YOUTUBE_TOKEN_FILE", "/secrets/token.json"), SCOPES)
    api = build("youtube", "v3", credentials=credentials)
    channels = api.channels().list(part="id", mine=True).execute()["items"]
    if [c["id"] for c in channels] != [channel]:
        raise RuntimeError("OAuth channel mismatch")
    return api


def upload(api, file, clip, privacy, kids):
    from googleapiclient.http import MediaFileUpload
    body = {"snippet": {"title": clip["title"], "description": clip["description"],
                        "categoryId": "1" if clip.get("kind")=="movie" else "24"},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": kids}}
    media = MediaFileUpload(str(file), mimetype="video/mp4", chunksize=8*1024*1024, resumable=True)
    req = api.videos().insert(part="snippet,status", body=body, media_body=media,
                              notifySubscribers=False)
    result = None
    while result is None:
        progress, result = req.next_chunk(num_retries=3)
        if progress:
            t.event("Upload progress", percent=round(progress.progress()*100))
    return result["id"]


def publish_next(out, state):
    mode = os.getenv("UPLOAD_MODE", "off")
    if mode == "off":
        return
    channel = os.environ["CHANNEL_ID"]
    kids = os.environ["MADE_FOR_KIDS"]
    if not channel or mode not in ("private", "unlisted", "public") or kids not in ("true", "false"):
        raise ValueError("Check channel ID, upload mode and audience setting")
    ledger = state/"uploads"
    ledger.mkdir(exist_ok=True)
    binding = ledger/"channel.json"
    if not binding.exists():
        write(binding, channel)
    if read(binding) != channel:
        raise RuntimeError("This queue belongs to another channel")
    if any(ledger.glob("*.pending")):
        return  # ambiguous completion, check Studio before retrying
    interval = max(60, int(os.getenv("UPLOAD_INTERVAL_SECONDS", "18000")))
    if any(time.time()-p.stat().st_mtime < interval for p in ledger.glob("*.sent")):
        return
    def priority(path):
        return read(path).get("media",{}).get("priority",[0,0,0,0])
    manifests=[p for p in out.glob("*/episode.json") if not p.parent.name.startswith(".") and not p.is_symlink() and not p.parent.is_symlink()]
    for manifest in sorted(manifests,key=priority,reverse=True):
        folder = manifest.parent
        if folder.name.startswith("."):
            continue
        episode = read(manifest)
        if os.getenv("ALL_SOURCES_CLEARED") != "yes" and not (state/f"{folder.name}.cleared").is_file():
            continue
        for index, clip in enumerate(episode["clips"], 1):
            sent = ledger/f"{folder.name}-{index}.sent"
            if sent.exists():
                continue
            path = folder/clip["file"]
            if path.resolve().parent != folder.resolve() or path.suffix != ".mp4" or not path.is_file():
                raise ValueError("Bad upload path")
            t.stage("Uploading", folder.name, clip=index, visibility=mode)
            api = service(channel)
            pending = sent.with_suffix(".pending")
            write(pending, dict(file=path.name, channel=channel))
            video_id = upload(api, path, clip, mode, kids == "true")
            write(pending, dict(id=video_id, file=path.name, channel=channel))
            pending.replace(sent)
            t.finished("Upload confirmed", clip=index)
            return


if __name__ == "__main__":
    authorize()
