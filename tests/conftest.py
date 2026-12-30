"""Test setup: replace PaddleOCR with a fake so tests run without paddle or a GPU."""
import os
import sys
import tempfile
import types

import numpy as np
import pytest

# app.main reads these at import time, so set them before it is imported.
os.environ["OCR_UPLOAD_DIR"] = tempfile.mkdtemp(prefix="ocr-test-uploads-")
os.environ["OCR_WARM_UP"] = "0"
os.environ["OCR_API_KEYS"] = "test-key, second-key"
# High enough that the other tests never hit it; test_security.py swaps in a small limiter.
os.environ["OCR_RATE_LIMIT_PER_MINUTE"] = "1000"

API_KEY = "test-key"


def _box(x: int, y: int, w: int, h: int) -> np.ndarray:
    return np.array([[x, y], [x + w, y], [x + w, y + h], [x, y + h]], dtype=np.float32)


class FakePaddleOCR:
    """Returns a fixed result in the shape paddleocr 3.x predict() yields."""

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.calls = 0
        self.predict_kwargs: list[dict] = []

    def predict(self, arr, **kwargs):
        self.calls += 1
        self.predict_kwargs.append(kwargs)
        return [
            {
                "rec_texts": ["你好", "  ", "hello world"],
                "rec_scores": [0.91234, 0.5, 0.9],
                "rec_polys": [_box(0, 0, 20, 10), _box(0, 20, 5, 5), _box(0, 40, 60, 10)],
                # Word boxes for line 0 reassemble into its text; line 2's don't.
                "text_word": [["你", "好"], [" "], ["hello", "wrld"]],
                "text_word_region": [
                    [_box(0, 0, 10, 10), _box(10, 0, 10, 10)],
                    [_box(0, 20, 5, 5)],
                    [_box(0, 40, 30, 10), _box(30, 40, 30, 10)],
                ],
            }
        ]


sys.modules["paddleocr"] = types.SimpleNamespace(PaddleOCR=FakePaddleOCR)


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    # Runs lifespan: creates the upload dir and loads the fake model.
    with TestClient(app, headers={"Authorization": f"Bearer {API_KEY}"}) as c:
        yield c


@pytest.fixture
def anon(client):
    """A client that sends no credentials (depends on `client` so the app is started)."""
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)
