# Afterframe Solo 0.8

Solo starts eligible TV and movie work at boot. YouTube auto-upload starts off.

One Linux machine handles the inbox, speech recognition, highlight selection, rendering, dashboard and optional YouTube uploads. No worker VM or network share is required. The dashboard and controller run independently. If you still run the retired Afterframe Cluster, keep it separate: never let both watch the same inbox or share queue state.

**Pick one installation method.** Use native Debian 13 inside a TrueNAS Debian container, or Docker Compose on a Linux server. Install in the guest, never in the TrueNAS host shell. This release targets x86-64 Linux. Allow storage for model downloads and rendered media. A GPU is optional. Start with 8 GB of available RAM if possible. Google credentials are optional.

For the NVIDIA deployment with TV and movie shares, see the [root installer](../README.md) and [library setup](../LIBRARIES.md). The optional libraries are recursive. The top-level inbox still works independently. Text subtitles can bypass Whisper. Movie clips use Film & Animation under automatic category selection.

## Control dashboard

[Preview the dark Solo dashboard](../design/Afterframe-Midnight.png). Use the sun or moon button to switch themes. The browser remembers your choice.

* **Shorts today** counts available Shorts from batches completed since midnight in your browser’s time zone. **Ready for review** opens the library filtered to local, unscheduled Shorts. Both charts cover the last 24 hours.
* CPU and GPU load come from the controller every ten seconds. CPU load covers the Linux host or VM. An unavailable reading shows a dash. The first CPU reading requires two samples.
* **Now processing** shows elapsed time and estimated progress. Open the current job or any **Up next** row for its controls. The preview uses the last library scan, episode order and Run first selections. The controller checks each file again before processing. Illustrated covers appear until a thumbnail is available.
* **Clips** shows the latest download batch, failures and clips in production. **YouTube channels** shows the connected destinations and whether auto-upload is enabled.

## YouTube auto-upload

Solo starts in manual mode. To automate uploads, open **YouTube**, [connect and verify the channel](#connect-a-youtube-channel), and save visibility and audience under **Video defaults**. Start with **Private** while testing. Switch **Auto-upload** on, review the channel and settings, choose how many Shorts each channel gets per day, and confirm you have publishing rights. The default is 25 a day per channel, spread evenly over 24 hours, so one upload starts about every 58 minutes. Each channel never starts more than that number in any 24-hour window. Manual uploads and uploads from an earlier auto-upload session count too, so switching auto-upload off and on again cannot cause a burst. The first upload can start right after an eligible job finishes if the channel has not uploaded recently. YouTube allows 100 API uploads a day per Google Cloud project, shared by all channels connected through it. Run one dashboard process per installation. The browser can close.

* Every movie or episode that starts processing while auto-upload is on qualifies, including restarts and files that were already in the library. A running session picks this up after an update, with no need to switch it off and on.
* **Up to three TV & movies channels.** Once the first TV & movies channel is connected, a **TV & movies · second channel** card appears, and once that one is connected, a **TV & movies · third channel** card. Connect a different channel on each and tick **Also publish to …** for each extra channel when turning auto-upload on. All channels draw from the same finished Shorts, each keeps its own schedule and they all start uploading as soon as auto-upload turns on. While auto-upload is on, **Split limits** gives each channel its own number of Shorts per day, for example 70, 15 and 15. The total can't exceed 100, the daily upload allowance of one Google project. **Same for all** goes back to one shared number per channel. A Short is only ever uploaded once, to one channel: the shared receipt ledger blocks sending it anywhere else. **Review upload** lets you pick any connected channel for a manual upload. Every channel counts toward the same Google project's daily API quota.
* Shorts from the removed Pulse news station and online clips features can be downloaded but not uploaded. A running media schedule continues without them. Completed jobs, jobs already underway, bundled samples and saved individual drafts stay manual. Saving a draft before transfer holds that Short.
* To send Shorts that were already finished, open **Shorts library**, choose **Select Shorts**, pick them and click **Add to upload queue**. Queued Shorts go out before newly finished ones, in the order you added them, using the same daily limit and spacing. They show **Queued** and wait while Auto-upload is off. Uploaded, deleted, redo-held and pending Shorts are skipped. A queued Short can keep its saved draft if the draft's visibility and audience match **Video defaults**. **Remove from queue** takes picked Shorts out again.
* To choose which series uploads first, open **YouTube → Upload order**. It lists every series and movie with Shorts waiting, in the order they go out. Use the arrows, or **Upload first** to send a title to the top. Once you change the order, each title uploads all its waiting Shorts before the next one starts, whether they were added by hand or just finished. New titles join at the bottom, and a title keeps its place after its Shorts run out. **Back to automatic** restores the normal order. The order applies to every connected channel.
* Switch **Auto-upload** off to stop after any transfer underway. Pausing rendering alone does not stop uploads. Disconnecting or an automatic transfer error stops scheduling. Check Activity and YouTube Studio before turning it back on. The switch survives a normal service restart. A [full queue reset](../README.md#start-over-on-solo) disarms it and preserves upload receipts to prevent duplicate sends.

Speech recognition, highlight selection, titles, descriptions, editing, rendering and tags run locally. With Qwen active the model also suggests a scene genre and topic tags. Choose **Automatic from genre** under Category for automatic mapping. Comedy uses YouTube Comedy, Animation uses Film & Animation, and the other TV genres use Entertainment. Lightweight scoring uses Entertainment and series tags. You can override any category or tag in a draft. Saved category defaults from older versions remain in effect until changed.

## Native Debian 13

Use a guest booted with systemd. Expose a render device or a working NVIDIA device to the guest for acceleration. Solo cannot enable passthrough or install host kernel drivers. If you have local Ollama running at 127.0.0.1:11434, Solo can fetch and use Qwen automatically. Without Ollama, the native install uses the lightweight selector after speech recognition. Run the following in the guest as root.

```sh
apt-get update
apt-get install -y git
git clone https://github.com/Langeboi/Afterframe.git
cd Afterframe/afterframe-solo
bash install.sh --with-ollama
systemctl status afterframe-solo-controller afterframe-solo-dashboard --no-pager
cat /etc/afterframe-solo/auth/password
```

The full install uses the official online Ollama installer if the command is missing. This runs as root in the guest and may attempt GPU driver setup. Use plain `bash install.sh` to skip this step, for example when managing Ollama separately. Both paths install FFmpeg, fonts, Python dependencies for Whisper and the Google client, and probe filesystem access and H.264 encoding. Packages, model weights, drivers and Google credentials are not bundled in the ZIP. Allow internet access for installation and first model use.

The installer creates an unprivileged account, application environment, password and two services. Its directories are under /afterframe-solo. Local directories are created if absent. For persistent datasets, map them to the paths below first and grant the mapped identity access. Check `id afterframe-solo`. Container IDs may differ from IDs on the storage host. Only read access is needed for the inbox. Avoid pointing it at your entire library.

| Directory under /afterframe-solo | Purpose |
| --- | --- |
| inbox | Top-level episodes ready for editing |
| work | Extracted audio, transcripts and cut plans |
| finished | Verified MP4s and episode metadata |
| state | Job status, upload receipts, thumbnails and logs |
| models | Speech model cache |

Edit /etc/afterframe-solo/solo.env for settings. Run `systemctl restart afterframe-solo-controller afterframe-solo-dashboard` after changes while idle. Reinstalling preserves the configuration and password. Run the installer again if NVIDIA devices become available after installation, to add the CUDA userspace libraries. Use --no-start to install without starting services. This still downloads packages. To run a storage and encoder check:

```sh
set -a
. /etc/afterframe-solo/solo.env
set +a
runuser -u afterframe-solo -- /opt/afterframe-solo/launch check
```

## Docker Compose alternative

Requires a Linux Docker Engine with BuildKit, Compose v2, Bash and openssl. Run from the extracted afterframe-solo directory. For NVIDIA install a working driver and the NVIDIA Container Toolkit with Docker runtime support first. Check nvidia-smi on the host. The helper generates a device override for the available hardware and starts the web UI, processor and local Ollama service. Ollama has no published network port.

```sh
bash install.sh docker
cat solo-data/auth/password
```

The default root is solo-data inside this project, with the same five data folders plus auth and secrets. Set ROOT to an absolute path for another location. Set APP_UID and APP_GID to the owner of existing datasets. Non-root invocation uses the caller's IDs by default, root uses 568. Existing directories retain their permissions. For example, from a shell where these remain set:

```sh
export ROOT=/srv/solo APP_UID=568 APP_GID=568
bash install.sh docker
docker compose -f compose.yaml -f devices.yaml logs --tail 100 controller dashboard ollama
docker compose -f compose.yaml -f devices.yaml exec controller python preflight.py
```

Use the same ROOT and IDs on redeploy. On a network with a private certificate authority, BuildKit supports the optional pip_ca build secret for the pip step. Use a trusted CA bundle for your own network. Edit native/solo.env for initial model settings before rerunning the helper. Container paths are fixed by compose.yaml. Pass DASHBOARD_BIND or DASHBOARD_PORT in the invoking shell to change published port binding. If a hardware-enabled build fails, `CPU_ONLY=1 bash install.sh docker` omits GPU mappings and CUDA dependencies. A separate local Ollama model volume persists across restarts.

## Dashboard and first episode

Change the generated **admin** password in **System → Dashboard access → Change password**. Enter the current password and type your new one twice. After a change only a hash is stored. To reset it from the Solo Compose directory run `docker compose exec dashboard python dashboard_password.py` in a terminal. On native Debian the installer preserves the old default password under `/etc/afterframe-solo/auth/password`. To reset it there, run

```sh
sudo -u afterframe-solo env DASHBOARD_PASSWORD_FILE=/etc/afterframe-solo/auth/password /opt/afterframe-solo/venv/bin/python /opt/afterframe-solo/dashboard_password.py
```

Both methods default to HTTP on the server's loopback interface, port 8787. From the same computer visit [http://127.0.0.1:8787](http://127.0.0.1:8787). From a workstation with SSH access use `ssh -N -L 8787:127.0.0.1:8787 user@server` and open that URL on the workstation. Use an HTTPS reverse proxy for permanent LAN access. Keep the username **admin** and generated password off unencrypted networks. Do not expose the HTTP listener publicly.

1. Open **System**. Check the detected CPU threads, available memory, encoder and speech model. The probe runs at startup. The ranking method updates when ranking begins. In **Activity logs**, open an event to see its details. The first model downloads need internet access and may take some time.
2. Place an episode you have permission to edit in inbox. Use a temporary filename until copying is complete, then rename it to a name like Show.S01E01.mkv. Supported extensions include .mkv, .mp4, .mov and .m4v. Files must stay stable for 90 seconds by default. Keep the original in place until the job finishes.
3. Select the episode in **Media queue** and follow extraction, transcription, ranking, rendering and verification. Solo finishes an episode before starting the next one so that models and rendering do not compete for GPU memory. Pausing processing takes effect at episode boundaries.
4. Watch the results in **Shorts library**. The target is 5–10 non-overlapping Shorts per 45 minutes of dialogue. Most run 30–59 seconds, with longer cuts for context. Weak material can yield fewer. Output is 1080 × 1920 H.264/AAC at 30 fps. Solo uses English audio and dialogue cues. It can miss visual action and silent reveals. Check the generated metadata and captions before publishing.

## Series and local files

**Run first** on a series or movie starts it now. Active work pauses at its next safe point (after transcription, during scene ranking or between clips), keeps its transcript, edit plan and verified clips, and resumes right after. **Add to Up next** builds a priority lane inside the queue: titles run in the order you add them, after any Run first title, and before the rest of the queue. Each title shows its place as **Up next 1**, **Up next 2** and so on. Run first on a title already in the lane moves it to the front, and the previous Run first title stays next in line. **First · Undo** or **Up next · Undo** takes a title out of the lane. A series includes its current unfinished episodes in your configured order. Skipped and failed items stay out. The lane survives restarts. Pauses and a specific episode selected with **Make Shorts next** still take precedence.

**Media queue** groups TV shows by their directory across seasons. Flat libraries use episode codes such as S01E03 or 1x03. Movies stay separate. Open a folder for **Series controls**, then filter by season, select an episode and preview its versions. **Skip series** excludes all unfinished episodes and future episodes with that same show identity. **Remove from queue** excludes one source version. **Removed** lets you restore either choice. Restoring a show preserves separately removed episodes. Active work stops at the next checkpoint. Renaming a show folder or replacing a file can change its identity.

**Restart series** queues a fresh selection from every available episode, starting with the earliest regular season. The season filter only changes the view. Skipped episodes stay skipped. Use **Restart episode** or **Restart movie** for one source. These actions run scene selection again, so the chosen clips can change. A restart goes to the front of the priority lane, respects pauses, and leaves active work to finish.

**Redo Short** in the series panel or player keeps one saved scene and its planned headline. It renders from the original source using the editing settings in effect when processing starts, including caption timing, framing and audio. If the original edit plan is missing, restart the episode instead. Each redo uses extra disk space. Originals, saved drafts and YouTube records stay intact. The versions being replaced are held back from auto-upload. A transfer already underway can finish.

Restarted series, episodes and movies, and redone Shorts, join auto-upload by default when they start processing while it is on, just like new episodes. A restart uploads its new selection even if Shorts from the earlier version are already on YouTube. **Redo Short** keeps the same scene, so if that Short was already sent to YouTube the new version stays local. To upload it anyway, add it to the upload queue. Redos that started before this behaviour was added, or while auto-upload was off, also need to be added to the queue by hand.

Open a Short in **Shorts library** and select **Delete Short** (or press the Delete key). After a delete the player moves on to the next Short in the same episode, so a batch can be reviewed in one pass. To remove several at once, choose **Select Shorts** at the top of the library, tick Shorts, a whole episode or everything shown, then **Delete**. The series page also has a delete button on each Short. The delete dialog offers an optional reason (not interesting, starts or ends badly, bad framing, caption problems, spoiler or unsuitable). Reasons about the scene itself teach the scene picker, see **Learning from your choices** below. Confirmation hides the Short and excludes it from scheduled publishing. The controller removes the local MP4, thumbnail and saved draft on its next cleanup pass, including when processing is paused. The dashboard keeps read-only access to the output mount. If the controller is offline the request waits. Check Activity for completion or a failure. The original, sibling Shorts, processing records, Studio upload history and any YouTube copies are preserved. A pending transfer blocks deletion. Deleting the last Short does not requeue its source.

**Learning from your choices.** Solo treats Shorts you upload manually as kept and Shorts you delete as rejected. Autopilot uploads are ignored because they are not your judgement. Once there are at least six scored Shorts of each kind, the minimum score for new episodes moves to the value that best separates the two, at most 5 below or 10 above the configured value. Activity shows **Minimum score adjusted from your feedback** when it changes and the library header shows the current value. The final comparison round also sees up to four recent kept titles and four deleted titles with their reasons. Framing and caption reasons are counted but do not change scene choice. Shorts made before this release have no stored score, so they only count as examples.

## Episode stories

Story Shorts are **off by default** and experimental: on real episodes they could come out as a loose montage of clips. Each episode gets separate Shorts instead. With **System → Experimental · make a story Short from each TV episode** enabled, the local Qwen ranker makes an extra pass over TV episodes of at least two minutes. It first maps the plot moments of the whole episode, then looks for one storyline that is set up in the first 40% of the episode, has a meaningful impact near the middle and pays off in the last 40%. Each act uses one to three moments, and moments from the same scene play as one continuous excerpt so they keep their context. The finished story Short can run past a minute, up to **Story Short length limit** (150 seconds by default, between 60 and 175, so it stays inside YouTube's three-minute Shorts limit). When that pass finds no storyline, Qwen tries once more with the episode's best ranked scenes and stitches three or more of them into a story if they share one. An episode with a story gets the story plus **Separate Shorts alongside a story** (1 by default, 0–9) instead of the usual number of separate Shorts. Episodes without a story keep the normal clip limit. It can select one story per episode, subject to your total clip limit. It compares the original excerpts with the proposed connection before joining them, then checks the caption timing on the edited audio. Normal clips avoid the selected source ranges. A story needs strong supporting material and can still be misinterpreted. Check the joins in the player. Dialogue rules skip this model pass.

**Listen for laughter, raised voices and sudden silences** is on by default. Solo measures the loudness of the English track and compares it with the episode's usual speech level. A burst of sound right after the last line, such as laughter, a music sting or a crash, counts as a reaction. A raised voice inside the exchange and a sudden silence just before the final line also count. Dialogue rules add points for these clues, and Qwen sees them as hints in both scoring rounds. They come from loudness alone, so a door slam can look like laughter. They never move a cut. Activity shows **Audio cues measured**. When subtitles are reused, this reads the audio track from the source once more.

**Episode frame analysis** defaults to Automatic. It uses an already installed Ollama vision model from the supported list, in order of preference `moondream:latest`, `qwen2.5vl:3b`, `gemma3:4b`. When none is installed it uses dialogue alone. Select **Moondream** and enable **Download missing local models** for an automatic download on the next eligible episode. The controller samples one frame every eight seconds and releases the vision model before Qwen scoring. This adds about 338 image requests per 45-minute episode. Frame descriptions can miss brief actions or confuse similar subjects. They inform selection only and never become subtitles. The optional pass reads the source again and uses local temporary storage for the joined story intermediate.

## Stories: long narrated videos

**Stories** in the dashboard makes narrated videos of up to 60 minutes: illustrated true stories, or realistic dramas. Everything runs on this server.

1. **Brief.** Enter a topic, or paste your own script when you create the story. Add notes if you have them. The language model collects facts (from your notes, and from Wikipedia unless you turn that off), plans chapters and writes one line for every picture. The topic is sent to Wikipedia as a search when the lookup is on.
2. **Script.** Edit, rewrite, split, join, move or remove single lines. Lines with a name or number that is not in the facts are marked for you to check.
3. **Characters.** The line-up shows every character side by side, and all scenes copy from it. Objects that are easy to get wrong, such as a tulip bulb, get a reference picture of their own. The standard style is stick figures with the hair and clothes of the story's own period.
4. **Narration.** Choose from nine voices, compare them on one of your own lines, listen, correct a pronunciation and record single lines again.
5. **Pictures.** Edit a description, draw again, ask for a change to a finished picture, compare picture models on the same scene and pick a version.
6. **Video.** **Test run** makes a few scenes into a short video. **Full run** makes what is missing or changed and then the whole video, which is also saved in the `Long videos` folder beside your finished Shorts. Subtitles, a description and chapter times are ready to copy. Afterframe does not upload long videos.

An edit only marks what it affects. A picture marked **Looks good** is never replaced by a run.

### Realistic dramas

**New story → Realistic drama** tells invented stories in photographs, with the same faces in every picture. Use invented adults only, never the name or looks of a real person. Start from an idea, from your own script or from the ready example **Table Nine**.

- **Plot.** Under **Brief**, Afterframe plans what really happened, what everyone wants and hides, the twists, and a card for every scene. The program itself decides in which scene each clue is planted and each twist comes out, so a clue always comes first (`longform_drama.py`). Change what you like and approve it. Nothing is written before that.
- **Script.** It is written scene by scene from the approved plot. For every scene the model is told what the audience knows by then and what must stay secret. Lines that seem to contradict the plot are marked for you.
- **Few, rich pictures.** About 20 seconds of the story are told over each picture while the camera moves slowly from one part of it to another, for example to whoever speaks. Every picture says who looks at whom. Under **Pictures**, choose how long a picture stays, where the camera goes for every line (a side, a face, or a spot you tap), and which line starts a new picture. **Share the lines out again** does the same for an older story.
- **Voices.** Choose one narrator, only the characters, or a narrator with characters who speak their own lines. A character can narrate. Each voice is made from a description, kept as one recording and copied from then on, or picked from the list. In a pasted script, `Clara: Who are you?` is spoken by Clara.
- **Portraits.** Every character gets a portrait of their own and every returning place a picture. Draw a few, choose one, and every scene copies from them. Write a scar or another lasting mark in its own field. Then every face that is large enough is drawn once more, enlarged, from the portrait, so the mark stays. Only a new description of the face or its marks makes a portrait outdated. New clothes or another look do not.
- **Face check.** After each drawing, Afterframe finds the faces and compares them with the portraits (`faces.py`). A face that does not match is redrawn from its portrait and set back into the picture. If that is not enough, the whole picture is drawn again, up to three times, and the best one is kept for you to judge. The version from before a face was mended stays beside it.
- **Repair.** Wrong hands, grips and handles are not found automatically, because local vision models miss most of them. Open the picture, tap the spot and say what it should be. Only that spot is drawn again, enlarged, and the earlier version stays. **Qwen-Image, fine** draws with 20 double passes for a picture that keeps failing.
- **Review.** **Characters** shows every face of a character side by side in story order and points out characters that look too much alike. **Pictures → Check faces** lists pictures with a weak match or a hidden face. The number is a likeness, not a percentage: the maker of the model puts the limit for the same person at 0.36 for real photographs. Afterframe asks for 0.42, or 0.52 when you choose **Strict**, and a little less for a face seen from the side. Drawn faces may need other limits, so trust your eyes first.

Pictures with one or two people work best. A third face gets a reference too, but then no room is left for the place. YouTube asks you to mark realistic AI scenes with its **AI use** setting when you upload.

**Shorts and stories share the graphics card.** The controller switches between them at safe points and no container is stopped, so Shorts continue after a story has finished, failed, been stopped or been interrupted by a restart. During a long run one TV or movie title is made every hour, unless you choose **Finish the story first** under Video. Test runs and small changes go ahead of both.

The picture and voice models run in the separate `studio` container. Its image takes about 20 GB and the models are downloaded into `ROOT/models` the first time they are used:

| Model | Download | Notes |
| --- | --- | --- |
| Qwen-Image Edit 2511 (standard for scenes) | 29 GB | 20 billion parameters. Most of it runs from system RAM on a 6 GB card, so keep about 24 GB of RAM. Apache 2.0 |
| Ming-Image 0.2 (standard for line-ups) | 24 GB | MIT |
| Z-Image Turbo (standard for portraits and places in dramas) | 7 GB, and 8 GB shared with klein | Apache 2.0 |
| SFace (face check) | 39 MB | Runs on the processor, in the controller. Apache 2.0. Its authors trained it on public research collections of faces |
| FLUX.2 klein 4B | 12 GB | For less memory or time. Apache 2.0 |
| Qwen3-TTS 1.7B | 4 to 5 GB for each of three kinds of voice | Uses the processor when the card is too small. Apache 2.0 |
| Kokoro | 0.4 GB | Two simple voices that need no graphics card. Apache 2.0 |

The studio needs NVIDIA driver 580 or newer. Set `STUDIO_CUDA=cu126` in `.env` for an older one. On a server without the studio, scripts can still be written and edited, and recordings and pictures report that the service is missing. The hand lettering on pictures is Patrick Hand (SIL Open Font License, in `PatrickHand-LICENSE.txt`).

## Editing and progress

Open a title in **Media queue**. The dashboard refreshes every five seconds. The percentage estimates completed work. It is not a prediction of time remaining. Speech progress follows the transcript position, ranking follows dialogue windows and encoding follows FFmpeg output time. A reused subtitle track skips full transcription. Rendering starts at 50%, divided evenly among the selected Shorts. The second percentage is for the current Short. The last steps include caption checks and saving. Only completed output reaches 100%. A paused job can show saved Shorts. A failed job retains its last stage and progress when available.

**System → Scene selection** controls how clips are chosen. The local language model looks for a setup, a change and a payoff in the same exchange. Dialogue rules use punctuation, exchanges and pauses as clues. Neither can reliably judge a visual reveal. Clips must fit your duration limits, with at least three dialogue segments. The editor avoids ending on an unanswered question, ellipsis or arbitrary time boundary. It leaves up to 0.65 seconds after the final line, bounded by the next line, duration limit and available footage. Subtitles with little punctuation can produce fewer candidates.

**Usual maximum** defaults to 59 seconds. Regular Shorts favour running close to it: scenes earn up to 8 extra points as they approach 51 seconds, every opening is offered with its longest complete payoff, and Qwen sees each interval's length and is asked to keep the build-up when two cuts end on the same payoff. A strong 35-second exchange can still win. Raise **Minimum seconds** for a hard floor. **Extra context limit** defaults to 90 seconds and can be set between 59 and 120. The model must identify essential setup or a late answer to extend an ordinary cut. Dialogue rules can extend a question that runs into a late answer. Story Shorts use their own length limit instead. Set the context limit to 59 or the usual maximum below 59 to keep a strict short limit. Pulse retains its own 30–60 second window.

Solo removes up to 30 quiet stretches before the closing line: gaps of 0.42 s or more after a line, and 0.75 s or more mid-sentence. Both a transcript gap and a quiet audio interval are required. Each cut keeps a short breath (0.14 s after a line, 0.1 s before the next) and uses the same frame boundaries for audio and video. The picture size only changes at a cut to another shot, up to about once every 12 seconds (`focus.zooms_for`: at most 2 for a 30-second Short, 5 for a minute). Cuts near the turning point and the payoff come first, then cuts in the longest steady stretches. A long take without cuts can change size where a pause was removed, because the picture jumps there anyway. A running shot never zooms, and removed pauses no longer shift the crop sideways. **System → Editing → Picture size** sets how much of the frame the scene fills. **Medium** (default) uses crops 960 and 1140 pixels high, between the old letterboxed views and full screen. **Large** uses full-screen 1920 crops and 1200 close-ups. Close picks the tighter size when the faces fit with room around them and keeps the chosen size from shot to shot until the next zoom. It never cuts out to the small letterboxed frame: stretches without a planned crop use the usual size, and a two-shot that needs the widest size (760, or 720 on Large) cuts in to the usual size. Two people who don't fit a close crop are shown one at a time as each speaks: a speaker needs to hold the floor for about 1.2 seconds, a change of speaker is a straight cut and small reframes ease across in 0.6 seconds. Quick replies and reactions keep the current framing. Close finds cuts by comparing each frame with its neighbours (`close.is_cut`), so dim or similar shots are told apart and fast movement isn't taken for a cut. Every shot is analysed as a whole before it is framed, so people are centred from its first frame. The crop then stays still while they move a little, and makes one smooth pan when they really cross the picture (`close.track`). A speaker change starts on the first word of the line. Shots without faces, a small profile looking across the frame, or faces seen in too few samples keep a fixed crop. Shots without faces use the widest centred crop. The editor adds a modest saturation boost before captions and uses more vivid accents with occasional type changes at sentence boundaries. For new selections, **Shorts library** includes buttons to seek just before the opening, turning point and closing line. Review the actual scene before publishing.

**System → Editing → Mirror the picture** flips TV and movie Shorts left to right. **Back and forth every few cuts** (default) flips the picture at every 3rd, then 4th cut, counting framing changes and removed pauses, so a Short switches between the original and the mirrored view (`focus.mirror_windows`). A Short with fewer than three cuts flips once, at the cut nearest the middle. **Every other Short** does the same on alternate Shorts, and **Off** never mirrors. Poster flips the whole Short. Captions, the headline and the label are drawn after the flip, so they stay readable. Signs and other text inside the show appear reversed.

**Headlines and emphasis** adapt to each exchange. The local model can write an opening question, a sentence or a brief situation description up to 60 characters. Short hooks are still allowed. Dialogue rules use the opening lines. In Close and Focus the headline stays at the top for the whole Short. Questions and urgent lines use italics. Reveals can use a serif face. Caption rows lift into place as speech starts. Each phrase appears in full, with up to six words. Close and Focus show both rows together. The picture captions and SRT export use the same phrase boundaries. The editor follows punctuation, pauses and speaker dashes, and tries to keep titles, names and short phrases together on both rows. The turning point, the payoff line and a few short punchy lines (at most about one phrase in four, never two in a row) appear about a fifth larger and pop in slightly oversized. Captions are sized to cover little of the scene (about 44 px on the 1080 × 1920 frame) and sit near the bottom of the picture. Most dialogue stays white. Each Short picks at most four key terms once, from names, places and objects the scene or episode actually mentions, and colors every mention of them the same way. Names are warm gold and places and objects are soft blue. The opening title reuses those colors for the same words.

Solo uses the full transcript, series or movie label, clip tags and recurring details to find terms. If available, it also reads local episode or movie `.nfo` files, `tvshow.nfo` and `movie.nfo` for character roles, titles and tags. These files are optional and no online lookup is made. Qwen can suggest up to eight terms of one to four words per Short. Both the model and the local rules must match spoken text. Nearby repeats and dense groups are limited. Names that double as places and ordinary words can still be misclassified. New plans get the episode context. A normal update preserves existing plans and finished videos.

**System → Editing → Ending fade** defaults to 1.25 seconds. Choose 1 second, 1.5 seconds or Off. Solo uses the available tail after the last line, then holds the last clean picture as needed, up to 120 seconds of total output. The original audio fades within the selected scene, keeping the final word intact wherever possible. The new music can continue through the picture fade. No footage or speech from the next scene is added.

**Background music** defaults to Automatic. Solo generates an instrumental track locally for each Short, mixed about 10 dB under the dialogue so it is clearly audible without covering speech. Urgent scenes, mysteries, action and thrillers favor a low rhythmic pulse. Quiet exchanges favor a softer sustained arrangement. The mix reduces the music as the original audio gets louder. Choose Ambient or Tension to select a mood, or Original audio only to disable the added music. The source soundtrack remains in the mix. Pulse has separate music controls.

**Cut and caption check.** With a language model, each chosen Short gets one more request before its titles are written (`short_review.py`). The model sees the scene with four lines either side and can move the start and end by up to three sentences, but only to boundaries that pass the same rules as the first pass: a complete sentence before the opening, a statement or exclamation at the end, the turning point inside, the usual length limits and no overlap with other Shorts. It moves the start to include missing setup or skip a slow opening, and the end to land on the payoff instead of a new subject or an unfinished thought. The player notes a moved cut and its reason. On Whisper transcripts the same request fixes up to six misheard names and words, using names learned from the episode and its NFO files. A fix must sound like the original (similar spelling, or a known name) and may not add swearing. Respelled words keep their exact timings, and a phrase with a different word count becomes one caption over the same time span. Embedded and sidecar subtitles are not changed. Activity shows **Cut and captions checked**. Story Shorts and dialogue-rules ranking skip this step.

**Titles, descriptions and hashtags** use the same dialogue matches as the caption colors. On new TV and movie plans, Qwen makes one additional local writing pass per selected Short before the ranking model unloads. It gets up to 12 matching details and the dialogue leading up to the payoff, with earlier titles from the same plan to avoid repetition. Qwen proposes three hooks of up to 60 characters each in the same request. Solo favors specific questions, reversals and cliffhangers, penalizes repeated openings and checks for unsupported names and clues. Descriptions target two or three sentences of context, around 40–65 words. The same request writes a separate on-screen headline of 2–6 words (at most 36 characters) that teases the payoff, and up to four hashtags. The screen uses that headline and falls back to the title. YouTube gets the title, plus the series or movie label when it fits. Hashtags lead with the show, then the writer's hashtags, then subtitle topics. Headlines and hashtags pass the same checks for unsupported names and clues, and generic tags such as #viral are dropped. If the writer is unavailable or the copy fails checks, Solo can use a specific line and a short exchange from the scene. The **Short metadata prepared** activity entry lists which fields came from the writing pass.

Solo adds hashtags for the title of the show or film, up to four scene details, the genre when known and the format. It keeps your YouTube footer and skips matching hashtags already in it. The editor, Studio ZIP and uploads use the same draft. Check names and story details before publishing. Completed Shorts and manual drafts are preserved.

**English audio** applies to new TV and movie Shorts. Solo checks language tags and track titles, excludes commentary and audio descriptions, then prefers a default English mix. When the remaining tracks have no language label, multilingual Whisper `base` checks speech sampled at three points and requires at least 80% confidence. Activity records the chosen audio track number starting at 1. If no English track qualifies, that file is marked failed and the queue continues. Review the labels and retry. Only English subtitle files or tracks are reused. The selected track follows every cut into the final mix.

**System → Editing** includes a profanity filter enabled by default.

**Mask swear words and bleep speech** uses a list of common English swear words. Solo masks matches with asterisks in burned captions, exported SRT, and generated titles and descriptions. It removes matching generated tags. The speech check also listens for words omitted by the subtitles. After timing corrections, the track goes quiet over each flagged span and a soft-edged 960 Hz tone plays for up to 230 ms. Adjacent words can share one bleep. Captions can be switched off independently.

Open the finished Short and click **Bleep** markers to review edits. Activity also records the time ranges. Names, fast speech and misaligned subtitles can cause errors. Source text already embedded in the video picture is outside the caption filter. Check the result before publishing. Filters leave source files and completed Shorts alone.

**Caption checks** use local CPU Whisper on the edited MP4. This may download the multilingual `base` model once when model downloads are enabled. Set `AF_CAPTION_MODEL` in the controller environment to use a different local model. Recognition and a second alignment pass share a timeout of 180 seconds plus the clip duration. The second pass uses overlapping windows to check word starts against the audio and combines close, confident estimates. The editor matches runs of words, keeps the subtitle text and interpolates unmatched words between anchors. Full alignment requires at least 60% matching words and at least four matches. When this fails, Solo can still correct a passage of four or more confident consecutive matches within 850 ms of the original timing. These corrections preserve neighboring words and show a review warning. For shifts over 1.5 seconds, Solo can correct up to four seconds of drift if at least ten anchors covering 70% of the words agree on the offset within 400 ms and the wording is varied. Implausible timing or a missing model leaves the original timing in place with a review note. A confident shift of at least 33 ms triggers one fresh encode from the source if captions are enabled. That encode adds time beyond the speech check. The audio check compares the corrected track with the reviewed one before any bleeps are added. Studio ZIP uses the revised speech timings even when burned captions are disabled. **System → Editing → Show captions early** controls a separate visual lead of 0–200 ms, default 160 ms. Settings from the previous release using its 90 ms default move to 160 ms. Solo rounds the reveal to a 30 fps frame and shows the letters at full opacity as they lift into place. Neither adjustment shifts the audio or exported SRT.

The match percentage measures words used as timing anchors. It does not certify every word, translation or speaker. Overlapping voices, sound effects and subtitles in a different language may need manual review. These reports do not change publishing settings. Completed videos are preserved on update. Incomplete jobs using a different audio track or an unverified transcript rebuild their plans. Changes to editing settings invalidate partial renders.

## Included sample and timing

For a quick pipeline check, select **System → Whisper transcription → tiny** and **Scene selection → Dialogue rules**, then save. Use the included 43-second synthetic dialogue file. From the extracted project directory, use one of the following commands. Use an empty test inbox.

```sh
# Debian guest
install -m 644 sample/Test.S01E01.mp4 /afterframe-solo/inbox/
# Docker with the default data root
install -m 644 sample/Test.S01E01.mp4 solo-data/inbox/
```

Look for one short. Switch back to automatic transcription and selection before trying a full episode. **Episode queue → episode** shows the processing time of the successful attempt and the average per short. This excludes the stable-file wait, queue time and any previous failed attempts. It includes first-use model downloads during processing. Open a short for its individual render and verification time. The activity log records audio, transcription, scene scoring and rendering milestones. All shorts from an episode appear together after verification. The time per short is most useful after two or three representative episodes with cached models.

**System → Editing → Editing style** defaults to Close on fresh installs. It automatically frames close-ups and pairs, reveals lower captions and keeps the opening headline at the top for the whole Short. If you have saved settings, select Close and save to switch. Focus and Poster remain available. [Compare the styles](../README.md#editing). Existing files stay as rendered.

**System** also controls the cut length range, maximum count, score threshold, burned-in captions and on-screen label. Changes take effect when the next job starts. The ending fade can extend the rendered Short beyond the selected dialogue duration by up to 1.5 seconds. Narrow duration ranges may produce no qualifying scenes. If this happens, widen the range and retry. Existing MP4s stay unchanged.

## Resource selection

| Task | Automatic behavior |
| --- | --- |
| CPU and memory | Reads CPU affinity, /proc/meminfo and cgroup v2 ceilings. Uses the smaller effective limits. These are scheduling estimates, not hard reservations. |
| Transcription | Picks the NVIDIA GPU with the most free VRAM when usable. Uses Whisper Small with about 2.1 GiB free, or CPU INT8 Tiny, Base or Small according to resources. Turbo is available in System but is not chosen automatically, because its word timings drifted on full episodes. A failed or garbled CUDA transcript is redone on CPU. The child exits to free memory before ranking. |
| Ranking | Chooses Qwen 3 30B MoE (`qwen3:30b-a3b`) when at least 22 GB of system RAM is free and there is a GPU with 4.4 GB free or 10 CPU threads (`resources.LARGE_RAM`). Otherwise it chooses Qwen 3 1.7B, 4B or 8B according to resource headroom. A 6 GB RTX 2060 with 32 GB of system RAM normally selects 30B MoE, and the RTX 2060 compose file sets it. Local Ollama manages its own GPU offload. Solo requests model unload after ranking. Solo turns off Qwen 3's thinking mode so replies stay short JSON. Qwen 2.5 1.5B, 3B and 7B remain selectable under **System → Qwen model**. Two larger models do not fit in 6 GB: Qwen 3 14B and Qwen 3 30B MoE (`qwen3:30b-a3b`). Ollama keeps the layers that do not fit in system RAM, about 6 GB and 16 GB respectively, and runs them on the CPU. Expect ranking to take several times longer. Solo extends its request timeouts for these models (`common.patience`). 30B MoE activates only 3B parameters per word, so it is usually quicker than 14B despite its size. Close other large programs on the host before trying it. Each five-minute window is scored in a separate request, so scores from different windows are not directly comparable. When there are many candidate openings in a window, the dialogue rules choose which 36 the model sees (27 strongest plus 9 spread across the window). After scoring, a final round shows the model up to ten eligible finalists side by side. It reorders them, can drop clearly weaker ones (but never all of them) and gives each one a new score on one shared scale with a one-sentence reason. That score replaces the window score, so scores within an episode are real rankings, and the player shows the reason. The original is kept as `edit.window_score`. Activity shows **Final comparison**. Then one more request per chosen Short checks its cut points and captions (see **Cut and caption check**). On low memory or when Ollama cannot be reached it uses dialogue rules and excerpts. This fallback scores punctuation, exchanges, vocabulary and endings. It does not have the same contextual understanding as a language model. |
| Rendering | Performs an actual H.264 encode probe. Tries NVIDIA NVENC, available VAAPI render nodes such as Intel or AMD, then CPU x264. Retries failed hardware renders in software. |

GPU support depends on what Linux, the runtime and installed drivers expose. Whisper acceleration here uses NVIDIA CUDA. Intel and AMD can assist with encoding when their drivers support H.264. GPU temperature and utilization telemetry use nvidia-smi. Solo does not pool GPU memory or require every resource to be busy.

**Initial environment settings** include CPU_ONLY=1, WHISPER_MODEL=tiny, LLM_MODEL=qwen2.5:3b, MIN_SCORE=65 and AUTO_PULL=0. RANKING=auto permits fallback, RANKING=ollama requires the language model and RANKING=lightweight avoids Ollama calls. AUTO_PULL controls Ollama downloads. Whisper still needs its weights on first use. Once saved, dashboard preferences in state/processing.json take precedence over model and scoring defaults. If you need strict AI-only metadata, use RANKING=ollama and check the selected model first.

## Processing time

The media queue shows **Series time** for each show, including active work. It adds each episode once, including saved work on holds, failures and retries. Pauses and time in the queue do not count. A hard shutdown may lose work time since the last saved Short. Series totals use the recorded episode times available on disk.

Open a Short for **Ready after**, the processing time from the start of its episode or movie through that Short, and **Rendered in**, the individual render time. A later Short includes earlier work from that source. Older clips show only the times already saved. The full episode appears in the library after verification.

## Diagnostics

New errors appear at the bottom right while the dashboard is open. Click **View details** for the failure stage and troubleshooting information. Search Activity logs for **Media processing failed** or an episode name. Up to 500 recent unresolved video failures remain searchable after queue removal and journal rotation if their state files survive. Restore removed items in **Media queue → Removed** before retrying.

In Automatic mode, if the model returns no qualifying scenes, Solo tries dialogue rules at the same minimum score. The rules check alternative exchanges when a higher-scoring choice has pauses that are too long. Scenes with a pause over 3.5 seconds, a pause over 1.5 seconds in the first three, or fewer than ten words are left out before scoring, so neither the model nor the rules spend a pick on them. With **Ollama required**, a movie where the model finds nothing ends without Shorts. **No eligible scenes** records the reason, score threshold, candidate count, how many scenes the pause rule left out (`unpaced`) and why each suggestion was dropped (`rejected`). Choose **Ollama required** to keep model selection mandatory.

Use **Download diagnostics** to get recent structured events and hardware details. It omits free-form error details, OAuth payloads and transcripts. Raw logs may contain private paths. Review before sharing. Journals in state rotate at approximately 2 MB per file, with four backups per service. Check native startup failures with:

```sh
journalctl -u afterframe-solo-controller -u afterframe-solo-dashboard -n 100 --no-pager
```

Fix the reported problem and use **Retry video**. Completed transcripts and plans are reused. Keep state and work together across upgrades. Renaming or modifying a source creates a new job. If the upload response is lost, the Short shows **Check Studio**. Look for it in YouTube Studio, then open the Short and choose **It is on YouTube** or **It is not on YouTube**. Auto-upload stays paused until you do.

When YouTube refuses to start an upload, nothing is created on YouTube and auto-upload keeps running. If the reason is an upload limit (for example `uploadLimitExceeded`, which YouTube sets per channel and is separate from the daily limit in Solo), auto-upload waits three hours and tries the same Short again. Any other refusal skips that Short and moves on. Activity records **YouTube refused the upload** with YouTube's reason, and the skipped Short can still be uploaded by hand.

## YouTube settings and offline exports

**YouTube** stores default visibility, audience, category, language, tags, license, notifications and description footer on this server. Visibility starts private. Choose the audience that fits each video. Only choose Creative Commons if you have the right to grant that license. **Shorts library → short** allows title, description and metadata edits. Save a draft to keep its settings independent of future default changes. Edits do not change words already rendered into the video.

**Studio ZIP** downloads the MP4, plain-text title and description, a settings JSON file, and the preview and SRT captions when available. Extract the ZIP and use YouTube Studio to upload the MP4 and enter the metadata yourself. Studio does not import the JSON directly. The preview is a local reference still. If captions are burned in, uploading a second caption track can duplicate text. Studio exports work without Google credentials. Files you upload independently in Studio do not have a Solo upload receipt.

## Connect a YouTube channel

Everything happens in the dashboard under **YouTube**. A **Set up YouTube** checklist at the top shows what is left. You need a free Google Cloud project once. No files have to be copied to the server and no redirect URI has to be registered.

1. In Google Cloud, enable **YouTube Data API v3**. In **Google Auth Platform**, choose **External** and add your Google account as a test user. Testing-mode connections expire after seven days, so set the publishing status to **In production** to stay connected. Google then shows an unverified-app warning, which is fine for your own channel.
2. Under **Clients**, create a client of type **Desktop app** and download its JSON.
3. In Solo, open **YouTube → Google client**, choose the downloaded file (or paste its contents) and click **Save client**. Solo stores only the client ID and secret, readable by the dashboard alone.
4. Click **Connect YouTube** under **TV & movies**, sign in, pick the media channel and tick both permissions. Solo checks the channel during sign-in. **Check connection** rechecks it later, **Switch channel** signs in again and **Disconnect** deletes the local token. To revoke access at Google, use your Google account permissions page. Connecting, switching or disconnecting any channel turns off auto-upload. Saving a different Google client disconnects every channel, because tokens belong to the client that issued them.
5. Save **Video defaults** with an audience, then open one Short. Choose **Review upload**, check the channel, visibility and audience, confirm you have publishing rights and click **Upload this short**. This sends that single MP4 and its metadata. Private uploads still send data to Google. The SRT and preview are not sent. Check YouTube Studio for processing, restrictions and final visibility. Google may restrict uploads to private for unaudited API projects.

A Desktop app client works wherever Solo is opened on a loopback address, such as `http://127.0.0.1:8787` on the server, `http://localhost:<port>` or an SSH tunnel (`ssh -N -L 8787:127.0.0.1:8787 user@server`). The port does not matter. For a permanent HTTPS reverse proxy, use a **Web application** client instead: set YOUTUBE_CALLBACK to the public HTTPS origin plus `/youtube/callback`, register that exact URL in Google Cloud, open Solo at that origin and disable query logging for the callback. Existing `client_secret.json` files in the secrets folder keep working.

The first transfer for each destination binds it to its verified channel. Solo routes uploads using the saved output manifest. The same receipt ledger prevents duplicate uploads across both destinations. A .pending marker blocks resending that clip after an uncertain transfer. Check Studio before changing it. The controller never scans for uploads or uses Google credentials. Protect the secrets folder, dashboard password and backups. Any dashboard administrator can authorize uploads. Legacy UPLOAD_MODE and ALL_SOURCES_CLEARED values have no effect. An auto-upload session started before the daily limit keeps its old minute interval until it is turned off and on again.

## After removing online clips

The Twitch and online clips feature is gone. Updating deletes nothing on the server. Unfinished clips leave the queue. Finished clip Shorts stay in the Shorts library, where you can play, download and delete them.

These leftovers in ROOT are no longer read and can be deleted by hand once you no longer want them:

* `state/twitch/`, with the downloaded clips, their search history and import lists
* `state/twitch-settings.json` and `state/twitch-status.json`
* `secrets/twitch.json`, `secrets/twitch-flow.json`, `secrets/twitch-token.json` and `secrets/twitch-verified.json`

To end the access itself, remove the app under **Connections** in your Twitch settings. If you connected a YouTube channel for clips, remove that access in your Google account permissions, unless the same Google account also manages your TV & movies channels.

## Upgrade from Solo 0.4, 0.5, 0.6 or 0.7

Stop both old services first, particularly if uploads were enabled. Back up the data directories, settings and credentials. Install from a clean extracted directory. For Docker keep the same absolute ROOT, APP_UID and APP_GID. For Debian remove any old controller LoadCredential override for YouTube and run the installer again. Use the new dashboard setup for the optional connection. Old output and receipt files stay readable. Old clips may lack timings. Keep any retired Cluster installation separate.

## Tests

Run `SMOKE=1 python3 -m unittest -v` in a Python environment with the dependencies from requirements.txt, httpx, FFmpeg and DejaVu fonts. Tests mock speech and Google services and use a real synthetic render. No user media or live upload is required.
