#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
export ROOT=${ROOT:-$PWD/solo-data}
export APP_UID=${APP_UID:-$(id -u)}
export APP_GID=${APP_GID:-$(id -g)}
if [[ $APP_UID == 0 ]]; then APP_UID=568; APP_GID=568; fi
if [[ $ROOT != /* ]]; then echo "ROOT must be absolute" >&2; exit 1; fi
if [[ ! -d $ROOT ]]; then mkdir -p "$ROOT"; fi
for dir in inbox finished work state auth secrets models; do
    if [[ ! -d $ROOT/$dir ]]; then
        mkdir "$ROOT/$dir"
        if [[ $EUID == 0 ]]; then chown "$APP_UID:$APP_GID" "$ROOT/$dir"; fi
    fi
done
if [[ ! -s $ROOT/auth/password ]]; then
    openssl rand -hex 24 > "$ROOT/auth/password"
    if [[ $EUID == 0 ]]; then chown "$APP_UID:$APP_GID" "$ROOT/auth/password"; fi
fi
export ENABLE_CUDA=0
export CPU_ONLY=${CPU_ONLY:-$(sed -n 's/^CPU_ONLY=//p' native/solo.env)}
if [[ $CPU_ONLY != 1 ]] && nvidia-smi -L >/dev/null 2>&1; then
    if docker info --format '{{json .Runtimes}}' | grep -q '"nvidia"'; then
        ENABLE_CUDA=1
    else
        echo 'NVIDIA runtime missing. Continuing without CUDA.' >&2
    fi
fi
# Generate a local override from hardware actually exposed on this host.
{
    echo 'services:'
    echo '  controller:'
    echo '    restart: unless-stopped'
    if [[ $CPU_ONLY != 1 ]] && compgen -G "/dev/dri/renderD*" >/dev/null; then
        echo '    devices:'
        for node in /dev/dri/renderD*; do printf '      - "%s:%s"\n' "$node" "$node"; done
        echo '    group_add:'
        stat -c %g /dev/dri/renderD* | sort -u | sed 's/.*/      - "&"/'
    fi
    if [[ $ENABLE_CUDA == 1 ]]; then
        echo '    deploy: &gpu'
        echo '      resources:'
        echo '        reservations:'
        echo '          devices:'
        echo '            - driver: nvidia'
        echo '              count: all'
        echo '              capabilities: [gpu]'
        echo '  ollama:'
        echo '    deploy: *gpu'
    fi
} > devices.yaml
compose=(docker compose -f compose.yaml -f devices.yaml)
if [[ -n ${TV_SHARE:-} || -n ${MOVIE_SHARE:-} ]]; then
    for mount in "${TV_SHARE:-}" "${MOVIE_SHARE:-}"; do
        [[ $mount == /* && -d $mount ]] || { echo "Both share paths must already be mounted directories." >&2; exit 1; }
    done
    compose+=(-f shares.yaml)
fi
"${compose[@]}" config -q
if [[ ${CHECK_ONLY:-0} == 1 ]]; then exit; fi
"${compose[@]}" build controller
"${compose[@]}" up -d
"${compose[@]}" exec -T controller python preflight.py
echo "Dashboard username admin. For first login only, read $ROOT/auth/password privately."
