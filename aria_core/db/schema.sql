-- ============================================================
-- ARIA Home AI - canonical DB schema
-- SQLite + PostgreSQL 공통 호환
-- CURRENT_TIMESTAMP = 두 DB 모두 지원
-- ============================================================

-- 사용자 (다중 사용자 대비, MVP에선 1인도 가능)
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    name TEXT,
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP)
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
    priority INTEGER DEFAULT 1,  -- 1~5 (5가 가장 높음)
    is_all_day INTEGER DEFAULT 0,
    recurrence_rule TEXT,
    is_completed INTEGER DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    updated_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE INDEX IF NOT EXISTS idx_events_user_start ON events(user_id, start_at);
CREATE INDEX IF NOT EXISTS idx_events_user_completed ON events(user_id, is_completed);

-- 할일 (tasks)
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT,
    due_at TEXT,
    priority INTEGER DEFAULT 1,
    is_completed INTEGER DEFAULT 0,
    completed_at TEXT,
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    updated_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE INDEX IF NOT EXISTS idx_tasks_user_due ON tasks(user_id, due_at);

-- 사용자가 명시적으로 등록한 장기 목표
CREATE TABLE IF NOT EXISTS tracked_goals (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT,
    source TEXT DEFAULT 'conversation',
    source_ref TEXT,
    target_at TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    progress_percent INTEGER DEFAULT 0,
    reminder_enabled INTEGER DEFAULT 0,
    reminder_interval_days INTEGER DEFAULT 3,
    preferred_time TEXT DEFAULT '19:00',
    next_reminder_at TEXT,
    reminder_delivery_mode TEXT NOT NULL DEFAULT 'notification',
    pending_checkin_at TEXT,
    last_reminded_at TEXT,
    paused_until TEXT,
    completed_at TEXT,
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    updated_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE INDEX IF NOT EXISTS idx_tracked_goals_user_status
    ON tracked_goals(user_id, status, next_reminder_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_tracked_goals_source_ref
    ON tracked_goals(user_id, source, source_ref) WHERE source_ref IS NOT NULL;

-- 목표에 대해 사용자가 직접 남긴 진행 상황과 상태 변경 기록
CREATE TABLE IF NOT EXISTS goal_checkins (
    id TEXT PRIMARY KEY,
    goal_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    note TEXT,
    progress_percent INTEGER,
    event_type TEXT NOT NULL DEFAULT 'checkin',
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    FOREIGN KEY (goal_id) REFERENCES tracked_goals(id),
    FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE INDEX IF NOT EXISTS idx_goal_checkins_goal_created
    ON goal_checkins(goal_id, created_at);

CREATE TABLE IF NOT EXISTS home_settings (
    user_id TEXT PRIMARY KEY,
    mode TEXT NOT NULL DEFAULT 'home' CHECK (mode IN ('home','away')),
    last_goal_voice_at TEXT,
    updated_at TEXT
);

-- 알람 (alarms)
CREATE TABLE IF NOT EXISTS alarms (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    event_id TEXT,
    task_id TEXT,
    trigger_at TEXT NOT NULL,
    alarm_type TEXT,
    delivery_mode TEXT DEFAULT 'notification',
    title TEXT,
    reason TEXT,
    source_text TEXT,
    priority INTEGER DEFAULT 1,
    dedupe_key TEXT,
    payload_json TEXT,
    is_triggered INTEGER DEFAULT 0,
    escalation_count INTEGER DEFAULT 0,
    last_escalation_at TEXT,
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    updated_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    FOREIGN KEY (user_id) REFERENCES users(id),
    FOREIGN KEY (event_id) REFERENCES events(id),
    FOREIGN KEY (task_id) REFERENCES tasks(id)
);

CREATE TABLE IF NOT EXISTS assistant_dialogue (
    user_id TEXT PRIMARY KEY,
    state_json TEXT NOT NULL,
    expires_at BIGINT NOT NULL
);

CREATE TABLE IF NOT EXISTS assistant_requests (
    user_id TEXT NOT NULL,
    request_id TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    result_json TEXT,
    expires_at BIGINT NOT NULL,
    PRIMARY KEY (user_id, request_id)
);

CREATE INDEX IF NOT EXISTS idx_alarms_trigger ON alarms(trigger_at, is_triggered);
CREATE UNIQUE INDEX IF NOT EXISTS idx_alarms_user_dedupe
    ON alarms(user_id, dedupe_key) WHERE dedupe_key IS NOT NULL;

-- 수면 기록
CREATE TABLE IF NOT EXISTS sleep_logs (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    sleep_at TEXT NOT NULL,
    wake_at TEXT,
    duration_minutes INTEGER,
    sleep_type TEXT DEFAULT 'night',
    note TEXT,
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE INDEX IF NOT EXISTS idx_sleep_logs_user_sleep ON sleep_logs(user_id, sleep_at);

-- 몸무게 기록
CREATE TABLE IF NOT EXISTS weight_logs (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    weight_kg REAL NOT NULL,
    note TEXT,
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE INDEX IF NOT EXISTS idx_weight_logs_user_recorded ON weight_logs(user_id, recorded_at);

-- 물 기록
CREATE TABLE IF NOT EXISTS water_logs (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE INDEX IF NOT EXISTS idx_water_logs_user_recorded ON water_logs(user_id, recorded_at);

-- 운동 기록
CREATE TABLE IF NOT EXISTS exercise_logs (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    exercise_type TEXT NOT NULL,
    duration_minutes INTEGER,
    note TEXT,
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE INDEX IF NOT EXISTS idx_exercise_logs_user ON exercise_logs(user_id, recorded_at);

-- 식사 기록
CREATE TABLE IF NOT EXISTS meal_logs (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    meal_type TEXT,
    description TEXT,
    note TEXT,
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE INDEX IF NOT EXISTS idx_meal_logs_user ON meal_logs(user_id, recorded_at);

-- 하루 일기 / 메모
CREATE TABLE IF NOT EXISTS journal_entries (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    entry_date TEXT NOT NULL,
    content TEXT NOT NULL,
    mood TEXT,
    mood_score INTEGER,
    tags TEXT,
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE INDEX IF NOT EXISTS idx_journal_user_date ON journal_entries(user_id, entry_date);

-- 라이프로그 하이라이트
CREATE TABLE IF NOT EXISTS lifelog_highlights (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    highlight_date TEXT NOT NULL,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT,
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE INDEX IF NOT EXISTS idx_highlights_user_date ON lifelog_highlights(user_id, highlight_date);

-- 루틴 패턴
CREATE TABLE IF NOT EXISTS routine_patterns (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    pattern_name TEXT NOT NULL,
    typical_hour INTEGER,
    typical_weekday TEXT,
    activity_type TEXT,
    confidence REAL DEFAULT 0.5,
    observation_count INTEGER DEFAULT 1,
    last_seen TEXT,
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    FOREIGN KEY (user_id) REFERENCES users(id)
);

-- 사용자 정의 일일 루틴 (시간대별 할 일 + 자동 격려 브리핑)
CREATE TABLE IF NOT EXISTS daily_routines (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    title TEXT NOT NULL,             -- "운동", "공부", "영어 공부"
    scheduled_time TEXT NOT NULL,    -- "HH:MM" 형식
    days_of_week TEXT DEFAULT 'all', -- 'all' | '0,1,2,3,4' (평일) | '5,6' (주말) | '0,2,4' 등
    enabled INTEGER DEFAULT 1,
    last_triggered TEXT,             -- 마지막 트리거 ISO timestamp (중복 방지)
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE INDEX IF NOT EXISTS idx_daily_routines_user ON daily_routines(user_id, scheduled_time);

-- 대화 기록 (세션 간 GPT 히스토리 영속화)
CREATE TABLE IF NOT EXISTS chat_history (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    session_date TEXT NOT NULL,  -- YYYY-MM-DD (하루 단위 세션)
    role TEXT NOT NULL,          -- 'user' | 'assistant'
    content TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE INDEX IF NOT EXISTS idx_chat_history_user_session ON chat_history(user_id, session_date, created_at);

-- FCM 디바이스 토큰 (푸시 알림용)
CREATE TABLE IF NOT EXISTS device_tokens (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    token TEXT NOT NULL UNIQUE,
    platform TEXT,               -- 'android' | 'ios'
    device_name TEXT,
    is_active INTEGER DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    last_seen TEXT,
    FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE INDEX IF NOT EXISTS idx_device_tokens_user ON device_tokens(user_id, is_active);

-- API 사용량 로그 (GPT / STT / TTS 비용 추적)
CREATE TABLE IF NOT EXISTS api_usage_logs (
    id TEXT PRIMARY KEY,
    recorded_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    session_id TEXT,                -- 한 턴(STT+GPT+TTS)을 묶는 ID
    call_type TEXT NOT NULL,        -- 'gpt' | 'stt_api' | 'stt_local' | 'tts_api' | 'tts_local'
    input_tokens INTEGER DEFAULT 0,
    output_tokens INTEGER DEFAULT 0,
    total_tokens INTEGER DEFAULT 0,
    audio_seconds REAL DEFAULT 0.0,
    text_chars INTEGER DEFAULT 0,
    usd REAL DEFAULT 0.0,
    krw REAL DEFAULT 0.0,
    user_text TEXT                  -- 발화 앞 200자 (참고용)
);

CREATE INDEX IF NOT EXISTS idx_api_usage_recorded ON api_usage_logs(recorded_at);
CREATE INDEX IF NOT EXISTS idx_api_usage_session  ON api_usage_logs(session_id);
CREATE INDEX IF NOT EXISTS idx_api_usage_type     ON api_usage_logs(call_type);

-- Google Calendar 연동 (예비)
-- Explicitly recorded personal finances, separate from investment simulations.
CREATE TABLE IF NOT EXISTS finance_entries (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    occurred_on TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('expense', 'income')),
    amount_krw BIGINT NOT NULL CHECK (amount_krw > 0),
    description TEXT NOT NULL,
    payment_method TEXT NOT NULL DEFAULT 'unspecified',
    source_ref TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (user_id, source_ref)
);
CREATE INDEX IF NOT EXISTS idx_finance_user_date ON finance_entries(user_id, occurred_on);
CREATE TABLE IF NOT EXISTS finance_card_bills (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    card_name TEXT NOT NULL,
    due_on TEXT NOT NULL,
    amount_krw BIGINT NOT NULL CHECK (amount_krw >= 0),
    created_at TEXT NOT NULL,
    UNIQUE (user_id, card_name, due_on)
);

CREATE TABLE IF NOT EXISTS sync_sources (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    source_type TEXT,
    external_id TEXT,
    last_sync_at TEXT,
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    FOREIGN KEY (user_id) REFERENCES users(id)
);
