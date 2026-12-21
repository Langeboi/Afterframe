"""A second look at each chosen Short: its cut points and caption spelling, in one request.

The model can only pick between precomputed sentence boundaries and can only respell a few
words in place. Word timings never move: a respelled word keeps its own start and end, and a
respelled phrase keeps the start of its first word and the end of its last."""
from bisect import bisect_left
import difflib
import re

import accents
import screening
import story_arc
import telemetry as t
from caption_sync import sentence_end as terminal
from common import clean

NEARBY=3      # Sentences either side of the current start or end that the model may move to.
CONTEXT=4     # Extra sentences shown around the cut so the model can judge the setup.
MAX_FIXES=6
GAP=3         # Seconds kept between Shorts from the same episode, as in worker.select.

INTEGER={"type":"integer"}
FIX=story_arc.schema(line=INTEGER,heard=dict(type="string",maxLength=40),correct=dict(type="string",maxLength=40))
CUT=dict(start=INTEGER,end=INTEGER,complete={"type":"boolean"},reason=dict(type="string",maxLength=160))
OUTPUT=story_arc.schema(**CUT,fixes=dict(type="array",maxItems=MAX_FIXES,items=FIX))
CUT_ONLY=story_arc.schema(**CUT)

TASK="""Check one vertical Short cut from a TV episode or film. lines are numbered dialogue
sentences. current gives the chosen first and last line, and turn the turning point.
Choose start from start_options and end from end_options. A new viewer must understand the
situation within the first seconds, so open on the setup: the question, request or claim that
the rest answers. End on the line that lands the answer, joke, reveal or a finished thought.
Keep current when it already does both. Move the start earlier only to include setup the scene
needs, later only to skip a slow or unrelated opening. Move the end earlier when the current end
runs past the payoff into a new subject, later only when the last line leaves a thought unfinished
or the reply is in the next line. Set complete to false when no option gives a complete setup
and payoff. reason is one short sentence about the cut."""

FIX_TASK="""
The lines come from speech recognition, which mishears names and unusual words. fixes lists clear
mistakes in lines between your start and end: line is the line number, heard the exact wrong words
as they appear in that line, correct the right words. Fix a name that sounds like one in names or
the show title, or a word that makes no sense in context and sounds like the right one. Never
rephrase, add or remove words, censor, translate, or change grammar, slang or tense. Leave fixes
empty when unsure. At most six."""

WORD=re.compile(r"[^\W\d_]+(?:['’\-][^\W\d_]+)*")
PUNCTUATION=".,!?…:;\"'“”‘’()[]-–— "


def locate(rows,seconds):
    """Index of the sentence that starts at this time, or None."""
    k=bisect_left([r[0] for r in rows],seconds-.002)
    if k<len(rows) and abs(rows[k][0]-seconds)<=.002:
        return k
    return None


def finishing(rows,seconds):
    k=bisect_left([r[1] for r in rows],seconds-.002)
    if k<len(rows) and abs(rows[k][1]-seconds)<=.002:
        return k
    return None


class Bounds:
    """The sentence boundaries a Short may move to, with the same rules as worker.select."""

    def __init__(self,rows,duration,low,normal,limit,resolution):
        self.rows,self.duration,self.low,self.normal,self.limit=rows,duration,low,normal,limit
        self.resolution=resolution

    def opening(self,k):
        rows=self.rows
        prior=rows[k-1] if k else None
        start=rows[k][0]
        if prior and not terminal(prior[2]) and start-prior[1]<.65:
            return None
        return start-min(.18,start,max(0,start-prior[1]) if prior else start)

    def interval(self,k,m):
        rows=self.rows
        a=self.opening(k)
        if a is None or m<=k+1:
            return None
        after=rows[m+1] if m+1<len(rows) else None
        if self.resolution(rows[m],after) is None:
            return None
        end=rows[m][1]
        if end-a>self.limit:
            return None
        cap=self.normal if end-a<=self.normal else self.limit
        b=min(end+.65,self.duration,a+cap,after[0] if after else self.duration)
        return (a,b) if b-a>=self.low else None


def options(bounds,i,j,turn,others):
    """Every valid (start, end) pair near the current cut, keeping the turn inside."""
    rows=bounds.rows
    pairs={}
    for k in range(max(0,i-NEARBY),min(turn,i+NEARBY+1)):
        for m in range(max(turn+1,j-NEARBY),min(len(rows),j+NEARBY+1)):
            span=bounds.interval(k,m)
            if span and all(span[1]+GAP<=a or span[0]>=b+GAP for a,b in others):
                pairs[k,m]=span
    return pairs


def plausible(heard,correct,names):
    """A respelling, not a rewrite: similar letters, or a known name that sounds close."""
    a=" ".join(heard).casefold()
    b=" ".join(correct).casefold()
    if a==b and " ".join(heard)==" ".join(correct):
        return False
    if screening.SWEAR.search(" ".join(correct)) and not screening.SWEAR.search(" ".join(heard)):
        return False
    ratio=difflib.SequenceMatcher(None,a,b).ratio()
    known=all(accents.token(w) in names for w in correct)
    return ratio>=.5 or (known and ratio>=.34)


def core(text):
    return text.strip(PUNCTUATION).casefold()


def dressed(old,new):
    """Keep the original token's surrounding punctuation and possessive ending."""
    lead=re.match(r"^\W*",old).group()
    trail=re.search(r"\W*$",old).group()
    middle=old[len(lead):len(old)-len(trail)]
    ending=re.search(r"['’]s$",middle)
    if ending and not re.search(r"['’]s$",new):
        new+=ending.group()
    return lead+new+trail


def respell(words,fixes,rows,first,last,names):
    """Apply fixes to the Short's words in place of the misheard ones. Returns what changed."""
    words=[list(w) for w in words]
    changed=[]
    for fix in fixes[:MAX_FIXES]:
        if not isinstance(fix,dict) or type(fix.get("line")) is not int or not first<=fix["line"]<=last:
            continue
        if not isinstance(fix.get("heard"),str) or not isinstance(fix.get("correct"),str):
            continue
        heard=[core(w) for w in fix["heard"].split()]
        correct=[w.strip(PUNCTUATION) for w in fix["correct"].split()]
        if not 1<=len(heard)<=3 or not 1<=len(correct)<=4 or not all(WORD.fullmatch(w) for w in correct):
            continue
        if not plausible(heard,correct,names):
            continue
        a,b=rows[fix["line"]][0],rows[fix["line"]][1]
        line=[n for n,w in enumerate(words) if a-.002<=w[0] and w[1]<=b+.002]
        # A possessive counts as its name, so "Shirley's" matches a fix for "Shirley".
        cores=[re.sub(r"['’]s$","",core(words[n][2])) for n in line]
        heard=[re.sub(r"['’]s$","",w) for w in heard]
        for s in range(len(line)-len(heard)+1):
            if cores[s:s+len(heard)]!=heard:
                continue
            span=line[s:s+len(heard)]
            before=" ".join(words[n][2] for n in span)
            if len(correct)==len(span):
                for n,new in zip(span,correct):
                    words[n][2]=dressed(words[n][2],new)
                after=" ".join(words[n][2] for n in span)
            else:
                # Different word counts become one caption token over the same time span.
                old=re.match(r"^\W*",words[span[0]][2]).group()+re.sub(r"^\W*","",words[span[-1]][2])
                after=dressed(old," ".join(correct))
                words[span[0]:span[-1]+1]=[[words[span[0]][0],words[span[-1]][1],after]]
            if after!=before:
                changed.append([before,after])
            break
    return words,changed


def review(plan,words,rows,duration,settings,request,names,rules):
    """Ask once per Short whether its cut opens on the setup and ends on the payoff, and
    for any misheard names in its captions. Failures leave the plan unchanged."""
    low,normal=settings.get("minimum",30),settings.get("maximum",59)
    high=settings.get("contextMax",90) if normal==59 else normal
    whisper=(request or {}).get("transcript","Whisper")=="Whisper"
    starts=[w[0] for w in words]
    label=re.split(r"(?i)\bs\d+e\d+\b",(request or {}).get("label",""))[0].strip(" -._")
    shown=sorted(names)[:40]
    for n,clip in enumerate(plan,1):
        if clip.get("segments") or not clip.get("words") or not isinstance(clip.get("edit"),dict):
            continue  # Story Shorts join separate scenes and keep their own plan.
        if rules.get("admitted") and not rules["admitted"]():
            return plan
        if t.current.get("stage")=="Ranking scenes":
            t.progress(47,phase=f"Checking cuts and captions · {n} / {len(plan)}")
        edit=clip["edit"]
        i=locate(rows,clip["words"][0][0])
        j=finishing(rows,clip["words"][-1][1])
        turn=locate(rows,clip["start"]+edit.get("turn",-1))
        if None in (i,j,turn) or not i<turn<j:
            t.event("Cut check skipped",level="warn",clip=n,reason="Cut does not match sentence boundaries")
            continue
        bounds=Bounds(rows,duration,low,normal,high if edit.get("context") else normal,rules["resolution"])
        others=[(c["start"],c["end"]) for c in plan if c is not clip and not c.get("segments")]
        others+=[s for c in plan if c.get("segments") for s in c["segments"]]
        pairs=options(bounds,i,j,turn,others)
        pairs.setdefault((i,j),(clip["start"],clip["end"]))
        lo,hi=max(0,i-NEARBY-CONTEXT),min(len(rows),j+NEARBY+CONTEXT+1)
        data=dict(show=label,lines={k:clean(rows[k][2],300) for k in range(lo,hi)},
                  current=dict(start=i,end=j),turn=turn,
                  start_options=sorted({k for k,_ in pairs}),end_options=sorted({m for _,m in pairs}))
        if whisper:
            data["names"]=[name.title() for name in shown]
        try:
            reply=story_arc.request(TASK+(FIX_TASK if whisper else ""),data,OUTPUT if whisper else CUT_ONLY,predict=400)
        except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
            t.event("Cut and caption check unavailable",level="warn",error=type(exc).__name__)
            return plan
        if not isinstance(reply,dict):
            continue
        cut=(reply.get("start"),reply.get("end"))
        if cut not in pairs:
            cut=(i,j)
        a,b=pairs[cut]
        first,last=cut
        begin=bisect_left(starts,rows[first][0])
        finish=bisect_left(starts,rows[last][1])
        clip_words=[list(w) for w in words[begin:finish] if w[1]<=rows[last][1]]
        if cut!=(i,j) and rules["pacing"](clip_words) is None:
            cut,first,last=(i,j),i,j
            a,b=clip["start"],clip["end"]
            clip_words=[list(w) for w in clip["words"]]
        if cut!=(i,j):
            edit["cut"]=dict(start_s=round(a-clip["start"],2),end_s=round(b-clip["end"],2),
                             reason=clean(reply.get("reason") or "",160))
            if last!=j:
                edit.pop("audio",None)  # Loudness clues described the old last line.
            if b-a<=normal+.001:
                edit.pop("context",None)
            clip.update(start=a,end=b)
            clip["pace"]=rules["pacing"](clip_words)
        if reply.get("complete") is False:
            edit["complete"]=False
            t.event("Short may lack a setup or payoff",level="warn",clip=n,reason=clean(reply.get("reason") or "",160))
        fixed=[]
        if whisper and isinstance(reply.get("fixes"),list):
            clip_words,fixed=respell(clip_words,reply["fixes"],rows,first,last,set(names))
            if fixed:
                edit["captions_fixed"]=fixed
        clip["words"]=clip_words
        edit.update(turn=round(rows[turn][0]-a,3),payoff=round(rows[last][0]-a,3),tail=round(b-rows[last][1],3),
                    turn_word=sum(w[0]<rows[turn][0] for w in clip_words))
        t.event("Cut and captions checked",clip=n,moved=cut!=(i,j),start_s=edit.get("cut",{}).get("start_s",0),
                end_s=edit.get("cut",{}).get("end_s",0),caption_fixes=len(fixed))
    return plan
