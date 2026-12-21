# Afterframe Solo on an RTX 2060

This standalone Compose project targets one Linux x86-64 Docker host with a Ryzen 5900X, 32 GB RAM and a 6 GB RTX 2060. It builds Afterframe from the public GitHub repository. Use this stack by itself. The root installer and this stack use the same project and storage.

## First start

Use a Debian or Ubuntu host or VM with the GPU visible, Python 3.10+, Docker Engine, Compose v2.24+, a CUDA 12 compatible NVIDIA driver, and NVIDIA Container Toolkit configured for Docker. In Proxmox, pass the card through to the Docker VM. The host needs to support CIFS mounts. Allow several GB of free space for the build and downloads, plus room for your renders. The commands below assume your account can run Docker.

From the extracted folder containing compose.yaml and setup.py, or the rtx2060 subdirectory of a checkout, run

```sh
nvidia-smi -L
docker compose version
sudo apt-get update
sudo apt-get install -y cifs-utils
sudo python3 setup.py
```

The installer uses the IPv4 address in server.local when present. Otherwise it asks for the server IP. It prompts for one read-only account that can access both Shows and Movies over SMB 3. Enter the username, optional domain and password directly on the host. It stores them in /etc/afterframe-solo-smb with root-only permissions. If a login fails, correct that file with `sudoedit /etc/afterframe-solo-smb` and rerun setup.

| Share | Linux mount | Container view |
| --- | --- | --- |
| Shows | /mnt/afterframe/tv | /library/shows |
| Movies | /mnt/afterframe/movies | /library/movies |

The installer mounts both shares read-only, checks the source, mode and access for UID 568, then appends missing mount entries to /etc/fstab for future boots. It leaves existing entries intact and stops on a conflicting path. If one mount fails, an earlier successful mount may remain active. Setup also prepares /srv/afterframe-solo for UID and GID 568. Existing application data and passwords persist.

**Starting the controller queues eligible files under both shares automatically.** For a small trial, give the SMB account access to test content only. After checking both mounts, run

```sh
docker compose config -q
docker compose up -d --build
docker compose ps
docker compose logs --tail 60 controller
sudo cat /srv/afterframe-solo/auth/password
```

The controller checks for both SMB mounts, tests the encoder and prints detected resources. Confirm the GPU name and encoder in the logs or dashboard. NVENC is preferred and software encoding is the fallback. Speech uses matching subtitles first and chooses a Whisper model based on available memory. Qwen 3 30B MoE (`qwen3:30b-a3b`, about 19 GB) downloads on the first ranking job. It does not fit in the card's 6 GB, so Ollama runs part of it from system RAM; keep about 16 GB of RAM free for it. To go back to the faster Qwen 3 4B, set `LLM_MODEL: qwen3:4b` in `compose.yaml` or pick it under **System → Qwen model**. Ollama runs one request and one loaded model at a time. Only the controller and Ollama request GPU 0. To select a different card put GPU_ID in a local .env file. Solo selects English dialogue and English subtitles. Set SUBTITLE_LANGUAGE=off to transcribe the English track instead.

## Dashboard

To change the dashboard password, open **System → Dashboard access → Change password**. After a change only a hash is stored. For a terminal reset, run `docker compose exec dashboard python dashboard_password.py` in the RTX 2060 package directory.

On the Docker host open http://127.0.0.1:8787 and log in as **admin** with the generated password. From a different computer, first run this command there with the Docker host's SSH login and address.

```sh
ssh -N -L 8787:127.0.0.1:8787 user@DOCKER_HOST_IP
```

Keep the tunnel open and visit the same localhost address on that computer. The dashboard binds to loopback. Ollama has no published port. The SMB server address and Docker host address can differ.

New installs use Close and manual YouTube review. No Google credentials are needed to render. Check **System → Editing** for saved preferences. Local output is under /srv/afterframe-solo/finished. The dashboard shows application events under Activity. Docker logs rotate at 10 MB per file with up to five files per service.

## Daily schedule

One Solo controller handles the entire queue. Eligible TV and movie files can start on boot. [Pulse](../PULSE.md) is due at **01:00 Europe/Copenhagen** by default and runs between jobs. To restore the old daily hold, open **Pulse → Production** and enable **Require Pulse to finish before TV and movie Shorts**. Uploads start in manual mode. See [YouTube auto-upload](../afterframe-solo/README.md#youtube-auto-upload) to connect separate channels for media and news.

## Updates and recovery

Wait for the current job to finish and back up /srv/afterframe-solo, including credentials. Run `docker compose up -d --build` to rebuild from main. Set AF_REF in .env to a full commit SHA to pin the application version. If you cloned the repository, `git pull --ff-only` also refreshes this Compose file. If you used a ZIP, replace the Compose and setup files when they change and retain server.local.

After repairing a disconnected share, check both with `findmnt -T /mnt/afterframe/tv` and `findmnt -T /mnt/afterframe/movies`, then run `docker compose up -d --force-recreate` to refresh bind mounts. Use `docker compose down` to stop the stack and retain the Ollama volume. This does not unmount the shares or remove the host configuration.
