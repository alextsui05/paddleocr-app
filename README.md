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
OCR_API_KEYS=$(openssl rand -hex 24) .venv/bin/uvicorn app.main:app --port 8000  # then open http://localhost:8000
```
The browser asks you to sign in: any user name, with an API key as the password.
For quick local runs you can set `OCR_AUTH_DISABLED=1` instead of a key.

## Auth and rate limiting
Every route except `GET /healthz` and `/static/*` needs an API key from `OCR_API_KEYS`, sent either as
`Authorization: Bearer <key>` (for other services) or as the password of HTTP Basic auth (the review UI,
whose image links then work too). The server refuses to start without keys unless `OCR_AUTH_DISABLED=1`.
List two keys while rotating, then drop the old one.

```bash
curl -H "Authorization: Bearer $KEY" -F file=@samples/sample.png http://localhost:8000/api/ocr
```

`POST /api/ocr` is limited per API key with a token bucket (`OCR_RATE_LIMIT_PER_MINUTE`, bursts up to the
same number). Over the limit it returns 429 with `Retry-After`. The count is kept in memory per worker
process, so with N workers the real limit is N times higher; a limit at the reverse proxy is still worth
adding. Auth and the limit are checked before the upload is read, so refused requests cost little.

## Configuration
All optional, set as environment variables:

| Variable | Default | Meaning |
| --- | --- | --- |
| `OCR_UPLOAD_DIR` | `./uploads` (absolute path) | Where normalized images are stored for the review UI |
| `OCR_UPLOAD_TTL_SECONDS` | `86400` | Stored images older than this are deleted by a background task; `0` keeps them |
| `OCR_MAX_BYTES` | `15728640` (15 MB) | Largest upload accepted (also set a limit at the reverse proxy) |
| `OCR_MAX_PIXELS` | `50000000` | Images with more pixels are refused before decoding |
| `OCR_MAX_SIDE` | `4000` | Longer side is downscaled to this before OCR |
| `OCR_WARM_UP` | `1` | Run one dummy inference at startup; `0` to skip |
| `OCR_API_KEYS` | none (required) | Comma-separated API keys; see Auth and rate limiting |
| `OCR_AUTH_DISABLED` | `0` | `1` serves every route without a key; local development only |
| `OCR_RATE_LIMIT_PER_MINUTE` | `30` | OCR requests per key per minute; `0` turns the limit off |

`GET /healthz` returns 200 once the model is loaded. Inference is serialized with a lock
because Paddle predictors aren't thread-safe; for more throughput run more worker
processes (each loads its own model, so check VRAM per worker).

## Tests
```bash
uv pip install pytest httpx
.venv/bin/pytest
```
The tests replace PaddleOCR with a fake (`tests/conftest.py`), so they need neither paddle nor a GPU. CI runs them on every push and pull request.

## Notes
- `enable_mkldnn=False` is required on the CPU build: oneDNN + PIR fails on paddle 3.4 (`ConvertPirAttribute2RuntimeAttribute`). It is harmless on GPU.
- On WSL2, Paddle logs a `libcuda.so ... not configured correctly` warning; `paddle.utils.run_check()` still passes and inference runs on the GPU. (Likely fixable with `LD_LIBRARY_PATH=/usr/lib/wsl/lib`, untested.)
- Default models in paddleocr 3.8 are PP-OCRv6. Korean/other languages need `lang=` and are not wired up yet.
