"""Restrict caption colour to concrete details present in the selected dialogue."""
from collections import Counter

# ASS stores blue first. People in gold, locations in cyan, objects in coral.
COLORS={"person":"49D3FF","place":"FFDF4E","object":"5866FF"}
SCHEMA=dict(type="array",maxItems=5,items=dict(type="object",required=["term","kind"],
            properties=dict(term=dict(type="string",maxLength=48),
                            kind=dict(type="string",enum=list(COLORS)))))
PROMPT="""For accents, pick up to five important names of people, named places or plot-critical
objects spoken in the selected dialogue. Copy each term exactly, one to three words without
articles. Skip ordinary words, pronouns and generic roles. Use [] if none qualify."""

OBJECTS=set("""gun handgun pistol rifle revolver shotgun weapon knife blade bomb bullet bullets
grenade detonator ammunition ammo badge evidence fingerprints passport photograph key keys
locket ring diamond diamonds necklace suitcase briefcase letter envelope note clock map
tape recorder recording flashdrive antidote poison serum vial treasure cash ransom
pistol kniv våben nøgle nøglen brev gevær bombe""".split())
PLACES=set("""london paris copenhagen københavn tokyo berlin rome boston chicago manhattan
brooklyn washington amsterdam moscow stockholm madrid sydney gotham vegas airport station
courthouse hospital prison warehouse bunker embassy headquarters""".split())
LOCATORS=set("at to in from near outside inside toward towards til fra ved i på".split())
TITLES=set("mr mrs miss ms dr doctor detective professor captain officer agent".split())
COMMON=set("""i i'm i'll i've i'd we we're we've you'll you're he she it it's that's this they
the you me her his our their him them my its your and or but is are was were be do did
does yes no not oh ah ok okay well hey just please now wait go stop run look listen what
who where why when how which there that here all really right fine sure god mom dad
mother father you’re i’m i’ll us sir mr miss dr mrs ms hi hello thanks thank good
a an one two if then can could will would should don't can't never let's maybe so
something someone nothing anything everything man woman guy girl boy thing name place
jeg han hun det vi de du den der en et til på og er ja nej""".split())


def token(text):
    return text.casefold().replace("’","'").strip(".,!?…:;\"'“”‘’()[]-–— ").removesuffix("'s")


def highlights(clip):
    """Match spans once by token index. Timing correction never picks different words."""
    raw=[w[2].strip(".,!?…:;\"'“”‘’()[]-–— ") for w in clip["words"]]
    words=[token(w) for w in raw]
    hints=clip.get("accents")
    choices={}
    for hint in hints[:5] if isinstance(hints,list) else []:
        if not isinstance(hint,dict) or not isinstance(hint.get("term"),str):
            continue
        kind=hint.get("kind")
        phrase=tuple(token(w) for w in hint["term"][:48].split())
        if (isinstance(kind,str) and kind in COLORS and 1<=len(phrase)<=3 and all(phrase)
                and phrase[0] not in COMMON and phrase[-1] not in COMMON):
            choices[phrase]=kind

    # Without a model, require context or repeated evidence for a capitalized name.
    mixed=any(w.islower() for w in raw)
    proper=Counter(w for w,x in zip(words,raw) if x.istitle() and w not in COMMON)
    phrases=sorted(choices,key=len,reverse=True)
    found={}
    recent={}
    i=0
    while i<len(words):
        word=words[i]
        prev=words[i-1] if i else ""
        phrase=next((p for p in phrases
                     if tuple(words[i:i+len(p)])==p),None)
        kind=choices.get(phrase)
        count=len(phrase) if phrase else 1
        if not kind and word in OBJECTS:
            kind="object"
        if not kind and word in PLACES:
            kind="place"
        if (not kind and mixed and word not in COMMON and word not in TITLES and len(word)>1
                and raw[i].istitle() and raw[i].isalpha()):
            initial=not i or clip["words"][i-1][2].endswith((".","?","!","…"))
            if not initial or proper[word]>1 or clip["words"][i][2].endswith(","):
                kind="place" if prev in LOCATORS else "person"
                if i+1<len(raw) and raw[i+1].istitle() and words[i+1] not in COMMON and raw[i+1].isalpha():
                    count=2
        if kind:
            key=tuple(words[i:i+count])
            if i-recent.get(key,-10)>=8:
                found.update({k:kind for k in range(i,i+count)})
                recent[key]=i
        i+=count
    return found


def headline(part,words,marks):
    # Reuse the dialogue palette. The same object should never change colour in the title.
    palette={token(words[i][2]):kind for i,kind in marks.items()}
    text=part.split()
    selected={i:palette[token(w)] for i,w in enumerate(text) if token(w) in palette}
    return painted(text,0,selected)


def painted(tokens,first,marks):
    return " ".join((r"{\c&H"+COLORS[marks[k]]+"&}"+text+r"{\c&HFFFFFF&}")
                    if k in marks else text for k,text in enumerate(tokens,first))


def motion(x,y,elapsed,emphasis=False):
    """A short upward entrance shared across word reveals, without restarting the row."""
    ms=round(elapsed*1000)
    rise=15 if emphasis else 10
    remaining=max(0,140-ms)
    if not remaining:
        return rf"\pos({x},{y})"
    shift=round(rise*remaining/140)
    return rf"\move({x},{y+shift},{x},{y},0,{remaining})"
