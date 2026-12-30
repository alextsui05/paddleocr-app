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

## Upside-down text lines
`POST /api/ocr` takes an optional form field `textline_orientation` (`true`/`false`, `1`/`0`,
`on`/`off`). When on, PaddleOCR's text line orientation classifier (`PP-LCNet_x1_0_textline_ori`)
checks each detected line and flips it if it is upside down before reading it. It only decides
between 0 and 180 degrees. Leave the field out to use `OCR_TEXTLINE_ORIENTATION` (off by default).
The review UI sends it from the "Fix upside-down lines" checkbox.

```bash
curl -H "Authorization: Bearer $KEY" -F file=@page.png -F textline_orientation=true http://localhost:8000/api/ocr
```

The classifier model is always loaded, so any request can turn it on; it adds a small model to
the download and to startup. Vertical text (columns read top to bottom) doesn't need this option:
PaddleOCR already turns any detected line that is at least 1.5 times taller than wide a quarter
turn before recognition, and the default PP-OCRv6 recognition model reads it from there.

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
| `OCR_TEXTLINE_ORIENTATION` | `0` | `1` flips upside-down text lines by default; a request's `textline_orientation` field overrides it |
| `OCR_DEVICE` | Paddle's default | Inference device, e.g. `cpu` or `gpu:0` |
| `OCR_LOG_LEVEL` | `INFO` | `DEBUG` also logs health checks and static files |

`GET /healthz` returns 200 once the model is loaded. Inference is serialized with a lock
because Paddle predictors aren't thread-safe; for more throughput run more worker
processes (each loads its own model, so check VRAM per worker).

## Logging
Logs go to stdout as one JSON object per line, so Modal's log view and `docker logs` show them
as-is. Each request gets one line with its `request_id` (also returned in the `X-Request-ID`
header; a caller's own `X-Request-ID` is reused if it's up to 64 safe characters), method, path,
status, `duration_ms` and `client` (a hash of the API key, never the key). OCR requests add
`image_bytes`, the normalized `width` and `height`, the number of `lines`, `lock_wait_ms` (time
spent waiting for another OCR to finish) and `ocr_ms`, plus where the rest of the time went:
`receive_ms` (from the request's headers until the upload is received and parsed, which includes
the client's upload speed), `read_ms`, `decode_ms` and `save_ms`. Startup logs `process_ms` (since
the Python process started, Linux only), `imports_ms` (importing the app and PaddleOCR), `load_ms`
and `warm_up_ms`.
Image contents and recognized text are never logged.

```json
{"ts":"2026-12-21T04:10:05.112Z","level":"INFO","event":"request","request_id":"9f2c41d0a1b2c3d4","method":"POST","path":"/api/ocr","client":"key:3fa1c2d4e5f60718","image_bytes":184233,"width":1600,"height":1200,"lines":23,"lock_wait_ms":0,"ocr_ms":688,"status":200,"duration_ms":742}
```
429s log at WARNING and 500s at ERROR with the traceback; health checks and static files only
at DEBUG. Uvicorn's own access log is turned down so requests aren't logged twice.

## Docker
The `Dockerfile` builds a CUDA 11.8 image with Python 3.12 and the app. The OCR models download on
the first start unless you build with `--build-arg PRELOAD_MODELS=1`, which needs a GPU during the
build, since the GPU build of paddle won't import without the NVIDIA driver. On Modal,
`modal_app.py` preloads them on a GPU builder.
`paddlepaddle-gpu` is downloaded from a URL you host, because Paddle's own index is slow from
outside China; the build checks it against its SHA-256. See the top of the `Dockerfile` for the
`docker build` and `docker run` commands. Uploads go to `/data/uploads` in the container.

## Deploy on Modal
1. **Host the wheel**, for example in an R2 bucket with public access (an r2.dev URL or a custom
   domain). Wrangler uploads only up to 315 MB, so use rclone or another S3 client, which switch
   to multipart for a file this size. Keep the wheel's original file name in the URL.
   ```bash
   rclone copyto downloads/paddlepaddle_gpu-3.3.1-cp312-cp312-linux_x86_64.whl \
     r2:<bucket>/wheels/paddlepaddle_gpu-3.3.1-cp312-cp312-linux_x86_64.whl
   sha256sum downloads/paddlepaddle_gpu-3.3.1-cp312-cp312-linux_x86_64.whl
   ```
   A stable public URL lets Modal reuse the cached layer; a presigned URL changes on every
   deploy, which would download the wheel again each time.
2. **Deploy** with the script, which sets the wheel URL and hash, creates the `paddleocr-app`
   Modal Secret with a new random `OCR_API_KEYS` value the first time (and prints the key), then
   runs `modal deploy`:
   ```bash
   pip install modal && modal setup   # once
   scripts/deploy_modal.sh            # or: scripts/deploy_modal.sh serve
   ```
   Modal prints the app's URL. `serve` runs a temporary copy that reloads on changes. To use
   another wheel, set `PADDLE_WHEEL_URL` and `PADDLE_WHEEL_SHA256` before running the script.

`modal_app.py` runs one T4 container at a time (`max_containers=1`) and stops it after 1 idle
minute. Uploads live on the container's own disk, so stored images go away when it stops. Modal's
web requests time out after 150 seconds (it then redirects to a result URL), and the first request
after an idle period waits for the container to start and load the model.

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
