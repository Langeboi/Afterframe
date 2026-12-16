import json
import math
import os
from pathlib import Path
import tempfile

EXCHANGE = Path(os.getenv("EXCHANGE", "/exchange"))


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


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("Invalid timestamp")
    return float(value)
