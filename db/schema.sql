-- ============================================================
-- AI Daily Manager - 자체 DB 스키마 (캘린더·일정·알람)
-- SQLite 호환 (라즈베리파이/Windows/Linux 공통)
-- ============================================================

-- 사용자 (다중 사용자 대비, MVP에선 1인도 가능)
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    name TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 일정 (events)
CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT,
    start_at TEXT NOT NULL,      -- ISO 8601: 2025-02-10T14:00:00
    end_at TEXT NOT NULL,
    location TEXT,
    category TEXT,               -- work, personal, study, exercise, meeting, etc.
    priority INTEGER DEFAULT 1,   -- 1~5 (5가 가장 높음)
    is_all_day INTEGER DEFAULT 0, -- 0/1
    recurrence_rule TEXT,        -- "daily", "weekly", "RRULE" 등 (나중에)
    is_completed INTEGER DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE INDEX IF NOT EXISTS idx_events_user_start ON events(user_id, start_at);
CREATE INDEX IF NOT EXISTS idx_events_user_completed ON events(user_id, is_completed);

-- 할일 (tasks) - 일정과 별도, due만 있음
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT,
    due_at TEXT,                 -- 마감일시 (nullable)
    priority INTEGER DEFAULT 1,
    is_completed INTEGER DEFAULT 0,
    completed_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE INDEX IF NOT EXISTS idx_tasks_user_due ON tasks(user_id, due_at);

-- 알람 (alarms)
CREATE TABLE IF NOT EXISTS alarms (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    event_id TEXT,               -- 연동 일정 (nullable = 단독 알람)
    task_id TEXT,                -- 연동 할일 (nullable)
    trigger_at TEXT NOT NULL,    -- 알람 울릴 시각
    alarm_type TEXT,             -- schedule_reminder, wake_up, custom
    title TEXT,                  -- "30분 뒤 출발"
    is_triggered INTEGER DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users(id),
    FOREIGN KEY (event_id) REFERENCES events(id),
    FOREIGN KEY (task_id) REFERENCES tasks(id)
);

CREATE INDEX IF NOT EXISTS idx_alarms_trigger ON alarms(trigger_at, is_triggered);

-- 수면 기록 (카메라 행동 감지로 자동 저장)
CREATE TABLE IF NOT EXISTS sleep_logs (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    sleep_at TEXT NOT NULL,          -- 취침 시각 (ISO 8601)
    wake_at TEXT,                    -- 기상 시각 (NULL = 아직 수면 중)
    duration_minutes INTEGER,        -- 수면 시간(분), wake_at 기록 시 자동 계산
    sleep_type TEXT DEFAULT 'night', -- 'night' | 'nap' (22시~06시 = night, 그 외 = nap)
    note TEXT,                       -- 메모 (예: "소파에서 잠든 것 감지")
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE INDEX IF NOT EXISTS idx_sleep_logs_user_sleep ON sleep_logs(user_id, sleep_at);

-- 나중에 Google Calendar 연동 시 사용
CREATE TABLE IF NOT EXISTS sync_sources (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    source_type TEXT,             -- google_calendar, outlook, etc.
    external_id TEXT,
    last_sync_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users(id)
);
