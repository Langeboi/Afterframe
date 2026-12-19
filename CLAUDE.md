# Afterframe developer handover

Start here if you received the project as a ZIP. The application is **Afterframe Solo** in `afterframe-solo/`. Run its commands from that directory because it uses local module names such as `controller`, `worker` and `common`. The older multi-host Cluster deployment (`afterframe/`) was retired; recover it from Git history if an existing Cluster installation needs maintenance.

The upstream repository is [Langeboi/Afterframe](https://github.com/Langeboi/Afterframe). The ZIP is a source snapshot. It includes test fixtures, design references, the bundled face detector, 3D meshes and sample voices. It omits Git history, local credentials, runtime data, the owner’s media and downloaded language, speech and voice model caches. For collaboration, compare your snapshot with the latest upstream changes and work on a branch. If you have only the ZIP, return a patch or list the changed files and tests. The archive grants no server or GitHub access.

## What to preserve

- The primary installation runs in an Ubuntu VM with an RTX 2060 6 GB passed through to Docker. The target host has a Ryzen 5900X and 32 GB RAM. Keep the low-memory and CPU fallbacks usable. Real performance depends on available resources, driver support and the model cache.
- Solo scans read-only TV and movie shares, groups episodes by series and supports manual queue control. Preserve the English track selection, phrase captions, story-based edits, Close framing, review controls and existing job history. Use licensed or synthetic fixtures in development.
- Pulse produces a daily English technology explainer. The default schedule is 01:00 Europe/Copenhagen. Eligible TV and movie work can start at boot. Pulse runs between jobs unless the optional daily hold is enabled. Its four-hour quality budget includes research, writing, narration and rendering. Let it finish early.
- Aim for a strong opening question, plain language, precise attribution, varied wording and a concrete visual example that pays off at the end. The preferred default voice is Michael. Keep the foreground clear, the background dim and gently animated, and the camera moving smoothly through recognizable components. Avoid repeating the same illustration for every sentence.
- Keep the two YouTube destinations separate. Use manual review for testing, leave automatic uploads disabled on a test install and never test with live publishing credentials. Do not copy real data into the repository. Avoid running queue resets or deploying over an active installation during development.

## Code map

| Area | Start with |
| --- | --- |
| Installation | Root `README.md`, `deploy.py`, `compose.yaml`, `.env.example`, `rtx2060/README.md` and `LIBRARIES.md`. The separate `compose.pulse.yaml` runs a dedicated news station. |
| Solo control | `controller.py` dispatches work. `media.py`, `preferences.py`, `resources.py`, `telemetry.py` and `status.py` handle libraries, settings, hardware, logs and status. |
| Dashboard | `dashboard.py` serves the Starlette API and static `web/` HTML, JS and CSS. Pulse settings and review are in `web/pulse.js`. |
| TV and movies | `controller.produce` runs the per-source stages (inspect, audio, transcript, render, publish) as separate functions. Then `speech.py`, `subtitles.py`, `worker.py`, `story_arc.py`, `short_metadata.py`, `render.py`, `close.py`, `screening.py` and `caption_sync.py`. |
| Publishing | `autopilot.py`, `delivery.py` and `youtube.py`. Check the Solo README for OAuth and channel separation. |
| Pulse production | Root `PULSE.md`, then `pulse.py` for schedule, retries, budget and local output. `pulse_feeds.py` reads the feeds and picks the article pair; `pulse_news.py` handles drafting and review with Ollama. `pulse_motion.py` chooses and captures 3D shots, built from `pulse_hardware.py` (devices), `pulse_attention.py` (attention-math scenes), `pulse_materials.py` (shared colours and finishes) `pulse_rigs.py` (shots around rigged Blender assets loaded by `pulse_assets.py` from `assets/*.glb`) and `pulse_models.py` (the per-edition story model the writer designs in `pulse_news.with_model`). `pulse_voice.py` and `pulse_video.py` handle narration, composition and verification. |

## Continuing the animation work

Compare [the new render](design/Pulse-Smooth.mp4) with [the earlier cut-based version](design/Pulse-Continuity.mp4). Both use the same recorded demo narration and a hand-written explanation of TCP. These are 360 × 640, 30 fps previews with estimated caption timings. The renderer produces 1080 × 1920 H.264/AAC. The preview tests picture continuity with one sample per frame. It does not exercise live news selection, fresh speech generation or the full high-detail budget.

1. `pulse_visuals.direct` maps narration to actions. The legacy `cuts` and `cut_at` values are normalized timing cues. `pulse_scenes.camera_moves` centers a non-overlapping move around each cue. `camera` blends pan, elevation, zoom and travel on two paths using the same subject time. The shutter samples across each cue.
2. `pulse_scenes.prepare` scores camera candidates. `motion.move_windows_s` in the finished `pulse.json` contains [start, center, end] in absolute video seconds. Look for **Pulse scene framed** in Activity. The review desk reads `timings.animation.moves` and can still display older records with `cuts`.
3. `pulse_flow.py` connects compatible scenes using shared named 3D parts. Keep the identity of each photo strip or component across the handoff. Unrelated scenes can wipe or dissolve. `pulse_motion.py` supplies hardware and `pulse_sets.py` supplies ambient motion on the edition clock.
4. `pulse_gl.py` uses headless EGL and ModernGL. Each sample renders a shadow map, a linear HDR pass and an ambient occlusion pass, and `Stage.begin`/`finish` wrap an exposure so samples add up on the GPU before bloom and tone mapping. A single `capture` outside an exposure still returns a finished image. The per-instance material travels through a flat shader varying so rounding cannot make the first printed strip flicker. Keep `pulse_meshes.npz` with the renderer. Its Blender generator lives under `tools/`. Inspect `fallback_frame` and the renderer logs if a render unexpectedly switches to illustrations.
5. The old preview jumped near 2.33, 8.67, 16.47, 21.67, 29.20, 33.87 and 36.03 seconds. Inspect these spots separately from the five scene boundaries around 6.12, 13.39, 19.47, 25.58 and 31.53. Compare the subject area without captions. For a different story, take times from its own camera plan.

## Local verification

Use a disposable checkout, scratch storage and a Python 3.12 virtual environment. Install FFmpeg with ffprobe, DejaVu fonts, EGL and Mesa drivers. The Solo Dockerfile lists Linux packages. The root deployment tests require Docker Compose 2.24 or newer. Node is useful for checking dashboard JavaScript.

From the repository root, with the virtual environment active, run

```sh
python3 -m pip install -r afterframe-solo/requirements.txt httpx
python3 -m unittest -q test_deploy
cd afterframe-solo
node --check web/pulse.js
SMOKE=1 python3 -m unittest -q test_pulse_scenes test_pulse_flow
SMOKE=1 python3 -m unittest -q
```

Without EGL, omit `SMOKE=1` for a partial run and report the skipped checks. For an isolated installation, use two empty local library directories, a fresh external ROOT and a separate output directory. Follow the root README and its bundled Clockwork sample. Keep the dashboard bound to localhost. A ZIP install uses `python3 deploy.py up` after configuration. The update command requires a clean Git checkout. Back up persistent data before a real upgrade.

When reviewing an issue, collect the commit, job ID, affected timestamp, relevant Activity events, encoder, renderer and sampling level. For Pulse, inspect the matching Studio export. Redact personal paths, OAuth data and passwords before sharing logs.
