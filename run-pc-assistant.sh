#!/usr/bin/env bash
set -euo pipefail
repo_dir=$(cd "$(dirname "$0")" && pwd)
cd "$repo_dir/apps/pc-assistant"
python_bin="$repo_dir/.venv/bin/python"
if [[ ! -x "$python_bin" ]]; then python_bin=python; fi
export PYTHONPATH="$repo_dir${PYTHONPATH:+:$PYTHONPATH}"
if [[ ${1:-} == --enroll-owner ]]; then
  shift
  exec "$python_bin" voice_registrar.py --samples 10 "$@"
fi
exec "$python_bin" voice_assistant_entry.py "$@"
