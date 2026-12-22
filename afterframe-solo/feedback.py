"""Learn the owner's taste from TV and movie Shorts they upload or delete.

Deleted Shorts keep a small marker in STATE (media.deleted). It now also records why the
Short was deleted and the ranking facts that chose it. Manual uploads in the YouTube ledger
count as kept. Autopilot uploads are not a judgement by the owner, so they are ignored.
"""
import json

from common import clean

REASONS = {
    "boring": "Not interesting",
    "cut": "Starts or ends badly",
    "framing": "Bad framing",
    "captions": "Caption problems",
    "unsuitable": "Spoiler or unsuitable",
}
# Only these reasons say something about scene choice. Framing and captions are render issues.
RANKING = {None, "boring", "cut", "unsuitable"}
MINIMUM = 6      # Decisions of each kind before the score threshold moves.
LOWER, RAISE = 5, 10


def snapshot(clip, reason=None):
    """The facts worth learning from, stored with the deletion marker."""
    edit = clip.get("edit") or {}
    # The minimum score filters window scores, before the final round rescales the finalists,
    # so learn from the window score when one was kept.
    facts = dict(reason=reason if reason in REASONS else None, title=clean(str(clip.get("title", "")), 100),
                 score=edit.get("window_score", clip.get("score")), pace=clip.get("pace"), genre=clip.get("genre"),
                 tone=edit.get("tone"), editor=edit.get("editor"), final_rank=edit.get("final_rank"),
                 seconds=round(clip["end"]-clip["start"], 1) if "end" in clip and "start" in clip else None)
    return {k: v for k, v in facts.items() if v is not None or k == "reason"}


def _load(path):
    try:
        if path.is_symlink():
            return None
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def deleted(state):
    """Deleted Shorts as (verdict, record, timestamp). Reads only local state."""
    rows = []
    for marker in state.glob("deleted-*-*.json"):
        record = _load(marker)
        if isinstance(record, dict) and "title" in record and record.get("editor") != "clip":
            rows.append(("deleted", record, marker.stat().st_mtime))
    return rows


def kept(state, out):
    """Manually uploaded media Shorts as (verdict, record, timestamp).

    Reads each episode manifest in the output folder at most once, because the output
    folder is often a network share."""
    rows = []
    ledger = state/"uploads"
    if not ledger.is_dir() or ledger.is_symlink():
        return rows
    manifests = {}
    for sent in ledger.glob("*.sent"):
        receipt = _load(sent)
        if not isinstance(receipt, dict) or receipt.get("automatic") or receipt.get("destination") in ("pulse", "twitch"):
            continue
        try:
            key, n = sent.stem.rsplit("-", 1)
            if key not in manifests:
                manifests[key] = _load(out/key/"episode.json")
            clip = manifests[key]["clips"][int(n)-1]
        except (TypeError, KeyError, IndexError, ValueError):
            continue
        if clip.get("kind") in ("tv", "movie", None):
            rows.append(("kept", snapshot(clip), sent.stat().st_mtime))
    return rows


def decisions(state, out, uploads=None):
    """Yield (verdict, record, timestamp) for media Shorts, newest first.

    Pass uploads, an earlier result of kept(), to skip reading the output folder again."""
    rows = deleted(state) + (kept(state, out) if uploads is None else list(uploads))
    rows.sort(key=lambda r: -r[2])
    return rows


def threshold(rows, base):
    """Move the minimum score to where it best separates kept from deleted Shorts.

    Stays within LOWER below and RAISE above the configured value, and only moves once
    there are enough scored decisions of each kind."""
    kept = [r["score"] for v, r, _ in rows if v == "kept" and type(r.get("score")) is int]
    dropped = [r["score"] for v, r, _ in rows if v == "deleted" and r.get("reason") in RANKING
               and type(r.get("score")) is int]
    if len(kept) < MINIMUM or len(dropped) < MINIMUM:
        return base
    def errors(t):
        return sum(s < t for s in kept) + sum(s >= t for s in dropped)
    return min(range(max(0, base-LOWER), min(100, base+RAISE)+1), key=lambda t: (errors(t), abs(t-base)))


def summary(state, out, base, uploads=None):
    """Settings for the ranking pass: an adjusted threshold and a few examples of taste."""
    rows = decisions(state, out, uploads)
    kept = [r["title"] for v, r, _ in rows if v == "kept" and r.get("title")][:4]
    deleted = [dict(title=r["title"], reason=REASONS.get(r.get("reason"), "No reason given"))
               for v, r, _ in rows if v == "deleted" and r.get("reason") in RANKING and r.get("title")][:4]
    reasons = {}
    for v, r, _ in rows:
        if v == "deleted":
            reasons[r.get("reason") or "none"] = reasons.get(r.get("reason") or "none", 0)+1
    return dict(score=threshold(rows, base), kept=kept, deleted=deleted,
                counts=dict(kept=sum(v == "kept" for v, _, _ in rows), deleted=sum(v == "deleted" for v, _, _ in rows)),
                reasons=reasons)
