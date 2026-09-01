#!/usr/bin/env sh
# Production FastAPI startup. Platforms inject PORT; default 8000 locally.
# No --reload. Monitoring, FIRMS ingest, and Ethereum broadcast stay env-gated.
set -e
cd "$(dirname "$0")"
exec uvicorn main:app --host 0.0.0.0 --port "${PORT:-8000}"
