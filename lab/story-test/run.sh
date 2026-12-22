#!/usr/bin/env bash
# Fourth style test for illustrated story videos. Usage: sudo ./run.sh, and sudo ./run.sh stop to end it early.
# Everything it makes goes in /srv/afterframe-story-test. It never changes Afterframe's files, settings or queue.
set -uo pipefail
cd "$(dirname "$0")"
OUT=${STORY_OUT:-/srv/afterframe-story-test}
PORT=${STORY_PORT:-8790}
IMAGE=afterframe-story-test
PAGE=afterframe-story-test-page
CHECKER=afterframe-story-test-checker
NET=afterframe-story-test
CONTROLLER=${CONTROLLER:-afterframe-solo-controller-1}
NOW=$OUT/round4

if [ "${1:-}" = stop ]; then
    # The test starts Afterframe again itself as soon as its current container is gone.
    pkill -f 'run.sh --g[o]' || { echo "No test is running."; exit 0; }
    docker ps --filter ancestor="$IMAGE" --format '{{.Names}}' | grep -vx "$PAGE" | xargs -r docker stop -t 2 >/dev/null
    for _ in $(seq 90); do pgrep -f 'run.sh --g[o]' >/dev/null || break; sleep 1; done
    docker start "$CONTROLLER" >/dev/null && echo "Stopped. Afterframe is running."
    exit
fi

if [ "${1:-}" != --go ]; then
    docker info >/dev/null 2>&1 || { echo "Run this with sudo: sudo ./run.sh"; exit 1; }
    nvidia-smi >/dev/null || { echo "No NVIDIA card found on this machine."; exit 1; }
    mkdir -p "$NOW/web/first" "$NOW/web/second" "$NOW/web/third" "$OUT/round2/web" "$OUT/round3/web"
    exec 9>"$OUT/lock"
    flock -n 9 || { echo "The test is already running. Follow it with: tail -f $OUT/run.log"; exit 1; }
    flock -u 9
    # Keep going if the terminal closes.
    setsid nohup "$PWD/run.sh" --go >"$OUT/run.log" 2>&1 </dev/null &
    echo "Started. Results: http://$(hostname -I | awk '{print $1}'):$PORT"
    echo "It keeps running if you close this window. Ctrl+C only stops watching. To end it: sudo $PWD/run.sh stop"
    exec tail -n +1 -f "$OUT/run.log"
fi

exec 9>"$OUT/lock"
flock -n 9 || exit 1
PAUSED=0
STATE=failed
DOCKER=(docker run --rm --ipc=host --network "$NET" -v "$OUT:/data" -e STORY_DATA=/data/round4 -e OLLAMA_URL="http://$CHECKER:11434")
kit() { "${DOCKER[@]}" --gpus all "$IMAGE" "$@"; }
note() { "${DOCKER[@]}" "$IMAGE" python -c 'import sys; from report import say; say(sys.argv[1])' "$1"; }
page() { "${DOCKER[@]}" "$IMAGE" python report.py "$1"; }
# The checker and the image model cannot share the card, so only one of them runs at a time.
checker_on() {
    docker run -d --rm --name "$CHECKER" --network "$NET" --gpus all -v "$OUT/ollama:/root/.ollama" ollama/ollama:0.40.25 >/dev/null || return 1
    for _ in $(seq 60); do docker exec "$CHECKER" ollama list >/dev/null 2>&1 && return 0; sleep 1; done
    return 1
}
checker_off() { docker stop -t 10 "$CHECKER" >/dev/null 2>&1; }
check() { checker_on && kit python check.py; local r=$?; checker_off; return $r; }
draw() { kit /opt/images/bin/python images.py "$@"; }
finish() {
    checker_off
    if [ $PAUSED = 1 ]; then docker start "$CONTROLLER" >/dev/null && echo "Afterframe is running again."; fi
    page "$STATE" || true
    echo "Test $STATE."
}
trap finish EXIT
trap 'exit 1' INT TERM

# PyTorch for CUDA 13 needs driver 580 or newer. Older drivers get the CUDA 12.6 build.
DRIVER=$(nvidia-smi --query-gpu=driver_version --format=csv,noheader | head -1 | cut -d. -f1)
CUDA=cu130; [ "$DRIVER" -lt 580 ] && CUDA=cu126
echo "Driver $DRIVER, building with $CUDA. This downloads several GB the first time."
docker build -t "$IMAGE" --build-arg TORCH_INDEX="https://download.pytorch.org/whl/$CUDA" . || exit 1

docker network inspect "$NET" >/dev/null 2>&1 || docker network create "$NET" >/dev/null || exit 1
[ -f "$OUT/voices.json" ] || { echo "The voices from the first test are missing in $OUT."; exit 1; }
[ -f "$NOW/voices.json" ] || cp -r "$OUT/voices.json" "$OUT/voices" "$NOW/"
page running
docker rm -f "$PAGE" >/dev/null 2>&1
docker run -d --name "$PAGE" -p "$PORT:8000" -v "$NOW/web:/web:ro" -v "$OUT/web:/web/first:ro" -v "$OUT/round2/web:/web/second:ro" -v "$OUT/round3/web:/web/third:ro" "$IMAGE" python serve.py /web 8000 >/dev/null || exit 1

HAVE=
for family in qwen ming; do
    draw download $family && HAVE="$HAVE $family" || note "The $family model could not be downloaded"
done
[ -n "$HAVE" ] || exit 1
checker_on && kit python check.py pull || exit 1
checker_off

# The card is too small to share, so Shorts wait from here until the test ends.
if [ "$(docker inspect -f '{{.State.Running}}' "$CONTROLLER" 2>/dev/null)" = true ]; then
    note "Pausing Afterframe while the test uses the graphics card"
    PAUSED=1
    docker stop -t 120 "$CONTROLLER" >/dev/null
    sleep 45   # Ollama unloads its model after 30 idle seconds.
fi

# Ming draws from words alone, which is what the character line-up needs. Qwen is the stand-in.
CAST=0
for design in ming qwen-fast; do
    [[ $HAVE == *${design%%-*}* ]] || continue
    draw sheets $design && check && [ -f "$NOW/images/cast/tulip.png" ] && [ -f "$NOW/images/cast/crash.png" ] && [ -f "$NOW/images/cast/root.png" ] && { CAST=1; break; }
done
[ $CAST = 1 ] || exit 1
kit python film.py

# Each model runs on its own, so one that fails does not stop the others. The slowest one is last.
OK=1
for design in qwen-fast ming qwen-full; do
    [[ $HAVE == *${design%%-*}* ]] || { OK=0; continue; }
    draw scenes $design || OK=0
    check || OK=0
    kit python film.py || OK=0
    page running
done
[ $OK = 1 ] && STATE=done
