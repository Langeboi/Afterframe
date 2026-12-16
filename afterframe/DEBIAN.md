# Afterframe 0.5 · Native Debian installation

Use a **Debian 13 guest with systemd** on TrueNAS. Run all installation commands inside that guest as root. The TrueNAS host only needs the guest, storage mappings, network and optional render device. The guest does not need Docker. Run one speech service on Server 2 and one ranking service on Server 3. Each can use native Debian or its own Docker Compose file.

## 1. Prepare the guest

Start with 4–6 vCPUs, 8 GB RAM and a 32 GB root disk plus separate media storage. Use a private LAN address. Enable guest autostart. Confirm `ps -p 1 -o comm=` reports systemd. The following paths are inside Debian. Use the TrueNAS container storage settings to map dedicated directories or datasets.

| Guest directory | Contents | App access |
| --- | --- | --- |
| /media/tv | Dedicated inbox for episodes selected for editing | Read and traverse |
| /afterframe/finished | MP4 files and metadata | Read/write |
| /afterframe/data | Logs, upload ledger, thumbnails and job state | Read/write |
| /afterframe/exchange | Compressed audio and analysis jobs | Read/write on all three hosts |

Start with an empty inbox. The watcher processes every supported top-level video there. Moving a huge existing library into the inbox is unnecessary. For a dashboard-only trial the installer can create local directories. Before adding an episode verify the real mounts with `findmnt -T /afterframe/exchange` and the other paths. Mounting over a local directory hides previous files. Keep the four locations separate and private.

The installer creates an unprivileged user named afterframe with guest UID 568. Set APP_UID before installation if 568 is occupied. Container ID mapping may translate guest UID 568 to a different TrueNAS UID. Grant permissions to the mapped identity. The installer leaves existing dataset ownership unchanged. Export **only exchange** via NFS to both compute guests. Check that each worker can read and replace files created by the NAS app user and vice versa. A matching number inside two guests alone does not establish access to owner-only files.

For Intel Arc A310 encoding, expose the render device to the guest using TrueNAS device settings if supported. Check `ls -l /dev/dri/renderD*`. The guest needs access to a render node, not a graphics desktop. The installer adds afterframe to the render or video group when appropriate. For an unmapped device group, correct the guest device mapping or ACL. Do not make the device world-writable.

## 2. Install on Server 1

Clone the repository in the guest. For a ZIP install, extract the project and run the installer from its afterframe directory. See [library setup](../LIBRARIES.md) for external storage.

```sh
apt-get update
apt-get install -y git
git clone https://github.com/Langeboi/Afterframe.git
cd Afterframe/afterframe
bash install.sh controller
systemctl status afterframe-controller afterframe-dashboard --no-pager
cat /etc/afterframe/password
```

The last command shows your dashboard password. Keep it private. The installer sets up FFmpeg, fonts, a Python virtual environment, a random web password, and two systemd services. It preserves existing configuration files and passwords on reinstall. The dashboard username is **admin**. Uploads start disabled on a new installation.

The dashboard binds to the guest's loopback interface by default. From a workstation with SSH access to the Debian guest, run the following with your guest username and IP.

```sh
ssh -N -L 8787:127.0.0.1:8787 user@DEBIAN_GUEST_IP
```

Open [http://127.0.0.1:8787](http://127.0.0.1:8787) on that workstation while the tunnel is running. If the guest has no SSH server, use an HTTPS reverse proxy. Set DASHBOARD_BIND in /etc/afterframe/controller.env to the guest's private IP for a proxy on another machine and restrict the port to that proxy. Preserve Authorization and Range headers. Do not send Basic credentials over plain HTTP on the LAN. No external proxy or SSH server is installed automatically.

## 3. Check storage and encoding

```sh
journalctl -u afterframe-controller -u afterframe-dashboard -n 80 --no-pager
```

Look for three writable paths, an encoder result and the inbox watcher. AF_ENCODER=auto selects a single Intel render node visible through sysfs and tests it, falling back to software if unavailable. If the guest hides sysfs, set AF_ENCODER=/dev/dri/renderD128 using the actual guest path. An explicit device selection fails the check if hardware encoding is unavailable. Use AF_ENCODER=cpu for software. If the free Intel driver cannot encode H.264, check the guest's Debian non-free repository for intel-media-va-driver-non-free. No host kernel driver or repository settings are changed.

Configuration is in /etc/afterframe/controller.env. After changing it run:

```sh
systemctl restart afterframe-controller afterframe-dashboard
journalctl -f -u afterframe-controller -u afterframe-dashboard
```

The dashboard reads rotating event journals under data and exchange. Process startup errors before logging is initialized appear in journalctl. See [Dashboard](DASHBOARD.md) for the diagnostic export and error filters.

## 4. Connect the RTX 2060 and RTX 3080 machines

**Simplest mixed setup** — run this native NAS controller with [separate speech.yaml and ranking.yaml deployments](README.md) on the other two hosts. Compose installs Ollama and pulls the model for you. The following native instructions are an alternative. Choose just one deployment method per host. Stop any previous combined worker before switching.

**Native compute guests** — install the NVIDIA driver on each Debian 13 guest. Verify each GPU with `nvidia-smi -L`. Use a persistent NFS mount at /afterframe/exchange on each, e.g. via /etc/fstab with _netdev. Make sure `mountpoint /afterframe/exchange` succeeds and UID mapping permits owner-only access to the same files on all three systems. Run the commands from the extracted Afterframe folder on each machine as root.

### Server 2 · Ryzen 5900X, 32 GB, RTX 2060

The default speech device is GPU 0. For a specific GPU pass its UUID in SPEECH_GPU on initial installation. The script installs CUDA userspace libraries and Faster-Whisper. No Ollama service is needed. Run the model check while idle.

```sh
bash install.sh speech
set -a
. /etc/afterframe/speech.env
set +a
runuser -u afterframe -- /opt/afterframe/launch check-speech
journalctl -u afterframe-speech -n 40 --no-pager
```

### Server 3 · Ryzen 3700X, 16 GB, RTX 3080

Install Ollama with NVIDIA support here and start its service on localhost. No additional inference service is needed on the network. The ranker uses Python's standard library. If memory is tight, keep Ollama to one loaded model and one parallel request.

```sh
ollama pull qwen2.5:7b
bash install.sh ranker
set -a
. /etc/afterframe/ranker.env
set +a
runuser -u afterframe -- /opt/afterframe/launch check-ranker
journalctl -u afterframe-ranker -n 40 --no-pager
```

A ranking failure leaves the transcript on the NAS. Resolve the cause and use Retry episode in the dashboard. The 2060 skips that job and the 3080 resumes from the transcript. If a host is offline, work ready for that stage waits in the exchange.

## 5. First test and later publishing

Confirm TrueNAS, Transcription and Scene ranking are online in System. Add a single licensed SDR episode to the inbox. Open the episode, inspect its logs, and check the rendered clip and captions in the library. Keep UPLOAD_MODE=off while testing.

For later use with a rights-cleared channel, follow README.md for desktop OAuth consent. On Debian store token.json under /etc/afterframe with root ownership and mode 0600. Use `systemctl edit afterframe-controller` to give only the controller a systemd credential:

```ini
[Service]
LoadCredential=youtube:/etc/afterframe/token.json
```

Use /etc/afterframe/controller.env in place of nas.env, /afterframe/data in place of state and /afterframe/finished in place of finished in the publishing guide. Restart both services after changes. Start with one private test and a clearance marker. Never keep tokens in the shared exchange.

## Updates

Wait for active work to finish. Back up the configuration, credential files, output and state. Stop previous services before replacing code, including any previous NAS Docker controller. Extract the new release separately and rerun the same installer. The optional --no-start flag stages files and units without enabling or starting them. For an offline install, run systemctl daemon-reload and systemctl enable --now afterframe-controller afterframe-dashboard after booting systemd.
