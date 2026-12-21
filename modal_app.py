"""Deploy paddleocr-app on Modal. See "Deploy on Modal" in the README.

    scripts/deploy_modal.sh          # or: PADDLE_WHEEL_URL=... PADDLE_WHEEL_SHA256=... modal deploy modal_app.py
"""
import os
from pathlib import Path

import modal

HERE = Path(__file__).parent
GPU = "T4"  # cheapest Modal GPU; "L4" or "A10" for faster inference



def preload_models():
    """Download the OCR models into the image and run one inference on the GPU.

    Runs as a build step with a GPU attached: paddlepaddle-gpu can't be imported without the
    NVIDIA driver, which Modal provides only to containers with a GPU. It also catches a CUDA
    mismatch at build time instead of on the first request.
    """
    from app import ocr  # /srv/app in the image (PYTHONPATH=/srv)

    ocr.load()
    ocr.warm_up()
    print("OCR models downloaded and checked on the GPU")


image = (
    modal.Image.from_dockerfile(
        HERE / "Dockerfile",
        context_dir=HERE,
        build_args={
            "PADDLE_WHEEL_URL": os.environ.get("PADDLE_WHEEL_URL", ""),
            "PADDLE_WHEEL_SHA256": os.environ.get("PADDLE_WHEEL_SHA256", ""),
        },
    )
    .entrypoint([])  # the CUDA base image's entrypoint only prints a banner
    .run_function(preload_models, gpu=GPU)
)

app = modal.App("paddleocr-app")


@app.function(
    image=image,
    gpu=GPU,
    secrets=[modal.Secret.from_name("paddleocr-app")],  # must hold OCR_API_KEYS
    # Uploads go to /data/uploads on the container's own disk, which Modal discards when the
    # container stops, so stored images last only as long as the container.
    # One container: the in-memory rate limit stays exact, uploads live in one place,
    # and cost has a ceiling. Extra requests queue instead of starting more GPUs.
    max_containers=1,
    scaledown_window=60,  # stop the GPU after 1 idle minute; billed while it waits
    timeout=600,
)
# Several requests per container, so health checks, images and the UI aren't stuck behind
# an OCR call. The app's lock still runs one OCR at a time.
@modal.concurrent(max_inputs=8)
@modal.asgi_app()
def web():
    from app.main import app as fastapi_app  # /srv/app in the image (PYTHONPATH=/srv)

    return fastapi_app
