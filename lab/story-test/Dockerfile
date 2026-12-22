FROM python:3.12-slim-trixie
ARG TORCH_INDEX=https://download.pytorch.org/whl/cu130
ARG COMFY_VERSION=v0.49.3
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg git sox libgomp1 ca-certificates && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir torch==2.9.1 torchvision==0.24.1 torchaudio==2.9.1 --index-url $TORCH_INDEX
# The image and voice tools need different library versions, so each gets its own environment on top of the same PyTorch.
RUN git clone -q --depth 1 --branch $COMFY_VERSION https://github.com/Comfy-Org/ComfyUI /opt/ComfyUI \
 && python -m venv --system-site-packages /opt/images \
 && /opt/images/bin/pip install --no-cache-dir -r /opt/ComfyUI/requirements.txt huggingface_hub
RUN python -m venv --system-site-packages /opt/voices \
 && /opt/voices/bin/pip install --no-cache-dir qwen-tts==0.1.1 kokoro-onnx==0.4.9 faster-whisper==1.2.1 soundfile
RUN pip install --no-cache-dir Pillow
COPY *.py PatrickHand.ttf /kit/
WORKDIR /kit
ENV PYTHONUNBUFFERED=1 HF_HOME=/data/models STORY_DATA=/data
