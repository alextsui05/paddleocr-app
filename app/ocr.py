"""PaddleOCR wrapper: load once, return plain JSON-friendly dicts."""
import numpy as np
from paddleocr import PaddleOCR
from PIL import Image

_ocr: PaddleOCR | None = None


def load() -> None:
    global _ocr
    _ocr = PaddleOCR(
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        enable_mkldnn=False,  # oneDNN + PIR is broken in paddle 3.4 CPU builds
    )


def run(img: Image.Image) -> list[dict]:
    assert _ocr is not None, "model not loaded"
    # PaddleOCR expects BGR ndarray
    arr = np.asarray(img.convert("RGB"))[:, :, ::-1]
    lines = []
    for res in _ocr.predict(arr):
        for text, score, poly in zip(res["rec_texts"], res["rec_scores"], res["rec_polys"]):
            if not text.strip():
                continue
            lines.append({
                "id": len(lines),
                "text": text,
                "score": round(float(score), 4),
                "polygon": np.asarray(poly).astype(int).tolist(),
            })
    return lines
