"""Write a long video with the local language model: facts, outline, lines, characters and picture descriptions.

Every step is one small question with a fixed answer format, because a model that fits this server loses track in a long
one. Results are saved as they arrive, so a stopped run continues and the page fills up while it works."""
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

import longform as lf
from common import LARGE_MODELS, generate, without_thinking
import resources
import worker

WIKI = "https://en.wikipedia.org/w/api.php?"
STYLE = ("You write narration for documentary videos that tell true stories from history and finance to a curious general audience. "
         "Write spoken English: short, clear, concrete sentences in the past tense, with people, places, numbers and turning points. "
         "Be vivid and a little wry. Never use headings, bullet points, stage directions, emojis or phrases like 'in this video'.")


DRAMA_STYLE = ("You work on realistic films about invented adults: romances, dramas, betrayals and family secrets. You write plain spoken English and describe only what a camera can see. "
               "Never use names or looks of real people. Keep every scene suitable for a general audience: no nudity, no sexual content, no gore.")


PACE = "three or four lines in a row share one picture, so they stay with one moment and mention things and gestures that can be seen in it"
used = set()   # Models that may still be in memory.


class NoWriter(ValueError):
    """The language model cannot be used. The message says what to do."""


def text_schema(**kinds):
    text, many = {"type": "string"}, {"type": "array", "items": {"type": "string"}}
    simple = {"text": text, "list": many, "number": {"type": "integer"}}
    fields = {k: simple[v] if isinstance(v, str) else v for k, v in kinds.items()}
    return {"type": "object", "properties": fields, "required": list(fields)}


def rows(**kinds):
    return {"type": "array", "items": text_schema(**kinds)}


def model(story):
    wanted = story["settings"]["writer"]
    if wanted != "auto":
        return wanted
    # A script is written once and read closely, so a slower and better model is worth the wait when memory allows it.
    if resources.PROFILE.get("llm") in LARGE_MODELS:
        return resources.PROFILE["llm"]
    if resources.PROFILE.get("memory", 0) >= 20000:
        return "qwen3:14b"
    return resources.PROFILE.get("llm")


def ready(name, note):
    if not name:
        raise NoWriter("No language model fits this server. Paste your own script and describe the pictures yourself.")
    try:
        with urllib.request.urlopen(worker.HOST+"/api/tags", timeout=5) as r:
            if any(m["name"] == name for m in json.load(r)["models"]):
                return
        if not worker.SETTINGS.get("pull", True):
            raise NoWriter(f"{name} is not downloaded. Turn on System, Download missing local models.")
        note(f"Downloading {name} for the script")
        if not worker.pull(name):
            raise NoWriter(f"{name} could not be downloaded.")
    except OSError as exc:
        raise NoWriter(f"The language model did not answer. {str(exc)[:200]}") from exc


def release(name):
    if not name:
        return
    try:
        body = json.dumps({"model": name, "keep_alive": 0}).encode()
        urllib.request.urlopen(worker.HOST+"/api/generate", body, timeout=30).close()
    except OSError:
        pass


def ask(name, prompt, schema, tokens=1500, warmth=.6, style=STYLE):
    used.add(name)
    payload = without_thinking({"model": name, "format": schema, "stream": False, "prompt": prompt, "system": style,
                                "options": {"temperature": warmth, "num_ctx": 8192, "num_predict": tokens, "num_thread": resources.PROFILE.get("threads", 2)}})
    if os.getenv("CPU_ONLY") == "1":
        payload["options"]["num_gpu"] = 0
    for attempt in range(3):
        req = urllib.request.Request(worker.HOST+"/api/generate", json.dumps(payload).encode(), {"Content-Type": "application/json"})
        try:
            answer = json.loads(generate(req, 3600 if name in LARGE_MODELS else 900))
            if not isinstance(answer, dict) or not set(schema["required"]) <= set(answer):
                raise ValueError("Incomplete answer")
            return answer
        except ValueError:   # Cut off or malformed. A little more variation usually helps.
            payload["options"]["temperature"] = min(1, warmth+.2*(attempt+1))
            payload["options"]["num_predict"] = int(tokens*1.6)
    raise ValueError("The language model gave no usable answer three times. Try again or choose a larger one.")


def tidy(value, limit):
    value = re.sub(r"\s+", " ", re.sub(r"[*_#<>{}\\\[\]]", "", str(value))).strip().strip("\"“”")
    return value if len(value) <= limit else value[:limit].rsplit(" ", 1)[0]


def wiki(**query):
    url = WIKI+urllib.parse.urlencode(dict(query, action="query", format="json", formatversion=2))
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Afterframe/1.0 (self-hosted story tool)"}), timeout=20) as r:
        return json.load(r)["query"]


def look_up(name, topic):
    """Up to three Wikipedia articles about the topic."""
    titles = ask(name, f"Which three English Wikipedia articles would best cover this story? Give their exact titles.\nStory: {topic}",
                 text_schema(titles="list"), 200, .2)["titles"][:3]
    found = []
    for title in [topic[:200], *titles]:
        hits = wiki(list="search", srsearch=tidy(title, 200), srlimit=1)["search"]
        if hits and hits[0]["title"] not in [f["title"] for f in found]:
            page = wiki(prop="extracts", explaintext=1, titles=hits[0]["title"], redirects=1)["pages"][0]
            if page.get("extract"):
                found.append(dict(title=page["title"], url="https://en.wikipedia.org/wiki/"+urllib.parse.quote(page["title"].replace(" ", "_")), text=page["extract"]))
    # The search for the whole topic goes first and can be off target, so the model's own choices win when there are enough.
    return found[-3:]


def collect_facts(name, topic, source, room, check, note):
    """Turn long notes into a list short enough to stay in the model's memory while it writes."""
    parts = [source[i:i+9000] for i in range(0, min(len(source), 45000), 9000)]
    facts = []
    for n, part in enumerate(parts, 1):
        check()
        note(f"Reading the notes · {n} of {len(parts)}")
        got = ask(name, f"Story: {topic}\n\nList the 12 facts in the text below that matter most for this story: names, dates, amounts, places, causes and surprising details. "
                        f"Copy numbers exactly. Each fact is one short sentence. Leave out anything that is not about the story.\n\nText:\n{part}",
                  text_schema(facts="list"), 1100, .1)["facts"]
        facts += [tidy(f, 220) for f in got if tidy(f, 220)]
    result, size = [], 0
    for fact in dict.fromkeys(facts):
        size += len(fact)+3
        if size > room:
            break
        result.append("- "+fact)
    return "\n".join(result)


def script(state, sid, note, check):
    """Write or finish the whole script. Pictures and recordings of an earlier script stay available through "before"."""
    story = lf.load(state, sid)
    name = model(story)
    ready(name, note)
    minutes, topic = story["settings"]["minutes"], story["topic"] or story["title"]
    draft = story["draft"]
    if not draft:
        note("Collecting facts")
        sources, extra = [], ""
        if story["settings"]["lookup"] == "on" and not story["facts"]:
            try:
                articles = look_up(name, topic)
                sources = [dict(title=a["title"], url=a["url"]) for a in articles]
                extra = "\n\n".join(a["text"][:18000] for a in articles)
            except (OSError, KeyError, ValueError, IndexError):
                note("Wikipedia did not answer. Continuing with your notes")
        facts = story["facts"]
        material = (story["notes"]+"\n\n"+extra).strip()
        if material and not facts:
            facts = collect_facts(name, topic, material, 6000, check, note)
        check()
        note("Planning the chapters")
        wanted = max(1, min(9, round(minutes/1.7)))
        plan = ask(name, f"Plan a {minutes} minute narrated video.\nStory: {topic}\n\nFacts you may use:\n{facts or '(none given, use only what you are sure of)'}\n\n"
                         f"Give a title of at most 70 characters, and exactly {wanted} chapters that tell the story in order. The first chapter opens in the middle of the most striking moment. "
                         "The last one says what it means today. Each chapter has a short title and 3 to 5 beats. A beat is one sentence with the concrete event or idea to tell. No beat is used twice.",
                   text_schema(title="text", chapters=rows(title="text", beats="list")), 2200)
        chapters = [dict(title=tidy(c["title"], 80), beats=[tidy(b, 260) for b in c["beats"][:6]]) for c in plan["chapters"][:wanted+1] if c.get("beats")]
        if not chapters:
            raise ValueError("The language model planned no chapters. Try again or choose a larger one.")
        with lf.editing(state, sid) as story:
            if story["scenes"]:
                story["before"] = {k: story[k] for k in lf.KEPT}
            story.update(scenes=[], cast=[], sheets=[], sheet=0, publish=dict(title="", description=""), facts=story["facts"] or facts, draft=dict(chapters=chapters, done=0))
            if sources:
                story["sources"] = sources
            if story["title"] == story["topic"][:80]:
                story["title"] = tidy(plan["title"], 100) or story["title"]
            draft = story["draft"]
    chapters = draft["chapters"]
    words = max(60, round(minutes*lf.WORDS_PER_MINUTE/len(chapters)))
    outline = "\n".join(f"{n}. {c['title']}" for n, c in enumerate(chapters, 1))
    for n in range(draft["done"], len(chapters)):
        check()
        chapter = chapters[n]
        note(f"Writing chapter {n+1} of {len(chapters)}")
        story = lf.load(state, sid)
        lines, recent = [], [s["line"] for s in story["scenes"][-4:]]
        for attempt in range(4):
            written = sum(len(x.split()) for x in lines)
            if written >= words*.85:
                break
            check()
            left = words-written
            place = ("This is the opening. The first line must make people stop and listen." if n == 0 else "This is the ending. Finish with one thought that stays with people." if n+1 == len(chapters) else "")
            answer = ask(name, f"Story: {topic}\n\nAll chapters:\n{outline}\n\nFacts you may use. Do not invent names, numbers or quotes:\n{story['facts'] or '(use only what you are sure of)'}\n\n"
                               f"Write chapter {n+1}, \"{chapter['title']}\". Cover these beats in order:\n"+"\n".join("- "+b for b in chapter["beats"])+
                               f"\n{place}\n"+("The narration so far ended with:\n"+"\n".join((recent+lines)[-5:])+"\nContinue from there without repeating it.\n" if recent or lines else "")+
                               f"\nWrite about {left} words as {max(3, round(left/15))} lines. Each line is one or two complete sentences with 8 to 22 words, and {PACE if story['settings']['hold'] else 'has something new to look at, because every line gets its own picture'}.",
                         text_schema(lines="list"), int(left*3)+500)
            known = {re.sub(r"\W", "", x).casefold() for x in [s["line"] for s in story["scenes"]]+lines}
            fresh = []
            for value in answer["lines"]:
                for _, piece in lf.pieces(tidy(value, 1200)):
                    key = re.sub(r"\W", "", piece).casefold()
                    if key and key not in known:
                        known.add(key)
                        fresh.append(piece[:600])
            if not fresh:
                break
            lines += fresh
        if not lines:
            raise ValueError(f"The language model wrote nothing for chapter {n+1}. Try again or choose a larger one.")
        with lf.editing(state, sid) as story:
            for line in lines[:lf.SCENE_LIMIT-len(story["scenes"])]:
                story["scenes"].append(lf.scene(story, line, chapter=chapter["title"]))
            story["draft"]["done"] = n+1
    with lf.editing(state, sid) as story:
        story["draft"] = None
    describe(state, sid, note, check)


def describe(state, sid, note, check, scenes=None):
    """Everything between the words and the pictures: characters, shots, doubts and the video text. Fills only what is missing."""
    story = lf.load(state, sid)
    name = model(story)
    ready(name, note)
    fresh = not any(s["shot"] for s in story["scenes"])
    if not story["cast"] and fresh:
        check()
        cast(state, sid, name, note)
    if fresh and not any(s["hold"] for s in story["scenes"]):
        with lf.editing(state, sid) as story:
            lf.share(story)
    shots(state, sid, name, note, check, scenes)
    if scenes is None:
        doubts(state, sid, name, note, check)
        if not lf.load(state, sid)["publish"]["title"]:
            check()
            publish(state, sid, name, note)


def whole(story, limit=9000):
    """The script, thinned out evenly when it is too long for one question."""
    lines = [s["line"] for s in story["scenes"]]
    keep = min(1, limit/max(1, sum(len(x)+1 for x in lines)))
    return "\n".join(x for n, x in enumerate(lines) if int((n+1)*keep) > int(n*keep))


def cast(state, sid, name, note):
    note("Choosing the characters")
    story = lf.load(state, sid)
    if story["settings"]["kind"] == "drama":
        return drama_cast(state, sid, name, story)
    answer = ask(name, f"This is the narration of an illustrated video:\n{whole(story)}\n\nPrepare the drawings.\n"
                       "world: two sentences about the place and period: buildings, streets, furniture, light, transport and tools that are right for the year.\n"
                       "people: the 2 to 5 characters who appear most often. When the story has few named people, add typical ones, such as a merchant or a clerk. For each, a short name as used in the text, "
                       "and looks: hair colour and style, beard, hat, and every piece of clothing with colour and material, exactly right for the period, their job and their wealth. "
                       "Make them easy to tell apart. Do not describe the face or the body.\n"
                       "objects: 0 to 3 objects that matter in the story and appear several times, above all those that are easy to misunderstand. For each, a short name and looks: what it is, shape, material, "
                       "colour and size. For example, a tulip bulb is 'a brown onion-shaped plant root with dry papery skin and a short green sprout'.",
                 text_schema(world="text", people=rows(name="text", looks="text"), objects=rows(name="text", looks="text")), 1800, .4)
    with lf.editing(state, sid) as story:
        if not story["settings"]["world"]:
            story["settings"]["world"] = tidy(answer["world"], 900)
        for kind, members in (("person", answer["people"][:5]), ("thing", answer["objects"][:3])):
            for m in members:
                label, looks = tidy(m["name"], 40), tidy(m["looks"], 600)
                label = re.sub(r"^(the|a|an) ", "", label, flags=re.I)
                if label and looks and label.casefold() not in [c["name"].casefold() for c in story["cast"]]:
                    story["cast"].append(lf.member(story, kind, label, looks))


def drama_cast(state, sid, name, story):
    import longform_drama
    plan = story["plot"]
    answer = ask(name, (f"This is the plan of a realistic film with invented people:\n{longform_drama.outline(plan)}\n\nPlaces in the plan: {', '.join(dict.fromkeys(c['place'] for c in plan['cards']))[:900]}\n\n" if plan else
                        f"This is the script of a realistic film with invented people:\n{whole(story)}\n\n")+"Prepare the casting and the locations.\n"
                       "world: two sentences about the town, the season and the time in which it happens.\n"
                       "people: the 2 to 6 people who are seen, all of them adults. For each, the name used in the script, face and clothes.\n"
                       "face: a man or a woman and the age, then hair colour, length and style, eye colour, skin, the shape of the face and the nose. "
                       "Give everyone a clearly different age, hair colour and face shape, also within a family.\n"
                       "marks: for one or two of the people one small lasting mark that everybody would notice, with its exact place, such as 'a small scar through the left eyebrow'. Empty for the others.\n"
                       "clothes: one outfit with colours and materials that the person wears in the whole film. No two people share a main colour.\n"
                       "voice: how the person sounds, in 15 to 30 words: a man or a woman, the age, high or low, warm or sharp, fast or slow, the accent and the temper. No two voices alike.\n"
                       "places: the 1 to 4 locations that return. For each, a short name and looks: size, walls, furniture, windows, lamps, and what is left and right.\n"
                       "objects: 0 to 2 objects that matter in the plot and return, such as a letter or a ring, with a short name and looks.",
                 text_schema(world="text", people=rows(name="text", face="text", marks="text", clothes="text", voice="text"), places=rows(name="text", looks="text"), objects=rows(name="text", looks="text")), 3000, .5, DRAMA_STYLE)
    with lf.editing(state, sid) as story:
        if not story["settings"]["world"]:
            story["settings"]["world"] = tidy(answer["world"], 900)
        found = [("person", m["name"], m["clothes"], m["face"], m["voice"], m["marks"]) for m in answer["people"][:6]]
        found += [("place", m["name"], m["looks"], "", "", "") for m in answer["places"][:4]]+[("thing", m["name"], m["looks"], "", "", "") for m in answer["objects"][:2]]
        for kind, label, looks, face, voice, marks in found:
            label, looks = re.sub(r"^(a|an) ", "", tidy(label, 40), flags=re.I), tidy(looks, 600)
            if label and looks and (face or kind != "person") and label.casefold() not in [c["name"].casefold() for c in story["cast"]]:
                story["cast"].append(lf.member(story, kind, label, looks, tidy(face, 600), tidy(voice, 500), "" if tidy(marks, 200).strip(". ").casefold() in ("none", "no", "empty", "n/a") else tidy(marks, 200)))
        people = {c["name"].casefold(): c["id"] for c in story["cast"] if c["kind"] == "person"}
        if plan and not story["narrator"]:
            story["narrator"] = people.get(plan["narrator"].casefold(), "")
        # In a pasted script, "Clara: Who are you?" is a line that Clara speaks.
        for item in story["scenes"]:
            said = re.match(r"([^:]{1,40}):\s+(?=\S)", item["line"])
            if said and said[1].strip().casefold() in people:
                item.update(line=item["line"][said.end():], by=people[said[1].strip().casefold()])


HANDS = ("- Hands are where pictures go wrong. Leave them empty, resting, folded or out of the picture unless the line needs them. Things lie on a table rather than in a hand. A hand holds one simple thing at most, "
         "and then say exactly how and which way it faces, such as 'holds a closed menu upright against the chest with both hands, the cover towards us'.\n"
         "- Nobody touches door handles, keys, phones, instruments or cutlery. A door is already open, and a person stands in it.\n")
TOGETHER = ("- People in one picture are in the same moment and know it. Say for each of them where the eyes look, by name: 'Clara looks at Jonas, and Jonas looks up at her'. Turn their bodies and heads towards each other, "
            "in three-quarter view so that both faces can be seen. Someone who looks away does it for a reason that you name, such as shame, and the other one notices and watches.\n"
            "- When only one of two people shows the face, the shoulder or the back of the other is in front, and the eyes are on that person.\n")
DIRECTING = ("You direct a realistic film that is told in still photographs.",
             "- One frozen moment that shows the line. Start with the size of the shot: wide, medium, two-shot, close-up or extreme close-up. Then say who is where, what the hands do, where the eyes look, and the expression.\n"
             "- Prefer close-ups and medium shots with one person. At most 2 faces in a picture. When someone speaks to another person, show one of them, or an over-the-shoulder view.\n"
             "- Every third or fourth picture shows no face: a place, hands, an object that matters, or someone from behind. Say 'seen from behind' when the face is hidden.\n"
             +TOGETHER+HANDS+
             "- Use the exact names from the list, also for the place. Change the size and the angle from picture to picture, but keep the place and the light while a scene goes on.\n"
             "- No text, letters, numbers, screens with words, mirrors, split pictures or symbols. Do not describe clothes, hair, faces or the style of the photograph.\n",
             "who: the names from the list that are visible, including the place.\nlabel: empty.")
DRAWING = ("You direct an illustrated documentary.",
           "- One frozen moment that shows the line. Say where it is, who stands or sits where, what they do with their hands, and their expression.\n"
           "- At most 3 characters, called by their exact names from the list. A hand holds at most one thing, and it is a simple grip.\n"
           "- Name real objects that everyone can recognise. Fill the background with details from the period.\n- Change the place, the distance and the angle from picture to picture.\n"
           "- No text, letters, numbers, charts, split pictures or symbols. Do not describe clothes, hair or drawing style.\n",
           "who: the names from the list that are visible.\nlabel: usually empty. Only when the line introduces a new place or year, 1 to 4 words such as 'HAARLEM, 1637'.")


SHARED = ("- One frozen moment, 70 to 110 words, rich enough to stay on screen while all its lines are spoken. The camera moves slowly from one part of it to another.\n"
          "- Choose a moment that holds the heart of these lines: people in the middle of doing something, with the tension visible in their hands, eyes and distance. Put things from the lines into the same picture, "
          "such as an object on the table, an empty chair or a person behind a window. Nothing impossible at one time and in one place.\n"
          "- Say what is on the left, in the middle and on the right, and what is in front and behind. Give each part something worth looking at.\n")
SHARED_DRAMA = ("- Use a medium or medium-wide shot. At most 2 people show their face, both large, clearly lit and with some space between them. When nobody is there, fill the place with traces of what happened.\n"
                +TOGETHER+HANDS+
                "- Use the exact names from the list, also for the place. Change the angle and the distance from picture to picture, but keep the place and the light while a scene goes on.\n"
                "- No text, letters, numbers, screens with words, mirrors, split pictures or symbols. Do not describe clothes, hair, faces or the style of the photograph.\n")
SHARED_DRAWN = DRAWING[1].split("\n", 1)[1]
LOOKS = ("\nlooks: for every line of the picture in the same order, where the camera should be at the end of that line: whole, left, middle, right, or the name of a person whose face is visible. "
         "Follow the line: the speaker, the listener, or the thing that is mentioned. Change it from line to line, and use whole once or twice.")


def looking(story, value, who):
    """A place in the picture from the model's words. Anything unknown shows the whole picture."""
    value = str(value).strip().casefold()
    return next((c["id"] for c in story["cast"] if c["kind"] == "person" and c["id"] in who and c["name"].casefold() == value), value if value in lf.AREAS else "")


def shots(state, sid, name, note, check, scenes=None):
    story = lf.load(state, sid)
    todo = [s["id"] for s in lf.leads(story, scenes) if scenes or not s["shot"]]
    shared = any(s["hold"] for s in story["scenes"])
    size = 3 if shared else 6
    for start in range(0, len(todo), size):
        check()
        note(f"Describing the pictures · {start} of {len(todo)}")
        story = lf.load(state, sid)
        batch = [s for s in story["scenes"] if s["id"] in todo[start:start+size]]
        if not batch:
            continue
        first = story["scenes"].index(batch[0])
        names = {c["name"].casefold(): c["id"] for c in story["cast"]}
        listed = "\n".join(f"- {c['name']} ({dict(person='character', place='place', thing='object')[c['kind']]})" for c in story["cast"]) or "(none)"
        earlier = "\n".join("- "+s["shot"][:160] for s in lf.leads(dict(story, scenes=story["scenes"][:first]))[-3:] if s["shot"])
        drama = story["settings"]["kind"] == "drama"
        role, rules, fields = DIRECTING if drama else DRAWING
        told = {g[0]["id"]: g for g in lf.groups(story)}
        if shared:
            rules = SHARED+(SHARED_DRAMA if drama else SHARED_DRAWN)
            listing = "\n".join(f"{n}. "+" / ".join(f"{spoken(story, x)}{x['line']}" for x in told[s["id"]]) for n, s in enumerate(batch, 1))
        else:
            listing = "\n".join(f"{n}. {spoken(story, s)}{s['line']}" for n, s in enumerate(batch, 1))
        kinds = dict(number="number", shot="text", who="list", label="text", **(dict(looks="list") if shared else {}))
        answer = ask(name, f"{role} World: {story['settings']['world']}\n\nCharacters and objects:\n{listed}\n\n"+(f"The previous pictures:\n{earlier}\n\n" if earlier else "")+
                           ("Describe one picture for each number. All lines after a number are told over that one picture, and a slash separates them:\n" if shared else "Describe one picture for each numbered line:\n")+listing+
                           f"\n\nRules for shot{'' if shared else ', in 45 to 80 words'}:\n{rules}{fields}{LOOKS if shared else ''}",
                     text_schema(pictures=rows(**kinds)), 2600, .6, DRAMA_STYLE if drama else STYLE)
        with lf.editing(state, sid) as story:
            for got in answer["pictures"]:
                item = next((s for s in story["scenes"] if 1 <= got["number"] <= len(batch) and s["id"] == batch[got["number"]-1]["id"]), None)
                shot = tidy(got["shot"], 1400)
                if item is None or not shot or (not scenes and item["shot"]):
                    continue
                mentioned = {names[w.casefold()] for w in got["who"] if w.casefold() in names}
                mentioned |= {i for w, i in names.items() if re.search(rf"\b{re.escape(w)}\b", shot.casefold())}
                item.update(shot=shot, who=[c["id"] for c in story["cast"] if c["id"] in mentioned])
                item["ok"]["picture"] = False
                lines = next(g for g in lf.groups(story) if g[0] is item) if shared and not item["hold"] else []
                for one, look in zip(lines, [*(got.get("looks") or []), *[""]*len(lines)] if lines else []):
                    one["focus"] = looking(story, look, item["who"])
                if not item["label"]:
                    item["label"] = tidy(got["label"], 40).upper()
        # The model sometimes skips a number. Those lines get their own question once.
        if scenes is None:
            todo += [s["id"] for s in lf.leads(lf.load(state, sid)) if not s["shot"] and s["id"] in todo[start:start+size] and todo.count(s["id"]) < 2]


def spoken(story, item):
    who = next((c["name"] for c in story["cast"] if c["id"] == item["by"]), "")
    return f"({who} says) " if who else ""


def share(state, sid, note, check):
    """Spread the lines over pictures again and describe the pictures that changed."""
    with lf.editing(state, sid) as story:
        before = {g[0]["id"]: [s["id"] for s in g] for g in lf.groups(story)}
        camera = {s["id"]: s["focus"] for s in story["scenes"]}
        lf.share(story)
        for group in lf.groups(story):
            if before.get(group[0]["id"]) == [s["id"] for s in group]:
                for item in group:
                    item["focus"] = camera[item["id"]]
            else:
                # An empty description also tells a run that was cut off what is left to do.
                group[0].update(shot="", who=[])
                group[0]["ok"]["picture"] = False
    describe(state, sid, note, check)


def doubts(state, sid, name, note, check):
    """Point out lines whose names or numbers are not in the facts, or that break the plot. A hint for the reviewer, never a correction."""
    import longform_drama
    story = lf.load(state, sid)
    drama = story["settings"]["kind"] == "drama"
    if not (story["plot"] if drama else story["facts"]):
        return
    for start in range(0, len(story["scenes"]), 12):
        check()
        note("Checking the script against the plot" if drama else "Checking facts", start, len(story["scenes"]))
        batch = story["scenes"][start:start+12]
        lines = "\n".join(f"{n}. {spoken(story, s)}{s['line']}" for n, s in enumerate(batch, 1))
        if drama:
            question = (f"{longform_drama.outline(story['plot'])}\n\nLines from the scene \"{batch[0]['chapter']}\" and after it:\n{lines}\n\nWhich lines contradict the plan: a wrong name, age, relation, place or event, "
                        "or a person who says something that they cannot know? Lies that fit what a person hides are fine. Mood and small details are fine. ")
        else:
            question = (f"Facts:\n{story['facts']}\n\nLines:\n{lines}\n\nWhich lines state a specific name, date, number, quote or event that contradicts the facts or is not supported by them? General remarks and mood are fine. ")
        found = ask(name, question+"For each such line, give its number and the reason in at most 15 words. Give an empty list when all are fine.",
                    text_schema(doubts=rows(number="number", reason="text")), 700, .1, DRAMA_STYLE if drama else STYLE)["doubts"]
        with lf.editing(state, sid) as story:
            for item, old in ((s, b) for b in batch for s in story["scenes"] if s["id"] == b["id"] and s["line"] == b["line"]):
                reason = next((tidy(d["reason"], 160) for d in found if d["number"] == batch.index(old)+1), "")
                item["doubt"] = reason


def recheck(state, sid, note, check):
    name = model(lf.load(state, sid))
    ready(name, note)
    doubts(state, sid, name, note, check)


def publish(state, sid, name, note):
    note("Writing the title and description")
    story = lf.load(state, sid)
    answer = ask(name, f"Narration of a video:\n{whole(story, 6000)}\n\nWrite a YouTube title of at most 80 characters that is specific, true and makes people curious, without capitals for emphasis. "
                       "Then a description of 60 to 110 words that says what the story is about without giving away the ending.", text_schema(title="text", description="text"), 500, .6,
                 DRAMA_STYLE if story["settings"]["kind"] == "drama" else STYLE)
    with lf.editing(state, sid) as story:
        story["publish"] = dict(title=tidy(answer["title"], 100), description=tidy(answer["description"], 1500))


def rewrite(state, sid, scene, instruction, note):
    story = lf.load(state, sid)
    name = model(story)
    ready(name, note)
    item = lf.find(story["scenes"], scene)
    n = story["scenes"].index(item)
    around = "\n".join(("> " if s is item else "  ")+s["line"] for s in story["scenes"][max(0, n-3):n+4])
    answer = ask(name, f"Part of a narration. The line to change starts with >.\n{around}\n\n{'The film: '+story['plot']['logline'] if story['plot'] else 'Facts:'+chr(10)+(story['facts'][:3000] or '(none)')}\n\nRewrite only that line. Instruction: {instruction}\n"
                       "Keep it 8 to 25 words, unless the instruction says otherwise. It must fit between its neighbours.", text_schema(line="text"), 300, .6, DRAMA_STYLE if story["settings"]["kind"] == "drama" else STYLE)
    line = tidy(answer["line"], 600)
    if not line:
        raise ValueError("The language model returned an empty line.")
    with lf.editing(state, sid) as story:
        lf.edit_scene(story, scene, dict(line=line, say=""))
