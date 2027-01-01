"""Text to speech in its own process, so it can be ended to free the graphics card.

Run by server.py. Reads one JSON request a line and answers with JSON lines: {"note"}, {"done"} or {"error"}."""
from functools import partial
import gc
import hashlib
import json
import os
from pathlib import Path
import sys
import urllib.request

MODELS = Path(os.getenv("HF_HOME", "/models"))
QWEN = "Qwen/Qwen3-TTS-12Hz-1.7B-"
KOKORO = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
SAMPLE = ("It started with a rumour, on an ordinary morning, in a town where nothing ever happened. "
          "By the end of the week, everyone had an opinion, and nobody could remember who said it first.")
loaded = {}
OUT = sys.stdout


def answer(**data):
    print(json.dumps(data), file=OUT, flush=True)


def qwen(kind):
    """Load one Qwen3-TTS model, on the graphics card when it fits and on the processor otherwise."""
    import torch
    from qwen_tts import Qwen3TTSModel
    if loaded.get("name") == kind:
        return loaded["model"]
    unload()
    where = ["cpu"] if loaded.get("no_gpu") or not torch.cuda.is_available() else ["cuda:0", "cpu"]
    for device in where:
        try:
            answer(note="Loading the voice model"+(" on the processor" if device == "cpu" else ""))
            model = Qwen3TTSModel.from_pretrained(QWEN+kind, attn_implementation="sdpa", device_map=device,
                                                  dtype=torch.float32 if device == "cpu" else torch.bfloat16)
            break
        except RuntimeError:
            if device == "cpu":
                raise
            loaded["no_gpu"] = True
            unload()
    # Turning speech codes into sound needs 800 MB at once by default, more than a 6 GB card has left.
    decoder = model.model.speech_tokenizer.model.decoder
    decoder.chunked_decode = partial(decoder.chunked_decode, chunk_size=60)
    loaded.update(name=kind, model=model, device=device)
    return model


def unload():
    for key in ("name", "model", "prompts"):
        loaded.pop(key, None)
    gc.collect()
    try:
        import torch
        torch.cuda.empty_cache()
    except (ImportError, RuntimeError):
        pass


def reference(voice):
    """A described voice comes out differently every time, so one recording is kept and copied from then on."""
    import soundfile as sf
    folder = MODELS/"afterframe-voices"
    folder.mkdir(exist_ok=True)
    path = folder/(hashlib.sha256(voice["description"].encode()).hexdigest()[:16]+".wav")
    if not path.exists():
        answer(note="Creating the voice for the first time")
        sounds, rate = qwen("VoiceDesign").generate_voice_design(text=SAMPLE, language="English", instruct=voice["description"])
        part = path.with_suffix(".part.wav")
        sf.write(part, sounds[0], rate)
        part.replace(path)
    return path


def speak(request):
    import soundfile as sf
    voice, text = request["voice"], request["text"]
    if voice["engine"] == "kokoro":
        from kokoro_onnx import Kokoro
        if loaded.get("name") != "kokoro":
            unload()
            folder = MODELS/"kokoro"
            folder.mkdir(exist_ok=True)
            for name in ("kokoro-v1.0.onnx", "voices-v1.0.bin"):
                if not (folder/name).exists():
                    answer(note=f"Downloading {name}")
                    urllib.request.urlretrieve(KOKORO+name, folder/(name+".part"))
                    (folder/(name+".part")).rename(folder/name)
            loaded.update(name="kokoro", model=Kokoro(str(folder/"kokoro-v1.0.onnx"), str(folder/"voices-v1.0.bin")))
        sound, rate = loaded["model"].create(text, voice=voice["speaker"], speed=1.0, lang="en-gb" if voice["speaker"][0] == "b" else "en-us")
    elif voice["engine"] == "design":
        path = reference(voice)
        model = qwen("Base")
        prompts = loaded.setdefault("prompts", {})   # In a dialogue the voices alternate.
        if path not in prompts:
            prompts[path] = model.create_voice_clone_prompt(ref_audio=str(path), ref_text=SAMPLE)
        sounds, rate = model.generate_voice_clone(text=text, language="English", voice_clone_prompt=prompts[path])
        sound = sounds[0]
    else:
        sounds, rate = qwen("CustomVoice").generate_custom_voice(text=text, language="English", speaker=voice["speaker"], instruct=request.get("tone", ""))
        sound = sounds[0]
    seconds = len(sound)/rate
    # A confused model can go silent or ramble on. Normal speech is about 2.5 words a second.
    words = max(1, len(text.split()))
    if not words/8 < seconds < 6+words*1.5:
        raise ValueError(f"The voice read {words} words in {seconds:.0f} seconds, which cannot be right")
    sf.write(request["path"], sound, rate)
    return seconds


def main():
    # Libraries print to standard output. Keep that stream for answers only.
    sys.stdout = sys.stderr
    for line in sys.stdin:
        request = json.loads(line)
        for attempt in range(3):
            try:
                answer(done=True, seconds=speak(request), device=loaded.get("device", "cpu"))
                break
            except Exception as exc:
                memory = "out of memory" in str(exc).lower()
                if memory and loaded.get("device") != "cpu" and not loaded.get("no_gpu"):
                    loaded["no_gpu"] = True
                    unload()
                elif attempt == 2 or not isinstance(exc, ValueError):
                    answer(error=f"{type(exc).__name__}: {str(exc)[:300]}")
                    break


if __name__ == "__main__":
    OUT = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)
    main()
