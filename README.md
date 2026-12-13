# PaddleOCR + FastAPI

Local OCR for CJK images with a small review UI.

## Setup
```bash
uv venv --python 3.12
# GPU build (CUDA 11.8 runtime; works with NVIDIA driver 546 / CUDA 12.3 under WSL2).
# paddlepaddle-gpu must come from Paddle's own index; cu118 tops out at 3.3.1.
# The download is ~1.4 GB and slow from outside China; a pre-downloaded wheel also works:
#   uv pip install ./downloads/paddlepaddle_gpu-3.3.1-cp312-cp312-linux_x86_64.whl
uv pip install paddlepaddle-gpu==3.3.1 -i https://www.paddlepaddle.org.cn/packages/stable/cu118/ \
  --extra-index-url https://pypi.org/simple --index-strategy unsafe-best-match
# CPU-only alternative: paddlepaddle==3.4.0 from .../packages/stable/cpu/
uv pip install paddleocr fastapi "uvicorn[standard]" python-multipart
```

## Run
```bash
.venv/bin/python scripts/make_sample.py     # optional: sample image (uses Windows fonts under WSL)
.venv/bin/python scripts/smoke_test.py      # first run downloads models to ~/.paddlex
.venv/bin/uvicorn app.main:app --port 8000  # then open http://localhost:8000
```

## Notes
- `enable_mkldnn=False` is required on the CPU build: oneDNN + PIR fails on paddle 3.4 (`ConvertPirAttribute2RuntimeAttribute`). It is harmless on GPU.
- On WSL2, Paddle logs a `libcuda.so ... not configured correctly` warning; `paddle.utils.run_check()` still passes and inference runs on the GPU. (Likely fixable with `LD_LIBRARY_PATH=/usr/lib/wsl/lib`, untested.)
- Default models in paddleocr 3.8 are PP-OCRv6. Korean/other languages need `lang=` and are not wired up yet.
