# Afterframe 0.6 · NAS dashboard

The dashboard runs next to the controller on TrueNAS. It reads the NAS folders directly. No Docker socket, OAuth credential, external database, hosted scripts or extra inbound port on either compute VM is needed.

## Studio controls

For native installation use [DEBIAN.md](DEBIAN.md). The web controls work in either deployment. Use the sun or moon to switch themes. Press / to find an episode, clip or job, or select the bell for recent errors. The activity lines count matching events per hour over the last day in the available log window. They follow file detection, processing starts, clip verification and confirmed uploads. They can be incomplete after log rotation. Use the library filter to see local clips, confirmed uploads or items awaiting a Studio check.

## Docker start or upgrade

1. Use the same ROOT, app UID, GPU assignments and share mounts as the main [setup guide](README.md). If upgrading, keep the old nas.env and compute.env, state, exchange, inbox, finished and secrets directories. Extract the new source into a separate directory and copy the env files there. Run the new Compose commands after current work finishes. Leave UPLOAD_MODE=off while testing. Do not run two installations against the same queues.
2. On the NAS create `ROOT/dashboard-auth/password` with a unique random password of at least 16 characters, one line of ASCII. Use a password manager. The folder should be private to administrators and the app user. Give the app UID read and traverse permissions via the TrueNAS dataset ACL. Never place the password in the shared exchange, project directory, URLs or logs. If a password is absent or too short, the web service refuses access. The controller can still operate.
3. Build each stack on the indicated server. Skip the first command for the native NAS installation.

```sh
docker compose --env-file nas.env -f nas.yaml -f arc.yaml up -d --build
# Server 2
docker compose --env-file speech.env -f speech.yaml up -d --build
# Server 3
docker compose --env-file ranking.env -f ranking.yaml up -d --build
```

4. By default the dashboard listens at 127.0.0.1 port 8787 on TrueNAS. HTTP Basic authentication requires a secure transport. From a workstation with SSH access and port forwarding allowed, open a tunnel and keep it open.

```sh
ssh -N -L 8787:127.0.0.1:8787 user@nas.lan
```

5. Visit [http://127.0.0.1:8787](http://127.0.0.1:8787) on that workstation. Log in as **admin** with the file's password. For permanent LAN access use a trusted HTTPS reverse proxy that preserves Authorization and byte-range headers. DASHBOARD_BIND and DASHBOARD_PORT in nas.env control host binding. Never expose the plain HTTP service to the public internet. Browsers can cache Basic credentials until closed. Rotate the file to revoke old credentials.

## First test

- Check **System**. The NAS and both workers send heartbeats roughly every ten seconds. Ensure all three hosts have synchronized clocks. A timestamp outside 45 seconds is stale. An unknown worker may still be downloading models or writing to a different mount. A heartbeat indicates the service is alive. Use the hardware checks in README.md to verify inference and encoding.
- The storage bar measures the output filesystem. The speech GPU's utilization, temperature and memory come from nvidia-smi when available. Ollama reports loaded VRAM via its API. It can show zero until a model loads. The ranking GPU also reports utilization and temperature if nvidia-smi is visible. The NAS gauge measures disk use.
- Pause processing, drop a single licensed episode in the inbox and confirm the filename appears in **Episode queue**. Resume, then open the episode and choose **View episode logs**. Processing pauses take effect between episodes on each host. An in-progress job finishes its current host's work. Publishing is independent and can be paused on **System**. Neither control enables uploads or grants clearance.
- Expect inspection and extraction on the NAS, transcription on Server 2 and dialogue scoring on Server 3, then render and verification on the NAS. Open **Shorts library** to seek through a finished clip. Keep publishing off until you have checked the results.
- The overview refreshes every five seconds when visible. Thumbnails for new episodes are stored in the private state/thumbnails directory. They show source frames. Older jobs or failed captures use decorative placeholders. Play the MP4 to inspect the actual vertical edit. Counts reflect the folders still on disk. A sent receipt confirms upload acceptance, not public visibility.

## Troubleshooting

In **Activity logs**, filter by level and service, search for a job ID or error, and select an event to inspect the available fields. **Freeze** stops log refresh while you read. **Download diagnostics** exports recent events across all services and current health independent of the selected filters. It omits free-form error details, filenames, transcript text, OAuth data and clip metadata. Inspect before sharing. Local event details can contain private paths in FFmpeg output.

| Symptom | Check |
| --- | --- |
| HTTP 503 at login | Confirm the NAS file is named password with no extension, readable by the app and long enough. |
| No worker heartbeat | Check the NFS mount, numeric app UID, pull service, analyzer logs and time sync. |
| Episode failed | Open its event, fix the cause, then use Retry episode. This clears a failure marker, retaining the source and transcript. It does not retry an uncertain YouTube upload. |
| Unconfirmed upload | Check YouTube Studio first. Follow the pending receipt procedure in README.md. |
| No records in the dashboard | Look at Docker logs for service startup failures, mount issues or a full dataset. |

JSON Lines files on the NAS are `state/controller.jsonl`, `state/dashboard.jsonl`, `exchange/speech.jsonl` and `exchange/ranker.jsonl`. Each has a 2 MB rotation threshold and four backups. The dashboard reads up to 1,000 recent events per service from the tails of the current file and first backup. It displays the latest 500 matches. For older events inspect the rotated files. Container logs remain subject to the host's Docker logging policy.

```sh
# On TrueNAS
docker compose --env-file nas.env -f nas.yaml -f arc.yaml logs --tail 200 controller dashboard
# On Server 2
docker compose --env-file speech.env -f speech.yaml logs --tail 200 speech
# On Server 3
docker compose --env-file ranking.env -f ranking.yaml logs --tail 200 ranker ollama pull
```

## Local developer tests

With Python 3.12, FFmpeg and DejaVu installed, install the HTTP test dependencies in a virtual environment. The tests use temporary directories, synthetic media and mocked YouTube and model responses.

```sh
python3 -m pip install 'starlette>=0.49.1,<2' 'httpx>=0.28,<1'
SMOKE=1 python3 -m unittest -v
```
