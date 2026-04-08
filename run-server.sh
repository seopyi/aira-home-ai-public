#!/usr/bin/env bash
set -euo pipefail
python -m uvicorn apps.server.main:app --reload
