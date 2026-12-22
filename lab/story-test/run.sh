#!/usr/bin/env bash
# Second style test for illustrated story videos. Usage: sudo ./run.sh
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
NOW=$OUT/round2

if [ "${1:-}" != --go ]; then
    docker info >/dev/null 2>&1 || { echo "Run this with sudo: sudo ./run.sh"; exit 1; }
    nvidia-smi >/dev/null || { echo "No NVIDIA card found on this machine."; exit 1; }
    mkdir -p "$NOW/web/first"
    exec 9>"$OUT/lock"
    flock -n 9 || { echo "The test is already running. Follow it with: tail -f $OUT/run.log"; exit 1; }
    flock -u 9
    # Keep going if the terminal closes.
    setsid nohup "$PWD/run.sh" --go >"$OUT/run.log" 2>&1 </dev/null &
    echo "Started. Results: http://$(hostname -I | awk '{print $1}'):$PORT"
    echo "It keeps running if you close this window. Ctrl+C only stops watching."
    exec tail -n +1 -f "$OUT/run.log"
fi

exec 9>"$OUT/lock"
flock -n 9 || exit 1
PAUSED=0
STATE=failed
DOCKER=(docker run --rm --ipc=host --network "$NET" -v "$OUT:/data" -e STORY_DATA=/data/round2 -e OLLAMA_URL="http://$CHECKER:11434")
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
check() { checker_on && kit python check.py "$1"; local r=$?; checker_off; return $r; }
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
docker run -d --name "$PAGE" -p "$PORT:8000" -v "$NOW/web:/web:ro" -v "$OUT/web:/web/first:ro" "$IMAGE" python serve.py /web 8000 >/dev/null || exit 1

kit /opt/images/bin/python images.py download || exit 1
kit /opt/voices/bin/python voices.py download || exit 1
checker_on && kit python check.py pull || exit 1
checker_off

# The card is too small to share, so Shorts wait from here until the test ends.
if [ "$(docker inspect -f '{{.State.Running}}' "$CONTROLLER" 2>/dev/null)" = true ]; then
    note "Pausing Afterframe while the test uses the graphics card"
    PAUSED=1
    docker stop -t 120 "$CONTROLLER" >/dev/null
    sleep 45   # Ollama unloads its model after 30 idle seconds.
fi

OK=1 VOICES=1
kit /opt/voices/bin/python voices.py lineup || VOICES=0
page running
for stage in sheets scenes; do
    # Two or three tries each, then more only for pictures that still have a mistake.
    for round in 1 2 3; do
        kit /opt/images/bin/python images.py $stage && check $stage || { OK=0; break; }
    done
    kit python film.py || OK=0
    page running
    [ $OK = 1 ] || break
done
[ $OK$VOICES = 11 ] && STATE=done
