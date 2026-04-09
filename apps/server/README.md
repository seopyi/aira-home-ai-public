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

## Run

개발용:

```bash
python -m uvicorn apps.server.main:app --reload
```

24시간 운영용:

```bash
python apps/server/run_24h.py
```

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

`run_24h.py`는 기본으로 아래 백그라운드 루틴을 켭니다.

- alarm worker
- proactive scheduler
- watchdog restart loop

즉 Mac mini에 올리면 서버가 스스로 알람과 일정 신호를 계속 챙기는 방향으로 설계돼 있습니다.
