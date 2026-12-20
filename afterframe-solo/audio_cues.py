"""Loudness hints for scene selection.

The English dialogue track is reduced to one loudness value every 0.1 seconds. Compared with
the episode's typical speech level and the transcript's word timings, that shows three clues
a transcript cannot: a burst of sound right after the last line (laughter, a music sting, a
crash), a raised voice inside the exchange, and a hush just before the payoff line. They are
hints for the ranker, never proof, and never change where a clip starts or ends.
"""
import math
import subprocess
import time

import numpy as np

from common import read, write
import telemetry as t

RATE = 10                 # loudness frames per second
SAMPLES = 8000            # decoding rate in Hz, plenty for loudness
FLOOR = -90.0
REACTION, RAISED, HUSH = "reaction", "raised", "hush"
BONUS = {REACTION: 6, RAISED: 3, HUSH: 3}
FF = ["ffmpeg", "-nostdin", "-v", "error"]


def measure(path, track=None, timeout=900):
    """Return the loudness in dBFS of each 0.1 second frame of a file's audio."""
    cmd = FF + ["-i", str(path)]
    if track is not None:
        cmd += ["-map", f"0:a:{int(track)}"]
    cmd += ["-vn", "-ac", "1", "-ar", str(SAMPLES), "-f", "s16le", "-"]
    frame = SAMPLES // RATE
    levels, rest = [], b""
    started = time.monotonic()
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        try:
            while chunk := proc.stdout.read(frame * 2 * 600):
                if time.monotonic() - started > timeout:
                    raise TimeoutError("Audio measurement took too long")
                data = rest + chunk
                usable = len(data) // (frame * 2) * frame * 2
                rest = data[usable:]
                if usable:
                    levels.extend(_db(np.frombuffer(data[:usable], "<i2").reshape(-1, frame)))
        finally:
            proc.kill()
    if proc.returncode not in (0, -9) and not levels:
        raise OSError("Audio measurement failed")
    if rest:
        levels.extend(_db(np.frombuffer(rest[:len(rest)//2*2], "<i2").reshape(1, -1)))
    return levels


def _db(frames):
    rms = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1)) / 32768
    return [round(max(FLOOR, 20 * math.log10(v)) if v > 0 else FLOOR, 1) for v in rms]


def load(job, source, track=None):
    """Read cached levels or measure them from the extracted speech or the source track."""
    cache = job / "audio.json"
    if cache.exists():
        data = read(cache)
        if isinstance(data, dict) and data.get("rate") == RATE and isinstance(data.get("levels"), list):
            return data["levels"]
    started = time.monotonic()
    speech = job / "speech.flac"
    levels = measure(speech) if speech.exists() else measure(source, track)
    write(cache, dict(rate=RATE, levels=levels))
    t.event("Audio cues measured", seconds=round(len(levels) / RATE), elapsed_s=round(time.monotonic() - started, 1))
    return levels


class Cues:
    """Relate loudness to the transcript and describe a candidate scene."""

    def __init__(self, levels, words):
        self.levels = np.asarray(levels, dtype=np.float32)
        self.speech = np.zeros(len(self.levels), dtype=bool)
        for start, end, _ in words:
            a, b = max(0, int(start * RATE) - 1), min(len(self.levels), int(math.ceil(end * RATE)) + 1)
            self.speech[a:b] = True
        spoken = self.levels[self.speech & (self.levels > FLOOR)]
        # Too little measured speech to tell what is loud for this episode.
        self.baseline = float(np.median(spoken)) if len(spoken) >= 50 else None

    def _span(self, a, b):
        a, b = max(0, int(a * RATE)), min(len(self.levels), int(math.ceil(b * RATE)))
        return slice(a, max(a, b))

    def hints(self, start, payoff_start, payoff_end):
        """List the audio clues for a scene from start to the end of its final line."""
        if self.baseline is None:
            return []
        base, found = self.baseline, []
        # Background under the exchange itself, so a constant score or crowd is not a reaction.
        # The quietest tenth of the exchange is the bed, even when the lines leave no clear gaps.
        inside = self.levels[self._span(start, payoff_start)]
        bed = float(np.percentile(inside, 10)) if len(inside) else FLOOR
        after = self._span(payoff_end + .05, payoff_end + 2.5)
        burst = self.levels[after][~self.speech[after]]
        burst = burst[burst >= max(base - 4, bed + 6)]
        if len(burst) >= 5:
            found.append(REACTION)
        spoken = self._span(start, payoff_end)
        voiced = self.levels[spoken][self.speech[spoken]]
        if np.count_nonzero(voiced >= base + 9) >= 4:
            found.append(RAISED)
        before = self._span(max(start + 3, payoff_start - 2), payoff_start)
        quiet = self.levels[before][~self.speech[before]]
        if np.count_nonzero(quiet <= base - 20) >= 6:
            found.append(HUSH)
        return found


def bonus(hints):
    return min(10, sum(BONUS.get(h, 0) for h in hints))
