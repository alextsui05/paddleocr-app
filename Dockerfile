# syntax=docker/dockerfile:1
# GPU image for paddleocr-app. Used as-is with `docker build`, and by modal_app.py on Modal.
#
# paddlepaddle-gpu isn't on PyPI and Paddle's own index is slow from outside China, so the
# wheel is downloaded from a URL you host (for example a public R2 bucket) and checked against
# its SHA-256. The URL's last path segment must be the wheel's original file name.
#
#   docker build \
#     --build-arg PADDLE_WHEEL_URL=https://<your-host>/paddlepaddle_gpu-3.3.1-cp312-cp312-linux_x86_64.whl \
#     --build-arg PADDLE_WHEEL_SHA256=<sha256sum of the wheel> \
#     -t paddleocr-app .
#   docker run --gpus all -e OCR_API_KEYS=<key> -p 8000:8000 paddleocr-app

ARG UV_VERSION=0.8
# CUDA 11.8 + cuDNN 8 runtime, to match the cu118 build of paddlepaddle-gpu 3.3.1.
# For the cu126 wheel, pass --build-arg CUDA_IMAGE=nvidia/cuda:12.6.3-cudnn-runtime-ubuntu22.04
ARG CUDA_IMAGE=nvidia/cuda:11.8.0-cudnn8-runtime-ubuntu22.04

FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

FROM ${CUDA_IMAGE}

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    UV_PYTHON_INSTALL_DIR=/opt/python \
    UV_LINK_MODE=copy \
    VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:$PATH

# curl for the wheel download; libgl1/libglib2.0-0/libgomp1 for OpenCV and Paddle.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl libgl1 libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=uv /uv /usr/local/bin/uv

# Python 3.12 venv with pip (--seed), on PATH as `python`, which Modal expects.
RUN uv venv --seed --python 3.12 /opt/venv

# The slow, large layer first, so app changes don't download the wheel again.
ARG PADDLE_WHEEL_URL
ARG PADDLE_WHEEL_SHA256
RUN set -eu; \
    if [ -z "${PADDLE_WHEEL_URL:-}" ] || [ -z "${PADDLE_WHEEL_SHA256:-}" ]; then \
      echo "Set --build-arg PADDLE_WHEEL_URL and PADDLE_WHEEL_SHA256 (see the top of this file)" >&2; exit 1; \
    fi; \
    wheel="/tmp/$(basename "${PADDLE_WHEEL_URL%%\?*}")"; \
    curl -fL --retry 5 --retry-delay 5 -o "$wheel" "$PADDLE_WHEEL_URL"; \
    echo "${PADDLE_WHEEL_SHA256}  $wheel" | sha256sum -c -; \
    uv pip install --no-cache "$wheel"; \
    rm -f "$wheel"

# Keep in step with pyproject.toml (minus paddlepaddle-gpu, installed above).
RUN uv pip install --no-cache "paddleocr==3.8.0" fastapi "uvicorn[standard]" python-multipart pillow

# Paddle may pull CUDA libraries in as nvidia-* pip packages; make them findable.
RUN find /opt/venv -type d -path "*/site-packages/nvidia/*/lib" > /etc/ld.so.conf.d/nvidia-pip.conf \
    && ldconfig

WORKDIR /srv
COPY app ./app
COPY scripts/preload_models.py ./scripts/preload_models.py
ENV PYTHONPATH=/srv

# Optionally bake the models into the image (~/.paddlex) so containers don't download them on
# start. The GPU build of paddle can't even be imported without the NVIDIA driver (libcuda.so.1),
# so this only works when the build itself has a GPU; it's off by default. modal_app.py does this
# step on a GPU builder instead. Without it, the models download on the first start.
ARG PRELOAD_MODELS=0
RUN if [ "$PRELOAD_MODELS" = "1" ]; then python scripts/preload_models.py; fi

ENV OCR_UPLOAD_DIR=/data/uploads
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
