# Library setup

Only the Solo machine or the Cluster controller needs the original files. The two Cluster workers need read/write access to the private exchange. Keep that exchange separate from the media shares. Use a separate read-only account on each source server.

## SMB and NFS

Mount the two paths persistently on the Linux host before starting Docker. For a native Debian container on TrueNAS, expose the mounted folders read-only to the guest or mount inside the guest if it supports that operation. Use the paths as seen inside Debian. Do not install packages in the TrueNAS host shell.

Example Linux /etc/fstab entries below show one share of each type. Replace host names, exports, paths and IDs. Install nfs-common for NFS or cifs-utils for SMB and create the local mount points first. Store the SMB username and password in a root-owned 0600 credentials file outside this project. Match the application's IDs to the reader on the NFS server.

```text
shows.lan:/exports/TV  /mnt/afterframe/tv      nfs4  ro,nosuid,nodev,noexec,_netdev,x-systemd.automount  0 0
//films.lan/Movies     /mnt/afterframe/movies  cifs  ro,nosuid,nodev,noexec,_netdev,x-systemd.automount,credentials=/etc/afterframe-smb,uid=568,gid=568,file_mode=0440,dir_mode=0550  0 0
```

Check the underlying filesystem with `findmnt -T /mnt/afterframe/tv` and `findmnt -T /mnt/afterframe/movies` and verify the app identity can list and read the files. An empty local directory left behind by a disconnected network mount looks like an empty library. The installer accepts local directories for testing and cannot distinguish that case. Ensure mounts are available before Docker starts at boot. After replacing a mount, run `docker compose up -d --force-recreate` from the project root for Solo.

| Deployment | Library settings |
| --- | --- |
| Root NVIDIA Compose | Edit TV_SHARE and MOVIE_SHARE in .env and run `python3 deploy.py up`. |
| Auto-detected Docker Solo | From afterframe-solo export both TV_SHARE and MOVIE_SHARE and run `bash docker-up.sh`. |
| Cluster Docker | In afterframe/nas.env set TV_SHARE and MOVIE_SHARE. Append `-f shares.yaml` after the NAS Compose files on every command. |
| Native Solo | Set TV_ROOT and MOVIE_ROOT in /etc/afterframe-solo/solo.env and restart afterframe-solo-controller and afterframe-solo-dashboard. |
| Native Cluster | Set TV_ROOT and MOVIE_ROOT in /etc/afterframe/controller.env and restart afterframe-controller and afterframe-dashboard. |

For Cluster Docker, prepare the dashboard password as described in [DASHBOARD.md](afterframe/DASHBOARD.md). Start the NAS stack from afterframe with `docker compose --env-file nas.env -f nas.yaml -f arc.yaml -f shares.yaml up -d --build`. Omit arc.yaml for CPU rendering. The speech and ranking stacks have their own Compose files and need no changes for source libraries.

## Intake and priority

Each library is scanned recursively. The local inbox remains top-level only. Keep all three inputs, state and outputs separate. Use a temporary extension until a copy completes. Recognized videos include MKV, MP4, MOV, M4V, WebM, AVI, TS and M2TS with usable duration, video and audio. Hidden files, symlinks, common extras and sample folders are skipped. A scan runs between jobs, at most once per 30 seconds by default. Stable files wait 90 seconds after discovery. A new source does not interrupt an active render.

Use names such as `Harbor/Season 02/Harbor.S02E06.mkv` and `Crossing (2025)/Crossing (2025).mp4`. A matching .nfo sidecar can supply aired or premiered for TV, and premiered, releasedate or year for film. Movies also support movie.nfo. ISO dates in filenames and film years in filenames or parent folders provide fallbacks. Year-only films sort at January 1. Otherwise the file modification date is used. Within the undated episodes of one show higher seasons and episodes take priority. Preserve dates when copying. Newer sources go first across both libraries.

## Reusing captions

Place `Harbor.S02E06.en.srt` alongside `Harbor.S02E06.mkv` or in its Subs or Subtitles subfolder before intake. SRT, WebVTT, ASS, SSA and embedded text tracks are supported. Matching sidecars take precedence at equal language preference. The default SUBTITLE_LANGUAGE=auto prefers the first audio language when tagged. Use a language code such as en or da to require an explicitly matching track, or off to force Whisper. This setting selects subtitles and does not translate audio.

The controller skips forced tracks, commentary and image-only subtitles. It checks text coverage and falls back to local speech recognition on missing or unusable tracks. Valid text bypasses the audio extraction and speech stage. Embedded extraction can still read the entire remote file. Initial highlights interpolate within each cue. Solo checks each selected Short against its edited audio and can adjust the timing without changing the subtitle text. Review the match report in the player. Changing only a subtitle does not invalidate an existing transcript. The source identity uses library, relative path, size and modification time. Renaming or touching a video can queue it again.
