#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
HOST="${HOST:-0.0.0.0}"
PORT="${PORT:-8900}"
CERT_FILE="${SSL_CERTFILE:-data/certs/cert.pem}"
KEY_FILE="${SSL_KEYFILE:-data/certs/key.pem}"

if [[ "${USE_HTTP:-0}" != "1" && -f "$CERT_FILE" && -f "$KEY_FILE" ]]; then
  exec .venv/bin/uvicorn app.main:app --host "$HOST" --port "$PORT" \
    --ssl-certfile "$CERT_FILE" --ssl-keyfile "$KEY_FILE"
else
  exec .venv/bin/uvicorn app.main:app --host "$HOST" --port "$PORT"
fi
