# DB 설계 - AI Daily Manager

자체 DB 기반 캘린더·일정·알람. 나중에 Google Calendar 연동 추가.

---

## 테이블 구조

| 테이블 | 용도 |
|--------|------|
| `users` | 사용자 (다중 사용자 대비) |
| `events` | 일정 (회의, 약속, 수업 등) |
| `tasks` | 할일 (due만 있는 작업) |
| `alarms` | 알람 (일정 연동 또는 단독) |
| `sync_sources` | 외부 연동 (Google 등, 나중에) |

---

## 주요 필드

### events (일정)
- `start_at`, `end_at`: ISO 8601 형식
- `category`: work, personal, study, exercise, meeting
- `priority`: 1~5 (5가 가장 높음)
- `is_all_day`: 종일 일정 여부
- `recurrence_rule`: 반복 규칙 (추후 확장)

### alarms (알람)
- `event_id`: 일정과 연동 시
- `alarm_type`: schedule_reminder, wake_up, custom
- `trigger_at`: 알람 울릴 시각

---

## DB 선택

- **SQLite**: 현재 사용 (파일 기반, 서버 불필요, 라즈베리파이 적합)
- **PostgreSQL**: 서버 배포 시 전환 가능 (스키마 호환 목표)

---

## 초기화

```bash
sqlite3 data/calendar.db < db/schema.sql
```

또는 Python에서:
```python
import sqlite3
with open("db/schema.sql") as f:
    conn.executescript(f.read())
```
