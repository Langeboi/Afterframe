"""Read the same script with Kokoro and the large Qwen3-TTS, and find when each line starts."""
import gc, re, sys, time, urllib.request
from difflib import SequenceMatcher
from functools import partial
from report import DATA, load, save, say
from story import NARRATION, SCENES

QWEN = "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice"
TONE = ("Speak like a warm, engaging documentary storyteller talking to one friend. Natural pace, varied intonation, "
        "a little suspense, short pauses between sentences.")
KOKORO = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"


def kokoro_files():
    folder = DATA / "kokoro"
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("kokoro-v1.0.onnx", "voices-v1.0.bin"):
        if not (folder / name).exists():
            say(f"Downloading {name}")
            urllib.request.urlretrieve(KOKORO + name, folder / (name + ".part"))
            (folder / (name + ".part")).rename(folder / name)
    return folder


def words(text):
    return re.findall(r"[a-z0-9]+", text.lower().replace("'", "").replace("’", ""))


def line_starts(lines, heard, duration):
    """Match transcribed (word, start) pairs to the script. Gaps fall back to the share of letters spoken so far."""
    script = [(w, i) for i, line in enumerate(lines) for w in words(line)]
    spoken = [(w, t) for word, t in heard for w in words(word)]
    first, found = {}, {}
    for n, (_, i) in enumerate(script):
        first.setdefault(i, n)
    for a, b, size in SequenceMatcher(None, [w for w, _ in script], [w for w, _ in spoken], autojunk=False).get_matching_blocks():
        for k in range(size):
            line = script[a+k][1]
            # Only trust a match near the start of the line.
            if a + k - first[line] < 3:
                found.setdefault(line, spoken[b+k][1])
    total = sum(map(len, lines))
    starts = [0.0]
    for i in range(1, len(lines)):
        guess = duration * sum(map(len, lines[:i])) / total
        starts.append(max(starts[-1] + .4, found.get(i, guess)))
    return [round(s, 2) for s in starts], len(found)


def finish(key, name, sound, rate, seconds, where, reader):
    import numpy as np
    import soundfile as sf
    path = DATA / "voices" / f"{key}.wav"
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(path, sound, rate)
    duration = len(sound) / rate
    # Whisper wants 16 kHz. Passing samples also avoids its file reader, which breaks with newer PyAV versions.
    samples = np.interp(np.arange(0, len(sound), rate / 16000), np.arange(len(sound)), np.asarray(sound, dtype="float32").reshape(-1)).astype("float32")
    segments, _ = reader.transcribe(samples, language="en", word_timestamps=True)
    heard = [(w.word, w.start) for s in segments for w in s.words]
    starts, matched = line_starts([s["line"] for s in SCENES], heard, duration)
    results = load("voices")
    results[key] = dict(name=name, seconds=round(seconds, 1), duration=round(duration, 2), where=where, starts=starts, matched=matched)
    save("voices", results)
    say(f"{name}: {duration:.0f} s of speech in {seconds:.0f} s ({where}), {matched} of {len(SCENES)} lines timed")


def qwen_model(where):
    import torch
    from qwen_tts import Qwen3TTSModel
    options = {
        "GPU": dict(device_map="cuda:0", dtype=torch.bfloat16),
        "GPU + system memory": dict(device_map="auto", max_memory={0: "3GiB", "cpu": "20GiB"}, dtype=torch.bfloat16),
        "CPU": dict(device_map="cpu", dtype=torch.float32),
    }[where]
    model = Qwen3TTSModel.from_pretrained(QWEN, attn_implementation="sdpa", **options)
    # Turning the finished speech codes into sound needs 800 MB at once by default, more than a 6 GB card has left.
    decoder = model.model.speech_tokenizer.model.decoder
    decoder.chunked_decode = partial(decoder.chunked_decode, chunk_size=60)
    return model


def main():
    from faster_whisper import WhisperModel
    reader = WhisperModel("base.en", device="cpu", compute_type="int8")
    done = load("voices")
    if "kokoro" not in done:
        from kokoro_onnx import Kokoro
        folder = kokoro_files()
        engine = Kokoro(str(folder / "kokoro-v1.0.onnx"), str(folder / "voices-v1.0.bin"))
        start = time.monotonic()
        sound, rate = engine.create(NARRATION, voice="am_michael", speed=1.0, lang="en-us")
        finish("kokoro", "Kokoro, Michael", sound, rate, time.monotonic() - start, "CPU", reader)
    todo = [(k, s) for k, s in (("qwen-ryan", "Ryan"), ("qwen-aiden", "Aiden")) if k not in done]
    for where in ("GPU", "GPU + system memory", "CPU"):
        if not todo:
            break
        model = None
        try:
            say(f"Loading Qwen3-TTS 1.7B on {where}")
            model = qwen_model(where)
            while todo:
                key, speaker = todo[0]
                start = time.monotonic()
                sounds, rate = model.generate_custom_voice(text=NARRATION, language="English", speaker=speaker, instruct=TONE)
                sound = sounds[0]
                if not 20 < len(sound) / rate < 120:
                    raise RuntimeError(f"{speaker} read for {len(sound)/rate:.0f} s, which cannot be right")
                finish(key, f"Qwen3-TTS, {speaker}", sound, rate, time.monotonic() - start, where, reader)
                todo.pop(0)
        except Exception as e:
            say(f"Qwen3-TTS on {where} did not work: {type(e).__name__}: {str(e)[:300]}")
        del model
        gc.collect()
        try:
            import torch
            torch.cuda.empty_cache()
        except Exception:
            pass
    if todo:
        raise SystemExit("Qwen3-TTS did not finish")


def download():
    kokoro_files()
    from faster_whisper import download_model
    from huggingface_hub import snapshot_download
    say("Downloading Qwen3-TTS 1.7B")
    snapshot_download(QWEN)
    download_model("base.en")


if __name__ == "__main__":
    {"download": download, "read": main}[sys.argv[1]]()
