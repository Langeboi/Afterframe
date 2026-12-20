FROM python:3.12-slim-trixie
ARG ENABLE_CUDA=0
RUN sed -i 's/^Components: main$/Components: main non-free/' /etc/apt/sources.list.d/debian.sources && apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core libegl1 libegl-mesa0 libgl1 libgl1-mesa-dri intel-media-va-driver-non-free mesa-va-drivers ca-certificates libgomp1 && rm -rf /var/lib/apt/lists/*
# Register NVIDIA's EGL library with glvnd. The NVIDIA runtime mounts
# libEGL_nvidia.so.0 for the graphics capability but not always this vendor
# file, and without it EGL only offers Mesa's CPU renderer (llvmpipe). Hosts
# without the NVIDIA library skip the entry and keep using Mesa.
RUN mkdir -p /usr/share/glvnd/egl_vendor.d && printf '%s\n' '{"file_format_version":"1.0.0","ICD":{"library_path":"libEGL_nvidia.so.0"}}' > /usr/share/glvnd/egl_vendor.d/10_nvidia.json
# Keep the ML dependencies cached when only code or UI files change.
WORKDIR /app
COPY requirements.txt youtube-requirements.txt ./
RUN --mount=type=secret,id=pip_ca \
    set -eu; \
    if [ -f /run/secrets/pip_ca ]; then export PIP_CERT=/run/secrets/pip_ca; fi; \
    pip install --no-cache-dir -r requirements.txt; \
    if [ "$ENABLE_CUDA" = 1 ]; then \
        pip install --no-cache-dir nvidia-cublas-cu12==12.6.4.1 nvidia-cudnn-cu12==9.5.1.17; \
    fi
COPY --chmod=644 *.py pulse_meshes.npz yunet.onnx yunet-LICENSE ./
COPY --chmod=755 web/ web/
COPY --chmod=755 assets/ assets/
ENV PYTHONPATH=/app HOME=/tmp PYTHONUNBUFFERED=1 HF_HOME=/models LD_LIBRARY_PATH=/usr/local/lib/python3.12/site-packages/nvidia/cublas/lib:/usr/local/lib/python3.12/site-packages/nvidia/cudnn/lib
CMD ["python", "/app/controller.py"]
