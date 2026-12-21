"""Restrict caption colour to concrete details present in the selected dialogue."""
from collections import Counter
import re
from pathlib import Path

# Two calm accents only (ASS stores blue first): warm yellow for character names and
# light blue for every other key detail (places, props, plot threads).
NAME_COLOR="4AD5FF"    # #FFD54A
DETAIL_COLOR="FFC87C"  # #7CC8FF
COLORS={"person":NAME_COLOR,"place":DETAIL_COLOR,"object":DETAIL_COLOR,"story":DETAIL_COLOR}
MAX_TERMS=4  # Distinct highlighted terms per Short. Every mention of a chosen term is coloured.
SCHEMA=dict(type="array",maxItems=8,items=dict(type="object",required=["term","kind"],
            properties=dict(term=dict(type="string",maxLength=48),
                            kind=dict(type="string",enum=list(COLORS)))))
PROMPT="""For accents, pick up to eight distinctive terms spoken in the selected dialogue.
Copy one to four words exactly. person = character name, nickname or surname. place = location.
object = important prop, evidence or ingredient. story = named group, case, callback, catchphrase
or detail that explains the payoff. Prefer recurring details. Skip generic roles, ordinary verbs
and standalone pronouns. Leave out leading articles. Use [] if none qualify."""

OBJECTS=set("""gun handgun pistol rifle revolver shotgun weapon knife blade bomb bullet bullets grenade
detonator ammunition ammo badge evidence fingerprints passport photograph key keys locket ring
diamond diamonds necklace suitcase briefcase letter envelope note clock map tape recorder
recording flashdrive antidote poison serum vial treasure cash ransom cartridge casing casings
shells silencer holster trigger crossbow machete crowbar handcuffs syringe gloves flashlight
mask safe vault wallet burner cellphone laptop harddrive usb camera microphone wire tracker
transmitter radio van truck cab ambulance helicopter fingerprint thumbprint prints blood
bloodstain bloodstains saliva swab sample samples fibers fibre fibres residue powder gunpowder
shrapnel pills drugs cocaine heroin fentanyl morphine sedative insulin scalpel defibrillator
transplant tumor tumour clot fracture x-ray warrant subpoena ledger contract receipt receipts
invoice photos footage video file folder documents diary journal notebook voicemail email
message password code blueprint ticket tickets package parcel bracelet pendant earrings tattoo
painting lighter matches bottle uniform scissors shovel rope hammer apron oven stove freezer
fridge pan skillet recipe tomatoes sauce dough steak brisket sandwich sandwiches burger beef
chicken pasta risotto omelette pastry cake dessert menu kniv våben nøgle nøglen brev gevær
bombe blod bevis beviser taske pengeskab medicin""".split())
PLACES=set("""london paris copenhagen københavn tokyo berlin rome boston chicago manhattan brooklyn
washington amsterdam moscow stockholm madrid sydney gotham vegas airport station courthouse
hospital prison warehouse bunker embassy headquarters lab morgue courtroom precinct jail clinic
cemetery garage basement attic rooftop alley balcony kitchen restaurant diner hotel motel
casino chapel church school university stadium harbor harbour miami seattle denver houston
atlanta dallas philadelphia detroit baltimore nashville phoenix california illinois nevada
florida texas colorado mexico canada england france italy japan ireland queens bronx hollywood
broadway dublin oslo aarhus odense hospitalet""".split())
STORY=set("""alibi motive confession accomplice suspect suspects witness witnesses victim killer murder
murders homicide kidnapping robbery burglary arson assault betrayal revenge trial verdict
testimony autopsy forensics ballistics toxicology dna csi fbi cia dea swat interpol diagnosis
surgery overdose infection cancer coma pregnancy divorce adoption inheritance bankruptcy debt
funeral wedding anniversary flashback secret sabotage conspiracy scandal bevismateriale mord
morder vidne hemmelighed""".split())
# Exact phrases take precedence over their component words.
PHRASES={
    "place":("new york","new jersey","new orleans","las vegas","los angeles","san francisco",
             "san diego","hong kong","miami dade","crime lab","police station","emergency room"),
    "object":("murder weapon","shell casing","security camera","surveillance footage","dna sample",
              "blood sample","fingerprint kit","flash drive","hard drive","black box","wedding dress",
              "wedding ring","birth certificate","search warrant","death certificate","secret recipe"),
    "story":("crime scene","cold case","chain of custody","time of death","cause of death",
             "serial killer","missing person","witness protection","plea deal","internal affairs",
             "reasonable doubt","blood type","heart attack","code blue","opening night",
             "family meal","michelin star","yes chef","every second counts","last service"),
}
NAMES=set("""carmy carmen berzatto richie jerimovich syd adamu fak mikey nat natalie marcus tina ebraheim
luca donna claire grissom warrick sidle stokes brass willows hodges robbins gil sara catherine
nick greg sanders horatio caine calleigh delko messer bonasera taylor alex maya jessica daniel
michael sarah james emily david tom john lucy olivia sophia george emma ethan jacob rachel
monica chandler joey phoebe ross derek meredith cristina bailey shepherd miranda karev lexie
callie jo jackson owen webber""".split())
LOCATORS=set("at to in from near outside inside toward towards til fra ved i på".split())
TITLES=set("mr mrs miss ms dr doctor detective professor captain officer agent nurse chef lieutenant sergeant chief inspector judge lawyer".split())
COMMON=set("""i i'm i'll i've i'd we we're we've you'll you're he she it it's that's this they the you me her
his our their him them my its your and or but is are was were be do did does yes no not oh ah
ok okay well hey just please now wait go stop run look listen what who where why when how which
there that here all really right fine sure god mom dad mother father you’re i’m i’ll us sir mr
miss dr mrs ms hi hello thanks thank good a an one two if then can could will would should
don't can't never let's maybe so something someone nothing anything everything man woman guy
girl boy thing name place yeah nope uh um sorry alright absolutely still because tell give take
see think try know need want must find make get put keep going back come let said got have has
had very more much out about been up down over again only even some any every other say says
ask call doing done happen happens happened help new last first after before than too through
under into hers old these those time people day night today tomorrow yesterday minute minutes
little big bad same second season episode movie film series show shorts trailer drama comedy
entertainment official scene family always whole part morning around away another start ready
getting best worst wrong problem actually next home kind like seems everybody already thought
many nice third jeg han hun det vi de du den der en et til på og er ja nej""".split())


IGNORED=COMMON|LOCATORS|TITLES
LOCATION_PREPS=LOCATORS-{"to","i"}
SPEECH={"said","says","told","called","asked","wants","thinks","knows","promised","gave","needs"}
ARTICLES={"the","a","an","my","his","her","our","your","their","this","that"}


def token(text):
    return text.casefold().replace("’","'").strip(".,!?…:;\"'“”‘’()[]-–— ").removesuffix("'s")


def sidecars(source,kind):
    """Read only the selected video's local NFO and its movie or TV folder metadata."""
    if not source:
        return
    from defusedxml import ElementTree
    source=Path(source)
    parent=source.parent
    if kind=="tv" and re.fullmatch(r"(?i)(?:season|series|s)[ ._-]*\d+|specials|\d{1,3}",parent.name):
        parent=parent.parent
    for path in dict.fromkeys((source.with_suffix(".nfo"),parent/("movie.nfo" if kind=="movie" else "tvshow.nfo"))):
        try:
            if path.is_symlink() or not path.is_file():
                continue
            with path.open("rb") as file:
                data=file.read(512*1024+1)
            if len(data)<=512*1024:
                yield ElementTree.fromstring(data,forbid_dtd=True)
        except (OSError,ValueError,LookupError,ElementTree.ParseError):
            continue  # Metadata is optional, including on a read-only or unavailable share.


def terms(text):
    return [token(w) for w in re.findall(r"[\w]+(?:['’\-][\w]+)*",text)]


def distinctive(word):
    return len(word)>=3 and word.isalpha() and word not in IGNORED


def enrich(plan,transcript,source,request):
    """Gather evidence once per episode. Persist only matching tokens in each edit plan."""
    context,titles,tags=episode_context(transcript,source,request)
    for clip in plan:
        local=context.copy()
        for text in titles+tags+clip.get("tags",[]):
            for word in terms(text):
                if distinctive(word):
                    local.setdefault(word,"story")
        present={token(w[2]) for w in clip["words"]}
        clip["episodeAccents"]={w:local[w] for w in sorted(present.intersection(local))}


def episode_context(transcript,source,request):
    """Names and places learned from the episode's own dialogue and its NFO metadata."""
    words=[token(w[2]) for w in transcript]
    counts=Counter(words)
    context={}
    titles=[re.split(r"(?i)\bs\d+e\d+\b",request.get("label",""))[0]]
    tags=[]
    if terms(titles[0])[:2]==["the","bear"]:
        context["sydney"]="person"
    for root in sidecars(source,request.get("kind","tv")):
        titles.extend(root.findtext(k,"") for k in ("title","showtitle","originaltitle"))
        tags.extend(node.text for node in root.findall("tag") if node.text)
        # Kodi/Jellyfin actor names are performers. Only the role describes a character.
        for node in root.findall("actor/role"):
            role=re.split(r"[\[(]",node.text or "")[0]
            for word in terms(role):
                if distinctive(word):
                    context[word]="person"
    # Learn names across scenes, including nicknames only used once in this Short.
    for i,(_,_,text) in enumerate(transcript):
        word=words[i]
        if not distinctive(word) or word in PLACES or word in OBJECTS or word in STORY:
            continue
        addressed=i and words[i-1] in TITLES
        mid=i and not transcript[i-1][2].endswith((".","?","!","…"))
        if text.istitle() and (addressed or (mid and counts[word]>=2 and words[i-1] not in ARTICLES)):
            context.setdefault(word,"place" if words[i-1] in LOCATION_PREPS else "person")
    return context,titles,tags


FIXED={tuple(term.split()):kind for kind,items in PHRASES.items() for term in items}


def selections(clip):
    """Prioritize exact dialogue matches. Timing correction never picks different words."""
    raw=[w[2].strip(".,!?…:;\"'“”‘’()[]-–— ") for w in clip["words"]]
    words=[token(w) for w in raw]
    hints=clip.get("accents")
    choices={}
    for hint in hints[:SCHEMA["maxItems"]] if isinstance(hints,list) else []:
        if not isinstance(hint,dict) or not isinstance(hint.get("term"),str):
            continue
        kind=hint.get("kind")
        phrase=tuple(terms(hint["term"][:48]))
        if (isinstance(kind,str) and kind in COLORS and 1<=len(phrase)<=4
                and any(distinctive(w) for w in phrase)):
            choices[phrase]=kind

    mixed=any(w.islower() for w in raw)
    proper=Counter(w for w,x in zip(words,raw) if x.istitle() and distinctive(w))
    context=clip.get("episodeAccents",{})
    candidates=[]
    i=0
    while i<len(words):
        word=words[i]
        prev=words[i-1] if i else ""
        kind=None
        priority=2
        for size in range(min(4,len(words)-i),0,-1):
            phrase=tuple(words[i:i+size])
            if phrase not in choices and phrase not in FIXED:
                continue
            if any(w[2].endswith((".","?","!","…")) for w in clip["words"][i:i+size-1]):
                continue
            kind=choices.get(phrase,FIXED.get(phrase))
            priority=0 if phrase in choices else 1
            break
        count=size if kind else 1
        if not kind:
            following=words[i+1] if i+1<len(words) else ""
            if word in PLACES and prev in LOCATION_PREPS:
                kind="place"
            elif (context.get(word)=="person" or word in NAMES
                    or (word=="sydney" and (prev in TITLES or following in SPEECH
                                            or clip["words"][i][2].endswith(",")))):
                kind="person"
                priority=1
            elif word in PLACES:
                kind="place"
            elif word in OBJECTS:
                kind="object"
            elif word in STORY:
                kind="story"
            elif context.get(word) in ("story","place"):
                kind=context[word]
            elif word in {"watch","drive","dress","box","hair"} and prev in ARTICLES:
                kind="object"
            elif mixed and distinctive(word) and raw[i].istitle():
                initial=not i or clip["words"][i-1][2].endswith((".","?","!","…"))
                if not initial or proper[word]>1 or clip["words"][i][2].endswith(","):
                    kind="place" if prev in LOCATION_PREPS else "person"
            if word in context:
                priority=1
        if kind:
            candidates.append((priority,i,count,kind))
        i+=count

    # Decide once per Short which terms are highlighted and in which colour, then colour
    # every mention. A name never changes colour or loses it later in the scene.
    found={}
    for priority,i,count,kind in candidates:
        key=tuple(words[i:i+count])
        entry=found.setdefault(key,dict(priority=priority,first=i,kinds=Counter(),mentions=0))
        entry["priority"]=min(entry["priority"],priority)
        entry["kinds"][kind]+=1
        entry["mentions"]+=1
    ranked=sorted(found.items(),key=lambda e:(e[1]["priority"],-e[1]["mentions"],e[1]["first"]))
    chosen={}
    for key,entry in ranked[:MAX_TERMS]:
        exact=choices.get(key) or FIXED.get(key)
        chosen[key]=exact or entry["kinds"].most_common(1)[0][0]
    selected=[]
    i=0
    while i<len(words):
        for size in range(min(4,len(words)-i),0,-1):
            key=tuple(words[i:i+size])
            if key in chosen and not any(w[2].endswith((".","?","!","…")) for w in clip["words"][i:i+size-1]):
                kind=chosen[key]
                # "in Sydney" is the city even in a scene about a character called Sydney.
                if kind=="person" and size==1 and key[0] in PLACES and i and words[i-1] in LOCATION_PREPS:
                    kind="place"
                selected.append((i,i+size,kind))
                i+=size
                break
        else:
            i+=1
    return selected


def highlights(clip):
    return {i:kind for a,b,kind in selections(clip) for i in range(a,b)}


def headline(part,words,marks):
    # Reuse the dialogue palette. The same object should never change colour in the title.
    palette={}
    for i,kind in marks.items():
        key=token(words[i][2])
        if palette.setdefault(key,kind)!=kind:
            palette[key]=None  # Ambiguous in this scene.
    text=part.split()
    selected={i:palette[token(w)] for i,w in enumerate(text) if palette.get(token(w)) and token(w) not in IGNORED}
    return painted(text,0,selected)


def painted(tokens,first,marks):
    return " ".join((r"{\c&H"+COLORS[marks[k]]+"&}"+text+r"{\c&HFFFFFF&}")
                    if k in marks else text for k,text in enumerate(tokens,first))


def motion(x,y,elapsed,emphasis=False):
    """Lift caption rows together."""
    ms=round(elapsed*1000)
    rise=15 if emphasis else 10
    remaining=max(0,140-ms)
    if not remaining:
        return rf"\pos({x},{y})"
    shift=round(rise*remaining/140)
    return rf"\move({x},{y+shift},{x},{y},0,{remaining})"
