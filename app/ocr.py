"""PaddleOCR wrapper: load once, return plain JSON-friendly dicts."""
import os
import threading
import time

import numpy as np
from paddleocr import PaddleOCR
from PIL import Image, ImageDraw

_ocr: PaddleOCR | None = None
# Paddle predictors are not guaranteed to be thread-safe, and FastAPI runs the
# sync endpoint in a threadpool. Serialize inference so only one image runs at a
# time. For more throughput, run more worker processes (each loads its own model;
# check VRAM per worker) instead of sharing one model across threads.
_lock = threading.Lock()

# Default for requests that don't say: run the text line orientation classifier or not.
# It flips individual text lines that are upside down (0 or 180 degrees only).
TEXTLINE_ORIENTATION = os.environ.get("OCR_TEXTLINE_ORIENTATION", "0") in ("1", "true", "True")


def load() -> None:
    global _ocr
    # OCR_DEVICE (e.g. "cpu", "gpu:0") overrides Paddle's default of the first GPU if any.
    # The Docker build uses "cpu" to download the models on a builder without a GPU.
    device = os.environ.get("OCR_DEVICE")
    _ocr = PaddleOCR(
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        # Load the text line orientation model even when it's off by default, so each request can
        # turn it on. Whether it runs is decided per call in run().
        use_textline_orientation=True,
        enable_mkldnn=False,  # oneDNN + PIR is broken in paddle 3.4 CPU builds
        return_word_box=True,  # per-character (CJK) / per-word (Latin) boxes for overlay alignment
        **({"device": device} if device else {}),
    )


def warm_up() -> None:
    """Run one small inference so the first real request doesn't pay for GPU setup."""
    img = Image.new("RGB", (320, 64), "white")
    ImageDraw.Draw(img).text((10, 20), "warm up 123", fill="black")
    run(img, textline_orientation=True)  # warms the orientation model as well


def is_loaded() -> bool:
    return _ocr is not None


def run(
    img: Image.Image, timings: dict | None = None, textline_orientation: bool | None = None
) -> list[dict]:
    """OCR one image. If `timings` is given, it gets lock_wait_ms and ocr_ms.

    `textline_orientation` turns the upside-down line classifier on or off for this call;
    None uses OCR_TEXTLINE_ORIENTATION.
    """
    assert _ocr is not None, "model not loaded"
    if textline_orientation is None:
        textline_orientation = TEXTLINE_ORIENTATION
    # PaddleOCR expects BGR ndarray
    arr = np.asarray(img.convert("RGB"))[:, :, ::-1]
    waited = time.perf_counter()
    with _lock:
        started = time.perf_counter()
        # Materialize inside the lock in case predict() yields results lazily.
        results = list(_ocr.predict(arr, use_textline_orientation=textline_orientation))
        finished = time.perf_counter()
    if timings is not None:
        timings["lock_wait_ms"] = round((started - waited) * 1000)
        timings["ocr_ms"] = round((finished - started) * 1000)
    lines = []
    for res in results:
        word_texts = res.get("text_word") or []
        word_regions = res.get("text_word_region") or []
        for i, (text, score, poly) in enumerate(zip(res["rec_texts"], res["rec_scores"], res["rec_polys"])):
            if not text.strip():
                continue
            line = {
                "id": len(lines),
                "text": text,
                "score": round(float(score), 4),
                "polygon": np.asarray(poly).astype(int).tolist(),
            }
            # Only trust word boxes if they reassemble into exactly the line text.
            if i < len(word_texts) and "".join(word_texts[i]) == text:
                line["words"] = [
                    {"text": w, "polygon": np.asarray(r).astype(int).tolist()}
                    for w, r in zip(word_texts[i], word_regions[i])
                ]
            lines.append(line)
    return lines
