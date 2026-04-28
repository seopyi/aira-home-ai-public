#!/usr/bin/env bash
set -euo pipefail

HOST="${ARIA_SERVER_HOST:-0.0.0.0}"
PORT="${ARIA_SERVER_PORT:-8000}"

python -m uvicorn apps.server.main:app --host "$HOST" --port "$PORT" --reload
