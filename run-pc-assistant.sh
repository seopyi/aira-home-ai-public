#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/apps/pc-assistant"
python voice_assistant.py
