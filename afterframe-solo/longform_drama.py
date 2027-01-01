"""Plan and write an invented drama with the local language model.

A model of this size loses track of secrets. So the program keeps the books: it decides in which scene a clue is planted and
a twist is revealed, and tells the model for each scene what the audience may know by then."""
import json
import re

import longform as lf
import longform_writer as writer
from longform_writer import rows, text_schema, tidy

CARD_MINUTES = 1.3
ACTS = (("the beginning", "Introduce the people in action, show what the main character wants, and end with a decision that cannot be taken back."),
        ("the first half of the middle", "Attraction or trust grows while pressure rises. Everyone hides something, and small things do not add up."),
        ("the second half of the middle", "Trust breaks. The main character loses what mattered most and blames the wrong person."),
        ("the end", "The truth comes out, the main character makes a hard choice, and the last scene answers the first."))
TELLING = {
    "narrator": "One narrator tells everything in the past tense, also what people said. speaker is always \"Narrator\".",
    "both": "A narrator carries the story in the past tense, and in the strongest moments the characters speak their own lines. Between a third and a half of the lines are spoken by characters. "
            "speaker is \"Narrator\" or the exact name of a person in the scene.",
    "voices": "There is no narrator. Only the people in the scene speak, in the present. Their words must make clear where they are and what happens. speaker is the exact name of a person in the scene."}


def core_schema():
    return text_schema(title="text", logline="text", truth="text", narrator="text", ending="text", people=rows(name="text", role="text", wants="text", hides="text"),
                       twists=rows(reveal="text", clues="list"))


def schedule(twists, cards):
    """For every scene, which clues it plants and what it reveals. Each twist comes after its own clues, the last one near the end."""
    plan = [dict(clues=[], reveals=[]) for _ in range(cards)]
    for n, twist in enumerate(twists):
        share = .9 if len(twists) == 1 else .3+.62*n/(len(twists)-1)
        at = min(cards-1, max(1, round(share*(cards-1))))
        plan[at]["reveals"].append(twist["reveal"])
        for k, clue in enumerate(twist["clues"], 1):
            plan[min(at-1, round(at*k/(len(twist["clues"])+1)))]["clues"].append(clue)
    return plan


def plot(state, sid, note, check):
    """Make a plan to read and change. Nothing is written from it before it is approved."""
    story = lf.load(state, sid)
    name = writer.model(story)
    writer.ready(name, note)
    minutes, twists = story["settings"]["minutes"], 2 if story["settings"]["minutes"] < 10 else 3 if story["settings"]["minutes"] < 25 else 4
    note("Inventing the plot")
    idea = f"Idea: {story['topic'] or story['title']}\n"+(f"Notes from the author, which you must follow:\n{story['notes'][:5000]}\n" if story["notes"] else "")
    form = (f"title: 2 to 5 words that fit the film.\nlogline: the story in two sentences.\ntruth: what really happened before and behind the story, in the order it happened, including every secret. 120 to 180 words.\n"
            "people: 4 to 6 adults with ordinary first names that sound clearly different. role: age, work and relation to the others. wants: one concrete thing. hides: one concrete secret that affects somebody else.\n"
            f"twists: exactly {twists}, in the order the audience learns them. reveal: what comes out and who it hurts. Each twist makes the earlier scenes mean something else. "
            "clues: 2 small things that can be seen or heard earlier and seem harmless then, such as an object, a habit or a sentence.\n"
            "narrator: the name of the person who tells the story afterwards, or empty for someone outside it.\nending: what the main character chooses, what it costs, and the last image. 50 to 90 words.")
    plan = writer.ask(name, f"{idea}\nInvent the plot of a {minutes} minute film for an adult audience. It lives from feelings, secrets and choices, not from violence. "
                            f"Avoid evil twins, memory loss, dreams and coincidences that solve a problem.\n{form}", core_schema(), 2600, .9, writer.DRAMA_STYLE)
    check()
    note("Checking the plot")
    better = writer.ask(name, f"{idea}\nThis is a first plan:\n{json.dumps({k: plan[k] for k in core_schema()['properties']}, ensure_ascii=False)}\n\n"
                              "You are a strict script editor. Look for holes: a person who has no reason to act, a secret that somebody would have mentioned, a twist without visible clues, a twist that contradicts the truth, "
                              f"two people with the same function, and an ending that the twists do not lead to. Return the whole plan again with every hole repaired. Keep what works.\n{form}",
                        core_schema(), 2800, .4, writer.DRAMA_STYLE)
    people = [{k: tidy(p[k], n) for k, n in dict(name=40, role=160, wants=300, hides=300).items()} for p in better["people"][:6]]
    people = [p for p in people if p["name"]]
    turns = [dict(reveal=tidy(x["reveal"], 400), clues=[c for c in (tidy(c, 250) for c in x["clues"][:3]) if c]) for x in better["twists"][:6]]
    turns = [x for x in turns if x["reveal"]]
    if len(people) < 2 or not turns:
        raise ValueError("The language model planned no usable plot. Try again or choose a larger one.")
    base = dict(logline=tidy(better["logline"], 400), truth=tidy(better["truth"], 1500), ending=tidy(better["ending"], 900), people=people, twists=turns, cards=[], ok=False,
                narrator=next((p["name"] for p in people if p["name"].casefold() == str(better["narrator"]).strip().casefold()), ""))
    total = max(4, min(46, round(minutes/CARD_MINUTES)))
    dates = schedule(turns, total)
    known = {p["name"].casefold(): p["name"] for p in people}
    for act, (place, task) in enumerate(ACTS):
        first, last = round(total*act/4), round(total*(act+1)/4)
        check()
        note(f"Planning the scenes · {first} of {total}")
        for attempt in range(2):
            have = len(base["cards"])
            if have >= last:
                break
            must = "\n".join(f"Scene {n+1}: "+" ".join([f"plant this clue in passing: {c}" for c in dates[n]["clues"]]+[f"this comes out: {x}" for x in dates[n]["reveals"]])
                             for n in range(have, last) if dates[n]["clues"] or dates[n]["reveals"])
            earlier = "\n".join(f"{n}. {c['title']}: {c['happens'][:150]}" for n, c in enumerate(base["cards"], 1))
            got = writer.ask(name, f"{outline(base)}\n\nScenes so far:\n{earlier or '(none)'}\n\nPlan scenes {have+1} to {last} of {total}. They are {place}. {task}\n"+(f"These scenes must do this:\n{must}\n" if must else "")+
                             "title: 2 to 5 words. place: where it is. Use only 3 or 4 places in the whole film. people: the names of those who are there, at most 3. "
                             "happens: 2 or 3 sentences. Who wants what from whom, what gets in the way, and how the situation has changed at the end of the scene. Every scene changes something.",
                             text_schema(scenes=rows(title="text", place="text", people="list", happens="text")), 250*(last-have)+400, .7, writer.DRAMA_STYLE)["scenes"]
            for x in got[:last-have]:
                if tidy(x["happens"], 700):
                    base["cards"].append(dict(title=tidy(x["title"], 80), place=tidy(x["place"], 80), happens=tidy(x["happens"], 700),
                                              people=list(dict.fromkeys(known[p.strip().casefold()] for p in x["people"] if p.strip().casefold() in known))[:4], **dates[len(base["cards"])]))
        if len(base["cards"]) < last:
            raise ValueError("The language model planned too few scenes. Try again or choose a larger one.")
    with lf.editing(state, sid) as story:
        story["plot"] = lf.checked_plot(base)
        if story["title"] in (story["topic"][:80], "Untitled story"):
            story["title"] = tidy(better["title"], 100) or story["title"]


def outline(plan):
    people = "\n".join(f"- {p['name']}, {p['role']}. Wants: {p['wants']} Hides: {p['hides']}" for p in plan["people"])
    twists = "\n".join(f"{n}. {x['reveal']}" for n, x in enumerate(plan["twists"], 1))
    return f"The film: {plan['logline']}\n\nWhat is true: {plan['truth']}\n\nPeople:\n{people}\n\nTwists in this order:\n{twists}\n\nEnding: {plan['ending']}"


def knowledge(cards, n):
    """What the audience has learned before scene n, and what must stay hidden in it."""
    told = [x for c in cards[:n] for x in c["reveals"]]
    later = [x for c in cards[n+1:] for x in c["reveals"]]
    return told, later


def script(state, sid, note, check):
    """Write the approved plot, one scene at a time. A stopped run goes on with the next scene."""
    story = lf.load(state, sid)
    name = writer.model(story)
    writer.ready(name, note)
    plan = story["plot"]
    if not story["draft"]:
        with lf.editing(state, sid) as story:
            if story["scenes"]:
                story["before"] = {k: story[k] for k in lf.KEPT}
            # Approved faces stay when the same people are in the new script.
            same = {p["name"].casefold() for p in plan["people"]} & {c["name"].casefold() for c in story["cast"] if c["kind"] == "person"}
            story.update(scenes=[], publish=dict(title="", description=""), draft=dict(done=0), **({} if same else dict(cast=[], narrator="", alike=[])))
    if not any(c["kind"] == "person" for c in lf.load(state, sid)["cast"]):
        check()
        writer.cast(state, sid, name, note)
    cards = plan["cards"]
    words = max(50, round(lf.load(state, sid)["settings"]["minutes"]*lf.WORDS_PER_MINUTE/len(cards)))
    for n in range(story["draft"]["done"], len(cards)):
        check()
        note("Writing the scenes", n, len(cards))
        story, card = lf.load(state, sid), cards[n]
        telling = story["settings"]["telling"]
        speakers = {c["name"].casefold(): c["id"] for c in story["cast"] if c["kind"] == "person"}
        lines = []
        for attempt in range(4):
            written = sum(len(x.split()) for _, x in lines)
            if written >= words*.85:
                break
            check()
            fresh = compose(name, story, plan, n, card, lines, words-written, telling, speakers)
            if not fresh:
                break
            lines += fresh
        if not lines:
            raise ValueError(f"The language model wrote nothing for scene {n+1}. Try again or choose a larger one.")
        with lf.editing(state, sid) as story:
            for by, line in lines[:lf.SCENE_LIMIT-len(story["scenes"])]:
                story["scenes"].append(lf.scene(story, line, chapter=card["title"], by=by))
            story["draft"]["done"] = n+1
    with lf.editing(state, sid) as story:
        story["draft"] = None
    writer.describe(state, sid, note, check)


def compose(name, story, plan, n, card, lines, left, telling, speakers):
    told, later = knowledge(plan["cards"], n)
    names = {c["id"]: c["name"] for c in story["cast"]}
    recent = [(s["by"], s["line"]) for s in story["scenes"][-8:]]+lines
    present = [p for p in plan["people"] if p["name"] in card["people"]]
    teller = next((p["name"] for p in plan["people"] if p["name"] == plan["narrator"]), "")
    voice = f"The narrator is {teller}, who says I and looks back. " if teller and telling != "voices" else ""
    place = "This is the opening. The first line must make people want to know more. " if n == 0 else "This is the last scene. End on the last image, without a moral. " if n+1 == len(plan["cards"]) else ""
    before = "\n".join(f"{i}. {c['happens'][:110]}" for i, c in enumerate(plan["cards"][:n], 1))[-3000:]
    answer = writer.ask(name, f"The film: {plan['logline']}\n\nPeople in this scene:\n"+("\n".join(f"- {p['name']}, {p['role']}. Wants: {p['wants']}" for p in present) or "(nobody)")+
                        f"\n\nWhat has happened:\n{before or '(nothing yet)'}\n\nThe audience already knows:\n"+("\n".join("- "+x for x in told) or "(no secrets yet)")+
                        (("\n\nSecret until a later scene. Do not say it, hint at it or explain it:\n"+"\n".join("- "+x for x in later)) if later else "")+
                        f"\n\nWrite scene {n+1} of {len(plan['cards'])}, \"{card['title']}\", at {card['place'] or 'a fitting place'}.\n{card['happens']}\n"+
                        "".join(f"Show this in passing, without pointing at it: {c}\n" for c in card["clues"])+"".join(f"In this scene it comes out: {x}\n" for x in card["reveals"])+
                        (f"Ending of the film: {plan['ending']}\n" if n+2 >= len(plan["cards"]) else "")+place+"\n"+voice+TELLING[telling]+
                        ("\n\nThe script so far ends with:\n"+"\n".join(f"{names.get(by, 'Narrator')}: {x}" for by, x in recent[-9:])+"\nContinue from there. Repeat nothing." if recent else "")+
                        f"\n\nWrite about {left} words as {max(3, round(left/14))} lines. Each line has 5 to 22 words and one speaker. "
                        +("The film lingers: "+writer.PACE+". " if story["settings"]["hold"] else "Every line gets its own picture, so there is something to see in it. ")+
                        "People talk past each other and do not explain their feelings. Use concrete things instead of big words. No stage directions, no names in front of a line.",
                        text_schema(lines=rows(speaker="text", line="text")), int(left*3.5)+600, .75, writer.DRAMA_STYLE)
    known = {re.sub(r"\W", "", x).casefold() for x in [s["line"] for s in story["scenes"]]+[x for _, x in lines]}
    fresh = []
    for row in answer["lines"]:
        by = "" if telling == "narrator" else speakers.get(re.sub(r"\W+$", "", str(row["speaker"])).strip().casefold(), "")
        line = tidy(re.sub(r"^\s*[A-Z][\w' ]{0,30}:\s+", "", str(row["line"])), 1200)
        for _, piece in lf.pieces(line):
            key = re.sub(r"\W", "", piece).casefold()
            if key and (key not in known or len(key) < 12):
                known.add(key)
                fresh.append((by, piece[:600]))
    return fresh
