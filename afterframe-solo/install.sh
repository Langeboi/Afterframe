#!/bin/bash
# Native install runs in a Debian guest. Never install packages in the TrueNAS host.
set -euo pipefail
umask 022
cd "$(dirname "$0")"
if [[ ${1:-} == docker ]]; then exec bash docker-up.sh; fi
if [[ $# -gt 1 || ( $# -eq 1 && $1 != --no-start && $1 != --with-ollama ) ]]; then
    echo 'Usage: bash install.sh [docker|--with-ollama|--no-start]' >&2; exit 2
fi
[[ $EUID == 0 ]] || { echo 'Run as root inside a Debian guest.' >&2; exit 1; }
source /etc/os-release
if [[ $ID != debian || $VERSION_ID != 13 || -e /usr/bin/midclt || -e /usr/sbin/middlewared ]]; then
    echo 'Use a dedicated Debian 13 guest. Never install on the TrueNAS host.' >&2; exit 1
fi
if [[ ${1:-} != --no-start && ! -d /run/systemd/system ]]; then echo 'This guest must boot systemd.' >&2; exit 1; fi
app=/opt/afterframe-solo
conf=/etc/afterframe-solo
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core libegl1 libegl-mesa0 libgl1 libgl1-mesa-dri ca-certificates python3-venv systemd passwd util-linux libgomp1
if compgen -G '/dev/dri/renderD*' >/dev/null; then
    driver=intel-media-va-driver
    if apt-cache show intel-media-va-driver-non-free >/dev/null 2>&1; then driver=intel-media-va-driver-non-free; fi
    apt-get install -y --no-install-recommends "$driver" mesa-va-drivers
fi
if [[ ${1:-} == --with-ollama ]]; then
    if ! command -v ollama >/dev/null; then
        apt-get install -y --no-install-recommends curl zstd
        installer=$(mktemp)
        trap 'unlink "$installer"' EXIT
        curl --fail --show-error --location --proto '=https' --proto-redir '=https' https://ollama.com/install.sh -o "$installer"
        sh "$installer"
    fi
    if systemctl cat ollama.service >/dev/null 2>&1; then systemctl enable --now ollama.service; fi
fi
if ! id afterframe-solo >/dev/null 2>&1; then
    useradd --system --user-group --home-dir /var/lib/afterframe-solo --shell /usr/sbin/nologin afterframe-solo
fi
[[ $(id -u afterframe-solo) != 0 && $(id -gn afterframe-solo) == afterframe-solo ]] || exit 1
install -d -m 755 "$app" "$app/web"
install -d -m 750 -g afterframe-solo "$conf"
install -d -o afterframe-solo -g afterframe-solo -m 750 /var/lib/afterframe-solo
install -d -o afterframe-solo -g afterframe-solo -m 700 /var/lib/afterframe-solo/secrets
if [[ ! -f $conf/solo.env ]]; then install -m 600 native/solo.env "$conf/solo.env"; fi
# Keep the rest of /etc root-owned. Only the credential directory is writable.
install -d -o afterframe-solo -g afterframe-solo -m 700 "$conf/auth"
if [[ ! -e $conf/auth/password ]]; then
    if [[ -f $conf/password && ! -L $conf/password ]]; then
        mv -T "$conf/password" "$conf/auth/password"
    else
        runuser -u afterframe-solo -- python3 -c 'import os,secrets,sys; os.umask(0o077); open(sys.argv[1],"x").write(secrets.token_urlsafe(24)+"\n")' "$conf/auth/password"
    fi
fi
for dir in /afterframe-solo/{inbox,finished,state,work,models}; do
    if [[ ! -d $dir ]]; then install -d -o afterframe-solo -g afterframe-solo -m 750 "$dir"; fi
done
for node in /dev/dri/renderD* /dev/nvidia0; do
    [[ -c $node ]] || continue
    grp=$(stat -c %G "$node")
    if [[ $grp == render || $grp == video ]]; then usermod -aG "$grp" afterframe-solo; fi
done
python3 -m venv "$app/venv"
pip_install=("$app/venv/bin/python" -m pip install --no-cache-dir)
"${pip_install[@]}" -r requirements.txt
if nvidia-smi -L >/dev/null 2>&1; then
    "${pip_install[@]}" nvidia-cublas-cu12==12.6.4.1 nvidia-cudnn-cu12==9.5.1.17 || echo 'CUDA packages unavailable. CPU fallback enabled.' >&2
fi
install -m 644 dashboard_password.py screening.py ambience.py accents.py short_metadata.py short_review.py story_arc.py caption_sync.py feedback.py audio_cues.py pulse.py pulse_benchmark.py pulse_explain.py pulse_parts.py pulse_images.py pulse_news.py pulse_video.py pulse_visuals.py pulse_scenes.py pulse_flow.py pulse_sets.py pulse_voice.py pulse_gl.py pulse_motion.py pulse_materials.py pulse_hardware.py pulse_attention.py pulse_feeds.py pulse_assets.py pulse_rigs.py pulse_models.py pulse_meshes.npz focus.py close.py yunet.onnx yunet-LICENSE media.py subtitles.py edition.py autopilot.py preferences.py delivery.py common.py telemetry.py preflight.py controller.py dashboard.py render.py youtube.py status.py worker.py resources.py speech.py "$app"
install -d -m 755 "$app/assets"
install -m 644 assets/*.glb "$app/assets"
install -m 644 web/cover-*.webp web/*.mp3 web/pulse.js web/settings.js web/series.js web/overview.js web/app.js web/index.html web/style.css "$app/web"
install -m 755 native/launch "$app/launch"
for service in controller dashboard; do
    cat > "/etc/systemd/system/afterframe-solo-$service.service" <<UNIT
[Unit]
Description=Afterframe Solo $service
After=network-online.target ollama.service
Wants=network-online.target
RequiresMountsFor=/afterframe-solo/inbox /afterframe-solo/work /afterframe-solo/finished /afterframe-solo/state

[Service]
Type=simple
User=afterframe-solo
Group=afterframe-solo
WorkingDirectory=$app
EnvironmentFile=$conf/solo.env
ExecStart=$app/launch $service
NoNewPrivileges=true
UMask=0077
Restart=on-failure
RestartSec=15
TimeoutStopSec=90

[Install]
WantedBy=multi-user.target
UNIT
done
id afterframe-solo
if [[ ${1:-} == --no-start ]]; then echo 'Staged only. No services started.'; exit; fi
set -a
. "$conf/solo.env"
set +a
runuser -u afterframe-solo -- "$app/launch" check
systemctl daemon-reload
for service in controller dashboard; do
    systemctl enable "afterframe-solo-$service"
    systemctl restart "afterframe-solo-$service"
done
echo 'Username admin. Read the initial /etc/afterframe-solo/auth/password privately. See README.md for dashboard access.'
