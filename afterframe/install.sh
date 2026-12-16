#!/bin/bash
# Run only in the Debian guest, never in the TrueNAS host shell.
set -euo pipefail
umask 022
cd "$(dirname "$0")"
role=${1:-}
[[ $role == controller || $role == worker || $role == speech || $role == ranker ]] && [[ $# == 1 || ( $# == 2 && $2 == --no-start ) ]] || {
    echo 'Usage: bash install.sh controller|speech|ranker|worker [--no-start]' >&2; exit 2; }
[[ $EUID == 0 ]] || { echo 'Run as root inside the Debian guest.' >&2; exit 1; }
source /etc/os-release
if [[ $ID != debian || $VERSION_ID != 13 || -e /usr/bin/midclt || -e /usr/sbin/middlewared ]]; then
    echo 'Use a dedicated Debian 13 guest. Never install on the TrueNAS host.' >&2; exit 1
fi
if [[ ${2:-} != --no-start && ! -d /run/systemd/system ]]; then
    echo 'This guest must boot systemd. Use --no-start only to stage an offline installation.' >&2; exit 1
fi
app=/opt/afterframe
conf=/etc/afterframe
if [[ -f $conf/role && $(cat "$conf/role") != "$role" ]]; then
    echo "Install the worker and NAS roles in separate guests." >&2; exit 1
fi
export DEBIAN_FRONTEND=noninteractive
packages=(ca-certificates python3-venv systemd passwd util-linux)
if [[ $role == controller ]]; then packages+=(ffmpeg fonts-dejavu-core); fi
apt-get update
apt-get install -y --no-install-recommends "${packages[@]}"
if [[ $role == controller ]] && compgen -G '/dev/dri/renderD*' >/dev/null; then
    if apt-cache show intel-media-va-driver-non-free >/dev/null 2>&1; then
        apt-get install -y --no-install-recommends intel-media-va-driver-non-free
    else
        apt-get install -y --no-install-recommends intel-media-va-driver
        echo 'Only the free Intel driver is available. If VAAPI fails, see DEBIAN.md.' >&2
    fi
fi
if ! id afterframe >/dev/null 2>&1; then
    useradd --system --uid "${APP_UID:-568}" --user-group --home-dir /var/lib/afterframe --shell /usr/sbin/nologin afterframe
fi
[[ $(id -u afterframe) != 0 && $(id -gn afterframe) == afterframe ]] || exit 1
install -d -m 755 "$app"
install -d -m 750 -g afterframe "$conf"
install -d -o afterframe -g afterframe -m 750 /var/lib/afterframe
printf '%s\n' "$role" > "$conf/role"
envfile=$conf/$role.env
if [[ ! -f $envfile ]]; then
    install -m 600 "native/$role.env" "$envfile"
    if [[ ( $role == worker || $role == speech ) && -n ${SPEECH_GPU:-} ]]; then
        [[ $SPEECH_GPU =~ ^GPU-[a-fA-F0-9-]+$ ]] || exit 2
        sed -i "s/^CUDA_VISIBLE_DEVICES=.*/CUDA_VISIBLE_DEVICES=$SPEECH_GPU/" "$envfile"
    fi
fi
python3 -m venv "$app/venv"
pip_install=("$app/venv/bin/python" -m pip install --no-cache-dir)
files=(common.py telemetry.py preflight.py)
units=("$role")
if [[ $role == controller ]]; then
    units+=(dashboard)
    "${pip_install[@]}" -r youtube-requirements.txt opencv-python-headless==4.12.0.88 'starlette>=0.49.1,<2' 'uvicorn>=0.35,<1'
    files+=(focus.py close.py yunet.onnx yunet-LICENSE media.py subtitles.py controller.py dashboard.py render.py youtube.py status.py)
    install -d -m 755 "$app/web"
    install -m 644 web/app.js web/index.html web/style.css "$app/web"
    if [[ ! -f $conf/password ]]; then
        (umask 077; python3 -c 'import secrets; print(secrets.token_urlsafe(24))' > "$conf/password")
        chgrp afterframe "$conf/password"
        chmod 640 "$conf/password"
    fi
    for folder in /media/tv /afterframe/{finished,data,exchange}; do
        if [[ ! -d $folder ]]; then
            install -d -o afterframe -g afterframe -m 750 "$folder"
            echo "Created local $folder. Verify the dataset mount before adding episodes."
        fi
    done
    for node in /dev/dri/renderD*; do
        [[ -c $node ]] || continue
        grp=$(stat -c %G "$node")
        if [[ $grp == render || $grp == video ]]; then usermod -aG "$grp" afterframe; fi
    done
else
    files+=(worker.py)
    if [[ $role != ranker ]]; then
        "${pip_install[@]}" 'setuptools<81' faster-whisper==1.2.1 av==16.0.1 ctranslate2==4.6.1 nvidia-cublas-cu12==12.6.4.1 nvidia-cudnn-cu12==9.5.1.17
    fi
fi
install -m 644 "${files[@]}" "$app"
install -m 755 native/launch "$app/launch"
for unit in "${units[@]}"; do
    opts=""
    if [[ $role != controller ]]; then opts="RequiresMountsFor=/afterframe/exchange"; fi
    cat > "/etc/systemd/system/afterframe-$unit.service" <<UNIT
[Unit]
Description=Afterframe $unit
After=network-online.target
Wants=network-online.target
$opts

[Service]
Type=simple
User=afterframe
Group=afterframe
WorkingDirectory=$app
EnvironmentFile=$envfile
ExecStart=$app/launch $unit
NoNewPrivileges=true
UMask=0077
Restart=on-failure
RestartSec=15
TimeoutStopSec=90

[Install]
WantedBy=multi-user.target
UNIT
done
id afterframe
if [[ ${2:-} == --no-start ]]; then echo "Staged only. No services started."; exit; fi
systemctl daemon-reload
for unit in "${units[@]}"; do
    systemctl enable "afterframe-$unit"
    systemctl restart "afterframe-$unit"
done
if [[ $role == controller ]]; then
    echo 'Dashboard login: admin. Read /etc/afterframe/password privately. See DEBIAN.md for local access.'
fi
echo 'Check journalctl -u "afterframe-*" -n 60 for startup and hardware results.'
