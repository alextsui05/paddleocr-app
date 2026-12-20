import asyncio
import contextlib
import io
import logging
import os
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps, UnidentifiedImageError

from . import ocr

log = logging.getLogger(__name__)


def _env_int(name: str, default: int) -> int:
    value = os.environ.get(name)
    return int(value) if value else default


BASE = Path(__file__).parent
# Absolute path so it doesn't depend on the working directory; point it at a
# persistent or tmpfs volume in production.
UPLOADS = Path(os.environ.get("OCR_UPLOAD_DIR") or BASE.parent / "uploads").expanduser().resolve()
MAX_BYTES = _env_int("OCR_MAX_BYTES", 15 * 1024 * 1024)
MAX_SIDE = _env_int("OCR_MAX_SIDE", 4000)  # downscale huge images to bound inference time/memory
# Refuse images with more pixels than this before decoding them (decompression bombs).
MAX_PIXELS = _env_int("OCR_MAX_PIXELS", 50_000_000)
# Delete stored uploads older than this many seconds; 0 keeps them forever.
UPLOAD_TTL = _env_int("OCR_UPLOAD_TTL_SECONDS", 24 * 60 * 60)
WARM_UP = os.environ.get("OCR_WARM_UP", "1") not in ("0", "false", "False")

# Pillow raises DecompressionBombError past 2x this value and only warns between
# 1x and 2x, so run_ocr also checks the size explicitly.
Image.MAX_IMAGE_PIXELS = MAX_PIXELS


def sweep_uploads(directory: Path, ttl: int, now: float | None = None) -> int:
    """Delete stored images older than ttl seconds. Returns how many were removed."""
    cutoff = (now if now is not None else time.time()) - ttl
    removed = 0
    for path in directory.glob("*.png"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
                removed += 1
        except FileNotFoundError:
            pass  # removed by another worker in the meantime
    return removed


async def _cleanup_loop() -> None:
    interval = max(60, min(600, UPLOAD_TTL // 2))
    while True:
        try:
            removed = await asyncio.to_thread(sweep_uploads, UPLOADS, UPLOAD_TTL)
            if removed:
                log.info("Removed %d expired upload(s)", removed)
        except Exception:
            log.exception("Upload cleanup failed")
        await asyncio.sleep(interval)


@asynccontextmanager
async def lifespan(app: FastAPI):
    UPLOADS.mkdir(parents=True, exist_ok=True)
    ocr.load()
    if WARM_UP:
        ocr.warm_up()
    cleanup = asyncio.create_task(_cleanup_loop()) if UPLOAD_TTL > 0 else None
    yield
    if cleanup:
        cleanup.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await cleanup


app = FastAPI(lifespan=lifespan)


@app.get("/healthz")
def healthz():
    if not ocr.is_loaded():
        return JSONResponse({"status": "loading", "model_loaded": False}, status_code=503)
    return {"status": "ok", "model_loaded": True}


# Sync endpoint: FastAPI runs it in a threadpool, so inference doesn't block the event loop.
@app.post("/api/ocr")
def run_ocr(file: UploadFile = File(...)):
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, f"Image too large (max {MAX_BYTES // (1024 * 1024)} MB)")
    image_id = uuid.uuid4().hex
    path = UPLOADS / f"{image_id}.png"
    try:
        img = Image.open(io.BytesIO(data))  # lazy: reads the header only
        if img.width * img.height > MAX_PIXELS:
            raise HTTPException(413, "Image has too many pixels")
        img = ImageOps.exif_transpose(img).convert("RGB")
    except Image.DecompressionBombError:
        raise HTTPException(413, "Image has too many pixels")
    except (UnidentifiedImageError, OSError):
        raise HTTPException(400, "Not a valid image")
    if max(img.size) > MAX_SIDE:
        img.thumbnail((MAX_SIDE, MAX_SIDE))
    img.save(path)  # store the normalized image so overlay coordinates match what is served
    return {
        "image_id": image_id,
        "width": img.width,
        "height": img.height,
        "lines": ocr.run(img),
    }


@app.get("/api/images/{image_id}")
def get_image(image_id: str):
    if not image_id.isalnum():
        raise HTTPException(404)
    path = UPLOADS / f"{image_id}.png"
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path)


@app.get("/")
def index():
    return FileResponse(BASE / "static" / "index.html")


app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
