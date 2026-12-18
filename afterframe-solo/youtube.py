"""Channel verification and shared single-video transfer ledger."""
import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
import threading
import time
from urllib.parse import urlencode
from urllib.request import urlopen

from common import read, write
from preferences import Invalid, stored, validate, save_draft
import telemetry as t

SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube.readonly"]
DIRECTORY = Path(os.getenv("YOUTUBE_DIR","/secrets"))
CALLBACK = os.getenv("YOUTUBE_CALLBACK","http://127.0.0.1:8787/youtube/callback")
TOKEN_URL = "https://oauth2.googleapis.com/token"
LOCK = threading.Lock()


def primary():
    # A standalone news station already has its Pulse credentials in token.json.
    return "pulse" if os.getenv("PULSE_ONLY")=="1" else "media"


def prefix(destination):
    if destination not in ("media","pulse"):
        raise Invalid("Choose TV and movies or Pulse.")
    return "" if destination==primary() else destination+"-"


def destination(manifest):
    media=manifest.get("media",{})
    if (media.get("origin")=="pulse" or media.get("kind")=="news"
            or any(c.get("kind")=="news" for c in manifest.get("clips",[]))):
        return "pulse"
    return "media"


def connection(destination="media"):
    key=prefix(destination)
    token=(DIRECTORY/(key+"token.json")).is_file()
    return dict(callback=CALLBACK, configured=(DIRECTORY/"client_secret.json").is_file(),
                token=token,channel=stored(DIRECTORY/(key+"verified.json"),{}) if token else {})


def client():
    data=stored(DIRECTORY/"client_secret.json",{}).get("web",{})
    if not data.get("client_id") or not data.get("client_secret") or CALLBACK not in data.get("redirect_uris",[]):
        raise Invalid("Install the Web OAuth client JSON with this exact redirect URI.")
    if not CALLBACK.startswith(("https://","http://127.0.0.1:","http://localhost:")):
        raise Invalid("Use HTTPS or the local SSH tunnel for OAuth.")
    return dict(client_id=data["client_id"],client_secret=data["client_secret"])


def begin(destination="media"):
    prefix(destination)
    config=client()
    state=secrets.token_urlsafe(32)
    verifier=secrets.token_urlsafe(64)
    challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    write(DIRECTORY/"flow.json",dict(state=state,verifier=verifier,expires=time.time()+600,destination=destination))
    query=urlencode(dict(client_id=config["client_id"],redirect_uri=CALLBACK,scope=" ".join(SCOPES),
                         response_type="code",access_type="offline",prompt="consent",state=state,
                         code_challenge_method="S256",code_challenge=challenge))
    return "https://accounts.google.com/o/oauth2/v2/auth?"+query,state


def identify(credentials):
    from googleapiclient.discovery import build
    api=build("youtube","v3",credentials=credentials,cache_discovery=False)
    items=api.channels().list(part="snippet",mine=True).execute()["items"]
    if len(items)!=1:
        raise Invalid("Authorize exactly one YouTube channel.")
    item=items[0]
    return api,dict(id=item["id"],name=item["snippet"]["title"],checked=time.time())


def check_binding(state,channel,destination="media"):
    bound=stored(state/"uploads"/(prefix(destination)+"channel.json"),None)
    if bound and channel["id"]!=bound:
        raise Invalid("This destination is bound to another channel.")
    other="media" if destination=="pulse" else "pulse"
    if connection(other)["channel"].get("id")==channel["id"]:
        raise Invalid("Choose a different channel for Pulse and for TV and movies.")


def finish(state,nonce,cookie,code):
    from google.oauth2.credentials import Credentials
    path=DIRECTORY/"flow.json"
    flow=stored(path,{})
    if not nonce or nonce!=cookie or nonce!=flow.get("state") or time.time()>flow["expires"] or not code:
        raise Invalid("Authorization expired or cancelled.")
    path.unlink()
    config=client()
    body=urlencode(dict(**config,code=code,code_verifier=flow["verifier"],
                        grant_type="authorization_code",redirect_uri=CALLBACK)).encode()
    with urlopen(TOKEN_URL,body,timeout=25) as result:
        token=json.load(result)
    if not token.get("refresh_token") or not set(SCOPES)<=set(token.get("scope","").split()):
        raise Invalid("Grant both permissions when connecting.")
    credentials=Credentials(token["access_token"],**config,token_uri=TOKEN_URL,
                            refresh_token=token["refresh_token"],scopes=SCOPES)
    _,channel=identify(credentials)
    target=flow["destination"]
    check_binding(state,channel,target)
    key=prefix(target)
    write(DIRECTORY/(key+"token.json"),json.loads(credentials.to_json()))
    write(DIRECTORY/(key+"verified.json"),channel)
    t.event("YouTube channel connected",destination=target)


def verify(state,expected=None,destination="media"):
    from google.oauth2.credentials import Credentials
    path=DIRECTORY/(prefix(destination)+"token.json")
    if path.is_symlink() or not path.is_file():
        raise Invalid("Connect a channel before checking it.")
    credentials=Credentials.from_authorized_user_file(str(path),SCOPES)
    api,channel=identify(credentials)
    check_binding(state,channel,destination)
    if expected and channel["id"]!=expected:
        raise Invalid("Channel changed. Verify the channel again.")
    write(DIRECTORY/(prefix(destination)+"verified.json"),channel)
    t.event("YouTube channel verified",destination=destination)
    return api


def disconnect(destination="media"):
    key=prefix(destination)
    flow=DIRECTORY/"flow.json"
    if stored(flow,{}).get("destination","media")==destination:
        flow.unlink(missing_ok=True)
    for name in ("verified.json","token.json"):
        (DIRECTORY/(key+name)).unlink(missing_ok=True)
    t.event("YouTube disconnected locally",destination=destination)


def upload(api,path,data,key,n):
    from googleapiclient.http import MediaFileUpload
    snippet=dict(title=data["title"],description=data["description"],categoryId=data["category"])
    if data["tags"]:
        snippet["tags"]=data["tags"].split(", ")
    if data["language"]:
        snippet["defaultLanguage"]=data["language"]
    status=dict(privacyStatus=data["privacy"],selfDeclaredMadeForKids=data["audience"]=="kids",
                license=data["license"])
    media=MediaFileUpload(str(path),mimetype="video/mp4",chunksize=8*1024*1024,resumable=True)
    req=api.videos().insert(part="snippet,status",body=dict(snippet=snippet,status=status),
                            media_body=media,notifySubscribers=data["notify"])
    result=None
    while result is None:
        progress,result=req.next_chunk(num_retries=0)
        if progress:
            t.event("Upload progress",key,clip=n,percent=round(progress.progress()*100))
    return result["id"]


def send_one(state,key,n,path,draft,confirmation):
    data=validate(dict(draft),clip=True)
    target=destination(read(path.parent/"episode.json"))
    channel=connection(target)["channel"].get("id")
    if not channel or not data["audience"]:
        raise Invalid("Verify the channel and set the audience first.")
    if (confirmation.get("confirm") is not True or confirmation.get("channel")!=channel
            or confirmation.get("draft")!=data):
        raise Invalid("Review the current saved draft and confirm this clip.")
    return transfer(state,key,n,path,data,channel,automatic=False)


def transfer(state,key,n,path,data,channel,*,automatic):
    if automatic:
        import edition
        if not edition.RELEASE:
            raise Invalid("Automatic transfers are disabled in test builds.")
    ledger=state/"uploads"
    if ledger.is_symlink():
        raise Invalid("Unexpected upload ledger link.")
    ledger.mkdir(exist_ok=True)
    sent=ledger/f"{key}-{n}.sent"
    pending=sent.with_suffix(".pending")
    if sent.exists() or pending.exists():
        raise Invalid("Already sent or awaiting a check in YouTube Studio.")
    target=destination(read(path.parent/"episode.json"))
    api=verify(state,channel,target)
    save_draft(state,key,n,data)
    write(ledger/(prefix(target)+"channel.json"),channel)
    receipt=dict(destination=target,automatic=automatic,file=path.name,channel=channel,visibility=data["privacy"])
    with pending.open("x") as f:
        json.dump(receipt,f)
        f.flush()
        os.fsync(f.fileno())
    t.event("Autopilot upload started" if automatic else "Manual upload started",key,clip=n,visibility=data["privacy"])
    video_id=upload(api,path,data,key,n)
    write(pending,dict(receipt,id=video_id))
    pending.replace(sent)
    t.event("Upload confirmed",key,clip=n)
    return dict(id=video_id)
