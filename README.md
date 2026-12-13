# PaddleOCR + FastAPI

Local OCR for CJK images with a small review UI.

## Setup
```bash
uv venv --python 3.12
# paddlepaddle must come from Paddle's own index (CPU build):
uv pip install paddlepaddle==3.4.0 -i https://www.paddlepaddle.org.cn/packages/stable/cpu/ \
  --extra-index-url https://pypi.org/simple --index-strategy unsafe-best-match
uv pip install paddleocr fastapi "uvicorn[standard]" python-multipart
```

## Run
```bash
.venv/bin/python scripts/make_sample.py     # optional: sample image (uses Windows fonts under WSL)
.venv/bin/python scripts/smoke_test.py      # first run downloads models to ~/.paddlex
.venv/bin/uvicorn app.main:app --port 8000  # then open http://localhost:8000
```

## Notes
- `enable_mkldnn=False` is required: oneDNN + PIR fails on paddle 3.4 CPU (`ConvertPirAttribute2RuntimeAttribute`).
- Default models in paddleocr 3.8 are PP-OCRv6. Korean/other languages need `lang=` and are not wired up yet.
