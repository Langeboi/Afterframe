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
    images, voices = load("images"), load("voices")
    e = html.escape
    out = []
    videos = [("qwen-ryan-pompom", "Qwen3-TTS, Ryan"), ("qwen-aiden-pompom", "Qwen3-TTS, Aiden"), ("kokoro-pompom", "Kokoro, Michael"),
              ("qwen-ryan-cloud", "Cloud bodies, Ryan"), ("qwen-ryan-fuzzy", "Fuzzy hair, Ryan")]
    ready = [(f, n) for f, n in videos if (web / f"{f}.mp4").exists()]
    if ready:
        out.append("<h2>Videos</h2><p>The first three have the same pictures, so you can compare the voices.</p><div class=grid>" + "".join(
            f"<figure><video controls preload=metadata src='{f}.mp4'></video><figcaption>{e(n)}</figcaption></figure>" for f, n in ready) + "</div>")
    for key, name in [*((k, v["name"]) for k, v in DESIGNS.items()), ("bigger", "Bigger image model, no character sheet")]:
        if (web / f"{key}.jpg").exists():
            out.append(f"<h2>{e(name)}</h2><img src='{key}.jpg' alt='{e(name)}'>")
    rows = []
    for model, name in (("klein", "FLUX.2 klein 4B"), ("z-image", "Z-Image Turbo 6B (bigger)")):
        # The first image of a run also loads the model, so leave it out of the average.
        every = [v for v in images.values() if v["model"] == model]
        t = [v["seconds"] for v in every][1:] or [v["seconds"] for v in every]
        if t:
            mid = statistics.median(t)
            rows.append(f"<tr><td>{name}<td>{mid:.0f} s<td>{mid*220/3600:.1f} hours<td>{max(v['vram'] for v in every)/1024:.1f} GB</tr>")
    if rows:
        out.append("<h2>Image speed</h2><table><tr><th>Model<th>Per image<th>220 images<th>Most GPU memory used</tr>" + "".join(rows) + "</table>")
    if voices:
        out.append("<h2>Voice speed</h2><table><tr><th>Voice<th>Speech<th>Time to make<th>Ran on</tr>" + "".join(
            f"<tr><td>{e(v['name'])}<td>{v['duration']:.0f} s<td>{v['seconds']:.0f} s<td>{e(v['where'])}</tr>" for v in voices.values()) + "</table>")
    log = (DATA / "progress.log").read_text() if (DATA / "progress.log").exists() else ""
    refresh = "<meta http-equiv=refresh content=20>" if state == "running" else ""
    title = {"running": "The test is running", "done": "The test is finished"}.get(state, "The test stopped early")
    (web / "index.html").write_text(f"""<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width">{refresh}
<title>Tulip style test</title><style>body{{font:17px/1.5 system-ui;margin:32px auto;max-width:1180px;padding:0 20px;background:#faf6ec;color:#221e1b}}
img,video{{width:100%;border-radius:8px}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:20px}}figure{{margin:0}}
td,th{{text-align:left;padding:6px 22px 6px 0}}pre{{background:#fff;padding:14px;overflow:auto;font-size:14px}}</style>
<h1>{title}</h1>{''.join(out)}<h2>Script</h2><p>{e(NARRATION)}</p><h2>Progress</h2><pre>{e(chr(10).join(log.splitlines()[-60:]))}</pre></html>""")


if __name__ == "__main__":
    page(sys.argv[1] if len(sys.argv) > 1 else None)
