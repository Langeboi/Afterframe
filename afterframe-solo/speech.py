"""Short-lived process releases model RAM/VRAM before scene scoring starts."""
from pathlib import Path
import sys
from common import write


def transcribe(job, model, device, threads):
    from faster_whisper import WhisperModel
    engine = WhisperModel(model, device=device, cpu_threads=int(threads),
                          compute_type="int8_float16" if device=="cuda" else "int8")
    segments,info = engine.transcribe(str(job/"speech.flac"), word_timestamps=True,language="en",
        vad_filter=True,beam_size=3,condition_on_previous_text=False)
    words=[]
    last=0
    for segment in segments:
        words.extend([round(w.start,3),round(w.end,3),w.word.strip()]
                     for w in segment.words if w.end>w.start and w.word.strip())
        percent=int(100*segment.end/max(.01,info.duration))
        if percent>last:
            print(f"speech:{percent}",flush=True)
            last=percent
    write(job/"words.json",words)


if __name__=="__main__":
    transcribe(Path(sys.argv[1]), *sys.argv[2:])
