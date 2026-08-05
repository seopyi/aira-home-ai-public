#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

python3 apps/server/mac_tts_bridge.py \
  --host "${ARIA_TTS_BRIDGE_HOST:-0.0.0.0}" \
  --port "${ARIA_TTS_BRIDGE_PORT:-8012}" \
  --voice "${ARIA_TTS_BRIDGE_VOICE:-Yuna}" \
  --rate "${ARIA_TTS_BRIDGE_RATE:-185}" \
  --timeout "${ARIA_TTS_BRIDGE_SAY_TIMEOUT_SEC:-20}"
