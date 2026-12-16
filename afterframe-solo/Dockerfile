FROM python:3.12-slim-trixie
ARG ENABLE_CUDA=0
RUN sed -i 's/^Components: main$/Components: main non-free/' /etc/apt/sources.list.d/debian.sources && apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core intel-media-va-driver-non-free mesa-va-drivers ca-certificates libgomp1 && rm -rf /var/lib/apt/lists/*
# BuildKit mounts keep the source tree and optional proxy CA out of image layers.
RUN --mount=type=bind,target=/src --mount=type=secret,id=pip_ca \
    set -eu; \
    if [ -f /run/secrets/pip_ca ]; then export PIP_CERT=/run/secrets/pip_ca; fi; \
    pip install --no-cache-dir -r /src/requirements.txt; \
    if [ "$ENABLE_CUDA" = 1 ]; then \
        pip install --no-cache-dir nvidia-cublas-cu12==12.6.4.1 nvidia-cudnn-cu12==9.5.1.17; \
    fi; \
    install -d -m 755 /app/web; \
    install -m 644 /src/*.py /app/; \
    install -m 644 /src/web/*.js /src/web/*.css /src/web/*.html /app/web/; \
    cd /app; \
    python -c "import dashboard, faster_whisper, googleapiclient.discovery, uvicorn"
ENV PYTHONPATH=/app HOME=/tmp PYTHONUNBUFFERED=1 HF_HOME=/models LD_LIBRARY_PATH=/usr/local/lib/python3.12/site-packages/nvidia/cublas/lib:/usr/local/lib/python3.12/site-packages/nvidia/cudnn/lib
CMD ["python", "/app/controller.py"]
