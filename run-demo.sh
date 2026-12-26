#!/bin/sh
# Try the app without Docker or a GOG account: ./run-demo.sh, then open http://localhost:8095
cd "$(dirname "$0")"
export DEMO=1 CONFIG_DIR="${CONFIG_DIR:-$PWD/data/config}" DOWNLOAD_DIR="${DOWNLOAD_DIR:-$PWD/data/downloads}"
mkdir -p "$CONFIG_DIR" "$DOWNLOAD_DIR"
exec "${PYTHON:-python3}" -m uvicorn app.main:app --host 127.0.0.1 --port "${PORT:-8095}" --no-access-log --timeout-graceful-shutdown 2
