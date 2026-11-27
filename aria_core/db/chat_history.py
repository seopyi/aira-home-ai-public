"""
대화 기록 CRUD - chat_history 테이블

GPT 대화 히스토리를 DB에 영속화해서 앱 재시작 후에도 이전 대화 맥락을 유지한다.

사용:
    from db.chat_history import save_turn, load_history, clear_history

    # 대화 턴 저장
    save_turn("오늘 일정 알려줘", "오늘은 회의가 두 개 있어요.")

    # 오늘 대화 기록 불러오기 (최근 20 쌍)
    history = load_history(max_pairs=20)
    # → [{"role": "user", "content": ...}, {"role": "assistant", "content": ...}, ...]

    # 오늘 대화 기록 초기화 (h 키 눌렀을 때)
    clear_history()
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from aria_core.db.connection import get_conn, Q, fetchall, now_iso as _now_iso, is_postgres, transactional
from aria_core.time_utils import now_local

DEFAULT_USER = "default"


def _today() -> str:
    return now_local().strftime("%Y-%m-%d")


def save_message(
    role: str,
    content: str,
    user_id: str = DEFAULT_USER,
    session_date: Optional[str] = None,
) -> str:
    """메시지 단건 저장. 반환: id"""
    mid = str(uuid.uuid4())
    date = session_date or _today()
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        Q("""INSERT INTO chat_history (id, user_id, session_date, role, content, created_at)
             VALUES (?, ?, ?, ?, ?, ?)"""),
        (mid, user_id, date, role, content, _now_iso()),
    )
    if not is_postgres():
        cur.execute("UPDATE chat_history SET message_order = rowid WHERE id = ?", (mid,))
    conn.commit()
    conn.close()
    return mid


@transactional
def save_turn(
    user_text: str,
    assistant_text: str,
    user_id: str = DEFAULT_USER,
) -> None:
    """user + assistant 턴 1쌍 저장."""
    date = _today()
    save_message("user", user_text, user_id=user_id, session_date=date)
    save_message("assistant", assistant_text, user_id=user_id, session_date=date)


def load_history(
    user_id: str = DEFAULT_USER,
    session_date: Optional[str] = None,
    max_pairs: int = 20,
) -> list[dict]:
    """
    특정 날짜(기본: 오늘)의 대화 기록을 최근 max_pairs 쌍으로 반환.
    반환 형식: [{"role": "user"|"assistant", "content": str}, ...]
    시간순(오래된 것 먼저) 정렬.
    """
    date = session_date or _today()
    limit = max_pairs * 2  # user + assistant
    conn = get_conn()
    cur = conn.cursor()
    # DESC로 최신 N개를 가져온 뒤 뒤집어서 시간순으로
    cur.execute(
        Q("""SELECT role, content FROM chat_history
             WHERE user_id = ? AND session_date = ?
             ORDER BY created_at DESC, message_order DESC
             LIMIT ?"""),
        (user_id, date, limit),
    )
    rows = fetchall(cur)
    conn.close()
    return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]


def load_recent_history(
    user_id: str = DEFAULT_USER,
    days: int = 3,
    max_pairs: int = 30,
) -> list[dict]:
    """
    최근 N일치 대화 기록 통합 로드 (세션을 넘어서도 맥락 유지하고 싶을 때).
    """
    from datetime import timedelta
    limit = max_pairs * 2
    since = (now_local() - timedelta(days=days)).strftime("%Y-%m-%d")
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        Q("""SELECT role, content FROM chat_history
             WHERE user_id = ? AND session_date >= ?
             ORDER BY created_at DESC, message_order DESC
             LIMIT ?"""),
        (user_id, since, limit),
    )
    rows = fetchall(cur)
    conn.close()
    return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]


def load_recent_with_timestamps(
    user_id: str = DEFAULT_USER,
    days: int = 3,
    max_rows: int = 60,
) -> list[dict]:
    """최근 N일 대화 기록 + created_at 포함. ConversationsView 등에서 사용."""
    from datetime import timedelta
    limit = max_rows
    since = (now_local() - timedelta(days=days)).strftime("%Y-%m-%d")
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        Q("""SELECT role, content, created_at FROM chat_history
             WHERE user_id = ? AND session_date >= ?
             ORDER BY created_at DESC, message_order DESC
             LIMIT ?"""),
        (user_id, since, limit),
    )
    rows = fetchall(cur)
    conn.close()
    return [
        {"role": r["role"], "content": r["content"], "created_at": r.get("created_at") or ""}
        for r in reversed(rows)
    ]


def clear_history(
    user_id: str = DEFAULT_USER,
    session_date: Optional[str] = None,
) -> None:
    """특정 날짜(기본: 오늘) 대화 기록 삭제."""
    date = session_date or _today()
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        Q("DELETE FROM chat_history WHERE user_id = ? AND session_date = ?"),
        (user_id, date),
    )
    conn.commit()
    conn.close()


def get_history_stats(user_id: str = DEFAULT_USER) -> dict:
    """대화 기록 통계 (총 턴 수, 날짜 범위)"""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        Q("""SELECT COUNT(*) as total,
                    MIN(session_date) as first_date,
                    MAX(session_date) as last_date
             FROM chat_history WHERE user_id = ?"""),
        (user_id,),
    )
    from aria_core.db.connection import fetchone
    row = fetchone(cur)
    conn.close()
    if not row:
        return {"total_messages": 0, "first_date": None, "last_date": None}
    total = row.get("total") or 0
    return {
        "total_messages": int(total),
        "total_turns": int(total) // 2,
        "first_date": row.get("first_date"),
        "last_date": row.get("last_date"),
    }
