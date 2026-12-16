# Afterframe

**Version 0.6** · [Native Debian 13 guest installation](DEBIAN.md) · [Dashboard and troubleshooting](DASHBOARD.md)

For a TrueNAS Debian container, start with DEBIAN.md. See [library setup](../LIBRARIES.md) for read-only TV and movie shares, subtitle reuse and priority. The following Docker setup remains available for Docker deployments. Both use the same exchange format.

A three-host project for turning TV and movie dialogue into single-channel YouTube Shorts. Use episodes you own or have permission to publish. The software cannot establish ownership, determine fair use or guarantee monetization.

## Where the work happens

| Server | Work | Storage |
| --- | --- | --- |
| 1 · TrueNAS SCALE | Watch inbox, dispatch work, validate edits, compose frames on CPU, encode with Arc A310 via VAAPI, publish to YouTube | Original episodes, queue, renders, credentials |
| 2 · Ryzen 5900X · 32 GB | Faster-Whisper Turbo on the RTX 2060 6 GB | Local speech model cache and exchange |
| 3 · Ryzen 3700X · 16 GB | Qwen2.5 7B through Ollama on the RTX 3080 10 GB, scene selection, titles and descriptions | Local Ollama cache and exchange |

The NAS first checks for usable subtitles. A matching text track supplies words.json directly, skipping the speech worker. Otherwise the NAS creates a mono 16 kHz FLAC and publishes a request by atomic rename. A 45-minute track is about 86 MB before lossless compression. Server 2 consumes the FLAC and publishes words.json by atomic rename. Server 3 reads only the request and transcript for each job and publishes plan.json. The two workers can process successive episodes concurrently. The NAS renders and uploads. Only the NAS needs original episodes or YouTube credentials. Both compute hosts are trusted with the exchange. No Ollama port needs to be exposed on the LAN.

**Upgrading from two machines** — stop the combined analyzer before starting the new services. Preserve the exchange, state, and outputs. A complete transcript or plan is reused. Keep exactly one controller, one speech process and one ranker. The old compute.yaml and worker role remain for the two-machine layout only. Never run both layouts on one exchange.

**Editing styles.** New controllers default to Close with local face detection, shot-based framing and lower progressive captions. For an existing installation set `EDIT_STYLE=close` in nas.env or /etc/afterframe/controller.env and recreate the Compose controller or restart the native service. Use `focus` for the prior framing or `poster` for a persistent headline and full composition. See [the style guide](../README.md#editing). All output is 1080 × 1920 H.264/AAC at 30 fps.

## Install

Use the native Debian instructions for your NAS container. For Docker on any host, use Compose v2. Each Linux compute guest needs the appropriate NVIDIA card passed through and visible to its driver. TrueNAS CORE would need a separate Linux environment. Build from the project directory on each host. Allow space for Docker layers, CUDA, models and exports. The first run downloads weights from Hugging Face and Ollama.

### Server 1

1. Create a dedicated dataset such as `/mnt/tank/afterframe` with subdirectories `inbox`, `exchange`, `finished`, `state` and `secrets` plus `dashboard-auth`. Use a separate NFS-exportable dataset for exchange if needed. Grant the app UID read access to inbox and secrets, and write access to exchange, finished and state. Keep state, finished and credentials private to the NAS. Only trusted operators should have write access. Never put secrets in exchange.
2. Export **only exchange** over NFS read/write to the two compute guest IPs on a trusted LAN. Map all three app accounts to the same effective NAS identity. JSON files are owner-only. Atomic rename must work. Each compute host is trusted to supply metadata and cut decisions.
3. Copy `nas.env.example` to `nas.env`. Set ROOT and IDs. Find the Intel render node using `ls -l /dev/dri/by-path` and get its numeric group using `stat -c %g /dev/dri/renderD128` with the correct device. Set ARC_DEVICE and RENDER_GID. The host must recognize the Arc GPU. Leave uploads off. Create the [dashboard password](DASHBOARD.md) before starting. Include `-f shares.yaml` on NAS commands when using TV_SHARE and MOVIE_SHARE.

```sh
docker compose --env-file nas.env -f nas.yaml -f arc.yaml up -d --build
docker compose --env-file nas.env -f nas.yaml -f arc.yaml logs -f controller
```

For software H.264 encoding, omit `-f arc.yaml` on all NAS commands. This also works for troubleshooting driver issues. The optional Intel overlay changes the encoder only. It does not accelerate subtitle layout or speech detection.

### Servers 2 and 3 · separate Docker deployments

Install the NVIDIA driver, Docker Compose and NVIDIA Container Toolkit on each compute guest. Verify the correct card with `nvidia-smi -L`. Mount the same NFS export read/write on each host and make it persistent before starting Docker. Example with placeholder export and server name:

```sh
sudo mkdir -p /mnt/afterframe-exchange
sudo mount -t nfs nas.lan:/mnt/tank/afterframe/exchange /mnt/afterframe-exchange
mountpoint /mnt/afterframe-exchange
```

Set EXCHANGE_PATH in both env files to that mount. Configure the numeric UID/GID for the mapped NAS identity. Test creating and reading owner-only files across all three hosts. Do not start Docker against an empty, unmounted directory. If you replace the mount, recreate the containers.

**Server 2** — copy speech.env.example to speech.env. Set SPEECH_GPU to the full 2060 GPU UUID. Create CACHE_PATH on local disk and make it writable by APP_UID. If the 2060 runs low on memory set WHISPER_MODEL=small.

```sh
docker compose --env-file speech.env -f speech.yaml up -d --build
docker compose --env-file speech.env -f speech.yaml exec speech python preflight.py
```

**Server 3** — copy ranking.env.example to ranking.env and set LLM_GPU to the 3080 UUID. One quantized model and one concurrent generation keep memory use down. The pull service downloads the model once and exits successfully. The ranking client speaks to Ollama on the isolated Compose network.

```sh
docker compose --env-file ranking.env -f ranking.yaml up -d --build
docker compose --env-file ranking.env -f ranking.yaml exec ranker python preflight.py
```

Run the checks while idle to avoid loading a second speech model mid-episode. They check local storage, load Whisper on Server 2 and run a test prompt with a VRAM check on Server 3. For a Docker NAS check use:

```sh
docker compose --env-file nas.env -f nas.yaml -f arc.yaml exec controller python preflight.py
```

## First episode

Start with one licensed SDR episode. Copy it to inbox under a temporary extension and rename it to `Show.Name.S01E02.mkv` when complete. The controller handles top-level MKV, MP4, M4V and MOV files with a usable duration, video and first audio stream. It waits for 90 seconds of stable size and modification time. A paused copy can appear stable, so prefer the rename method. Leave originals in place through rendering.

```sh
docker compose --env-file nas.env -f nas.yaml -f arc.yaml exec controller python status.py
```

Read `finished/<job>/episode.json` and watch the MP4s on the NAS. The first pass aims for 5–10 scenes per 45 minutes. It considers roughly 36- and 53-second intervals at dialogue boundaries and asks Qwen to rank up to two per four-minute window with one minute of lookahead. It rejects overlaps and long speech gaps and keeps up to ten above MIN_SCORE. There is no forced minimum. Raising the threshold reduces output. Scores are subjective. Silent reveals, rapid action, multiple languages and dialogue over loud music can produce poor results. Visual analysis runs only on selected clips for framing. HDR tone mapping and translation are unavailable. Typography is tuned for Latin-script dialogue. Review the first batch for captions, plot accuracy and cut quality before enabling uploads.

An unchanged file is skipped after completion. Renaming, touching or replacing an input creates a new job. This is file identity tracking, not content fingerprinting. Avoid reintroducing previous exports. The controller deletes the FLAC after success but retains the transcript and edit plan. Keeping the NAS state, upload receipts and exchange records together prevents accidental reprocessing.

## Single-channel YouTube setup

Uploads default to off. Private uploads still send media to Google. Start with one private test for material you have rights to publish.

1. Enable YouTube Data API v3 in Google Cloud, configure OAuth consent and create a Desktop app OAuth client. On a computer with a browser, put its downloaded JSON in the project directory as `client_secret.json`. Use a private folder. Never commit or share the client file or token.
2. Run the following on that computer. Select the intended YouTube channel in the consent flow. Note the printed channel ID. Securely transfer just `token.json` to the NAS secrets directory. Ensure only the app user and admin can read it. Remove the extra local copy after secure transfer.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r youtube-requirements.txt
.venv/bin/python youtube.py
```

3. In nas.env set CHANNEL_ID to that exact ID, MADE_FOR_KIDS to true or false based on the actual audience of the entire queue, and UPLOAD_MODE to private. Keep ALL_SOURCES_CLEARED=no and create an empty file named `state/<job>.cleared` on the NAS for the one rights-cleared episode. Run the NAS up command again. Confirm the result in Studio. OAuth apps in testing can have short-lived refresh tokens. Google may restrict uploads to private until its API audit is complete.
4. Supported modes are off, private, unlisted and public. For automatic publishing from a dedicated rights-cleared inbox, set ALL_SOURCES_CLEARED=yes and choose the desired mode. This includes **all existing unsent outputs**. The first eligible clip can upload immediately, subsequent uploads are spaced at least UPLOAD_INTERVAL_SECONDS apart (default five hours). This is a local queue, not a calendar scheduler. Existing private uploads stay private when mode changes. The first enabled run binds the ledger to one channel.

## Recovery and testing

- The NAS reports failed jobs in `state/<job>.error.json`. Worker failures are in `exchange/<job>/analysis-error.json`. Read the logs, fix the cause and remove just the error record to retry. Analysis reuses words.json. If changing transcription settings for a failed job, stop the worker and remove that job's words.json before retrying. Partial renders in hidden directories are never uploaded.
- A lost upload response leaves `state/uploads/<job>-<index>.pending` and pauses the publisher. Stop the controller and check YouTube Studio. If already uploaded, rename the record to the same stem with extension .sent. If definitely absent, remove the pending record. Restart the controller. Never clear the ledger just to retry.
- Tests use Python 3.12. Run `python3 -m unittest -v` or `SMOKE=1 python3 -m unittest -v` with FFmpeg 7, libass and DejaVu fonts. To exercise the built image, run `docker run --rm --user 568:568 -e SMOKE=1 afterframe-controller:local python -m unittest -v`. The smoke test generates test bars and a sine tone, simulates transcription and model choices, extracts real FLAC, composes a real video and checks the output streams. Upload tests use mocks. Nothing is sent to YouTube.
