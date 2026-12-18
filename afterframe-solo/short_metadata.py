"""Write titles and descriptions from the selected dialogue before rendering Solo Shorts."""
import re

import accents
from common import clean

TASK = """Write the YouTube title and description for one vertical clip in the language of
the dialogue. The dialogue ends before the payoff. The details list contains colored terms
from the actual subtitles. Use the most relevant ones naturally. Copy the spelling of names
and concrete details. A name mentioned in conversation does not identify a speaker.
Write three different clickbait-style hooks: your best title and two alternatives.
Try a burning question, a surprising contrast and a cliffhanger about the most tense choice.
Put a name or specific clue up front. Make the viewer need the answer, then withhold it.
Each title must use a listed detail when available. Aim for 4–11 words, maximum 60 characters.
Vary the opening from previous titles. Skip flat summaries, empty hype and episode labels.
Never exaggerate the stakes or imply events that the dialogue does not support.
Write 2–3 connected sentences, about 40–65 words, explaining the setup, what changes and
what is at stake. Use two different details when available. Avoid repeating the title.
No invented facts, motives, speaker attributions, spoilers, calls to action, labels or hashtags.
Use only what the dialogue supports. Prefer fewer words to speculation."""

HOOK = dict(type="string",maxLength=60)
FIELDS = dict(type="object",required=["title","alternatives","description"],additionalProperties=False,
              properties=dict(title=HOOK,alternatives=dict(type="array",items=HOOK,minItems=2,maxItems=2),
                              description=dict(type="string",maxLength=600)))
GENERIC = re.compile(r"(?i)\b(?:you won['’]t believe|what happens next|shocking moment|"
                     r"everything changes|watch until|in this (?:clip|short|scene)|big reveal|plot twist)\b")


def setup(clip):
    # A three-scene edit reserves its entire closing scene. Ordinary clips reserve
    # their final line. Never mine a spoiler for a hashtag.
    payoff=clip.get("edit",{}).get("payoff")
    words=clip["words"]
    if payoff is not None:
        before=[w for w in words if w[0]-clip["start"]<payoff-.001]
        words=before
    details=[]
    seen=set()
    for a,b,kind in accents.selections(clip):
        if b>len(words):
            continue
        tokens=[accents.token(w[2]) for w in words[a:b]]
        term=" ".join(tokens)
        if term in seen or not term or len(term)>48:
            continue
        seen.add(term)
        text=" ".join(w[2].strip(".,!?…:;\"'“”‘’()[]-–— ") for w in words[a:b])
        text=re.sub(r"['’]s$","",text,flags=re.I)
        if accents.terms(text):
            details.append(dict(term=text,kind=kind))
    return words,details[:12]


def mentions(text,details):
    normalized=" "+" ".join(accents.terms(text))+" "
    return sum(" "+" ".join(accents.terms(d["term"]))+" " in normalized for d in details)


def supported(text,dialogue):
    if not text or GENERIC.search(text) or re.search(r"#|https?://|www\.",text,re.I):
        return False
    source=set(accents.terms(dialogue))
    # Reject new numbers, known names and unexpected proper nouns in prose.
    for match in re.finditer(r"[\w]+(?:['’\-][\w]+)*",text):
        token=match.group()
        prefix=text[:match.start()].rstrip()
        word=accents.token(token)
        if word in source or word in accents.IGNORED:
            continue
        if (any(c.isdigit() for c in word) or word in accents.NAMES or word in accents.PLACES
                or (token.istitle() and prefix and prefix[-1] not in ".!?" and not text.istitle())
                or word in accents.STORY or word in accents.OBJECTS):
            return False
    return True


def fallback(lines,details,previous):
    """Select a complete line and a short exchange in the original language."""
    def score(line):
        return (mentions(line,details)*4 + 2*line.endswith("?") + int(len(line.split())>=4)
                - 10*(line.casefold() in previous) - 6*bool(GENERIC.search(line)))
    usable=[s for s in lines if 3<=len(s.split()) and len(s)<=60]
    specific=[line for line in usable if mentions(line,details)]
    title=max(specific or usable or lines,key=score)
    if details and not mentions(title,details):
        # If the only specific line is too long, keep a word-bounded excerpt
        # around its strongest detail rather than clipping the subject off.
        title=max(lines,key=score)
    if len(title)>60:
        tokens=title.split()
        spans=[]
        for i in range(len(tokens)):
            part=""
            for word in tokens[i:]:
                if len(part)+len(word)+1>58:
                    break
                part=(part+" "+word).strip()
            if part:
                spans.append(("…" if i else "")+part+("" if title.endswith(part) else "…"))
        title=max(spans,key=lambda s:(score(s),len(s))) if spans else title[:59]+"…"
    # Preserve the order of the exchange, including the line that gives it context.
    groups=[lines[i:i+3] for i in range(max(1,len(lines)-2))]
    group=max(groups,key=lambda g:(mentions(" ".join(g),details),title in g))
    quotes=[]
    for line in group:
        if sum(map(len,quotes))+len(line)>420:
            break
        if line not in quotes:
            quotes.append(line)
    excerpt=" ".join("“"+line.strip('“”"')+"”" for line in quotes)
    return title, excerpt or group[0][:410].rsplit(" ",1)[0]+"…"


# Match turns in the setup. A concrete reversal is a better hook than punctuation alone.
TURN = re.compile(r"(?i)\b(?:but|until|except|only to|(?:just|right) (?:before|after|as)|instead)\b")
TENSION = re.compile(r"(?i)\b(?:never|nobody|still|already|missing|wrong|refused|lied|secretly|"
                     r"last chance|too late|can't|won't|wasn't|shouldn't)\b")


def dialogue_hook(line):
    """Keep the original language and wording, emphasizing the point of surprise."""
    if line.endswith(("?","？","!","！","…","...")) or "… " in line:
        return line
    text=line.rstrip(".,;: ")
    turn=TURN.search(text)
    if turn and turn.start() and len(text)<=58:
        lead=text[:turn.start()].rstrip(", ")
        return lead+"… "+text[turn.start():]+"?"
    # Invert simple English statements without guessing a motive or changing tense.
    match=re.fullmatch(r"(The [\w'-]+|[A-Z][\w'-]*) (is|was|were|are) (.+)",text)
    if match and len(text)<=55:
        subject,verb,rest=match.groups()
        if subject.startswith("The ") or subject in {"It","He","She","They","You","We","This","That"}:
            subject=subject[:1].lower()+subject[1:]
        return f"Why {verb} {subject} {rest}?"
    return text+"?" if len(text)<60 else text


def choose_hook(clip,lines,details,previous,draft,excerpt):
    dialogue=" ".join(lines)
    seen={tuple(accents.terms(title)) for title in previous}
    options=[]

    def consider(value,origin):
        if not isinstance(value,str):
            return
        title=clean(value,100)
        if not 3<=len(title.split())<=13 or len(title)>60:
            return
        words=tuple(accents.terms(title))
        count=mentions(title,details)
        if words in seen or (details and not count) or not supported(title,dialogue):
            return
        question=title.endswith(("?","？"))
        twist=bool(TURN.search(title))
        tension=bool(TENSION.search(title))
        cliff=title.endswith(("…","...")) or " — " in title or "… " in title
        if not (question or twist or cliff or (tension and len(words)>=4)):
            return
        score=3*question + 4*twist + 2*tension + 2*cliff
        score+=min(2,count) + bool(mentions(" ".join(title.split()[:4]),details))
        score+=int(4<=len(words)<=11) + 2*(origin=="writer")
        if any(words[:2]==last[:2] for last in seen):
            score-=3
        options.append((score,title,origin))

    if isinstance(draft,dict):
        consider(draft.get("title"),"writer")
        alternatives=draft.get("alternatives")
        if isinstance(alternatives,list):
            for hook in alternatives[:2]:
                consider(hook,"writer")
    if clip.get("edit",{}).get("editor")=="model":
        consider(clip["title"],"ranker")
    for line in lines:
        if line.endswith(("?","？")):
            consider(line,"dialogue")
    # Use an adapted statement only if the models and the actual questions fell short.
    if not options:
        for line in lines:
            if len(line)<=60:
                consider(dialogue_hook(line),"dialogue")
    if options:
        _,title,origin=max(options,key=lambda item:item[0])
        return title,origin=="writer"
    return dialogue_hook(excerpt),False


def polish(clip,lines,details,previous,draft):
    dialogue=" ".join(lines)
    excerpt,description=fallback(lines,details,previous)
    title,written=choose_hook(clip,lines,details,previous,draft,excerpt)
    used=["title"] if written else []
    if isinstance(draft,dict):
        body=draft.get("description")
        if isinstance(body,str):
            body=clean(body,1000)
            if (100<=len(body)<=600 and body.endswith((".","?","!","。","！","？"))
                    and len(re.findall(r"[.!?。！？](?:\s|$)",body))>=2
                    and supported(body,dialogue) and mentions(body,details)>=min(2,len(details))):
                description=body
                used.append("description")
    clip.update(title=title,description=description)
    previous.add(title.casefold())
    ranked=sorted(details,key=lambda d:(-mentions(title,[d]),-mentions(description,[d])))
    clip["topics"]=[d["term"] for d in ranked[:5]]
    return used


def hashtags(clip,series,kind):
    name=re.split(r"(?i)\bS\d+E\d+\b",series)[0]
    name=re.sub(r"\s*\((?:19|20)\d{2}\)\s*$","",name)
    genre=clip.get("genre")
    items=[name,*clip.get("topics",[])[:4]]
    if genre and genre!="Entertainment":
        items.append(genre)
    items.append("MovieClips" if kind=="movie" else "TVShorts")
    result=[]
    seen=set()
    for item in items:
        tag="".join(w if (w.isupper() and len(w)<=4) or (not w.isupper() and w[0].isupper()) else w.capitalize()
                    for w in re.findall(r"[^\W_]+",item))
        if 2<=len(tag)<=32 and not tag.isdigit() and tag.casefold() not in seen:
            seen.add(tag.casefold())
            result.append("#"+tag)
    return result


def publication(clip,series):
    """The renderer keeps a short hook. YouTube can also fit a source label."""
    title=clip["title"]
    for suffix in (series,re.split(r"(?i)\bS\d+E\d+\b",series)[0].strip()):
        if suffix and len(title)+3+len(suffix)<=100:
            title+=" | "+suffix
            break
    tags=hashtags(clip,series,clip["kind"])
    body=clip["description"]+"\n\n"+series+"\n\n"+" ".join(tags)
    return dict(title=title,description=body+"\n#Shorts #Afterframe",
                tags=[*clip.get("tags",[]),*clip.get("topics",[])])


def description(text,footer):
    """Keep the saved footer intact and avoid repeating its hashtags."""
    text=text.removesuffix("\n#Shorts #Afterframe")
    body,_,last=text.rpartition("\n\n")
    if not body or not re.fullmatch(r"#\w+(?: #\w+)*",last):
        return (text+"\n\n"+footer).rstrip()
    hashtags=last.split()
    existing={tag.casefold() for tag in re.findall(r"#\w+",body+" "+footer)}
    tags=[tag for tag in hashtags if tag.casefold() not in existing]
    def join():
        return "\n\n".join(x for x in (body," ".join(tags),footer) if x).rstrip()
    while tags and len(join().encode())>5000:
        tags.pop()
    return join()
