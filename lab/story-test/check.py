"""Let a local vision model look at every take, and keep the best one for each picture."""
import base64, io, json, os, shutil, sys, time, urllib.request
from PIL import Image
from report import DATA, load, save, say
from story import DESIGNS, PROP_CHECK, SCENES

URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
# Best first. The second one also runs on older Ollama versions.
MODELS = ("qwen3-vl:8b-instruct", "qwen2.5vl:7b")
FLAGS = {
    "wrong_object": "the plant bulb is missing, or is drawn as a light bulb, lamp, flame, candle or glowing food",
    "missing_mouth": "any character whose face is visible has no mouth",
    "bad_hands": "a cup, paper, tulip or tool floats, is held by the wrong end, passes through a hand, or a character has more than two arms",
    "modern_object": "there is a car, electric light, light bulb, phone, screen or other thing from after 1700",
    "clones": "two or more characters look identical, with the same clothes",
    "text": "there are letters, numbers or scribbled writing",
}
WEIGHTS = dict(wrong_object=5, missing_mouth=3, bad_hands=3, modern_object=4, clones=1, text=2)
# A picture with one of these is redrawn.
SERIOUS = ("wrong_object", "missing_mouth", "bad_hands", "modern_object")


def ask(path, wanted, flags):
    im = Image.open(path).convert("RGB")
    raw = io.BytesIO()
    im.save(raw, "JPEG", quality=92)
    question = ("You check pictures for a cartoon about Holland in 1637. Look closely at every face, every hand and every object. Keep your notes short.\n"
                f"The picture should show: {wanted}.\nFirst list each character and what its mouth looks like, then what each hand holds, then the objects. "
                "Then answer true or false for each problem:\n" + "\n".join(f"- {k}: {v}" for k, v in flags.items()) +
                "\nmatch is 0 to 10, how well the picture shows what it should.")
    schema = dict(type="object", required=["seen", *flags, "match"],
                  properties=dict(seen=dict(type="string"), **{k: dict(type="boolean") for k in flags}, match=dict(type="integer", minimum=0, maximum=10)))
    body = dict(model=load("checker")["model"], stream=False, format=schema, keep_alive="10m", options=dict(temperature=0, num_predict=1100, num_ctx=6144),
                messages=[dict(role="user", content=question, images=[base64.b64encode(raw.getvalue()).decode()])])
    req = urllib.request.Request(URL + "/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(json.load(r)["message"]["content"])


def score(answer, flags):
    problems = [k for k in flags if answer[k]]
    return dict(score=answer["match"] - sum(WEIGHTS[k] for k in problems), problems=problems, seen=answer["seen"][:600],
                ok=answer["match"] >= 6 and not any(k in SERIOUS for k in problems))


def pull():
    for model in MODELS:
        say(f"Downloading {model}")
        try:
            req = urllib.request.Request(URL + "/api/pull", json.dumps(dict(model=model, stream=True)).encode())
            with urllib.request.urlopen(req, timeout=600) as r:
                for line in r:
                    state = json.loads(line)
                    if "error" in state:
                        raise RuntimeError(state["error"])
            save("checker", dict(model=model))
            return
        except (OSError, RuntimeError) as e:
            say(f"{model} could not be downloaded: {' '.join(str(e).split())[:200]}")
    raise SystemExit("No model to check pictures with")


def jobs(stage):
    if stage == "sheets":
        flags = {k: FLAGS[k] for k in ("missing_mouth", "text")}
        for d in DESIGNS:
            yield f"{d}/sheet", "the same stick figure character three times side by side, smiling, frowning and surprised", flags
        yield "prop/root", PROP_CHECK, {"wrong_object": FLAGS["wrong_object"], "text": FLAGS["text"]}
        return
    for d in DESIGNS:
        for i, scene in enumerate(SCENES, 1):
            flags = {k: v for k, v in FLAGS.items() if k != "wrong_object" or scene.get("root")}
            yield f"{d}/{i:02}", scene["need"], flags


def main(stage):
    picks = load("picks")
    started, looked = time.monotonic(), 0
    for key, wanted, flags in jobs(stage):
        pick = picks.setdefault(key, dict(scores=[]))
        while (path := DATA / "takes" / f"{key}-{len(pick['scores']) + 1}.png").exists():
            try:
                pick["scores"].append(score(ask(path, wanted, flags), flags))
            except (ValueError, KeyError) as e:
                pick["scores"].append(dict(score=-20, problems=["not checked"], seen=str(e)[:200], ok=False))
            looked += 1
        if not pick["scores"]:
            continue
        best = max(range(len(pick["scores"])), key=lambda n: pick["scores"][n]["score"])
        pick.update(best=best + 1, ok=pick["scores"][best]["ok"])
        target = DATA / "images" / f"{key}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(DATA / "takes" / f"{key}-{best + 1}.png", target)
        save("picks", picks)
    if looked:
        bad = sum(not picks[k]["ok"] for k, *_ in jobs(stage) if k in picks)
        say(f"Checked {looked} pictures, {(time.monotonic() - started) / looked:.0f} s each. {bad} still have no take without a mistake.")


if __name__ == "__main__":
    pull() if sys.argv[1] == "pull" else main(sys.argv[1])
