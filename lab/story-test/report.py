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
    from story import DESIGNS, NARRATION, SCENES, STORIES, numbers
    web = DATA / "web"
    web.mkdir(parents=True, exist_ok=True)
    if state:
        (DATA / "state").write_text(state)
    state = (DATA / "state").read_text() if (DATA / "state").exists() else "running"
    images = load("images")
    e = html.escape
    out = ["<p>Earlier tests: <a href='third/'>third, blob people</a>, <a href='second/'>second, with all the voices</a>, <a href='first/'>first</a>.</p>"]
    for story, info in STORIES.items():
        if (web / f"{story}.jpg").exists():
            out.append(f"<h2>Characters: {e(info['name'])}</h2><img src='{story}.jpg' alt='The four characters'>")
    speeds = []
    for key, design in DESIGNS.items():
        times = [v["seconds"] for k, v in images.items() if k.startswith(key + "/")]
        if times:
            t = statistics.median(times)
            speeds.append(f"<tr><td>{e(design['name'])}<td>{t / 60:.1f} minutes<td>{t * 220 / 3600:.0f} hours<td>{max(v['vram'] for k, v in images.items() if k.startswith(key + '/')) / 1024:.1f} GB</tr>")
    if speeds:
        out.append("<h2>Speed</h2><table><tr><th>Model<th>Per picture<th>A 14 minute video (220 pictures, one try each)<th>Graphics memory</tr>" + "".join(speeds) + "</table>")
    if any((web / f"{key}-{i:02}.jpg").exists() for key in DESIGNS for i in numbers(key)):
        out.append("<h2>Same scene, different models</h2><a href='compare.jpg'><img src='compare.jpg' alt='All scenes side by side'></a>")
    for key, design in DESIGNS.items():
        body = f"<video controls preload=metadata src='qwen-ryan-{key}.mp4'></video>" if (web / f"qwen-ryan-{key}.mp4").exists() else ""
        for i in numbers(key):
            if (web / f"{key}-{i:02}.jpg").exists():
                other = f" <a href='{key}-{i:02}-other.jpg'>See the other try</a>" if (web / f"{key}-{i:02}-other.jpg").exists() else ""
                body += f"<figure><img loading=lazy src='{key}-{i:02}.jpg' alt='Scene {i}'><figcaption>{i}. {e(SCENES[i-1]['line'])}{other}</figcaption></figure>"
        if body:
            out.append(f"<h2>{e(design['name'])}</h2><p>{e(design['about'])}</p>{body}")
    log = (DATA / "progress.log").read_text() if (DATA / "progress.log").exists() else ""
    refresh = "<meta http-equiv=refresh content=20>" if state == "running" else ""
    title = {"running": "The test is running", "done": "The test is finished"}.get(state, "The test stopped early")
    (web / "index.html").write_text(f"""<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width">{refresh}
<title>Story style test 4</title><style>body{{font:17px/1.5 system-ui;margin:32px auto;max-width:1180px;padding:0 20px;background:#faf6ec;color:#221e1b}}
img,video{{width:100%;border-radius:8px;margin-bottom:12px}}figure{{margin:0 0 26px}}
td,th{{text-align:left;padding:6px 22px 6px 0}}pre{{background:#fff;padding:14px;overflow:auto;font-size:14px}}</style>
<h1>{title}</h1>{''.join(out)}<h2>Tulip script</h2><p>{e(NARRATION)}</p><h2>Progress</h2><pre>{e(chr(10).join(log.splitlines()[-60:]))}</pre></html>""")


if __name__ == "__main__":
    page(sys.argv[1] if len(sys.argv) > 1 else None)
