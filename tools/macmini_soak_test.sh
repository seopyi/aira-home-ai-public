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

duration_sec="${ARIA_SOAK_DURATION_SEC:-3600}"
interval_sec="${ARIA_SOAK_INTERVAL_SEC:-60}"
server_url="${ARIA_SERVER_URL:-http://127.0.0.1:${ARIA_SERVER_HOST_PORT:-8000}}"
tts_url="${ARIA_TTS_BRIDGE_LOCAL_URL:-http://127.0.0.1:${ARIA_TTS_BRIDGE_PORT:-8012}}"
log_dir="${ARIA_SOAK_LOG_DIR:-./logs}"
log_path="$log_dir/macmini-soak-$(date +%Y%m%d-%H%M%S).log"

mkdir -p "$log_dir"

deadline=$((SECONDS + duration_sec))
round=0

log() {
  printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$log_path"
}

check_url() {
  local name="$1"
  local url="$2"
  local code
  code="$(curl -sS -o /dev/null -w '%{http_code}' "$url")"
  if [[ "$code" != "200" ]]; then
    log "$name failed http_status=$code url=$url"
    return 1
  fi
  log "$name ok"
}

post_json() {
  local name="$1"
  local url="$2"
  local body="$3"
  local code
  code="$(curl -sS -o /dev/null -w '%{http_code}' -X POST "$url" -H "Content-Type: application/json" -d "$body")"
  if [[ "$code" != "200" ]]; then
    log "$name failed http_status=$code"
    return 1
  fi
  log "$name ok"
}

log "soak started duration=${duration_sec}s interval=${interval_sec}s server=$server_url"

while (( SECONDS < deadline )); do
  round=$((round + 1))
  log "round $round"
  check_url "health" "$server_url/health"
  check_url "runtime" "$server_url/server/runtime"

  if (( round % 5 == 0 )); then
    post_json "assistant_nlp" "$server_url/server/assistant/respond" '{"user_text":"오늘 일정 뭐 있어","user_id":"default"}'
  fi

  if [[ "${ARIA_SOAK_CHECK_TTS:-true}" == "true" ]]; then
    check_url "tts_health" "$tts_url/health"
  fi

  sleep "$interval_sec"
done

log "soak completed"
log "log saved at $log_path"
