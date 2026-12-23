#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

HOST="${HOST:-0.0.0.0}"
PORT="${PORT:-8900}"
USE_HTTP="${USE_HTTP:-0}"
CERT_FILE="${SSL_CERTFILE:-data/certs/cert.pem}"
KEY_FILE="${SSL_KEYFILE:-data/certs/key.pem}"
CERT_IP="${CERT_IP:-127.0.0.1}"

# 1. Verify Python virtualenv
if [[ ! -x ".venv/bin/uvicorn" ]]; then
  echo "[ERROR] Missing .venv/bin/uvicorn. Please create .venv and install dependencies from pyproject.toml first." >&2
  exit 1
fi

# 2. Build React frontend automatically if static/dist/index.html is missing
if [[ ! -f "static/dist/index.html" && -f "frontend/package.json" ]]; then
  echo "[start.sh] static/dist not found, building React frontend..."
  (cd frontend && npm run build)
fi

# 3. Auto-generate self-signed HTTPS certificate for LAN microphone / system audio access
if [[ "$USE_HTTP" != "1" ]]; then
  if [[ ! -f "$CERT_FILE" || ! -f "$KEY_FILE" ]]; then
    echo "[start.sh] Generating self-signed TLS certificate for $CERT_IP / localhost..."
    mkdir -p "$(dirname "$CERT_FILE")"
    openssl req -x509 -newkey rsa:2048 -nodes \
      -keyout "$KEY_FILE" \
      -out "$CERT_FILE" \
      -days 365 \
      -subj "/CN=${CERT_IP}" \
      -addext "subjectAltName=IP:${CERT_IP},IP:127.0.0.1,DNS:localhost" >/dev/null 2>&1
  fi
fi

# 4. Default CN HuggingFace mirror if not already set
export HF_ENDPOINT="${HF_ENDPOINT:-https://hf-mirror.com}"

# 5. Launch FastAPI / Uvicorn
if [[ "$USE_HTTP" != "1" && -f "$CERT_FILE" && -f "$KEY_FILE" ]]; then
  echo "[start.sh] Starting Audia (HTTPS) on https://${HOST}:${PORT}"
  exec .venv/bin/uvicorn app.main:app \
    --host "$HOST" \
    --port "$PORT" \
    --ssl-certfile "$CERT_FILE" \
    --ssl-keyfile "$KEY_FILE"
else
  echo "[start.sh] Starting Audia (HTTP) on http://${HOST}:${PORT}"
  exec .venv/bin/uvicorn app.main:app \
    --host "$HOST" \
    --port "$PORT"
fi
