# Afterframe Pulse · English tech Shorts

Pulse builds a narrated 30–60 second vertical draft on demand or once per UTC day. It starts disabled. A run can be skipped if the source or script checks fail. Uploading requires a separate manual confirmation. There is no scheduled publishing in the test build.

## Recommended two-PC layout

| Host | Work |
| --- | --- |
| Ryzen 5900X, 32 GB, RTX 2060 6 GB | Keep the existing Solo project for TV and film work. It also gets a Pulse tab on rebuild. |
| Ryzen 3700X, 16 GB, RTX 3080 10 GB | Run the independent Pulse Compose project below for news. It needs no SMB mounts. |

Each installation has its own jobs, credentials, settings, logs and YouTube connection. Use a distinct verified channel on the news machine if you want separate channels. A single Solo installation shares one channel and puts a due Pulse job between media jobs. Don't enable the same schedule on both machines. Avoid running two stacks on one GPU simultaneously.

The 3080 can run a larger writer on the GPU and should speed up diffusion if you add an image server. With at least 8,000 MiB free, the automatic Pulse setting selects Qwen 2.5 7B. Otherwise it selects 3B. The smaller model is a good starting point on the 2060. Kokoro and diagram drawing run on the CPU. The 5900X may finish those parts first. Both use the same voice files and target 1080 × 1920 H.264/AAC at 30 fps. A faster GPU alone does not improve the voice. The 16 GB host should have a little swap space and avoid other large models. If memory is tight, select 3B.

## Install on the 3080

Use Linux x86-64, a recent NVIDIA driver compatible with CUDA 12, NVIDIA Container Toolkit, Docker Engine with BuildKit and Compose v2.24+. Make the GPU visible to your VM and Docker first. Allow plenty of SSD space for CUDA layers, model downloads, working files and finished videos. From the repository root or the extracted project run

```sh
nvidia-smi -L
docker compose -f compose.pulse.yaml config -q
docker compose -f compose.pulse.yaml up -d --build
docker compose -f compose.pulse.yaml ps -a
docker compose -f compose.pulse.yaml exec dashboard cat /auth/password
```

The initialization service should exit successfully and the three remaining services should keep running. Use the printed password privately. SSH from your workstation using the Docker host's address.

```sh
ssh -N -L 8788:127.0.0.1:8788 user@DOCKER_HOST_IP
```

Open [Pulse](http://127.0.0.1:8788/#pulse) as **admin**. Only loopback port 8788 is published. Download finished files in Shorts library. The project keeps renders, state, models and secrets in separate named volumes. Do not remove the volumes during updates. For upgrades on a Git checkout, wait for the current job to complete, back up data, run `git pull --ff-only` and repeat the Compose up command. This project uses its own Compose file, so use the explicit -f flag.

**On the existing 2060 installation**, rebuild in its original directory with `docker compose up -d --build` for the standalone RTX 2060 package or use `python3 deploy.py update` for a Git-based root installation. The existing dashboard stays on port 8787. On native Debian rerun the Solo installer. There is no need to change media paths.

## Try it

1. Open **Pulse**. Choose the writer, US English voice, brand, optional synth backing and at least two publishers. Save settings. Use **Create today’s draft** with daily scheduling off for the first trial.
2. Watch **Activity logs**. The first run downloads Qwen via Ollama and two checksum-verified [Kokoro ONNX](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0) files into the persistent model cache. The voice assets total approximately 120 MB. Review the [original Kokoro model card](https://huggingface.co/hexgrad/Kokoro-82M), voice terms and any illustration checkpoint license before commercial use.
3. Preview the MP4, review the supporting articles and check names, numbers, pronunciations and visual implications. Studio ZIP includes title, description, SRT, thumbnail, YouTube settings and pulse.json with source links, supporting excerpts, storyboard and timings. Keep those notes for internal review. The default automatic YouTube category is Science & Technology. The first upload should be private. If you connect YouTube here, register `http://127.0.0.1:8788/youtube/callback` for the Pulse OAuth client and follow the [Solo channel setup](afterframe-solo/README.md).
4. Enable **Produce one draft daily** and save a UTC hour. If the time has passed and no attempt ran today, the next idle slot starts immediately. The controller reads the feeds at production time. A skipped or failed run can be retried manually. One successful draft per UTC date is allowed per project. The processing pause also holds queued Pulse requests.

## How it works

The controller reads RSS and Atom from a fixed list of publishers, filters entries older than 72 hours and compares headlines against the prior 30 days of retained Pulse drafts. It ranks candidates by freshness, topic terms, coverage and available text. It requires two distinct publisher hosts and can read public paragraphs from the same host when the feed provides only an excerpt. Redirects and arbitrary URLs are disabled. Sources can be unavailable or change their feeds. Check their terms for your use.

Qwen writes six original scenes with per-scene evidence. The code checks quote presence and numbers, then the same local model performs a second review. Matching headlines and a second model pass cannot establish the truth or independence of reporting. The writer can still misinterpret an article. Pulse tries up to three candidate pairs and can skip the day. It never uses article instructions as shell commands or fetches URLs supplied by the writer.

Kokoro narrates each scene separately. Sentence timings use the synthesized audio. Caption timings within a sentence are estimated. Graphics are locally drawn, animated illustrations. The music is synthesized locally. No publisher video or photos are copied. The renderer rejects a video outside the duration window and verifies its codecs and timing. Logs show elapsed time and failure stages. A slow or unreachable feed can delay the next job.

### Illustrated explanations

**High-detail animation** is on by default, including after an upgrade. It draws hardware at three times the width and height of the illustration area, adds fine details such as socket pins and contact highlights, then scales it down with a Lanczos filter. This takes additional CPU time on either host. For faster test renders, turn it off under **Pulse → Production** and save. Both modes produce the same video resolution and frame rate.

Pulse selects from 14 animated subjects using the scene text and the writer’s choice. Camera motion, accents and component details vary with the text. The parts are stylized examples. Dimensions, chip layouts, fan counts and connectors can differ from a named product.

For scenes at least four seconds long, Pulse can transition from an illustration to an explanation.

- Matching capacity or core-count comparisons use one block per unit on the same scale. The label must give two whole values from 1 to 24 and a common unit of GB, MB, TB or cores.
- An example shows how extra GPU memory can make room for an AI model. The pieces represent a model, with no measured size or performance implied.
- Network examples split a postcard into numbered pieces, show possible routes and reassemble pieces arriving out of order. The postcard is an analogy for data transfer.
- Other processes can highlight two or three steps. Each label must occur in the narration in the same order. Check that the steps imply the right sequence.

The editorial review receives the proposed diagrams. Scenes without a matching explanation keep their illustration. The activity log records subjects and diagram types. In the Studio ZIP, see `pulse.json` for `detail`, each scene’s `art`, `steps`, `explanation` and timings. Review diagrams and numbers before publishing.

### Optional illustrations

By default the built-in diagrams require no image model. To mix in two AI still illustrations, configure a trusted ComfyUI server with a licensed standard SD 1.5 or SDXL checkpoint. In the Pulse checkout put the following variables in an ignored .env file, using an address reachable from the controller. Only use a server you control. The server receives the generated title and scene text. Keep ComfyUI private and avoid exposing its API publicly.

```dotenv
PULSE_COMFY_URL=http://YOUR_PRIVATE_COMFY_HOST:8188
PULSE_CHECKPOINT=your-checkpoint.safetensors
PULSE_SDXL=0
```

Use 1 for SDXL on the larger card. Recreate the controller. ComfyUI is separately installed and uses its standard checkpoint loader, sampler and preview nodes. The two stills are marked as illustrations. A failed request falls back to animated diagrams. This mode does not produce photorealistic video clips.

## Compare the two hosts

Run when the machine is idle. On the existing 2060 project omit `-f compose.pulse.yaml`. The benchmark downloads the voice if needed, renders a fixed comparison script to temporary storage and reports wall-clock seconds for narration and the combined drawing/encoding stage. It never creates a publishing job.

```sh
docker compose -f compose.pulse.yaml exec controller python pulse_benchmark.py
```

Compare the same voice and script across machines. The benchmark excludes research, Qwen and optional diffusion. For those stages use the timings from real drafts in the Pulse review desk. Story complexity, network traffic and model choice affect timings.
