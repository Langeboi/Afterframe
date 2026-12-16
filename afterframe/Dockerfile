FROM python:3.12-slim-trixie AS controller
RUN sed -i 's/^Components: main$/Components: main non-free/' /etc/apt/sources.list.d/debian.sources && apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core intel-media-va-driver-non-free ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY youtube-requirements.txt .
RUN --mount=type=secret,id=cert,target=/run/secrets/ca.pem if [ -f /run/secrets/ca.pem ]; then export PIP_CERT=/run/secrets/ca.pem; fi; pip install --no-cache-dir -r youtube-requirements.txt opencv-python-headless==4.12.0.88
COPY --chmod=644 *.py yunet.onnx yunet-LICENSE .
ENV PYTHONUNBUFFERED=1 HOME=/tmp
CMD ["python", "controller.py"]

FROM python:3.12-slim-bookworm AS analyzer
WORKDIR /app
RUN --mount=type=secret,id=cert,target=/run/secrets/ca.pem if [ -f /run/secrets/ca.pem ]; then export PIP_CERT=/run/secrets/ca.pem; fi; pip install --no-cache-dir 'setuptools<81' faster-whisper==1.2.1 av==16.0.1 ctranslate2==4.6.1 nvidia-cublas-cu12==12.6.4.1 nvidia-cudnn-cu12==9.5.1.17
ENV LD_LIBRARY_PATH=/usr/local/lib/python3.12/site-packages/nvidia/cublas/lib:/usr/local/lib/python3.12/site-packages/nvidia/cudnn/lib PYTHONUNBUFFERED=1 HF_HOME=/models HOME=/tmp
COPY --chmod=644 common.py worker.py preflight.py telemetry.py ./
CMD ["python","worker.py"]

FROM python:3.12-slim-trixie AS dashboard
WORKDIR /app
RUN --mount=type=secret,id=cert,target=/run/secrets/ca.pem if [ -f /run/secrets/ca.pem ]; then export PIP_CERT=/run/secrets/ca.pem; fi; pip install --no-cache-dir 'starlette>=0.49.1,<2' 'uvicorn>=0.35,<1'
COPY --chmod=644 focus.py close.py common.py media.py subtitles.py telemetry.py controller.py dashboard.py render.py youtube.py ./
COPY --chmod=755 web/ web/
ENV PYTHONUNBUFFERED=1 HOME=/tmp
CMD ["uvicorn", "dashboard:app", "--host", "0.0.0.0", "--port", "8787", "--no-access-log"]

FROM python:3.12-slim-trixie AS ranker
WORKDIR /app
COPY --chmod=644 common.py telemetry.py worker.py preflight.py ./
ENV PYTHONUNBUFFERED=1 HOME=/tmp AF_ROLE=ranker
CMD ["python", "worker.py"]
