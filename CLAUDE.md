# Afterframe developer handover

Start here if you received the project as a ZIP. The application is **Afterframe Solo** in `afterframe-solo/`. Run its commands from that directory because it uses local module names such as `controller`, `worker` and `common`. The older multi-host Cluster deployment (`afterframe/`) was retired; recover it from Git history if an existing Cluster installation needs maintenance.

The upstream repository is [Langeboi/Afterframe](https://github.com/Langeboi/Afterframe). The ZIP is a source snapshot. It includes test fixtures, design references and the bundled face detector. It omits Git history, local credentials, runtime data, the owner’s media and downloaded language, speech and voice model caches. For collaboration, compare your snapshot with the latest upstream changes and work on a branch. If you have only the ZIP, return a patch or list the changed files and tests. The archive grants no server or GitHub access.

## What to preserve

- The primary installation runs in an Ubuntu VM with an RTX 2060 6 GB passed through to Docker. The target host has a Ryzen 5900X and 32 GB RAM. Keep the low-memory and CPU fallbacks usable. Real performance depends on available resources, driver support and the model cache.
- Solo scans read-only TV and movie shares, groups episodes by series and supports manual queue control. Preserve the English track selection, phrase captions, story-based edits, Close framing, review controls and existing job history. Use licensed or synthetic fixtures in development.
- The Clips page handles public batches without Twitch sign-in. Limit downloads to supported public video links, channel lists or opted-in public Twitch discovery, require permission, preserve platform and creator credits and hold these imports for review. The optional Twitch API scheduler retains its separate broadcaster and editor checks.
- Keep the two YouTube destinations separate. Use manual review for testing, leave automatic uploads disabled on a test install and never test with live publishing credentials. Do not copy real data into the repository. Avoid running queue resets or deploying over an active installation during development.

## Code map

| Area | Start with |
| --- | --- |
| Installation | Root `README.md`, `deploy.py`, `compose.yaml`, `.env.example`, `rtx2060/README.md` and `LIBRARIES.md`. |
| Solo control | `controller.py` dispatches work. `media.py`, `preferences.py`, `resources.py`, `telemetry.py` and `status.py` handle libraries, settings, hardware, logs and status. |
| Dashboard | `dashboard.py` serves the Starlette API and static `web/` HTML, JS and CSS. The Twitch page is in `web/twitch.js`. |
| TV and movies | `controller.produce` runs the per-source stages (inspect, audio, transcript, render, publish) as separate functions. Then `speech.py`, `subtitles.py`, `worker.py`, `story_arc.py`, `short_metadata.py`, `render.py`, `close.py`, `screening.py` and `caption_sync.py`. |
| Publishing | `autopilot.py`, `delivery.py` and `youtube.py`. Check the Solo README for OAuth and channel separation. |
| Online clips | `clip_discovery.py` for the public Twitch schedule, ranking and shared worker. `clip_download.py` for public link batches and Twitch channel lists. `twitch.py` for sign-in, search, downloads and records (runs in the dashboard process). `twitch_edit.py` for the edit plan, facecam detection, layout and credits. |

## Local verification

Use a disposable checkout, scratch storage and a Python 3.12 virtual environment. Install FFmpeg with ffprobe and DejaVu fonts. The Solo Dockerfile lists Linux packages. The root deployment tests require Docker Compose 2.24 or newer. Node is useful for checking dashboard JavaScript.

From the repository root, with the virtual environment active, run

```sh
python3 -m pip install -r afterframe-solo/requirements.txt httpx
python3 -m unittest -q test_deploy
cd afterframe-solo
node --check web/twitch.js
SMOKE=1 python3 -m unittest -q test_clip_discovery test_clip_download test_twitch
SMOKE=1 python3 -m unittest -q
```

Omit `SMOKE=1` for a partial run and report the skipped checks. For an isolated installation, use two empty local library directories, a fresh external ROOT and a separate output directory. Follow the root README and its bundled Clockwork sample. Keep the dashboard bound to localhost. A ZIP install uses `python3 deploy.py up` after configuration. The update command requires a clean Git checkout. Back up persistent data before a real upgrade.

When reviewing an issue, collect the commit, job ID, affected timestamp, relevant Activity events and encoder. Redact personal paths, OAuth data and passwords before sharing logs.
