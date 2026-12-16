"""Authenticated NAS console. No access to the OAuth secrets mount."""
import media
import base64
from contextlib import asynccontextmanager
import hmac
import json
import os
from pathlib import Path
import re
import time

from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from common import EXCHANGE, read, write
from controller import INBOX, OUT, STATE, identity
import telemetry as t

PASSWORD = Path(os.getenv("DASHBOARD_PASSWORD_FILE","/auth/password"))
KEY = re.compile("[0-9a-f]{20}")
ASSETS = Path(__file__).with_name("web")
PAUSES = {"processing": EXCHANGE/"processing.pause", "publishing": STATE/"publishing.pause"}


@asynccontextmanager
async def startup(app):
    t.start("dashboard")
    if not PASSWORD.is_file():
        t.event("Create /auth/password to enable access", level="warn")
    yield


def load(path, default=None):
    try:
        if path.is_symlink() or path.stat().st_size > 1_000_000:
            return default
        return read(path)
    except (OSError, ValueError):
        return default


def modified(path):
    try:
        return path.stat().st_mtime
    except OSError:
        return 0


def hosts():
    result = {}
    combined = (EXCHANGE/"worker.pulse").exists() and not any(
        (EXCHANGE/f"{role}.pulse").exists() for role in ("speech","ranker"))
    workers = ["worker"] if combined else ["speech", "ranker"]
    for name in ["controller", *workers]:
        folder = STATE if name == "controller" else EXCHANGE
        pulse = load(folder/f"{name}.pulse") or {}
        pulse["online"] = abs(time.time()-pulse.get("ts", 0)) < 45
        result[name] = pulse
    return result


def episode(key, source, nodes, indexed=None):
    job = EXCHANGE/key
    local = STATE/f"{key}.json"
    failure = STATE/f"{key}.error.json"
    manifest = OUT/key/"episode.json"
    info = load(local, {})
    heading = source or info.get("file", key)
    item = dict(key=key, source=heading, poster=(STATE/"thumbnails"/f"{key}-0.jpg").is_file(), duration=info.get("duration"), clips=[],
                ts=modified(local) or 0)
    fields=("kind","label","origin","date","basis","priority","transcript")
    item.update({k:v for k,v in {**(indexed or {}),**info}.items() if k in fields})
    if indexed and not info:
        item["ts"]=indexed["modified"]
    active = next((h for h in nodes.values() if h["online"] and h.get("job")==key), None)
    if manifest.is_file():
        details = load(manifest)
        if not details:
            return dict(item, stage="Failed", reason="Unreadable episode manifest")
        item.update({k:v for k,v in details.get("media",{}).items() if k in fields})
        item.update(stage="Complete", ts=modified(manifest), source=details["source"])
        for i, clip in enumerate(details["clips"], 1):
            ledger = STATE/"uploads"/f"{key}-{i}"
            status = "Uploaded" if ledger.with_suffix(".sent").exists() else (
                "Check Studio" if ledger.with_suffix(".pending").exists() else "Local")
            item["clips"].append(dict(index=i, poster=(STATE/"thumbnails"/f"{key}-{i}.jpg").is_file(), title=clip["title"], description=clip["description"],
                                      seconds=clip["end"]-clip["start"], status=status))
    elif failure.exists() or (job/"analysis-error.json").exists():
        issue = failure if failure.exists() else job/"analysis-error.json"
        value = load(issue, "See service logs")
        item.update(stage="Failed", reason=str(value.get("reason") if isinstance(value,dict) else value)[:800],
                    ts=modified(issue), retry=bool(source))
    elif active:
        item.update(stage=active["stage"], ts=active["since"], active=True,
                    clip=active.get("clip"), total=active.get("total"))
    elif (job/"done.json").exists():
        item.update(stage="Archived")
    elif not source:
        item.update(stage="Source missing")
    else:
        item.update(stage="Waiting")
        for marker, label in (("plan", "Render queued"), ("words", "Ranking queued"), ("request","Analysis queued")):
            path = job/f"{marker}.json"
            if path.exists():
                item.update(stage=label, ts=modified(path))
                break
    return item


def snapshot(request):
    nodes = hosts()
    keys = {p.name[:20]:None for p in STATE.glob("*.json") if KEY.fullmatch(p.name.split(".")[0])}
    keys.update({p.parent.name:None for p in OUT.glob("*/episode.json") if KEY.fullmatch(p.parent.name)})
    catalog=media.catalog(INBOX,STATE)
    entries=catalog["items"]
    keys.update({key:Path(row["relative"]).name for key,row in entries.items() if KEY.fullmatch(key)})
    jobs = [episode(k,v,nodes,entries.get(k)) for k,v in keys.items()]
    jobs.sort(key=media.dashboard_order)
    return JSONResponse(dict(nodes=nodes, jobs=jobs, sources=catalog["roots"], scanned=catalog["scanned"], paused={k:v.exists() for k,v in PAUSES.items()},
                             pending=any((STATE/"uploads").glob("*.pending")),
                             mode=os.getenv("UPLOAD_MODE","off"), now=time.time()))


def entries():
    # Keep reads bounded even with a long-running installation.
    rows = []
    for role, base in (("controller",STATE), ("worker",EXCHANGE), ("speech",EXCHANGE), ("ranker",EXCHANGE), ("dashboard",STATE)):
        recent = []
        for suffix in ("",".1"):
            path = base/(role+".jsonl"+suffix)
            if path.is_symlink():
                continue
            try:
                with path.open("rb") as f:
                    f.seek(max(0, os.fstat(f.fileno()).st_size-512_000))
                    lines = f.readlines()
            except FileNotFoundError:
                continue
            for line in reversed(lines):
                try:
                    row = json.loads(line)
                    if isinstance(row,dict) and isinstance(row.get("ts"), (float,int)):
                        row["role"] = role
                        recent.append(row)
                except ValueError:
                    continue
                if len(recent)>=1000:
                    break
            if len(recent)>=1000:
                break
        rows.extend(recent)
    return sorted(rows, key=lambda e:-e["ts"])


def logs(request):
    return JSONResponse(entries())


def diagnostics(request):
    # Explicit allow list. In particular omit ffmpeg stderr, paths and free-form details.
    allowed = set("ts role level message job stage elapsed_s trace error errno http exit duration_s size_bytes clip total clips words candidates suggestions offset_s attempt percent threshold version visibility gpu_metrics_unavailable ollama_offline".split())
    events = [{k:v for k,v in row.items() if k in allowed} for row in entries()]
    return JSONResponse({"version":"0.6", "generated":time.time(), "events":events,
                         "nodes":{k:{a:b for a,b in v.items() if a in allowed or a in
                                   ("online","since","gpu","free","disk_total","encoder","vram","ollama_offline")}
                                   for k,v in hosts().items()}},
                        headers={"Content-Disposition":"attachment; filename=afterframe-diagnostics.json"})


def preview(request):
    key, n = request.path_params["key"], request.path_params["n"]
    root = STATE/"thumbnails"
    if not KEY.fullmatch(key) or not 0 <= n <= 10 or root.is_symlink():
        return Response(status_code=404)
    path = root/f"{key}-{n}.jpg"
    if not path.is_file() or path.is_symlink():
        return Response(status_code=404)
    return FileResponse(path,media_type="image/jpeg")


def video(request):
    key, n = request.path_params["key"], request.path_params["n"]
    if not KEY.fullmatch(key) or not 1<=n<=10:
        return Response(status_code=404)
    folder = OUT/key
    clips = load(folder/"episode.json",{}).get("clips",[])
    if folder.is_symlink() or n>len(clips):
        return Response(status_code=404)
    path = folder/clips[n-1]["file"]
    if path.is_symlink() or path.parent!=folder or path.suffix!=".mp4" or not path.is_file():
        return Response(status_code=404)
    return FileResponse(path,media_type="video/mp4")


def action(request):
    name, value = request.path_params["name"], request.path_params["value"]
    if request.headers.get("x-afterframe")!="console" or request.headers.get("sec-fetch-site","same-origin")!="same-origin":
        return Response(status_code=403)
    if name in PAUSES and value in ("pause","resume"):
        if value=="pause":
            write(PAUSES[name], True)
        else:
            PAUSES[name].unlink(missing_ok=True)
        t.event(name.title()+(" paused" if value=="pause" else " resumed"))
    elif name=="retry" and KEY.fullmatch(value):
        if (OUT/value).exists() or (EXCHANGE/value).is_symlink():
            return Response(status_code=409)
        for marker in (STATE/f"{value}.error.json", EXCHANGE/value/"analysis-error.json"):
            if marker.is_file():
                marker.unlink()
                t.event("Retry requested",value)
                break
        else:
            return Response(status_code=409)
    else:
        return Response(status_code=404)
    return Response(status_code=204)


def icon(request):
    return Response(status_code=204)


def asset(request):
    name = request.path_params.get("name","index.html")
    if name not in ("index.html","app.js","style.css"):
        return Response(status_code=404)
    return FileResponse(ASSETS/name)


app = Starlette(lifespan=startup,routes=[
    Route("/favicon.ico", icon), Route("/",asset), Route("/api/state",snapshot), Route("/api/logs",logs),
    Route("/diagnostics",diagnostics), Route("/preview/{key}/{n:int}",preview), Route("/video/{key}/{n:int}",video),
    Route("/api/{name}/{value}",action,methods=["POST"]), Route("/{name}",asset)])


async def access(request,call_next):
    try:
        password=PASSWORD.read_bytes().strip()
    except OSError:
        password=b""
    if len(password)<16:
        return Response("Set a dashboard password of 16 or more characters on the NAS.",503)
    expected=b"Basic "+base64.b64encode(b"admin:"+password)
    if not hmac.compare_digest(request.headers.get("authorization","").encode(),expected):
        return Response(status_code=401,headers={"WWW-Authenticate":'Basic realm="Afterframe"'})
    try:
        response=await call_next(request)
    except Exception as exc:
        t.failure("Dashboard request failed",exc)
        return Response(status_code=500)
    cache = "private, max-age=120" if request.url.path.startswith("/preview/") and response.status_code == 200 else "no-store"
    response.headers.update({"Cache-Control":cache,"X-Content-Type-Options":"nosniff",
                             "Content-Security-Policy":"default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"})
    return response


app.add_middleware(BaseHTTPMiddleware, dispatch=access)
