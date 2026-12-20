"""Read fixed public publisher feeds and choose a pair of articles for a Pulse edition."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import re
from urllib.parse import urlsplit
import urllib.request

from common import clean
import telemetry as log

FEEDS = {
    "Ars Technica": "https://arstechnica.com/feed/",
    "TechCrunch": "https://techcrunch.com/feed/",
    "The Verge": "https://www.theverge.com/rss/index.xml",
    "Google": "https://blog.google/rss/",
    "NVIDIA": "https://blogs.nvidia.com/feed/",
    "Microsoft": "https://blogs.microsoft.com/feed/",
    "Engadget": "https://www.engadget.com/rss.xml",
    "MIT News": "https://news.mit.edu/rss/topic/artificial-intelligence2",
    "NVIDIA Developer": "https://developer.nvidia.com/blog/feed/",
    "Google Research": "https://research.google/blog/rss/",
    "Cloudflare": "https://blog.cloudflare.com/rss/",
}
ORIGINAL_FEEDS=frozenset(FEEDS)
FEEDS.update({
    "BleepingComputer":"https://www.bleepingcomputer.com/feed/",
    "SecurityWeek":"https://www.securityweek.com/feed/",
    "KrebsOnSecurity":"https://krebsonsecurity.com/feed/",
    "Cisco Talos":"https://blog.talosintelligence.com/rss/",
    "Tom's Hardware":"https://www.tomshardware.com/feeds.xml",
    "TechPowerUp":"https://www.techpowerup.com/rss/news",
    "OpenAI":"https://openai.com/news/rss.xml",
    "Hugging Face":"https://huggingface.co/blog/feed.xml",
    "Microsoft Security":"https://www.microsoft.com/en-us/security/blog/feed/",
})
STOP = set("the a an with from into will over its for are has after not what when about your they that this more how new why their and but out now than says first here tech you can could just want get still been have like best make need say says some these take big consider wants must".split())
TOPIC = re.compile(r"\b(cve|vulnerabilit\w*|cyber\w*|ransomware|hack\w*|breach\w*|zero.day|malware|security|patch\w*|"
                   r"hardware|cpu\w*|motherboard\w*|graphics|ryzen|geforce|memory|ssd\w*|ddr\d|ram|semiconductor\w*|"
                   r"gemini|claude|anthropic|llm\w*|chatgpt|deepmind|research\w*|neural|"
                   r"antitrust|regulator\w*|scandal\w*|investigat\w*|lawsuit\w*|fraud|layoffs|"
                   r"ai|amd|intel|arm|chips?|processors?|models?|robot\w*|batter\w+|google|apple|nvidia|tesla|gpu\w*|rtx|openai|microsoft|android|iphone|space\w*|quantum|software|comput\w*|linux|launch\w*|gaming|phones?|laptops?)\b",re.I)


class Skip(Exception):
    """Only operator-safe, predefined explanations belong here."""


class EventMismatch(Skip):
    """Changing the angle cannot repair unrelated sources."""


class Text(HTMLParser):
    def __init__(self, article=False):
        super().__init__()
        self.article=article
        self.hidden=self.in_article=0
        self.paragraph=None
        self.parts=[]
        self.body=[]

    def handle_starttag(self,tag,attrs):
        if tag in ("script","style","nav","footer","aside"):
            self.hidden+=1
        if tag=="article":
            self.in_article+=1
        if tag=="p" and self.article:
            self.finish_paragraph()
            self.paragraph=[]

    def handle_endtag(self,tag):
        if tag in ("script","style","nav","footer","aside"):
            self.hidden=max(0,self.hidden-1)
        if tag in ("p","article"):
            self.finish_paragraph()
        if tag=="article":
            self.in_article=max(0,self.in_article-1)

    def finish_paragraph(self):
        if self.paragraph is None:
            return
        text=" ".join(self.paragraph).strip()
        self.paragraph=None
        # Some sites put each navigation link in a separate paragraph.
        if len(text.split())>=5 or text.endswith((".","?","!")):
            self.parts.append(text)
            if self.in_article:
                self.body.append(text)

    def handle_data(self,data):
        if not self.hidden:
            if not self.article:
                self.parts.append(data)
            elif self.paragraph is not None:
                self.paragraph.append(data)


def plain(source, article=False):
    parser=Text(article)
    parser.feed(source)
    parser.close()
    parser.finish_paragraph()
    if article:
        body=clean(" ".join(parser.body),8000)
        if len(body)>=140:
            return body
    return clean(" ".join(parser.parts),8000)


def allowed(name,url):
    try:
        ref=urlsplit(url)
        return bool(ref.scheme=="https" and ref.netloc==urlsplit(FEEDS[name]).netloc
                    and ref.path.startswith("/") and len(url)<400 and not re.search(r'[\s<>"\\]',url))
    except ValueError:
        return False


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


def fetch(name,url):
    if not allowed(name,url):
        raise ValueError("Unexpected publisher host")
    req=urllib.request.Request(url,headers={"User-Agent":"AfterframePulse/1.0 RSS reader"})
    with urllib.request.build_opener(NoRedirect).open(req,timeout=12) as result:
        data=result.read(4_000_001)
    if len(data)>4_000_000:
        raise ValueError("Document too large")
    return data


def stories(name,data,now):
    from defusedxml.ElementTree import fromstring
    for entry in fromstring(data).iter():
        if entry.tag.split("}")[-1] not in ("entry","item"):
            continue
        fields={}
        for node in entry:
            key=node.tag.split("}")[-1]
            if key=="link" and node.get("rel","alternate")!="alternate":
                continue
            fields[key]=node.get("href") or "".join(node.itertext()).strip()
        url=fields.get("link","").split("#")[0]
        if not allowed(name,url):
            continue
        date=next((fields[k] for k in ("pubDate","published","updated","date") if k in fields),"")
        try:
            dt=datetime.fromisoformat(date.replace("Z","+00:00")) if date[:4].isdigit() else parsedate_to_datetime(date)
            ts=dt.astimezone(timezone.utc).timestamp()
        except (ValueError,TypeError,OverflowError,OSError):
            continue
        title=plain(fields.get("title",""))[:180]
        if not 0<=now-ts<=72*3600 or len(title)<14 or re.search(r"\b(deals?|sponsored|giveaway|coupon|discounts?)\b",title,re.I):
            continue
        summary=max((fields.get(k,"") for k in ("encoded","summary","content","description")),key=len)
        yield dict(name=name,url=url,title=title,ts=ts,text=plain(summary)[:3500])


def terms(text):
    return set(re.findall(r"[a-z0-9]{2,}",text.lower()))-STOP


CVE=re.compile(r"\bCVE-\d{4}-\d{4,}\b",re.I)
DISPUTE=re.compile(r"\b(?:alleg\w*|scandal\w*|lawsuit\w*|antitrust|regulator\w*|suing|sues?|"
                   r"fraud|misconduct|indict\w*|accus\w*|criminal|whistleblower\w*|controvers\w*|"
                   r"rumou?rs?|reportedly|investigat\w*|leak\w*|layoffs?|settlement)\b",re.I)
SECURITY=re.compile(r"\b(?:cve|zero.day|cyber\w*|vulnerabilit\w*|breach\w*|patch\w*|malware|"
                    r"security|hack\w*|ransomware|exploit\w*|phishing|advisory)\b",re.I)
ANNOUNCEMENT=re.compile(r"\b(?:announc\w*|launch\w*|introduc\w*|unveil\w*|releas\w*|"
                        r"available|rolls? out|updates?|research\w*|breakthrough\w*|advisory|"
                        r"patch\w*|vulnerabilit\w*|cve|benchmark\w*)\b",re.I)


def coverage(item):
    text=item["title"]+" "+item["text"][:450]
    if DISPUTE.search(text):
        return "industry"
    if SECURITY.search(text):
        return "security"
    if ANNOUNCEMENT.search(text) and not MECHANISM.search(text):
        return "release"
    return "engineering"


def official(item):
    text=item["title"]+" "+(item.get("lead") or item["text"])[:700]
    return (item["name"] in PRIMARY and allowed(item["name"],item["url"]) and
            not DISPUTE.search(text) and bool(ANNOUNCEMENT.search(text)))


def brief(pair):
    """One attributed report: an official announcement, or the day's best available story."""
    return len(pair)==1 and (fallback(pair) or (pair[0].get("brief") is True and official(pair[0])))


def fallback(pair):
    return len(pair)==1 and pair[0].get("fallback") is True


def related(a,b):
    if a["url"]==b["url"]:
        return True
    ids=[set(CVE.findall(x["title"].upper())) for x in (a,b)]
    if all(ids):
        return bool(ids[0]&ids[1])
    x,y=terms(a["title"]),terms(b["title"])
    # A year and "review" alone should not link unrelated launches.
    common=len({w for w in x&y if not re.fullmatch(r"20\d\d|reviews?|year",w)})
    return common>=2 and common/max(1,min(len(x),len(y)))>=.38


PRIMARY={"Google","Microsoft","NVIDIA","MIT News","NVIDIA Developer","Google Research","Cloudflare",
         "Cisco Talos","OpenAI","Hugging Face","Microsoft Security"}
PARENTS={"NVIDIA Developer":"NVIDIA","Google Research":"Google","Microsoft Security":"Microsoft"}
GENERIC={"review","year","years","best","top","ai","google","nvidia","amd","openai","microsoft","apple","tech","model","models",
         "software","intel","first","launches","launch","announces","company","says","data",
         "to","on","by","in","at","of","as","if","an","no","so","it","its","has","had","is",
         "do","we","or","be","up","out","off","get","use","can","was","now","new","more",
         "make","makes","over","into","let","lets","need","all","us","our","next","will"}
MECHANISM=re.compile(r"\b(architectures?|algorithms?|inference|semiconductor|processors?|cache|"
    r"training|transformers?|quantization|interconnects?|bandwidth|manufacturing|attention|"
    r"photonic\w*|quantum|transistors?|lithography|memory|storage|compression|networking|"
    r"accelerators?|latency|throughput|neural|databases?|robotics|power consumption)\b",re.I)
EVIDENCE=re.compile(r"\b(?:benchmarks?|measured|experiments?|dataset|researchers?|"
    r"evaluat\w+|results?|compared with|testing|baseline)\b|\d+(?:\.\d+)?(?:%| ?(?:ms|GB|nm|watts?|GHz)\b)",re.I)
LIMIT=re.compile(r"\b(?:limited|limits?|drawback|trade[ -]?offs?|bottlenecks?|"
    r"constraints?|overhead|requires?|depends on|only when|under these conditions)\b",re.I)


def publisher(name):
    return PARENTS.get(name,name)


def depth(text):
    # Rank distinct signals. Repetition of the same headline keyword earns nothing.
    topics=len({term.casefold() for term in MECHANISM.findall(text)})
    return min(3,topics)*5+7*bool(EVIDENCE.search(text))+6*bool(LIMIT.search(text))


def passage(text,limit):
    """Choose one contiguous passage so a quote can never bridge omitted text."""
    if len(text)<=limit:
        return text
    starts=[0]+[m.end() for m in re.finditer(r"[.!?]\s+",text) if len(text)-m.end()>=limit*.75]
    i=max(starts,key=lambda x:depth(text[x:x+limit]))
    return text[i:i+limit]


def affinity(a,b):
    # A product/version in both headlines is stronger evidence than a company name.
    left,right=(terms(x["title"])-GENERIC for x in (a,b))
    shared=left & right
    leads=[terms(x["text"][:600])-GENERIC for x in (a,b)]
    return (len(shared)/max(1,len(left|right)) + .15*len(shared)
            + .25*any(re.search(r"\d",word) for word in shared)
            + .04*min(10,len(leads[0]&leads[1])))


def candidates(entries,history,now,quality=False):
    ranked=[]
    for item in entries:
        summary=item["title"]+" "+item["text"][:500]
        if not (TOPIC.search(summary) or MECHANISM.search(summary)) or any(related(item,old) for old in history):
            continue
        partners=[p for p in entries if publisher(p["name"])!=publisher(item["name"]) and related(item,p)]
        if quality:
            specific=terms(item["title"])-GENERIC
            partners=[p for p in partners if specific & terms(p["title"])]
        if not partners:
            continue
        partners.sort(key=lambda p:affinity(item,p),reverse=True)
        sources=[item]
        for other in partners:
            if publisher(other["name"]) not in {publisher(x["name"]) for x in sources}:
                sources.append(other)
            if len(sources)>=(7 if quality else 2):
                break
        score=(36+15*affinity(item,partners[0])-(now-item["ts"])/7200+min(20,5*len(partners))
               +min(10 if quality else 30,10*len(TOPIC.findall(item["title"])))+min(14,len(item["text"])/100))
        if quality:
            score+=5*len(sources)+8*any(x["name"] in PRIMARY for x in sources)
            score+=sum(depth(x["title"]+" "+x["text"]) for x in sources)/len(sources)
            sources.sort(key=lambda x:x["name"] not in PRIMARY)
        ranked.append((score,sources))
    chosen=[]
    for _,pair in sorted(ranked,key=lambda p:-p[0]):
        if not any(related(pair[0],prior[0]) for prior in chosen):
            chosen.append(pair)
    return chosen


def best_reports(entries,history,now,limit=8):
    """Every fresh on-topic article on its own, best score first.

    Pulse falls back to these when no corroborated pair or official brief
    survives review, so a day with tech news never ends without a story.
    Disputed stories still need two publishers and are left out."""
    ranked=[]
    for item in entries:
        text=item["title"]+" "+item["text"][:700]
        if (not (TOPIC.search(text) or MECHANISM.search(text)) or DISPUTE.search(text)
                or any(related(item,old) for old in history)):
            continue
        score=(36-(now-item["ts"])/7200+min(30,10*len(TOPIC.findall(item["title"])))
               +min(14,len(item["text"])/100)+depth(item["title"]+" "+item["text"])+8*(item["name"] in PRIMARY))
        ranked.append((score,item))
    chosen=[]
    for _,item in sorted(ranked,key=lambda p:-p[0]):
        if not any(related(item,prior) for prior in chosen):
            chosen.append(item)
    return [[dict(item,fallback=True)] for item in chosen[:limit]]


def collect(names,history,now,quality=False,briefs=False):
    entries=[]
    for name in names:
        try:
            batch=list(stories(name,fetch(name,FEEDS[name]),now))[:50]
            entries.extend(batch)
            log.event("Pulse feed scanned",publisher=name,articles=len(batch))
        except Exception as exc:
            log.event("Pulse feed unavailable",level="warn",publisher=name,error=type(exc).__name__)
    ranked=candidates(entries,history,now,quality)
    singles=[]
    if briefs:
        for item in entries:
            if official(item) and not any(related(item,old) for old in history):
                singles.append(item)
        singles.sort(key=lambda x:(depth(x["text"][:1500])+int(bool(SECURITY.search(x["title"])))*5
                                   -(now-x["ts"])/7200),reverse=True)
    reports=best_reports(entries,history,now)
    log.event("Pulse stories ranked",articles=len(entries),candidates=len(ranked),official=len(singles),
              fallback=len(reports))
    ranked.extend([[dict(item,brief=True)] for item in singles])
    ranked.extend(reports)
    if not ranked:
        raise Skip("No fresh matching reports or eligible official announcements. Check feeds in Activity.")
    return ranked


def enrich(pair,quality=False):
    single=brief(pair)
    limit=8000 if quality else 2600
    for item in pair:
        if len(item["text"])<(3500 if quality else 1000):
            try:
                article=plain(fetch(item["name"],item["url"]).decode("utf-8","replace"),True)
                if len(article)>len(item["text"]):
                    item["text"]=article[:limit]
            except Exception as exc:
                log.event("Using Pulse feed excerpt",publisher=item["name"],error=type(exc).__name__)
        item["text"]=item["text"][:limit]
    pair[:]=[x for x in pair if len(x["text"])>=140]
    if single:
        if not brief(pair) or len(pair[0]["text"].split())<(80 if fallback(pair) else 130) or DISPUTE.search(pair[0]["text"]):
            raise Skip(("Report" if fallback(pair) else "Official report")+" has insufficient detail or needs corroboration.")
        return
    if len(pair)<2:
        raise Skip("Fewer than two articles had enough readable detail.")
