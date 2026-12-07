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

-- 출처를 확인한 명언과 사용자별 노출 이력. 앱 재설치와 서버 재시작에도 반복하지 않는다.
CREATE TABLE IF NOT EXISTS daily_quotes (
    id TEXT PRIMARY KEY,
    text TEXT NOT NULL UNIQUE,
    author TEXT NOT NULL,
    work TEXT NOT NULL,
    reference TEXT NOT NULL,
    source_url TEXT NOT NULL,
    original_text TEXT NOT NULL,
    translation_note TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS daily_quote_deliveries (
    user_id TEXT NOT NULL,
    delivery_date TEXT NOT NULL,
    quote_id TEXT NOT NULL,
    delivered_at TEXT NOT NULL,
    PRIMARY KEY (user_id, delivery_date),
    UNIQUE (user_id, quote_id),
    FOREIGN KEY (quote_id) REFERENCES daily_quotes(id)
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
    supplement_names TEXT NOT NULL DEFAULT '[]',
    source_ref TEXT,
    target_at TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    progress_percent INTEGER DEFAULT 0,
    reminder_enabled INTEGER DEFAULT 0,
    reminder_interval_days INTEGER DEFAULT 3,
    reminder_weekdays TEXT NOT NULL DEFAULT '[]',
    starts_on TEXT,
    ends_on TEXT,
    reminder_kind TEXT NOT NULL DEFAULT 'gentle',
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
    recorded_on TEXT,
    checked_at TEXT,
    performed_at TEXT,
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    FOREIGN KEY (goal_id) REFERENCES tracked_goals(id),
    FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE INDEX IF NOT EXISTS idx_goal_checkins_goal_created
    ON goal_checkins(goal_id, created_at);

-- Date-specific tasks, separate from recurring practices.
CREATE TABLE IF NOT EXISTS daily_plan_items (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    planned_for TEXT NOT NULL,
    title TEXT NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,
    completed_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_daily_plan_user_day ON daily_plan_items(user_id, planned_for);

-- Short delivery lease prevents two alarm workers from nudging the same practice.
CREATE TABLE IF NOT EXISTS goal_delivery_claims (
    goal_id TEXT PRIMARY KEY,
    token TEXT NOT NULL,
    claimed_at TEXT NOT NULL
);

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

-- 취침 시각을 모르는 기상 기록 (수면 시간 통계와 분리)
CREATE TABLE IF NOT EXISTS wake_logs (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    wake_at TEXT NOT NULL,
    note TEXT,
    FOREIGN KEY (user_id) REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS idx_wake_logs_user ON wake_logs(user_id, wake_at);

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
    amount_ml INTEGER,
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE INDEX IF NOT EXISTS idx_water_logs_user_recorded ON water_logs(user_id, recorded_at);

-- Interpretation receipts reference the existing domain records. Plans and
-- observations stay distinct and revisions retain the original user evidence.
CREATE TABLE IF NOT EXISTS life_observations (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    title TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    reported_at TEXT NOT NULL,
    source_text TEXT NOT NULL,
    details_json TEXT NOT NULL,
    refs_json TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_life_observations_day ON life_observations(user_id, occurred_at, kind);

CREATE TABLE IF NOT EXISTS life_expression_aliases (
    user_id TEXT NOT NULL,
    expression TEXT NOT NULL,
    kind TEXT NOT NULL,
    source_text TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, expression)
);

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
    english_content TEXT NOT NULL DEFAULT '',
    mood TEXT,
    mood_score INTEGER,
    tags TEXT,
    revision INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT,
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

-- 앱 API 인증: 기기별 ARIA 토큰 (위 device_tokens는 FCM 푸시용이라 이름을 나눴다)
-- 토큰 원문은 저장하지 않고 SHA-256 해시만 둔다. scopes는 JSON 문자열 배열.
CREATE TABLE IF NOT EXISTS auth_devices (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    device_name TEXT NOT NULL,
    scopes TEXT NOT NULL DEFAULT '[]',
    role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
    invite_id TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT,
    revoked_at TEXT,
    last_used_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_auth_devices_user ON auth_devices(user_id, revoked_at);

-- 기기 등록용 일회용 초대 코드. 사용자가 코드에 고정되고 관리자 역할은 발급하지 않는다.
CREATE TABLE IF NOT EXISTS auth_invites (
    id TEXT PRIMARY KEY,
    code_hash TEXT NOT NULL UNIQUE,
    user_id TEXT NOT NULL,
    scopes TEXT NOT NULL DEFAULT '[]',
    role TEXT NOT NULL DEFAULT 'user' CHECK (role = 'user'),
    note TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used_at TEXT,
    used_by_device_id TEXT
);

-- 소셜 로그인 신원: 공급자(google·kakao…) + 그 공급자의 sub → ARIA 사용자.
-- 이메일은 바뀌거나 재사용될 수 있어 키로 쓰지 않는다. 한 사용자가 여러 공급자를 연결할 수 있다.
-- 로그인하면 이 행의 사용자·역할·범위로 auth_devices에 기기 토큰을 만든다.
CREATE TABLE IF NOT EXISTS auth_identities (
    id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    subject TEXT NOT NULL,
    user_id TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
    scopes TEXT NOT NULL DEFAULT '[]',
    linked_via TEXT NOT NULL CHECK (linked_via IN ('owner', 'invite', 'link')),
    created_at TEXT NOT NULL,
    last_login_at TEXT,
    disabled_at TEXT,
    UNIQUE (provider, subject)
);

CREATE INDEX IF NOT EXISTS idx_auth_identities_user ON auth_identities(user_id);

-- 로그인 한 번에 쓰는 nonce. 서버가 만들어 주고 로그인 때 지운다(재사용 불가). 해시만 둔다.
CREATE TABLE IF NOT EXISTS auth_login_nonces (
    nonce_hash TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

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

-- 사용자별 집 위치와 장소 기억 (전에는 home_location.json, place_memory.json 파일을 모두가 공유)
CREATE TABLE IF NOT EXISTS user_home_locations (
    user_id TEXT PRIMARY KEY,
    address TEXT NOT NULL,
    lat DOUBLE PRECISION NOT NULL DEFAULT 0,
    lon DOUBLE PRECISION NOT NULL DEFAULT 0,
    nx INTEGER NOT NULL DEFAULT 0,
    ny INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_places (
    user_id TEXT NOT NULL,
    alias_key TEXT NOT NULL,
    alias TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    lat DOUBLE PRECISION NOT NULL,
    lon DOUBLE PRECISION NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'auto_resolved',
    created_at TEXT NOT NULL,
    last_used_at TEXT NOT NULL,
    use_count INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (user_id, alias_key)
);
