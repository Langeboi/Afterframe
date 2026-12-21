# Afterframe Pulse · English tech Shorts

Afterframe Solo creates 30–60 second information videos on the same host as TV and movie Shorts. Connect a separate **Pulse news** channel in YouTube settings to publish news. [Auto-upload](afterframe-solo/README.md#youtube-auto-upload) requires explicit approval for future editions.

[Watch the 38-second 3D postcard example](design/Pulse-Motion.mp4) · [See the six scenes](design/Pulse-Motion.jpg) · [Browse the animation gallery](design/Pulse-Gallery.jpg)

This example reuses the [earlier demo’s](design/Pulse-Explainer.mp4) hand-written explanation and recorded Michael narration. It uses three motion samples per frame. The gallery shows the newer nine-sample lighting pass. It demonstrates the visual style with estimated caption timings. A production edition uses current articles, the local writer and your saved voice settings.

## Daily order on one server

New installations use **01:00 Europe/Copenhagen** every day. The time follows Danish summer and winter time. Use the existing [RTX 2060 Solo installation](rtx2060/README.md) or [Solo installer](README.md). Only one Solo stack is needed. The standalone Pulse project described below is for a dedicated news station and has no access to the Solo queue.

| When | Solo controller |
| --- | --- |
| Boot | Processes an eligible episode or movie first. Unchanged files keep their stability history. New or modified sources still wait for copying to finish. |
| 01:00 | Pulse becomes due. It runs after the current episode or movie, or on an idle scan. |
| Draft verified and saved | Stops looking for news until the next local day. |
| No story or unsuitable narration | Tries again after 5, 15 and 30 minutes, then once per hour when enabled. Media continues between attempts. |
| Render failure or four-hour timeout | Check Activity and use **Retry Pulse**. The next local day gets a fresh automatic attempt. |

Open **Pulse → Production** to adjust the start hour and IANA time zone. Upgrades keep your schedule. **Require Pulse to finish before TV and movie Shorts** defaults to off, including on upgrade. Turn it on to hold media from midnight until the draft succeeds. An explicit Pulse request gets the next free slot. With daily scheduling disabled, Pulse runs only on request. The global pause applies to both queues.

### Extra drafts on the same day

After today's edition is ready, the button on the Pulse page changes to **Create another draft**. Each click queues one more edition for the next free slot, up to five extra drafts per local day. An extra draft gets its own folder and key, so the daily edition is never replaced. Pulse compares new stories against every draft from the last 30 days, including today's, and starts from a different candidate, so each extra draft covers a different story when one is available. Extra drafts run only on request: a skipped or failed extra draft does not schedule its own retries, does not hold TV and movie Shorts and does not change the daily schedule. Auto-upload applies only to the daily edition. Extra drafts always wait in the Shorts library for manual review. The Pulse page shows how many extra drafts were made today.

**Keep looking for a story** is on by default for daily scheduling. Pulse refreshes the feeds, rotates the starting story and stops at one successful draft per local day. The dashboard shows the next search time. You can retry immediately or disable retries. A skipped search from an older version becomes eligible on the next scan after the configured start hour. Resume processing if the queue is paused.

A controller restart resumes scheduling from the saved day and status. Interrupted Pulse work can start over. TV and movie jobs reuse completed clips from an unchanged edit plan with the same editing settings. There is no second simultaneous render on the same controller.

### Manually making TV and movie Shorts

Solo keeps scanning the libraries between jobs during a Pulse hold. The queue displays 100 videos per page. Search and filters apply to the entire library. **Media queue** shows the file counts for each source. Check **System → Media sources** if expected titles are missing. See [Library setup](LIBRARIES.md) for the read-only mounts and supported formats. Allow the normal scan interval and file stability delay.

- Select a waiting title and click **Make Shorts from this video**. Pulse continues to hold the other titles. If the queue is already open, **Make Shorts next** gives that title priority. A new selection replaces the previous one.
- Choose **Start all for today** in Pulse or Media queue to run every eligible TV episode and movie, including new arrivals, until local midnight. **Restore schedule** reinstates the normal rule. **Clear selection** cancels a single selection.
- An active Pulse attempt finishes first. The global pause still applies. These controls do not mark a Pulse draft complete, change saved publishing settings or cancel the next scheduled attempt. A later successful Pulse draft opens the normal queue.

## Quality mode

The default **Quality mode** allows up to four hours per attempt including first-use downloads. Pulse finishes as soon as the checks pass. The timer can interrupt a job, though native processing and cleanup may take additional time. No deliberate delay is added.

- Pulse ranks matching coverage from up to seven selected publishers. It compares specific terms and article leads, then chooses a pair of distinct publishers covering the same event. Only the selected pair goes to the writer for a paired report. It favors stories with a concrete technical change, evidence and a constraint. For example, a new chip design with memory benchmarks and an explanation of the bottleneck should outrank a similar product announcement with no engineering detail.
- The writer tries up to three angles per story. Each six-scene draft should explain what changed, the earlier bottleneck, how the design works, what the evidence shows, when the result applies and why it matters. Engineering explainers require a specific change, a causal explanation and evidence in context. Announcements, security advisories and industry disputes use an event report with impact, uncertainty and attribution. If all drafts fail, Pulse tries another candidate when available. After two unsuccessful attempts, Pulse tries a concise report with the same checks for the event, evidence and contradictions. The simpler first draft can skip the additional engineering explanation. Both paired reports and official briefs still go through the extended writing pass on retries.
- After the first factual review, the writer proposes three openings, identifies a difficult concept and plans a concrete example and a payoff. It tries three rewrites of the six scenes, each with a different opening strategy. Every version keeps the cited passages fixed. The writer checks for unsupported claims, then reviews the hook, example, language and ending. A final comparison chooses among the passing scripts and the original. If the rewrites fail, the verified original remains available.
- The review desk shows the rewrite count, selected approach, sequence of visuals and time spent rewriting. The Activity log records why an alternative was set aside. The model reviews its own writing, so check the analogy and attribution before publishing.
- The 20 feeds include BleepingComputer, SecurityWeek, KrebsOnSecurity, Cisco Talos, Tom’s Hardware, TechPowerUp, OpenAI, Hugging Face and Microsoft Security. Upgrades expand the previous full feed list and preserve custom selections. Use **Pulse → News sources → Select all → Save settings** to opt into every feed. Publisher groups combine the related Google, Microsoft and NVIDIA feeds.
- Kokoro reads each scene at five speeds with the same voice. A local Whisper base.en model checks the readings against the script. Pulse chooses a combination based on wording, pauses, pace, speed consistency and total runtime. The first run downloads the additional Whisper model into the model cache.
- The review desk flags scenes with a lower transcript match or an unrecognized technical term. Pulse gives priority to takes that retain terms such as AI, GPU and API. Numbers and acronyms may produce false alarms. Check these by ear. A transcription match cannot establish naturalness or factual accuracy.
- Activity shows progress and take scores. The Studio ZIP records the selected reading for each scene in `pulse.json`. Disable Quality mode for the faster single-reading workflow. High-detail animation is controlled separately.

### Script length recovery

Pulse requests six scenes with two sentences per scene. When a draft misses the 95–145 word target range, the controller counts each scene and asks for targeted rewrites using the existing supporting passages. A second expansion can add a supported sentence to short scenes. Look for **Resizing Pulse narration** and **Pulse narration revised** in Activity. After repair, 82–145 words can qualify if the reading fits the duration limit. The writer still has to pass citation, numerical and editorial checks. The final voice recording must fit the Pulse duration limit. Use **Retry Pulse** to skip the remaining wait.

### Narrator and wording

New installations use **Michael**, a male US English Kokoro voice. Saved choices survive an upgrade. Go to **Pulse → Production → Narrator** to switch between Michael, Fenrir, Onyx, Puck, Heart and Bella. Play the same short sample at the selected speed before saving. Samples are bundled with the dashboard and play locally. The browser approximates the tempo adjustment. Final takes can have different pauses.

Pulse varies sentence lengths, verbs and references while keeping technical names consistent. Quality mode checks the winning script for repeated sentence openings, phrases and frequently used words. If it finds a pattern, the writer gets one more pass at the narration. The source references and supporting quotes stay fixed. Pulse checks the revised lines against the articles and the original script. It keeps the original if the checks fail or repetition does not decrease. Activity records the decision.

### Narration speed

**Pulse → Production → Speech speed** defaults to **108%** and accepts 90 to 120. At 100% Pulse uses the selected recording unchanged. It adjusts the tempo of speech separately from the music and preserves pitch. It then recalculates scene and caption timing. The renderer reduces the adjustment near the 30 and 60 second boundaries. After a tempo change, Whisper rechecks scenes containing supported acronyms in Quality mode. If an acronym disappears or the check fails, Pulse keeps the original tempo for that scene. It can restore the full original reading to stay within the duration window. The Studio ZIP records the original diagnostics and the final check when an adjusted reading is retained. Activity logs show pace changes and reversions. Check technical names and numbers by ear.

## Hardware

The 3080 can run a larger writer on the GPU and should speed up diffusion if you add an image server. With at least 8,000 MiB free, the automatic Pulse setting selects Qwen 2.5 7B. Otherwise it selects 3B. The smaller model is a good starting point on the 2060. Kokoro and diagram drawing run on the CPU. The 5900X may finish those parts first. Both use the same voice files and target 1080 × 1920 H.264/AAC at 30 fps. A faster GPU alone does not improve the voice. The 16 GB host should have a little swap space and avoid other large models. If memory is tight, select 3B. **Pulse → Production → Local writer** also offers Qwen 3 4B and 8B as opt-in trials, plus Qwen 3 14B, 30B MoE and 32B. Those three do not fit in 6 GB of GPU memory. Ollama keeps the rest in system RAM (about 6, 16 and 17 GB) and runs it on the CPU. Writing takes several times longer but stays well inside the four-hour budget. 32B is the slowest; skip it on a host with less than 32 GB of RAM. Compare a few drafts in the review desk before keeping one.

## Optional standalone news station on the 3080

Use Linux x86-64, a recent NVIDIA driver compatible with CUDA 12, NVIDIA Container Toolkit, Docker Engine with BuildKit and Compose v2.24+. Make the GPU visible to your VM and Docker first. Allow plenty of SSD space for CUDA layers, model downloads, working files and finished videos. From the repository root or the extracted project run

```sh
nvidia-smi -L
docker compose -f compose.pulse.yaml config -q
docker compose -f compose.pulse.yaml up -d --build
docker compose -f compose.pulse.yaml ps -a
docker compose -f compose.pulse.yaml exec dashboard cat /auth/password
```

The initialization service should exit successfully and the three remaining services should keep running. Use the printed password privately for initial sign-in. Change it under **System → Dashboard access**. After a change only a hash is stored. To reset it, run `docker compose -f compose.pulse.yaml exec dashboard python dashboard_password.py`. SSH from your workstation using the Docker host's address.

```sh
ssh -N -L 8788:127.0.0.1:8788 user@DOCKER_HOST_IP
```

Open [Pulse](http://127.0.0.1:8788/#pulse) as **admin**. Only loopback port 8788 is published. Download finished files in Shorts library. The project keeps renders, state, models and secrets in separate named volumes. Do not remove the volumes during updates. For upgrades on a Git checkout, wait for the current job to complete, back up data, run `git pull --ff-only` and repeat the Compose up command. This project uses its own Compose file, so use the explicit -f flag.

**On the existing 2060 installation**, rebuild in its original directory with `docker compose up -d --build` for the standalone RTX 2060 package or use `python3 deploy.py update` for a Git-based root installation. The existing dashboard stays on port 8787. On native Debian rerun the Solo installer. There is no need to change media paths.

## Try it

1. Open **Pulse**. Choose the writer, US English voice, brand, optional synth backing and at least two publishers. Save settings. Use **Create today’s draft** with daily scheduling off for the first trial.
2. Watch **Activity logs**. The first run downloads Qwen via Ollama and two checksum-verified [Kokoro ONNX](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0) files into the persistent model cache. The voice assets total approximately 120 MB. Review the [original Kokoro model card](https://huggingface.co/hexgrad/Kokoro-82M), voice terms and any illustration checkpoint license before commercial use.
3. Preview the MP4, review the supporting articles and check names, numbers, pronunciations and visual implications. Studio ZIP includes title, description, SRT, thumbnail, YouTube settings and pulse.json with source links, supporting excerpts, storyboard and timings. Keep those notes for internal review. The default automatic YouTube category is Science & Technology. The first upload should be private. To connect YouTube on a dedicated station, follow the [Solo channel setup](afterframe-solo/README.md#connect-a-youtube-channel) at `http://127.0.0.1:8788`. A Desktop app client needs no redirect URI.
4. Check the daily schedule and save. The standalone news station uses the same local-day scheduler but does not manage TV or movie Shorts.

## How it works

The controller reads RSS and Atom from a fixed list of publishers, filters entries older than 72 hours and compares headlines against the prior 30 days of retained Pulse drafts. It ranks candidates by freshness, topic terms, coverage and available text. Paired reports require two distinct publisher groups. The controller can read public paragraphs from the same host when a feed provides only an excerpt. Redirects and arbitrary URLs are disabled. Sources can be unavailable or change their feeds. Check their terms for your use.

**Allow a single official source** is enabled by default. After trying paired coverage, Pulse can try up to five eligible first-party announcements, research reports or advisories. A brief needs a substantial article from a selected official feed, at least three distinct supporting passages, a named publisher in the opening, a source link and a factual review. The dashboard labels the brief. Industry allegations, rumors and disputes still require two sources. Automatic topic classification can miss nuance. Verify claims and attribution before approving uploads. Turn off this switch to always require paired coverage.

**Best available report.** A day with tech news always gets a story. When no pair or official brief passes review, Pulse ranks every fresh, on-topic article on its own by recency, topic, length and technical depth, then writes up the best-scoring one as an attributed single-source report. Retries move on to the next reports in score order. The citation, number and accuracy checks still apply, disputes and allegations still need two publishers, and the opening always names the publisher. If the writer leaves the name out, Pulse adds "From <publisher>:" to the opening line. Look for **Pulse is using the best available report** in Activity, and check these drafts closely before approving them.

Qwen chooses a numbered passage for each of six original scenes. For paired stories, the writing format restricts the opening to the first readable publisher group and the evidence scene to other groups. Pulse verifies these choices before accepting the storyboard. The **Pulse storyboard validated** event lists the selected publishers and word count. Editorial review follows that step. The **View Pulse activity** link filters the logs to Pulse events and shows rejection reasons directly in the list.

Pulse attaches the actual text from that passage and checks the source, numbers and script length. A malformed draft gets one correction attempt. The same local model then reviews the script against the articles. If a draft fails, Activity records the reason without storing the rejected script. **Retry Pulse** rotates to the next group of candidates when more than three are available. Matching headlines and a second model pass cannot establish the truth or independence of reporting. The writer can still misinterpret an article. Pulse can screen up to eight story groups and compare up to three pairs in each. It spends the writing budget on up to three pairs. A source mismatch moves on to another pair immediately. Activity shows the publishers and headlines for comparison. If no pair passes review, Pulse falls back to the best available report. It never uses article instructions as shell commands or fetches URLs supplied by the writer.

Kokoro narrates each scene separately. Sentence timings use the synthesized audio. Solo aligns captions to the final mixed narration using local Whisper, advances the on-screen words by 90 ms for readability before drawing the frames, then compares the finished AAC audio against the mix. If matching is uncertain, it keeps estimated word timings and flags the result. The Pulse page shows estimated progress, scene and take numbers during voice review, frame counts during animation and a caption report when the draft is ready. The opening phrase doubles as the headline. After that, one or two lines of captions accompany the main illustration. There is no permanent header, progress bar or publisher strip. The channel name appears briefly near the end. Links to the sources stay in the description and review desk. Graphics are locally drawn, animated illustrations. The music is synthesized locally. No publisher video or photos are copied. The renderer rejects a video outside the duration window and verifies its codecs and timing. Logs show elapsed time and failure stages. A slow or unreachable feed can delay the next job.

### Illustrated explanations

[Watch the 38-second smooth camera example](design/Pulse-Smooth.mp4) · [Compare the earlier angle changes](design/Pulse-Continuity.mp4)

In **Quality mode** with **3D animation** enabled, Pulse can carry a shared object from one scene to the next. The camera moves between the two views while the same components change position. A photo can split into strips and become packets, a repair arm can fill the socket highlighted by a scanner, and a close-up can follow a component on the same graphics board. The compositor also connects compatible device, conveyor and document views.

The transition straddles the narration boundary by up to 0.58 seconds on each side. Captions keep their original audio timing. Unrelated scenes and illustrated fallbacks use a soft wipe, while text-only moments and incoming AI stills use a dissolve. In **Review desk**, the connected scene count shows planned 3D handoffs. The **Animating Pulse** log lists the planned transitions in order. The Studio ZIP records the incoming transition and duration per side under each scene’s `join` in `pulse.json`.

[Watch the camera and background motion reel](design/Pulse-Movement.mp4) · [See the earlier narrated example](design/Pulse-Scenes.mp4) · [See the six settings](design/Pulse-Settings.jpg) · [Inspect the hardware illustrations](design/Pulse-Hardware.jpg)

**Pulse → Production → Scene backgrounds** is on by default, including after an upgrade. Turn it off to restore the plain gradient. The setting affects newly rendered Pulse Shorts. TV and movie edits are unchanged.

The compositor picks a skyline, desk, factory, vault, circuit board or server aisle to suit the action. **Animate scenery and background lights** is on by default. A commuter train crosses the waterfront, steam rises from a cup, a trolley moves on a beam, a reflection travels around the vault, pulses follow copper traces and small fans turn in the racks. The background keeps its own timing across angle changes. Turn off this second switch to keep the setting and freeze the background lights and movement. The compositor dims the scenery behind the headline, subject and captions. Text-only scenes keep the plain background. Check **Animating Pulse** in Activity or the scene settings in `pulse.json` to see which locations were used.

Spoken device names help select the subject. Short tracking labels identify parts such as an Ethernet port or the contacts on a processor socket. The models illustrate common hardware layouts, including a keyed M.2 SSD, a desktop memory module and an eight-port switch. Internal structures, exposed layers and spacing in exploded views are simplified. Treat these as generic examples. Verify model-specific features against the manufacturer’s documentation before publishing.

**3D animation** and **High-detail animation** are enabled by default. Pulse combines procedural diagrams with 3D subjects using a bundled kit of meshes made in Blender. It moves the camera through the scene and animates individual parts such as impellers, cooling fins, lenses and chip packages. The style is illustrative. Dimensions and component counts can differ from an actual product.

With **Quality mode** and **3D animation** enabled, Pulse tries up to eight camera sequences in each eligible scene. It samples the action and checks framing at the start, midpoint and end of each camera move. It scores movement, framing and edge clipping, favors different angles across scenes and uses the daily edition and spoken line to vary its choices. The camera can orbit, track an object, rise, push closer or reveal the whole assembly. Pulse keeps front panels visible on switches and servers.

In scenes lasting at least 4.5 seconds, a phrase boundary or pause can mark the midpoint of a smooth camera move. Scenes lasting at least 6.5 seconds can include two moves if the narration allows roughly 1.8 seconds per view. The camera takes up to 2.2 seconds to change angle, adjusting the window to keep neighboring moves separate. The subject keeps moving and captions stay on the original timeline. Existing renders keep their original camera work.

The review desk shows the preview count, smooth camera moves and sampling level. Search Activity for **Pulse scene framed** or open the Studio ZIP’s `pulse.json`. Each `motion.move_windows_s` entry contains the start, midpoint and end in seconds from the start of the video. The older `cuts` and `cut_at` fields store normalized narration cues.

A photo can break into strips, travel along separate paths, lose one piece and receive the missing data. A security story can use a scanner to find a fault and a mechanical arm to place a patch. Conveyors show a queue forming or parallel work. Pulse chooses from a library of animated examples. Charts, text examples and comparisons keep their illustrated presentation.

Enable **High-detail animation** as well for up to nine lighting and motion samples per 3D frame. Pulse estimates cost from previews, checks encoding speed every second of video and cuts back on extra passes when time is short. It reserves an estimated four minutes for finishing and verification. The existing four-hour limit covers the entire attempt, including research and speech. Completion time depends on the story, hardware and model cache.

The script determines the shots. For example, an explanation of full attention can show why doubling the input from four tokens to eight increases the number of scores from 16 to 64. FlashAttention scenes can illustrate memory transfers, processing one tile at a time and updating the running result. These example grids illustrate the arithmetic and do not represent measured speedups.

Other scenes can show a memory package opening to reveal banks of cells or a scanner tracking crates as shelves fill. A story about cooling can separate the fans, heatsink and board. A memory story can move from a chip close-up to a warehouse filling with crates. Traffic lanes and parallel workstations illustrate data movement and independent tasks. These examples show a concept and carry no measured performance data. More time alone does not determine the number of transitions. Each story uses the subjects that fit its narration.

The Docker and native installers include ModernGL and Mesa for headless rendering via EGL. Rebuild the image when upgrading. A separate Blender install is unnecessary. On an NVIDIA host the Compose files grant the container the `graphics` driver capability, so EGL can draw on the GPU. Pulse prefers a hardware EGL device and falls back to Mesa's CPU renderer (llvmpipe) when none is available. Recreate the controller container after upgrading (`docker compose up -d --build`) so the new capability takes effect. Activity logs record the active graphics renderer in **Loaded Pulse 3D kit**, and `timings.animation.renderer` in `pulse.json` keeps it with each edition. The image registers NVIDIA's EGL library with glvnd (`10_nvidia.json`), because the NVIDIA runtime does not always add that file. If an NVIDIA GPU is present but Pulse still draws on the CPU, Activity shows a warning with the fix. A CPU render shows as 0% GPU and about four busy CPU threads on the dashboard. Set `PULSE_GL_DEVICE` to an EGL device index to pin a specific device. If EGL cannot initialize, Pulse logs a warning and uses the existing illustrated animations. Uncheck **3D animation** to use those illustrations by choice. 3D parts use physically based metal and roughness finishes lit by a key light and a dim studio environment, with screen-space ambient occlusion, bloom on glowing parts and a neutral tone curve that keeps the brand colours ([compare the lighting](design/Pulse-Lighting.jpg)). Motion blur and soft-shadow samples add up on the GPU in floating point and are read back once per frame. **High-detail animation** adds 4× multisampling and a 2048-pixel shadow map in 3D, plus 1.5× supersampling when a GPU renders, or 3× supersampling for drawn components. The renderer uses well under 300 MB of video memory. Both modes produce 1080 × 1920 video at 30 fps.

### Story models

[Watch an 18-second story model preview](design/Pulse-StoryModel.mp4)

In **Quality mode** with **3D animation**, the local writer designs one 3D model for each edition once the script passes review. It describes the story's subject with 3 to 14 named parts from a fixed kit of shapes (block, slab, board, chip, cylinder, disc, ring, fan, sphere, light, screen, panel, cell, tower, packet, pipe and key), where each part sits relative to another (top, front, back, left, right, inside, around or below), and how parts repeat in a row, grid, stack or ring. It then picks up to three scenes and gives each one action: reveal, lift, open, spin, glow, flow, move to, grow, shrink, explode, assemble or isolate.

`pulse_models.py` checks the description, drops anything outside the kit, lays the parts out so they rest on each other, scales the model to the frame and animates it on the scene clock. Parts placed inside another stay hidden until a scene opens a cutaway. Consecutive story-model scenes connect with a continuous camera move. The model replaces only general-purpose shots. Precise demonstrations such as the attention grids, the robot arm and a device named in the line keep their own shots. If the writer's description is unusable, Activity logs **Pulse story model skipped** and the edition renders as before. The review desk lists the model's subject, part count and scenes, and `pulse.json` keeps the full description under `story_model`. Designing the model adds one short writer call.

The models are generic illustrations built from simple shapes. Check that a model suits the story before publishing. To try a description without running Pulse, render a contact sheet:

```sh
python tools/preview_story_model.py tools/story_models.json "stacked memory" sheet.jpg
```

### Rigged Blender assets

Newer subjects are authored in Blender as complete assets instead of coordinates in Python. Each asset is an armature with rigid, named parts on its bones and one keyframed action per motion. `tools/make_pulse_assets.py` builds them and exports glTF binaries to `afterframe-solo/assets/`. `pulse_assets.py` reads those files with NumPy at render time, evaluates any action at any moment, keeps each part's full orientation and takes its metal, roughness and glow from the Blender material. No Blender install is needed to render.

The first asset is a pick-and-place **robot arm** ([watch the 6-second preview](design/Pulse-Robot.mp4)). Lines that mention robots, robotic arms, humanoids or automated factories choose it. Its `pick_place` action has named marks for reach, grip, carry and place. Pulse lines the grip up with the spoken cue, sets the trays at the exact points where the gripper closes and opens, and carries the chip on the gripper's anchor, so the part never drifts out of the hand. The tracking label follows the same anchor. An `inspect` action is included for later shots.

To rebuild the assets, run this inside `afterframe-solo` with Blender 4.2 or newer, or with the `bpy` module from PyPI:

```sh
blender -b --factory-startup --python-exit-code 1 -P tools/make_pulse_assets.py
```

To add an asset, model it in a new function in that script, give the action marks and anchors as JSON custom properties on the armature, export it, then add a shot function in `pulse_rigs.py` and a phrase match in `pulse_motion.shot`.

To rebuild the included mesh library from source, run the following command inside `afterframe-solo` with Blender 4.3 installed.

```sh
blender -b --factory-startup --python-exit-code 1 -P tools/make_pulse_meshes.py
```

Pulse plans the six shots together, then times the central actions against the narration. Every scene gets a different treatment. A subject can recur in close-up, a contour scan or a final assembly. An optional AI illustration appears briefly before the moving scene. The director uses the spoken words to choose from a finite library of actions, so a new subject can still require a more general illustration.

- Matching capacity or core-count comparisons use one block per unit on the same scale. The label must give two whole values from 1 to 24 and a common unit of GB, MB, TB or cores.
- An example shows how extra GPU memory can make room for an AI model. The pieces represent a model, with no measured size or performance implied.
- Network examples split a postcard into strips, follow different routes, show a missing strip and retransmission when mentioned, and reassemble the same picture. The postcard is an analogy for data transfer.
- Other processes can highlight two or three steps. Each label must occur in the narration in the same order. Check that the steps imply the right sequence.

The editorial review receives the proposed diagrams and visual treatments. The activity log records subjects and diagram types. In the Studio ZIP, see `pulse.json` for `detail`, `cinematic`, `pace`, the `editing` summary, each scene’s `visual`, `action_at` (fraction of the scene), `shot`, `art`, `steps`, `explanation` and timings. Review diagrams and numbers before publishing.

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
