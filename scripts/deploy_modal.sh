#!/usr/bin/env bash
# Deploy paddleocr-app to Modal.
#
#   scripts/deploy_modal.sh          # modal deploy (persistent app)
#   scripts/deploy_modal.sh serve    # modal serve (temporary, reloads on changes)
#
# Override the wheel with PADDLE_WHEEL_URL and PADDLE_WHEEL_SHA256.
set -euo pipefail
cd "$(dirname "$0")/.."

export PADDLE_WHEEL_URL="${PADDLE_WHEEL_URL:-https://gaveta.atsui.click/paddlepaddle_gpu-3.3.1-cp312-cp312-linux_x86_64.whl}"
export PADDLE_WHEEL_SHA256="${PADDLE_WHEEL_SHA256:-b9b298ebebb8ab3417f1e816f0230a76e7978afd97aaf553f0826496c2202e01}"
SECRET=paddleocr-app

cmd="${1:-deploy}"
case "$cmd" in
  deploy | serve) ;;
  *) echo "Usage: $0 [deploy|serve]" >&2; exit 2 ;;
esac

if ! command -v modal >/dev/null; then
  echo "Install the Modal CLI first: pip install modal && modal setup" >&2
  exit 1
fi

# Create the API key secret on first deploy. The key is printed once; Modal keeps it after that.
if ! modal secret list --json 2>/dev/null | grep -q "\"$SECRET\""; then
  key="$(openssl rand -hex 24)"
  if modal secret create "$SECRET" OCR_API_KEYS="$key" >/dev/null; then
    echo "Created Modal secret '$SECRET'. Your API key (save it now):"
    echo "  $key"
  fi
fi

exec modal "$cmd" modal_app.py
