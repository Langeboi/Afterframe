"""Shared notes, plus the results page."""
import html, json, os, statistics, sys, time
from pathlib import Path

DATA = Path(os.getenv("STORY_DATA", "/data"))


def load(name):
    path = DATA / f"{name}.json"
    return json.loads(path.read_text()) if path.exists() else {}


def save(name, value):
    part = DATA / f"{name}.json.part"
    part.write_text(json.dumps(value, indent=1))
    part.replace(DATA / f"{name}.json")


def say(text):
    line = f"{time.strftime('%H:%M:%S')}  {text}"
    print(line, flush=True)
    with open(DATA / "progress.log", "a") as f:
        f.write(line + "\n")
    page()


def page(state=None):
    from story import DESIGNS, NARRATION
    web = DATA / "web"
    web.mkdir(parents=True, exist_ok=True)
    if state:
        (DATA / "state").write_text(state)
    state = (DATA / "state").read_text() if (DATA / "state").exists() else "running"
    images, picks, lineup = load("images"), load("picks"), load("lineup")
    e = html.escape
    out = ["<p><a href='first/'>See the first test</a></p>"]
    if lineup:
        out.append("<h2>Voices</h2><p>All Qwen3-TTS, reading the same five lines.</p><div class=grid>" + "".join(
            f"<figure><audio controls preload=none src='voice-{k}.m4a' style='width:100%'></audio><figcaption>{e(v['name'])}</figcaption></figure>" for k, v in lineup.items()) + "</div>")
        made = [v for v in lineup.values() if v["where"]]
        if made:
            out.append(f"<p>On the {'graphics card' if made[0]['where'] == 'GPU' else 'processor'}, one second of speech took {statistics.median(v['seconds']/v['duration'] for v in made):.1f} seconds to make.</p>")
    for key, design in DESIGNS.items():
        body = ""
        if (web / f"qwen-ryan-{key}.mp4").exists():
            body += f"<video controls preload=metadata src='qwen-ryan-{key}.mp4'></video>"
        if (web / f"{key}.jpg").exists():
            body += f"<img src='{key}.jpg' alt='Character and scenes'>"
        if (web / f"{key}-takes.jpg").exists():
            left = [f"scene {k[-2:].lstrip('0')}: {', '.join(p['scores'][p['best']-1]['problems']).replace('_', ' ') or 'weak match'}"
                    for k, p in sorted(picks.items()) if k.startswith(key + "/") and not k.endswith("sheet") and not p["ok"]]
            body += (f"<p>{'The checker still sees mistakes in ' + e('; '.join(left)) + '.' if left else 'The checker found no serious mistakes in the chosen pictures.'}</p>"
                     f"<details><summary>All tries, with the chosen one in green</summary><img src='{key}-takes.jpg' alt='All tries'></details>")
        if body:
            out.append(f"<h2>{e(design['name'])}</h2>{body}")
    if (web / "root.jpg").exists():
        out.append("<h2>The tulip bulb the model copies</h2><img src='root.jpg' alt='Tulip bulb' style='max-width:420px'>")
    if images:
        t = [v["seconds"] for v in images.values() if v["references"]] or [v["seconds"] for v in images.values()]
        scenes = {k: p for k, p in picks.items() if not k.endswith(("sheet", "root"))}
        tries = sum(len(p["scores"]) for p in scenes.values()) / len(scenes) if scenes else 0
        out.append(f"<h2>Speed</h2><p>{statistics.median(t):.0f} seconds per try" + (f", {tries:.1f} tries per picture on average. Drawing 220 pictures would take about {statistics.median(t)*tries*220/3600:.1f} hours, plus checking." if tries else ".") + "</p>")
    log = (DATA / "progress.log").read_text() if (DATA / "progress.log").exists() else ""
    refresh = "<meta http-equiv=refresh content=20>" if state == "running" else ""
    title = {"running": "The test is running", "done": "The test is finished"}.get(state, "The test stopped early")
    (web / "index.html").write_text(f"""<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width">{refresh}
<title>Tulip style test 2</title><style>body{{font:17px/1.5 system-ui;margin:32px auto;max-width:1180px;padding:0 20px;background:#faf6ec;color:#221e1b}}
img,video{{width:100%;border-radius:8px;margin-bottom:12px}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:20px}}figure{{margin:0}}
td,th{{text-align:left;padding:6px 22px 6px 0}}pre{{background:#fff;padding:14px;overflow:auto;font-size:14px}}</style>
<h1>{title}</h1>{''.join(out)}<h2>Script</h2><p>{e(NARRATION)}</p><h2>Progress</h2><pre>{e(chr(10).join(log.splitlines()[-60:]))}</pre></html>""")


if __name__ == "__main__":
    page(sys.argv[1] if len(sys.argv) > 1 else None)
