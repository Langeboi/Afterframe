# Afterframe

Afterframe turns TV episodes and films into captioned portrait clips on local hardware. It ranks dialogue, creates titles and descriptions, then verifies each 1080 × 1920 H.264/AAC render. The Solo test build requires individual approval for every YouTube upload. Cluster starts with uploading off. No Google account is needed to test.

| Deployment | Entry point |
| --- | --- |
| Ryzen 5900X, 32 GB RAM, RTX 2060 6 GB | Use the root Compose setup below |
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

Read `ROOT/auth/password` privately, for example `cat /srv/afterframe-solo/auth/password`. From your workstation run the tunnel below. Open [the dashboard](http://127.0.0.1:8787/) and sign in as **admin**. Use HTTPS if you configure LAN access. Keep the default localhost binding for the tunnel.

```sh
ssh -N -L 8787:127.0.0.1:8787 user@SERVER_IP
```

## Test a clip

Check **System** for the GPU, encoder and models. For a deterministic first run select **Dialogue rules** and save. With the default ROOT, run the following as a user who can write to the inbox. The SRT must arrive before the video.

```sh
install -m 644 afterframe-solo/sample/Clockwork.S01E01.en.srt /srv/afterframe-solo/inbox/
install -m 644 afterframe-solo/sample/Clockwork.S01E01.mp4 /srv/afterframe-solo/inbox/
docker compose logs -f --tail 100 controller dashboard
```

After the 90-second settle period look for **Subtitles reused** in the log, then one clip in the library. Finished videos and metadata are in `ROOT/finished`. Return scene selection to automatic for Qwen. Try two or three representative sources before connecting a large collection. [System settings and diagnostics](afterframe-solo/README.md#diagnostics) explain the logs and offline export.

## Update

Wait for the current job to finish. Back up ROOT, including state and credentials. From a clean Git checkout on main run the following.

```sh
python3 deploy.py update
```

This uses a fast-forward pull and reruns the installer. Your ignored .env, dashboard password, model caches, settings, job history and renders persist. Docker caches the dependencies separately from the editor and web UI. For ZIP installs, extract the new version into a fresh directory, copy the existing .env there, and run `python3 deploy.py up`. Keep the same ROOT and project name. Use `docker compose stop` to stop the stack. Avoid removing the Ollama volume.

## Editing

<img src="afterframe-solo/preview.png" width="270" alt="Synthetic Clockwork scene with headline, a progressive caption and the channel label">

The editor favors an immediate question, disagreement or surprise, a tight exchange and a complete closing line. It rejects long pauses and overlapping selections. It targets 5–10 clips for a dialogue-rich 45-minute episode, with up to 10 per source, including films. A weak source can yield fewer or no usable clips. Selection uses the dialogue, so a great silent moment can be missed. Source order and audio are preserved, with loudness normalization and short fades.

**Focus** is the default for new renders. The hook leaves after 5.2 seconds. Short uppercase captions appear in sync with the speech, with a brighter accent for the end of a phrase. The renderer samples each selected landscape clip locally at 10 fps to estimate shot changes. An OpenCV detector checks a few frames per shot for faces and sets a steady crop for the whole shot. Wide groups and uncertain detections keep the original width over a blurred background. No face identities or images from the detector are saved. The crop follows shot changes, so it can miss profiles or people moving across the frame. Check framing and caption timing in the library.

**Poster** keeps the original widescreen view, persistent title, source label and progress line. In Solo use **System → Editing → Editing style**. In Cluster set `EDIT_STYLE=poster` or `EDIT_STYLE=focus` in the controller environment and restart the controller. Existing renders stay unchanged. Both layouts keep the original soundtrack. Neither adds generated narration or background music.

## Development checks

`python3 test_deploy.py` validates the merged Compose configuration and installer behavior without starting containers. Run the application suites from their own subdirectories with `SMOKE=1 python3 -m unittest -v` and the dependencies described in their READMEs. The tests use synthetic media and mock online services.
