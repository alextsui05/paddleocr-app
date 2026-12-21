"""Deploy paddleocr-app on Modal. See "Deploy on Modal" in the README.

    PADDLE_WHEEL_URL=... PADDLE_WHEEL_SHA256=... modal deploy modal_app.py
"""
import os
from pathlib import Path

import modal

HERE = Path(__file__).parent
GPU = "T4"  # cheapest Modal GPU; "L4" or "A10" for faster inference

image = modal.Image.from_dockerfile(
    HERE / "Dockerfile",
    context_dir=HERE,
    build_args={
        "PADDLE_WHEEL_URL": os.environ.get("PADDLE_WHEEL_URL", ""),
        "PADDLE_WHEEL_SHA256": os.environ.get("PADDLE_WHEEL_SHA256", ""),
    },
).entrypoint([])  # the CUDA base image's entrypoint only prints a banner

# Stored images for the review UI. A Volume keeps them across container restarts.
uploads = modal.Volume.from_name("paddleocr-uploads", create_if_missing=True)

app = modal.App("paddleocr-app")


@app.function(
    image=image,
    gpu=GPU,
    secrets=[modal.Secret.from_name("paddleocr-app")],  # must hold OCR_API_KEYS
    volumes={"/data/uploads": uploads},
    # One container: the in-memory rate limit stays exact, uploads live in one place,
    # and cost has a ceiling. Extra requests queue instead of starting more GPUs.
    max_containers=1,
    scaledown_window=300,  # keep the GPU warm for 5 idle minutes; billed while it waits
    timeout=600,
)
# Several requests per container, so health checks, images and the UI aren't stuck behind
# an OCR call. The app's lock still runs one OCR at a time.
@modal.concurrent(max_inputs=8)
@modal.asgi_app()
def web():
    from app.main import app as fastapi_app  # /srv/app in the image (PYTHONPATH=/srv)

    return fastapi_app
