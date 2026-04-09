# ARIA Server

이 앱은 Mac mini에서 24시간 돌아갈 ARIA 중앙 서버입니다.

## Role

- 일정, 할 일, 알람, 수면, 라이프로그를 한곳에서 관리하는 중앙 두뇌
- PC 음성 클라이언트와 모바일 앱이 함께 붙는 공통 API
- 저사양 기기에서도 동일한 서비스 경험을 만들기 위한 서버 중심 구조
- proactive 플래닝, 출발/취침 브리핑, 자동 리마인더를 서버가 책임지는 구조

## Current Phase

현재는 `apps/pc-assistant`에 있던 판단 로직을 서버 중심으로 옮기는 2차 단계입니다.
이미 서버가 맡기 시작한 영역은 아래와 같습니다.

- 오늘 일정 스냅샷과 브리핑
- 날씨/집 위치 기반 일정 컨텍스트
- 일정 충돌 감지와 재조정 제안
- overdue 할 일 재배치 제안
- 다음 일정 출발 준비 브리핑
- 내일 첫 일정 기준 취침 브리핑
- proactive 알람 생성
- 서버 우선 fast response 판단 엔진
- 하루 계획 생성과 스케줄 반영
- watchdog 기반 24시간 런타임 복구

## Local Run

개발용:

```bash
python -m uvicorn apps.server.main:app --reload
```

24시간 운영용:

```bash
python apps/server/run_24h.py
```

## Docker Run

현재 기본 Docker 구성은 SQLite 유지형입니다.
Mac mini에서 바로 올릴 때는 루트에서 아래처럼 실행하면 됩니다.

```bash
docker compose up -d --build
```

내릴 때:

```bash
docker compose down
```

로그 확인:

```bash
docker compose logs -f aria-server
```

편의 스크립트도 같이 들어 있습니다.

```bash
./run-docker-server.sh
./stop-docker-server.sh
```

Windows에서는 `.bat` 스크립트를 쓰면 됩니다.

## Important Notes

- 현재 `compose.yaml`은 SQLite volume을 사용합니다.
- SQLite 파일은 컨테이너 내부 `/app/apps/pc-assistant/data/calendar.db` 에 놓이고, volume으로 영속화됩니다.
- PostgreSQL로 바꿀 때는 `compose.postgres.example.yaml`을 참고하면 됩니다.
- Docker 기본 설정에서는 `ARIA_SERVER_RUN_ALARM_WORKER=false` 입니다.
  이유: 지금 alarm worker는 오디오 출력/TTS와 엮여 있어서, Mac mini에서 컨테이너 내부 오디오까지 바로 안정적으로 처리하도록 만들진 않았기 때문입니다.
- 그래서 현재 Docker 서버는 API, planning, proactive scheduler 중심으로 돌고, 오디오 재생형 알람은 다음 단계에서 별도 정리하는 게 안전합니다.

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
- `/api/*` via existing shared API router

## Runtime Notes

`run_24h.py`와 Docker 런타임은 기본으로 아래 백그라운드 루틴을 켭니다.

- proactive scheduler
- watchdog restart loop

즉 Mac mini에 올리면 서버가 스스로 일정 신호와 planning 상태를 계속 챙기는 방향으로 설계돼 있습니다.
