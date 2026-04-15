# ARIA Server

ARIA Server는 Mac mini에서 24시간 돌아가는 중앙 두뇌입니다.
데스크톱 음성 클라이언트는 듣고 말하는 역할을 맡고,
이 서버는 일정 판단, 계획 재조정, 알람 생성, 백업, 상태 진단을 담당합니다.

## Role

- 일정, 할 일, 알람, 라이프로그 같은 핵심 데이터 관리
- 날씨, 집 위치, 출발 준비, 취침 브리핑 같은 생활형 판단
- proactive scheduler와 watchdog 기반 24시간 운영
- 데스크톱 음성 클라이언트와 모바일 앱이 붙는 중앙 API 제공
- 수동 백업, 자동 백업, 운영 진단 같은 maintenance 기능 제공
- 일반 대화 fallback까지 서버가 맡을 수 있도록 remote-first 구조 지원

## Current Direction

현재 방향은 `Mac mini server + desktop voice client + mobile companion app` 구조입니다.

- `apps/server`: 중앙 두뇌
- `apps/pc-assistant`: 공용 desktop voice client
- `apps/mobile`: 일정/알람/브리핑 확인용 companion app

즉 GPT 판단과 데이터/운영 책임은 서버로 더 몰아주고,
클라이언트에는 wake word, microphone, speaker, local device glue만 남기는 방향입니다.

## Key Endpoints

- `/`
- `/health`
- `/capabilities`
- `/topology`
- `/server/runtime`
- `/server/assistant/respond`
- `/server/agenda/today`
- `/server/planning/today`
- `/server/planning/replan`
- `/server/briefing/today`
- `/server/briefing/leave`
- `/server/briefing/sleep`
- `/server/proactive/signals`
- `/server/proactive/sync`
- `/server/maintenance/backups`
- `/server/maintenance/backup`
- `/server/maintenance/diagnostics`
- `/api/*` via shared API router

## Runtime Features

- background alarm worker
- proactive scheduler
- watchdog restart loop
- SQLite backup helper during the current phase
- Mac mini host TTS bridge support
- server diagnostics summary for 24/7 readiness checks

## Local Run

```bash
python -m uvicorn apps.server.main:app --reload
```

24시간 운영 루프만 따로 보고 싶다면:

```bash
python apps/server/run_24h.py
```

## Docker Run

```bash
docker compose up -d --build
```

중지:

```bash
docker compose down
```

로그 확인:

```bash
docker compose logs -f aria-server
```

루트 래퍼 스크립트도 같이 있습니다.

```bash
./run-docker-server.sh
./stop-docker-server.sh
```

Windows에서는 같은 이름의 `.bat` 파일을 쓰면 됩니다.

## Notes

- 지금은 SQLite 단계라 `/app/apps/pc-assistant/data/calendar.db` 기준으로 동작합니다.
- PostgreSQL 전환 예시는 `compose.postgres.example.yaml`에 정리돼 있습니다.
- Docker 안에서 알람 재생까지 직접 처리하지 않고, Mac mini host TTS bridge를 통해 스피커 출력까지 연결할 수 있습니다.
- 원격 클라이언트가 `USE_REMOTE_SERVER=true` 로 붙으면, 서버의 fast rule + general chat fallback을 우선 사용합니다.

## Related Docs

- `docs/ARCHITECTURE.md`
- `docs/SERVER_SPLIT.md`
- `docs/MAC_MINI_OPERATIONS.md`
- `docs/DESKTOP_VOICE_CLIENT_STRATEGY.md`
