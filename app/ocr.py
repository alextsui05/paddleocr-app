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
        return_word_box=True,  # per-character (CJK) / per-word (Latin) boxes for overlay alignment
    )


def run(img: Image.Image) -> list[dict]:
    assert _ocr is not None, "model not loaded"
    # PaddleOCR expects BGR ndarray
    arr = np.asarray(img.convert("RGB"))[:, :, ::-1]
    lines = []
    for res in _ocr.predict(arr):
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
