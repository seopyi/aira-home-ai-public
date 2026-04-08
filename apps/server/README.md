# ARIA Server

이 앱은 앞으로 Mac mini에서 돌아갈 ARIA 중앙 서버입니다.

## Role

- AI 로직과 일정/알람/기억/통계의 단일 백엔드
- PC 클라이언트와 모바일 앱이 함께 붙는 공통 API
- 저사양 사용자 기기에서도 동일한 서비스 경험 제공
- 24시간 알람 워커와 오늘 일정 집계를 서버에서 유지

## Current Phase

현재는 기존 `apps/pc-assistant`의 API와 DB 로직을 재사용해서
서버 프로세스로 먼저 띄울 수 있게 만든 초기 뼈대입니다.

## Run

개발용:

```bash
python -m uvicorn apps.server.main:app --reload
```

24시간 운영용:

```bash
python apps/server/run_24h.py
```

## First Endpoints

- `/`
- `/health`
- `/capabilities`
- `/topology`
- `/server/runtime`
- `/server/agenda/today`
- `/api/*` via existing shared API router
