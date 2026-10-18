"""
API 사용량 로그 모듈

GPT / STT / TTS 호출마다 DB에 기록하고,
기간별 통계 및 최근 내역을 조회한다.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta

try:
    # Preserve desktop `.env` loading while the legacy config adapter exists.
    from config import (
        GPT4O_MINI_INPUT_USD_PER_1K,
        GPT4O_MINI_OUTPUT_USD_PER_1K,
        GPT_MODEL,
        LOCAL_STT_MODEL,
        LOCAL_TTS_VOICE,
        TTS1_USD_PER_1K_CHAR,
        TTS_MODEL,
        USD_TO_KRW,
        WHISPER1_USD_PER_MIN,
        WHISPER_MODEL,
    )
except ModuleNotFoundError:
    from aria_core.model_config import (
        GPT4O_MINI_INPUT_USD_PER_1K,
        GPT4O_MINI_OUTPUT_USD_PER_1K,
        GPT_MODEL,
        LOCAL_STT_MODEL,
        LOCAL_TTS_VOICE,
        TTS1_USD_PER_1K_CHAR,
        TTS_MODEL,
        USD_TO_KRW,
        WHISPER1_USD_PER_MIN,
        WHISPER_MODEL,
    )
from aria_core.db.connection import Q, fetchall, fetchone, get_conn, is_postgres, now_iso


_SCHEMA_READY = False


def _has_column(table: str, column: str) -> bool:
    conn = get_conn()
    cur = conn.cursor()
    try:
        if is_postgres():
            cur.execute(
                """
                SELECT 1
                FROM information_schema.columns
                WHERE table_name = %s AND column_name = %s
                """,
                (table, column),
            )
            return cur.fetchone() is not None
        cur.execute(f"PRAGMA table_info({table})")
        return column in {row[1] for row in cur.fetchall()}
    finally:
        conn.close()


def _ensure_usage_schema() -> None:
    global _SCHEMA_READY
    if _SCHEMA_READY:
        return

    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute(
            Q("""
            CREATE TABLE IF NOT EXISTS api_usage_logs (
                id TEXT PRIMARY KEY,
                recorded_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
                session_id TEXT,
                call_type TEXT NOT NULL,
                input_tokens INTEGER DEFAULT 0,
                output_tokens INTEGER DEFAULT 0,
                total_tokens INTEGER DEFAULT 0,
                audio_seconds REAL DEFAULT 0.0,
                text_chars INTEGER DEFAULT 0,
                usd REAL DEFAULT 0.0,
                krw REAL DEFAULT 0.0,
                user_text TEXT
            )
            """)
        )
        conn.commit()
    finally:
        conn.close()

    extra_columns = {
        "user_id": "TEXT NOT NULL DEFAULT 'default'",
        "feature": "TEXT NOT NULL DEFAULT 'unknown'",
        "model": "TEXT",
        "request_status": "TEXT NOT NULL DEFAULT 'success'",
        "latency_ms": "INTEGER DEFAULT 0",
        "error_message": "TEXT",
    }
    for column, sql_type in extra_columns.items():
        if _has_column("api_usage_logs", column):
            continue
        conn = get_conn()
        cur = conn.cursor()
        try:
            if is_postgres():
                cur.execute(f"ALTER TABLE api_usage_logs ADD COLUMN IF NOT EXISTS {column} {sql_type}")
            else:
                cur.execute(f"ALTER TABLE api_usage_logs ADD COLUMN {column} {sql_type}")
            conn.commit()
        except Exception:
            conn.rollback()
        finally:
            conn.close()

    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute("CREATE INDEX IF NOT EXISTS idx_api_usage_recorded ON api_usage_logs(recorded_at)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_api_usage_session ON api_usage_logs(session_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_api_usage_type ON api_usage_logs(call_type)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_api_usage_user ON api_usage_logs(user_id, recorded_at)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_api_usage_feature ON api_usage_logs(feature, recorded_at)")
        conn.commit()
    finally:
        conn.close()

    _SCHEMA_READY = True


def _metadata_for_call(call_type: str) -> tuple[str, str]:
    if call_type == "gpt":
        return "pc_fallback_chat", GPT_MODEL
    if call_type == "stt_api":
        return "speech_to_text", WHISPER_MODEL
    if call_type == "stt_local":
        return "speech_to_text", f"faster-whisper/{LOCAL_STT_MODEL}"
    if call_type == "tts_api":
        return "text_to_speech", TTS_MODEL
    if call_type == "tts_local":
        return "text_to_speech", f"edge-tts/{LOCAL_TTS_VOICE}"
    return call_type or "unknown", "unknown"


# ──────────────────────────────────────────────
# 내부 헬퍼
# ──────────────────────────────────────────────

def _insert(
    session_id: str | None,
    call_type: str,
    *,
    input_tokens: int = 0,
    output_tokens: int = 0,
    total_tokens: int = 0,
    audio_seconds: float = 0.0,
    text_chars: int = 0,
    usd: float = 0.0,
    krw: float = 0.0,
    user_text: str | None = None,
    user_id: str = "default",
    request_status: str = "success",
    latency_ms: int = 0,
    error_message: str | None = None,
) -> None:
    try:
        _ensure_usage_schema()
        feature, model = _metadata_for_call(call_type)
        conn = get_conn()
        cur = conn.cursor()
        cur.execute(
            Q("""
            INSERT INTO api_usage_logs
                (id, recorded_at, session_id, call_type, user_id, feature, model,
                 input_tokens, output_tokens, total_tokens,
                 audio_seconds, text_chars, usd, krw,
                 request_status, latency_ms, error_message, user_text)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """),
            (
                str(uuid.uuid4()),
                now_iso(),
                session_id or "",
                call_type,
                user_id or "default",
                feature,
                model,
                input_tokens,
                output_tokens,
                total_tokens,
                audio_seconds,
                text_chars,
                usd,
                krw,
                request_status or "success",
                int(latency_ms or 0),
                (error_message or "")[:500],
                (user_text or "")[:200],
            ),
        )
        conn.commit()
        conn.close()
    except Exception:
        pass  # 로깅 실패가 메인 기능을 방해하면 안 됨


# ──────────────────────────────────────────────
# 공개 로깅 함수
# ──────────────────────────────────────────────

def new_session_id() -> str:
    """한 대화 턴(STT→GPT→TTS)을 묶을 ID 생성."""
    return datetime.now().strftime("%Y%m%d_%H%M%S_") + str(uuid.uuid4())[:6]


def log_gpt(
    session_id: str | None,
    input_tokens: int,
    output_tokens: int,
    user_text: str | None = None,
) -> None:
    total = input_tokens + output_tokens
    usd = (
        (input_tokens / 1000.0) * GPT4O_MINI_INPUT_USD_PER_1K
        + (output_tokens / 1000.0) * GPT4O_MINI_OUTPUT_USD_PER_1K
    )
    _insert(
        session_id,
        "gpt",
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total,
        usd=usd,
        krw=usd * USD_TO_KRW,
        user_text=user_text,
    )


def log_stt(
    session_id: str | None,
    audio_seconds: float,
    is_local: bool = False,
    user_text: str | None = None,
    latency_ms: int = 0,
) -> None:
    usd = 0.0 if is_local else (audio_seconds / 60.0) * WHISPER1_USD_PER_MIN
    _insert(
        session_id,
        "stt_local" if is_local else "stt_api",
        audio_seconds=audio_seconds,
        usd=usd,
        krw=usd * USD_TO_KRW,
        user_text=user_text,
        latency_ms=latency_ms,
    )


def log_tts(
    session_id: str | None,
    text_chars: int,
    is_local: bool = False,
    latency_ms: int = 0,
) -> None:
    usd = 0.0 if is_local else (text_chars / 1000.0) * TTS1_USD_PER_1K_CHAR
    _insert(
        session_id,
        "tts_local" if is_local else "tts_api",
        text_chars=text_chars,
        usd=usd,
        krw=usd * USD_TO_KRW,
        latency_ms=latency_ms,
    )


# ──────────────────────────────────────────────
# 조회 함수
# ──────────────────────────────────────────────

def _since_iso(period: str) -> str:
    now = datetime.now()
    if period == "today":
        return now.strftime("%Y-%m-%d") + "T00:00:00"
    if period == "week":
        return (now - timedelta(days=7)).isoformat(timespec="seconds")
    if period == "month":
        return (now - timedelta(days=30)).isoformat(timespec="seconds")
    return "2000-01-01T00:00:00"  # all


def get_stats(period: str = "today") -> dict:
    """
    period: 'today' | 'week' | 'month' | 'all'
    반환: 집계 dict
    """
    since = _since_iso(period)
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        Q("""
        SELECT
            COUNT(DISTINCT session_id)                                  AS session_count,
            COUNT(*)                                                    AS call_count,
            COALESCE(SUM(input_tokens), 0)                             AS input_tokens,
            COALESCE(SUM(output_tokens), 0)                            AS output_tokens,
            COALESCE(SUM(total_tokens), 0)                             AS total_tokens,
            COALESCE(SUM(audio_seconds), 0.0)                          AS audio_seconds,
            COALESCE(SUM(text_chars), 0)                               AS text_chars,
            COALESCE(SUM(usd), 0.0)                                    AS total_usd,
            COALESCE(SUM(krw), 0.0)                                    AS total_krw,
            COALESCE(SUM(CASE WHEN call_type = 'gpt'      THEN krw ELSE 0 END), 0.0) AS gpt_krw,
            COALESCE(SUM(CASE WHEN call_type = 'stt_api'  THEN krw ELSE 0 END), 0.0) AS stt_krw,
            COALESCE(SUM(CASE WHEN call_type = 'tts_api'  THEN krw ELSE 0 END), 0.0) AS tts_krw,
            COALESCE(SUM(CASE WHEN call_type LIKE '%local' THEN
                (CASE call_type
                    WHEN 'stt_local' THEN audio_seconds / 60.0 * ?
                    WHEN 'tts_local' THEN text_chars / 1000.0 * ?
                    ELSE 0 END) * ?
            ELSE 0 END), 0.0)                                          AS saved_krw
        FROM api_usage_logs
        WHERE recorded_at >= ?
        """),
        (WHISPER1_USD_PER_MIN, TTS1_USD_PER_1K_CHAR, USD_TO_KRW, since),
    )
    row = fetchone(cur)
    conn.close()
    return row or {}


def get_recent_calls(limit: int = 100, period: str = "today") -> list[dict]:
    """최근 N건 원시 로그 반환 (최신순)."""
    since = _since_iso(period)
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        Q("""
        SELECT id, recorded_at, session_id, call_type,
               input_tokens, output_tokens, total_tokens,
               audio_seconds, text_chars, usd, krw, user_text
        FROM api_usage_logs
        WHERE recorded_at >= ?
        ORDER BY recorded_at DESC
        LIMIT ?
        """),
        (since, limit),
    )
    rows = fetchall(cur)
    conn.close()
    return rows


def get_session_summary(period: str = "today") -> list[dict]:
    """세션별 집계 (한 턴 = STT+GPT+TTS 묶음)."""
    since = _since_iso(period)
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        Q("""
        SELECT
            session_id,
            MIN(recorded_at)                           AS started_at,
            COUNT(*)                                   AS calls,
            COALESCE(SUM(total_tokens), 0)             AS tokens,
            COALESCE(SUM(krw), 0.0)                    AS krw,
            MAX(CASE WHEN call_type='gpt' THEN user_text ELSE '' END) AS user_text
        FROM api_usage_logs
        WHERE recorded_at >= ?
          AND session_id != ''
        GROUP BY session_id
        ORDER BY started_at DESC
        LIMIT 200
        """),
        (since,),
    )
    rows = fetchall(cur)
    conn.close()
    return rows
