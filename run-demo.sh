#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"
export FRESHDOCS_DEMO=1
export DATABASE_URL="${DATABASE_URL:-sqlite:///freshdocs-demo.db}"
export EMBEDDED_WORKER=1
exec python -m uvicorn freshdocs.main:app --host 127.0.0.1 --port "${PORT:-8000}"
