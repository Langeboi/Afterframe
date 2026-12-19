# Afterframe

Solo starts eligible TV and movie work at boot. [Afterframe Pulse](PULSE.md) is due at **01:00 Europe/Copenhagen** by default and runs between media jobs. A missed edition leaves the media queue open. The optional **Require Pulse to finish before TV and movie Shorts** switch restores the daily hold. YouTube auto-upload starts off.

[View all three dashboard concepts on GitHub](design/README.md) or download the [interactive comparison](design/Afterframe.html) and open it locally. The examples use sample data.

Afterframe turns TV episodes and films into captioned portrait clips on local hardware. It ranks dialogue, creates titles and descriptions, then verifies each 1080 × 1920 H.264/AAC render. Solo supports manual publishing and [optional YouTube auto-upload](afterframe-solo/README.md#youtube-auto-upload). Cluster starts with uploading off. No Google account is needed to test.

| Deployment | Entry point |
| --- | --- |
| Ryzen 5900X, 32 GB RAM, RTX 2060 6 GB with SMB shares named Shows and Movies | [Standalone RTX 2060 Compose and mount setup](rtx2060/README.md) |
| NVIDIA host with existing mounts or custom paths | Use the root Compose setup below |
| Other GPUs, CPU only, or native Debian | [Solo 0.8](afterframe-solo/README.md) |
| TrueNAS Debian guest + 2060 speech worker + 3080 ranking worker | [Cluster 0.6](afterframe/README.md) and [Debian instructions](afterframe/DEBIAN.md) |

Use one deployment per library. Keep queue state and output separate between deployments. Only process and publish material you have permission to use.

## Install Solo on the RTX 2060 host

Use Linux x86-64, Python 3.10+, Git, Docker Engine with BuildKit, Docker Compose v2.24+, a working NVIDIA driver and NVIDIA Container Toolkit configured for Docker. Run as the same user for install and updates. If using a non-root Docker user, set APP_UID and APP_GID to the output of `id -u` and `id -g`, and choose a writable data path. The default 568 account requires running the installer as root when it needs to set ownership.

1. Mount the [TV and film libraries](LIBRARIES.md) on this machine. For a first test, use two empty local directories outside the checkout. Every eligible file under either directory enters the queue automatically.
2. Get the code. If using the project ZIP, extract it and start in the directory containing this README.

   ```sh
   git clone https://github.com/Langeboi/Afterframe.git
   cd Afterframe
   ```
3. Create the local configuration once. Edit TV_SHARE, MOVIE_SHARE, ROOT and the two numeric IDs. The paths must be absolute local directories. The two library paths can contain spaces. Keep data outside the checkout. Avoid exporting shell variables with these names because Compose gives them priority.

   ```sh
   cp .env.example .env
   nano .env
   python3 deploy.py check
   python3 deploy.py up
   ```

The check resolves Compose and checks the directories. The installer initializes missing data folders and a random password, builds the local CUDA image, runs a storage and encoder check, and starts the controller, dashboard and Ollama. The first build and model downloads need internet access and several GB of disk space. Only the dashboard publishes a port. Use `python3 deploy.py prepare` for storage initialization alone. After that, a direct Compose deployment is `docker compose build controller && docker compose up -d --no-build`.

For the initial sign-in, read `ROOT/auth/password` privately, for example `cat /srv/afterframe-solo/auth/password`. From your workstation run the tunnel below. Open [the dashboard](http://127.0.0.1:8787/) and sign in as **admin**. Use HTTPS if you configure LAN access. Keep the default localhost binding for the tunnel.

```sh
ssh -N -L 8787:127.0.0.1:8787 user@SERVER_IP
```

### Change or reset the dashboard password

Open **System → Dashboard access → Change password**. Enter the current password and the new password twice. Use 16 to 128 characters. Sign back in as **admin**. Use HTTPS or the SSH tunnel above to protect your credentials.

After a change the file holds a salted scrypt hash. Save the new password in a password manager. If you forget it or prefer to set it directly on the VM, run `python3 deploy.py password` in the checkout with the dashboard running. This prompts privately in the terminal and requires Docker access. It changes only the dashboard password. Updates preserve your choice.

### If Docker reports `unknown flag: --env-file`

Check Compose as the same user who runs Afterframe. A plugin installed in a user's home directory may be missing when running as root. The installer tries `docker compose` first and then `docker-compose`. Either command must provide Compose 2.24 or newer to load this project's included files. Legacy Compose 1.x cannot load them.

```sh
docker compose version
docker-compose version
cat /etc/os-release
apt-cache policy docker-ce-cli docker.io docker-compose-plugin docker-compose-v2 docker-compose
```

If neither command provides a compatible version, run `sudo apt update` and install the package that matches your Docker installation. Omit `sudo` in a root shell.

| Docker installation | Command |
| --- | --- |
| Docker CE from Docker's official APT repository | `sudo apt install docker-compose-plugin` |
| Ubuntu's docker.io with a compatible package available | `sudo apt install docker-compose-v2` |
| Debian's docker.io with a docker-compose candidate of 2.24 or newer | `sudo apt install docker-compose` |

If no suitable package is available, follow [Docker's Compose plugin instructions](https://docs.docker.com/compose/install/linux/). Keep the existing `.env`. Retry `python3 deploy.py check` from the repository root. Once the check passes, run `python3 deploy.py up`. When using only the standalone client, substitute `docker-compose` for `docker compose` in manual commands such as logs and stop.

## Test a clip

Check **System** for the GPU, encoder and models. For a deterministic first run select **Dialogue rules** and save. With the default ROOT, run the following as a user who can write to the inbox. The SRT must arrive before the video.

```sh
install -m 644 afterframe-solo/sample/Clockwork.S01E01.en.srt /srv/afterframe-solo/inbox/
install -m 644 afterframe-solo/sample/Clockwork.S01E01.mp4 /srv/afterframe-solo/inbox/
docker compose logs -f --tail 100 controller dashboard
```

After the 90-second settle period look for **Subtitles reused** in the log, then one clip in the library. Finished videos and metadata default to `ROOT/finished`. See [choosing a NAS output folder](LIBRARIES.md#solo-output-folder) to change this later. Return scene selection to automatic for Qwen. Try two or three representative sources before connecting a large collection. [System settings and diagnostics](afterframe-solo/README.md#diagnostics) explain the logs and offline export.

## Update

Wait for the current job to finish. Back up ROOT, including state and credentials, and any separate FINISHED_DIR. From a clean Git checkout on main run the following.

```sh
python3 deploy.py update
```

This uses a fast-forward pull and reruns the installer. Your ignored .env, dashboard password, model caches, settings, job history and renders persist. Docker caches the dependencies separately from the editor and web UI. For ZIP installs, extract the new version into a fresh directory, copy the existing .env there, and run `python3 deploy.py up`. Keep the same ROOT and project name. Use `docker compose stop` to stop the stack. Avoid removing the Ollama volume.

## Start over on Solo

To permanently delete **all local Solo Shorts** and restart from your original media, wait for any active YouTube transfer to finish. Check that the shares and output location in `.env` are mounted. Run this once in your existing checkout.

```sh
git pull --ff-only origin main && python3 deploy.py reset --delete-shorts
```

This builds and checks the updated image, stops both writers, rescans the inbox and shares, then restarts the stack. It removes finished and partial TV, film and Pulse renders from the configured output, clears local drafts, thumbnails, plans, progress, failures, skips and pauses, and turns auto-upload off. Previously skipped shows return. Pulse follows the saved schedule and can remake today's edition. Use **Start all for today** to release TV and film work during a Pulse hold.

Sources, settings, channel credentials, model downloads, activity logs, upload receipts and videos on YouTube stay intact. If an unknown file blocks cleanup, move it outside the generated job directory and rerun the reset. A failed reset leaves the services stopped. Use `python3 deploy.py update` for routine upgrades that preserve the queue and Shorts.

## Editing

<img src="afterframe-solo/preview.png" width="270" alt="Synthetic Clockwork scene with headline, a progressive caption and the channel label">

The editor favors an immediate question, disagreement or surprise, a tight exchange and a complete closing line. It rejects long pauses and overlapping selections. It targets 5–10 clips for a dialogue-rich 45-minute episode, with up to 10 per source, including films. A weak source can yield fewer or no usable clips. Selection uses the dialogue, so a great silent moment can be missed. Dialogue stays in source order, with loudness normalization and short fades.

In **Solo**, open **Media queue** to skip or restore a whole series, browse episodes and follow progress. Open a Short to delete its local output. An episode can yield a connected three-scene story with a setup, setback and payoff. The usual 59-second limit can extend to 90 seconds by default when context requires it. Each completed Short has a speech timing report. The player lets you jump to the opening, turn or closing line for review. [Solo editing and progress](afterframe-solo/README.md#editing-and-progress) explains the selection rules, pause cuts, and the optional model download for caption checks.

**Close** is the default for new installations. The headline normally clears after 5.2 seconds. In Solo a longer question or sentence can stay up to 7.5 seconds. Lower, uppercase captions reveal words as the dialogue plays. Solo uses selective color for names, places and important objects. A small channel label stays on screen. The editor checks each selected landscape clip for cuts at 30 fps and samples faces five times a second. It holds a steady 1080 × 1200 close-up over a blurred background when the subjects fit. Wider scenes can use a 1080 × 720 view or the original width.

The crop can follow a sustained change in focus. For two widely spaced faces the editor uses repeated mouth movement during timed speech as a clue to the speaker. Overlapping dialogue, missed faces and text near the edges can still need review. A shot without detected faces can use a centred medium crop. Detector errors preserve the original width. Look for **Close framing complete** or **Close using original framing** in Activity. The bundled [OpenCV YuNet model](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) runs locally on CPU. The model file is face_detection_yunet_2023mar.onnx, distributed as yunet.onnx with its MIT license in each package. No face images or identities are stored by the detector.

**Focus** keeps the previous conservative face crops and higher captions. **Poster** keeps the full composition, persistent title, source label and progress line. All styles use the original soundtrack. Solo can shorten quiet gaps in both picture and sound. New Solo renders default to a 1.25-second fade and quiet locally generated background music. Both are adjustable in **System → Editing**.

**Upgrading** preserves saved styles and completed videos. In Solo select **System → Editing → Editing style → Close** and save. In Cluster set `EDIT_STYLE=close` in the controller environment. Other options are `focus` and `poster`. Restart the native controller or recreate the Compose controller after editing its environment. Changes apply to new renders.

## Development checks

`python3 test_deploy.py` validates the merged Compose configuration and installer behavior without starting containers. Run the application suites from their own subdirectories with `SMOKE=1 python3 -m unittest -v` and the dependencies described in their READMEs. The tests use synthetic media and mock online services.
