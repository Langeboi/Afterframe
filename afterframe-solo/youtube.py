"""YouTube connection, channel verification and the shared single-video transfer ledger.

Setup needs one Google OAuth client, pasted into the dashboard. A Desktop app client is the
simplest: Google accepts any loopback redirect for it, so nothing has to be registered.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
import threading
import time
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen

from common import read, write
from preferences import Invalid, stored, validate, save_draft, draft_path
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


# TV and movie Shorts can go to up to three channels; Pulse has its own.
EXTRA_MEDIA = ("media2","media3")
DESTINATIONS = ("media",*EXTRA_MEDIA,"pulse")


def available(destination):
    """Extra TV and movie channels exist only on a TV and movies installation."""
    return destination in DESTINATIONS and (destination not in EXTRA_MEDIA or primary()!="pulse")


def prefix(destination):
    if not available(destination):
        raise Invalid("Choose a TV and movies channel or Pulse.")
    return "" if destination==primary() else destination+"-"


def channels_for(kind):
    """Destinations that may carry a Short of this kind ("media" or "pulse")."""
    return ("pulse",) if kind=="pulse" else ("media",*EXTRA_MEDIA)


def destination(manifest):
    media=manifest.get("media",{})
    if (media.get("origin")=="pulse" or media.get("kind")=="news"
            or any(c.get("kind")=="news" for c in manifest.get("clips",[]))):
        return "pulse"
    return "media"


LOOPBACK = ("127.0.0.1","localhost","[::1]")
PATH = "/youtube/callback"


def client_kind(data=None):
    data=stored(DIRECTORY/"client_secret.json",{}) if data is None else data
    return next((kind for kind in ("installed","web") if isinstance(data.get(kind),dict)),None)


def connection(destination="media"):
    key=prefix(destination)
    token=(DIRECTORY/(key+"token.json")).is_file()
    data=stored(DIRECTORY/"client_secret.json",{})
    kind=client_kind(data)
    return dict(callback=CALLBACK, configured=bool(kind), client=kind,
                clientId=(data.get(kind) or {}).get("client_id","") if kind else "",
                token=token,channel=stored(DIRECTORY/(key+"verified.json"),{}) if token else {})


def loopback(origin):
    parts=urlsplit(origin or "")
    return parts.scheme=="http" and parts.netloc.rsplit(":",1)[0] in LOOPBACK and not parts.path.strip("/")


def callback_for(kind,origin=None):
    """Desktop clients accept any loopback address, so they follow the address in the browser.

    Web clients need the exact redirect URI registered in Google Cloud (YOUTUBE_CALLBACK).
    """
    origin=(origin or "").rstrip("/")
    if kind=="installed":
        if loopback(origin):
            return origin+PATH
        if loopback(CALLBACK.removesuffix(PATH)) and not origin:
            return CALLBACK
        raise Invalid("Desktop app clients only work on this computer or through an SSH tunnel. "
                      "Open Solo at http://127.0.0.1 or use a Web application client.")
    if origin and origin!=CALLBACK.removesuffix(PATH):
        raise Invalid(f"Open Solo at {CALLBACK.removesuffix(PATH)} to connect, or switch to a Desktop app client.")
    return CALLBACK


def save_client(raw):
    """Store a Google OAuth client from its downloaded JSON (pasted text or parsed object)."""
    try:
        data=json.loads(raw) if isinstance(raw,str) else raw
    except ValueError:
        raise Invalid("Paste the whole JSON file you downloaded from Google Cloud.") from None
    if not isinstance(data,dict):
        raise Invalid("Paste the whole JSON file you downloaded from Google Cloud.")
    kind=client_kind(data)
    entry=data.get(kind) if kind else None
    if not entry or not str(entry.get("client_id","")).endswith(".apps.googleusercontent.com") or not entry.get("client_secret"):
        raise Invalid("This is not a Google OAuth client file. Create a Desktop app client and download its JSON.")
    if kind=="web" and CALLBACK not in entry.get("redirect_uris",[]):
        raise Invalid(f"Add {CALLBACK} as an authorized redirect URI in Google Cloud, download the JSON again, "
                      "or use a Desktop app client instead.")
    keep=dict(client_id=entry["client_id"],client_secret=entry["client_secret"])
    if kind=="web":
        keep["redirect_uris"]=list(entry["redirect_uris"])
    previous=connection("media").get("clientId")
    path=DIRECTORY/"client_secret.json"
    write(path,{kind:keep})
    path.chmod(0o600)
    changed=bool(previous) and previous!=keep["client_id"]
    if changed:
        # Tokens belong to the client that issued them.
        for destination in DESTINATIONS:
            if available(destination):
                disconnect(destination)
    t.event("YouTube client saved",kind=kind)
    return changed


def client():
    data=stored(DIRECTORY/"client_secret.json",{})
    kind=client_kind(data)
    entry=data.get(kind) if kind else None
    if not entry or not entry.get("client_id") or not entry.get("client_secret"):
        raise Invalid("Add your Google OAuth client first.")
    if kind=="web" and CALLBACK not in entry.get("redirect_uris",[]):
        raise Invalid(f"Register {CALLBACK} as a redirect URI for the Web client, or use a Desktop app client.")
    if kind=="web" and not CALLBACK.startswith(("https://","http://127.0.0.1:","http://localhost:")):
        raise Invalid("Use HTTPS or the local SSH tunnel for OAuth.")
    return dict(client_id=entry["client_id"],client_secret=entry["client_secret"]),kind


def begin(destination="media",origin=None):
    prefix(destination)
    config,kind=client()
    redirect=callback_for(kind,origin)
    state=secrets.token_urlsafe(32)
    verifier=secrets.token_urlsafe(64)
    challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    write(DIRECTORY/"flow.json",dict(state=state,verifier=verifier,expires=time.time()+600,
                                     destination=destination,callback=redirect))
    query=urlencode(dict(client_id=config["client_id"],redirect_uri=redirect,scope=" ".join(SCOPES),
                         response_type="code",access_type="offline",prompt="consent",state=state,
                         code_challenge_method="S256",code_challenge=challenge))
    return "https://accounts.google.com/o/oauth2/v2/auth?"+query,state,redirect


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
    for other in DESTINATIONS:
        if other!=destination and available(other) and connection(other)["channel"].get("id")==channel["id"]:
            raise Invalid("Use a different YouTube channel for each destination.")


def finish(state,nonce,cookie,code):
    from google.oauth2.credentials import Credentials
    path=DIRECTORY/"flow.json"
    flow=stored(path,{})
    if not nonce or nonce!=cookie or nonce!=flow.get("state") or time.time()>flow["expires"] or not code:
        raise Invalid("Authorization expired or cancelled.")
    path.unlink()
    config,_=client()
    body=urlencode(dict(**config,code=code,code_verifier=flow["verifier"],
                        grant_type="authorization_code",redirect_uri=flow.get("callback",CALLBACK))).encode()
    with urlopen(TOKEN_URL,body,timeout=25) as result:
        token=json.load(result)
    if not token.get("refresh_token") or not set(SCOPES)<=set(token.get("scope","").split()):
        raise Invalid("Tick both YouTube permissions on the Google consent screen.")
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


# Reasons YouTube gives when a channel or Google project has used up its uploads for now.
LIMITS={"uploadLimitExceeded","quotaExceeded","dailyLimitExceeded","rateLimitExceeded","userRateLimitExceeded"}


class Rejected(Exception):
    """YouTube refused to open the upload, so no video was created and nothing needs checking in Studio."""
    def __init__(self,http,reason,message):
        super().__init__(f"YouTube refused the upload ({http} {reason}): {message}"[:300])
        self.http,self.reason,self.message=http,reason,message

    @property
    def limit(self):
        return self.reason in LIMITS


def rejection(exc):
    """Turn the error from opening a resumable upload into a Rejected with YouTube's own reason."""
    http=getattr(getattr(exc,"resp",None),"status",0) or 0
    reason,message="",""
    try:
        body=json.loads(getattr(exc,"content",b"") or b"{}")
        error=body.get("error",{}) if isinstance(body,dict) else {}
        rows=error.get("errors") or [{}]
        reason=str(rows[0].get("reason") or error.get("status") or "")
        message=str(error.get("message") or rows[0].get("message") or "")
    except (ValueError,TypeError,AttributeError):
        pass
    return Rejected(int(http),reason or "unknown",message or str(exc)[:200])


def upload(api,path,data,key,n):
    from googleapiclient.errors import ResumableUploadError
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
        try:
            progress,result=req.next_chunk(num_retries=0)
        except ResumableUploadError as exc:
            # Raised only when YouTube refuses to open the upload session, before any video exists.
            raise rejection(exc) from exc
        if progress:
            t.event("Upload progress",key,clip=n,percent=round(progress.progress()*100))
    return result["id"]


def send_one(state,key,n,path,draft,confirmation):
    data=validate(dict(draft),clip=True)
    kind=destination(read(path.parent/"episode.json"))
    target=confirmation.get("destination",kind)
    if target not in channels_for(kind):
        raise Invalid("Choose a channel for this kind of Short.")
    channel=connection(target)["channel"].get("id")
    if not channel or not data["audience"]:
        raise Invalid("Verify the channel and set the audience first.")
    if (confirmation.get("confirm") is not True or confirmation.get("channel")!=channel
            or confirmation.get("draft")!=data):
        raise Invalid("Review the current saved draft and confirm this clip.")
    return transfer(state,key,n,path,data,channel,automatic=False,target=target)


def transfer(state,key,n,path,data,channel,*,automatic,target=None):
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
    kind=destination(read(path.parent/"episode.json"))
    target=target or kind
    if target not in channels_for(kind):
        raise Invalid("This Short belongs on a different channel.")
    api=verify(state,channel,target)
    draft=draft_path(state,key,n)
    had_draft=draft.exists()
    save_draft(state,key,n,data)
    write(ledger/(prefix(target)+"channel.json"),channel)
    receipt=dict(destination=target,automatic=automatic,file=path.name,channel=channel,visibility=data["privacy"],started=time.time())
    with pending.open("x") as f:
        json.dump(receipt,f)
        f.flush()
        os.fsync(f.fileno())
    t.event("Autopilot upload started" if automatic else "Manual upload started",key,clip=n,visibility=data["privacy"])
    try:
        video_id=upload(api,path,data,key,n)
    except Rejected as exc:
        # Nothing reached YouTube, so release the clip instead of leaving it for a Studio check.
        pending.unlink(missing_ok=True)
        if automatic and not had_draft:
            draft.unlink(missing_ok=True)
        t.event("YouTube refused the upload",key,level="warn",clip=n,http=exc.http,reason=exc.reason,
                detail=exc.message[:240],destination=target)
        raise
    write(pending,dict(receipt,id=video_id))
    pending.replace(sent)
    t.event("Upload confirmed",key,clip=n,destination=target)
    return dict(id=video_id)
