import time

_IMPORTS_STARTED = time.perf_counter()  # imports below include Paddle, the slow part

import asyncio  # noqa: E402
import contextlib  # noqa: E402
import io  # noqa: E402
import logging  # noqa: E402
import math  # noqa: E402
import os  # noqa: E402
import uuid  # noqa: E402
from contextlib import asynccontextmanager  # noqa: E402
from pathlib import Path  # noqa: E402

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from PIL import Image, ImageOps, UnidentifiedImageError  # noqa: E402

from . import ocr  # noqa: E402
from .logs import (  # noqa: E402
    add_request_fields,
    ms_since,
    process_age_ms,
    request_fields,
    request_id_from,
    request_started,
    setup_logging,
)
from .security import RateLimiter, client_id, match_key, parse_keys, presented_key  # noqa: E402

IMPORTS_MS = ms_since(_IMPORTS_STARTED)

setup_logging()
log = logging.getLogger(__name__)
access_log = logging.getLogger("app.access")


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
# Comma-separated API keys. Every route except /healthz and /static needs one, sent as
# `Authorization: Bearer <key>` or as the password of HTTP Basic auth (the browser UI).
API_KEYS = parse_keys(os.environ.get("OCR_API_KEYS"))
# Local development only: serve without auth when no keys are set.
AUTH_DISABLED = os.environ.get("OCR_AUTH_DISABLED", "0") in ("1", "true", "True")
# OCR requests allowed per client per minute (bursts up to the same number); 0 turns it off.
limiter = RateLimiter(_env_int("OCR_RATE_LIMIT_PER_MINUTE", 30))

PUBLIC_PATHS = ("/healthz",)
PUBLIC_PREFIXES = ("/static/",)
RATE_LIMITED = {("POST", "/api/ocr")}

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
                log.info("upload_cleanup", extra={"fields": {"removed": removed}})
        except Exception:
            log.exception("upload_cleanup_failed")
        await asyncio.sleep(interval)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not API_KEYS and not AUTH_DISABLED:
        raise RuntimeError(
            "OCR_API_KEYS is not set. Set it to one or more comma-separated keys, "
            "or set OCR_AUTH_DISABLED=1 for local development."
        )
    if not API_KEYS:
        log.warning("auth_disabled", extra={"fields": {"detail": "OCR_AUTH_DISABLED=1; every route is public"}})
    UPLOADS.mkdir(parents=True, exist_ok=True)
    # Process start until now: Modal's runtime starting up plus importing the app (imports_ms).
    process_ms = process_age_ms()
    started = time.perf_counter()
    ocr.load()
    loaded = time.perf_counter()
    warm_up_ms = None
    if WARM_UP:
        ocr.warm_up()
        warm_up_ms = round((time.perf_counter() - loaded) * 1000)
    log.info(
        "startup",
        extra={
            "fields": {
                "process_ms": process_ms,
                "imports_ms": IMPORTS_MS,
                "load_ms": round((loaded - started) * 1000),
                "warm_up_ms": warm_up_ms,
            }
        },
    )
    cleanup = asyncio.create_task(_cleanup_loop()) if UPLOAD_TTL > 0 else None
    yield
    if cleanup:
        cleanup.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await cleanup


app = FastAPI(lifespan=lifespan)


@app.middleware("http")
async def auth_and_rate_limit(request: Request, call_next):
    path = request.url.path
    if path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES):
        return await call_next(request)

    key = None
    if API_KEYS:
        key = match_key(presented_key(request), API_KEYS)
        add_request_fields(client=client_id(key, request) if key else None)
        if key is None:
            return JSONResponse(
                {"detail": "Missing or invalid API key"},
                status_code=401,
                # Makes browsers show a sign-in prompt for the review UI.
                headers={"WWW-Authenticate": 'Basic realm="paddleocr-app", charset="UTF-8"'},
            )
    elif not AUTH_DISABLED:
        return JSONResponse({"detail": "Server has no API keys configured"}, status_code=503)
    else:
        add_request_fields(client=client_id(None, request))

    if (request.method, path) in RATE_LIMITED:
        retry_after = limiter.hit(client_id(key, request))
        if retry_after:
            add_request_fields(retry_after_s=math.ceil(retry_after))
            return JSONResponse(
                {"detail": "Too many requests, try again shortly"},
                status_code=429,
                headers={"Retry-After": str(math.ceil(retry_after))},
            )
    return await call_next(request)


# Registered after auth_and_rate_limit, so it wraps it and logs refused requests too.
@app.middleware("http")
async def log_requests(request: Request, call_next):
    request_id = request_id_from(request.headers.get("x-request-id"))
    path = request.url.path
    fields = {"request_id": request_id, "method": request.method, "path": path}
    token = request_fields.set(fields)
    started = time.perf_counter()
    started_token = request_started.set(started)

    def finish(status: int) -> None:
        fields["status"] = status
        fields["duration_ms"] = round((time.perf_counter() - started) * 1000)

    try:
        response = await call_next(request)
    except Exception:
        finish(500)
        access_log.error("request", exc_info=True, extra={"fields": fields})
        raise
    finally:
        request_fields.reset(token)
        request_started.reset(started_token)

    finish(response.status_code)
    response.headers["X-Request-ID"] = request_id
    if response.status_code >= 500:
        level = logging.ERROR
    elif response.status_code == 429:
        level = logging.WARNING
    elif path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES):
        level = logging.DEBUG  # health checks and static files are noise at INFO
    else:
        level = logging.INFO
    access_log.log(level, "request", extra={"fields": fields})
    return response


@app.get("/healthz")
def healthz():
    if not ocr.is_loaded():
        return JSONResponse({"status": "loading", "model_loaded": False}, status_code=503)
    return {"status": "ok", "model_loaded": True}


# Sync endpoint: FastAPI runs it in a threadpool, so inference doesn't block the event loop.
@app.post("/api/ocr")
def run_ocr(
    file: UploadFile = File(...),
    # Optional form field: true/false, 1/0, on/off. Leave it out for OCR_TEXTLINE_ORIENTATION.
    textline_orientation: bool | None = Form(None),
):
    # The upload is received and parsed before this function runs.
    add_request_fields(receive_ms=ms_since(request_started.get()))
    stage = time.perf_counter()
    data = file.file.read(MAX_BYTES + 1)
    add_request_fields(read_ms=ms_since(stage))
    if len(data) > MAX_BYTES:
        raise HTTPException(413, f"Image too large (max {MAX_BYTES // (1024 * 1024)} MB)")
    image_id = uuid.uuid4().hex
    path = UPLOADS / f"{image_id}.png"
    stage = time.perf_counter()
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
    add_request_fields(decode_ms=ms_since(stage))
    stage = time.perf_counter()
    img.save(path)  # store the normalized image so overlay coordinates match what is served
    add_request_fields(save_ms=ms_since(stage))
    timings: dict = {}
    if textline_orientation is None:
        textline_orientation = ocr.TEXTLINE_ORIENTATION
    lines = ocr.run(img, timings, textline_orientation=textline_orientation)
    add_request_fields(
        textline_orientation=textline_orientation,
        image_bytes=len(data), width=img.width, height=img.height, lines=len(lines), **timings
    )
    return {
        "image_id": image_id,
        "width": img.width,
        "height": img.height,
        "lines": lines,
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
