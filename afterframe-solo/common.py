import json
import math
import os
from pathlib import Path
import tempfile
import urllib.error
import urllib.request

EXCHANGE = Path(os.getenv("EXCHANGE", "/exchange"))


class OutputCheckError(ValueError):
    """Only keep stream measurements, never the source path or container tags."""
    def __init__(self, expected, video, audio, video_s, audio_s):
        def display(value):
            return "unknown" if value is None else f"{value:.3f}s"

        self.expected_s=expected
        self.video_s=video_s
        self.audio_s=audio_s
        super().__init__(f"Expected H.264 1080x1920 + AAC, {display(expected)}. "
                         f"Video {video.get('codec_name','missing')} {video.get('width','?')}x{video.get('height','?')} "
                         f"{display(self.video_s)}, audio {audio.get('codec_name','missing')} {display(self.audio_s)}.")


def write(path, data):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        json.dump(data, f, ensure_ascii=False, allow_nan=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def read(path):
    return json.loads(path.read_text())


def clean(value, limit):
    if not isinstance(value, str):
        raise ValueError("Expected text")
    return " ".join(value.translate(str.maketrans("", "", "<>{}\\")).split())[:limit].strip()


# Models larger than the RTX 2060's 6 GB. Ollama keeps the layers that do not fit in system RAM
# and runs them on the CPU, so they work but answer several times slower. The value is roughly the
# RAM in GB the CPU part needs on a 6 GB card, with the default 6144-token context.
LARGE_MODELS={"qwen3:14b":6,"qwen3:30b-a3b":16,"qwen3:32b":17}
SLOW_FACTOR=6


def patience(model, seconds):
    """Request timeout for a model. Partly offloaded models get several times longer."""
    return seconds*SLOW_FACTOR if str(model) in LARGE_MODELS else seconds


def without_thinking(payload):
    """Qwen 3 reasons aloud by default. Ask Ollama for the direct JSON answer instead."""
    if str(payload.get("model","")).startswith("qwen3"):
        payload["think"]=False
    return payload


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("Invalid timestamp")
    return float(value)


class OllamaError(OSError):
    """Ollama answered with an error, such as a model that needs more memory than is free."""
    def __init__(self, status, detail):
        super().__init__(detail)
        self.code=status
        self.detail=detail


def generate(req, timeout):
    """POST to Ollama and return the reply's text. Keep Ollama's own error message on failure."""
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return json.load(response)["response"]
    except urllib.error.HTTPError as exc:
        raise ollama_error(exc) from None


def ollama_error(exc):
    """Turn Ollama's HTTP error reply into an OllamaError that keeps its message."""
    try:
        detail=json.loads(exc.read().decode("utf-8","replace")).get("error","")
    except (OSError,ValueError,AttributeError):
        detail=""
    return OllamaError(exc.code, clean(str(detail),300) if detail else f"HTTP {exc.code}")
