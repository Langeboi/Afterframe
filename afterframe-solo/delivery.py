"""Generate local, portable YouTube Studio packages without contacting Google."""
import json
import tempfile
from zipfile import ZipFile
from starlette.responses import StreamingResponse
from starlette.background import BackgroundTask
from common import read
from preferences import CATEGORIES


def stamp(seconds):
    seconds,ms=divmod(max(0,round(seconds*1000)),1000)
    minutes,s=divmod(seconds,60)
    return f"{minutes//60:02}:{minutes%60:02}:{s:02},{ms:03}"


def subtitles(clip):
    words=clip["words"]
    start=clip["start"]
    cues=[]
    i=0
    while i<len(words):
        j=i+1
        while j<len(words) and j-i<6 and words[j][0]-words[j-1][1]<0.48:
            j+=1
        text=" ".join(w[2] for w in words[i:j]).replace("\n"," ")
        cues.append(f"{len(cues)+1}\n{stamp(words[i][0]-start)} --> {stamp(words[j-1][1]-start)}\n{text}\n\n")
        i=j
    return "".join(cues)


def bundle(path,draft,poster,plan,key,n):
    tmp=tempfile.TemporaryFile()
    try:
        with ZipFile(tmp,"w") as archive:
            archive.write(path,"short.mp4")
            archive.writestr("title.txt",draft["title"])
            archive.writestr("description.txt",draft["description"])
            archive.writestr("youtube.json",json.dumps(dict(draft,categoryName=CATEGORIES[draft["category"]]),
                                                       ensure_ascii=False,indent=2))
            review=path.parent/"pulse.json"
            if path.name=="pulse.mp4":
                if review.is_file() and not review.is_symlink() and review.stat().st_size<=100000:
                    archive.write(review,"pulse.json")
            if poster.is_file() and not poster.is_symlink() and not poster.parent.is_symlink():
                archive.write(poster,"preview.jpg")
            if plan.is_file() and not plan.is_symlink() and not plan.parent.is_symlink():
                clips=read(plan)
                if len(clips)>=n:
                    archive.writestr("captions.srt",subtitles(clips[n-1]))
        size=tmp.tell()
        tmp.seek(0)
    except Exception:
        tmp.close()
        raise
    return StreamingResponse(iter(lambda:tmp.read(256*1024),b""),media_type="application/zip",
        headers={"Content-Disposition":f'attachment; filename="afterframe-{key}-{n}.zip"',
                 "Content-Length":str(size)},background=BackgroundTask(tmp.close))
