"""Read-only queue report for the NAS."""
from controller import STATE, OUT, EXCHANGE, read


def report(key):
    job = EXCHANGE/key
    error = STATE/f"{key}.error.json"
    if error.exists():
        return "controller error: " + read(error)["reason"]
    manifest = OUT/key/"episode.json"
    if manifest.exists():
        count = len(read(manifest)["clips"])
        sent = len(list((STATE/"uploads").glob(f"{key}-*.sent")))
        return f"{count} rendered, {sent} sent"
    for filename, label in [("done", "archived"), ("analysis-error", "analysis error"),
                            ("plan", "render queued"), ("words", "ranking"),
                            ("request", "waiting for transcript")]:
        if (job/f"{filename}.json").exists():
            return label
    return "extracting"


if __name__ == "__main__":
    for path in sorted(STATE.glob("?"*20 + ".json")):
        print(path.stem, report(path.stem), read(path)["file"], sep="  ")
    for path in (STATE/"uploads").glob("*.pending"):
        print("Check YouTube Studio before resuming uploads", path.name)
