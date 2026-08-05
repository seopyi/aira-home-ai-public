#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

server_url="${ARIA_SERVER_URL:-http://127.0.0.1:${ARIA_SERVER_HOST_PORT:-8000}}"
tts_url="${ARIA_TTS_BRIDGE_LOCAL_URL:-http://127.0.0.1:${ARIA_TTS_BRIDGE_PORT:-8012}}"

curl_json() {
  local method="$1"
  local url="$2"
  local body="${3:-}"
  if [[ -n "$body" ]]; then
    curl -fsS -X "$method" "$url" -H "Content-Type: application/json" -d "$body"
  else
    curl -fsS -X "$method" "$url"
  fi
}

echo "[smoke] docker compose services"
docker compose -f compose.yaml -f compose.postgres.example.yaml ps

echo "[smoke] server health"
curl_json GET "$server_url/health"
echo

echo "[smoke] server runtime"
curl_json GET "$server_url/server/runtime"
echo

echo "[smoke] assistant NLP route"
curl_json POST "$server_url/server/assistant/respond" '{"user_text":"오늘 일정 뭐 있어","user_id":"default"}'
echo

echo "[smoke] TTS bridge health"
curl_json GET "$tts_url/health"
echo

if [[ "${ARIA_SMOKE_SPEAK:-false}" == "true" ]]; then
  echo "[smoke] TTS bridge speak"
  curl -fsS -X POST "$tts_url/speak" \
    -H "Content-Type: application/json" \
    -H "X-Aria-Bridge-Token: ${ARIA_TTS_BRIDGE_TOKEN:-}" \
    -d '{"text":"아리아 운영 점검입니다. 음성 브리지가 정상입니다."}'
  echo
fi

if [[ "${ARIA_SMOKE_CREATE_TEST_ALARM:-false}" == "true" ]]; then
  echo "[smoke] creating a 10 minute test alarm"
  curl_json POST "$server_url/server/assistant/respond" '{"user_text":"10분 뒤 운영 점검 알람 알려줘","user_id":"default"}'
  echo
fi

echo "[smoke] ok"
