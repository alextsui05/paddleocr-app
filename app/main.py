import io
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps, UnidentifiedImageError

from . import ocr

BASE = Path(__file__).parent
UPLOADS = BASE.parent / "uploads"
MAX_BYTES = 15 * 1024 * 1024
MAX_SIDE = 4000  # downscale huge images to bound inference time/memory


@asynccontextmanager
async def lifespan(app: FastAPI):
    UPLOADS.mkdir(exist_ok=True)
    ocr.load()
    yield


app = FastAPI(lifespan=lifespan)


# Sync endpoint: FastAPI runs it in a threadpool, so inference doesn't block the event loop.
@app.post("/api/ocr")
def run_ocr(file: UploadFile = File(...)):
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "Image too large (max 15 MB)")
    image_id = uuid.uuid4().hex
    path = UPLOADS / f"{image_id}.png"
    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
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
