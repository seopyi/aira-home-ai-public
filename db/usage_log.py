"""
API 사용량 로그 모듈

GPT / STT / TTS 호출마다 DB에 기록하고,
기간별 통계 및 최근 내역을 조회한다.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from config import (
    GPT4O_MINI_INPUT_USD_PER_1K,
    GPT4O_MINI_OUTPUT_USD_PER_1K,
    TTS1_USD_PER_1K_CHAR,
    USD_TO_KRW,
    WHISPER1_USD_PER_MIN,
)
from db.connection import Q, fetchall, fetchone, get_conn, now_iso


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
) -> None:
    try:
        conn = get_conn()
        cur = conn.cursor()
        cur.execute(
            Q("""
            INSERT INTO api_usage_logs
                (id, recorded_at, session_id, call_type,
                 input_tokens, output_tokens, total_tokens,
                 audio_seconds, text_chars, usd, krw, user_text)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """),
            (
                str(uuid.uuid4()),
                now_iso(),
                session_id or "",
                call_type,
                input_tokens,
                output_tokens,
                total_tokens,
                audio_seconds,
                text_chars,
                usd,
                krw,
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
) -> None:
    usd = 0.0 if is_local else (audio_seconds / 60.0) * WHISPER1_USD_PER_MIN
    _insert(
        session_id,
        "stt_local" if is_local else "stt_api",
        audio_seconds=audio_seconds,
        usd=usd,
        krw=usd * USD_TO_KRW,
        user_text=user_text,
    )


def log_tts(
    session_id: str | None,
    text_chars: int,
    is_local: bool = False,
) -> None:
    usd = 0.0 if is_local else (text_chars / 1000.0) * TTS1_USD_PER_1K_CHAR
    _insert(
        session_id,
        "tts_local" if is_local else "tts_api",
        text_chars=text_chars,
        usd=usd,
        krw=usd * USD_TO_KRW,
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
