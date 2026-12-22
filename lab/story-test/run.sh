#!/usr/bin/env bash
# Style and voice test for illustrated story videos. Usage: sudo ./run.sh
# Everything it makes goes in /srv/afterframe-story-test. It never changes Afterframe's files, settings or queue.
set -uo pipefail
cd "$(dirname "$0")"
OUT=${STORY_OUT:-/srv/afterframe-story-test}
PORT=${STORY_PORT:-8790}
IMAGE=afterframe-story-test
PAGE=afterframe-story-test-page
CONTROLLER=${CONTROLLER:-afterframe-solo-controller-1}

if [ "${1:-}" != --go ]; then
    docker info >/dev/null 2>&1 || { echo "Run this with sudo: sudo ./run.sh"; exit 1; }
    nvidia-smi >/dev/null || { echo "No NVIDIA card found on this machine."; exit 1; }
    mkdir -p "$OUT/web"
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
kit() { docker run --rm --gpus all --ipc=host -v "$OUT:/data" "$IMAGE" "$@"; }
note() { docker run --rm -v "$OUT:/data" "$IMAGE" python -c 'import sys; from report import say; say(sys.argv[1])' "$1"; }
finish() {
    if [ $PAUSED = 1 ]; then docker start "$CONTROLLER" >/dev/null && echo "Afterframe is running again."; fi
    docker run --rm -v "$OUT:/data" "$IMAGE" python report.py "$STATE" || true
    echo "Test $STATE."
}
trap finish EXIT
trap 'exit 1' INT TERM

# PyTorch for CUDA 13 needs driver 580 or newer. Older drivers get the CUDA 12.6 build.
DRIVER=$(nvidia-smi --query-gpu=driver_version --format=csv,noheader | head -1 | cut -d. -f1)
CUDA=cu130; [ "$DRIVER" -lt 580 ] && CUDA=cu126
echo "Driver $DRIVER, building with $CUDA. This downloads several GB the first time."
docker build -q -t "$IMAGE" --build-arg TORCH_INDEX="https://download.pytorch.org/whl/$CUDA" . || exit 1

docker run --rm -v "$OUT:/data" "$IMAGE" python report.py running
docker rm -f "$PAGE" >/dev/null 2>&1
docker run -d --name "$PAGE" -p "$PORT:8000" -v "$OUT/web:/web:ro" "$IMAGE" python -m http.server 8000 --directory /web >/dev/null || exit 1

note "Computer: $(nproc) CPU threads, $(free -g | awk '/Mem/{print $2}') GB memory, $(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader | head -1)"
kit /opt/images/bin/python images.py download || exit 1
kit /opt/voices/bin/python voices.py download || exit 1
kit /opt/images/bin/python images.py download-big || note "The bigger image model could not be downloaded, so it is skipped."

# The card is too small to share, so Shorts wait from here until the test ends.
if [ "$(docker inspect -f '{{.State.Running}}' "$CONTROLLER" 2>/dev/null)" = true ]; then
    note "Pausing Afterframe while the test uses the graphics card"
    PAUSED=1
    docker stop -t 120 "$CONTROLLER" >/dev/null
    sleep 45   # Ollama unloads its model after 30 idle seconds.
fi

OK=1
kit /opt/voices/bin/python voices.py read || OK=0
kit /opt/images/bin/python images.py draw || OK=0
kit python film.py || OK=0
kit /opt/images/bin/python images.py big || note "The bigger image model did not finish. See comfy.log."
kit python film.py || OK=0
[ $OK = 1 ] && STATE=done
