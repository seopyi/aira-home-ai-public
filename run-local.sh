#!/bin/sh
set -eu
ARIA_REPO_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$ARIA_REPO_DIR"
if [ ! -x .venv/bin/python ]; then
  echo "먼저 Python 3.12로 설치해 주세요: python3.12 -m venv .venv && .venv/bin/python -m pip install -r requirements-local.txt"
  exit 1
fi
exec .venv/bin/python tools/run_local.py "$@"
