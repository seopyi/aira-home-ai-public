"""
사용자 정의 루틴 DB 모듈.

루틴 = 매일(또는 특정 요일) 특정 시각에 ARIA가 먼저 말을 걸어주는 항목.
예: "매일 09:00 운동", "평일 11:00 공부"
"""
from __future__ import annotations

import uuid
from datetime import datetime

from .connection import get_conn


def _row(cur) -> list[dict]:
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def add_routine(
    user_id: str,
    title: str,
    scheduled_time: str,
    days_of_week: str = "all",
) -> str:
    """루틴 추가. scheduled_time은 'HH:MM' 형식."""
    rid = str(uuid.uuid4())
    conn = get_conn()
    conn.execute(
        """INSERT INTO daily_routines (id, user_id, title, scheduled_time, days_of_week)
           VALUES (?, ?, ?, ?, ?)""",
        (rid, user_id, title, scheduled_time, days_of_week),
    )
    conn.commit()
    conn.close()
    return rid


def list_routines(user_id: str) -> list[dict]:
    """활성화된 루틴 목록 (시간순)."""
    conn = get_conn()
    cur = conn.execute(
        "SELECT * FROM daily_routines WHERE user_id = ? AND enabled = 1 ORDER BY scheduled_time",
        (user_id,),
    )
    rows = _row(cur)
    conn.close()
    return rows


def delete_routine_by_title(user_id: str, title_hint: str) -> int:
    """제목에 title_hint가 포함된 루틴 삭제. 삭제 건수 반환."""
    conn = get_conn()
    cur = conn.execute(
        "DELETE FROM daily_routines WHERE user_id = ? AND title LIKE ?",
        (user_id, f"%{title_hint}%"),
    )
    conn.commit()
    conn.close()
    return cur.rowcount


def disable_all_routines(user_id: str) -> int:
    conn = get_conn()
    cur = conn.execute(
        "UPDATE daily_routines SET enabled = 0 WHERE user_id = ?",
        (user_id,),
    )
    conn.commit()
    conn.close()
    return cur.rowcount


def mark_triggered(routine_id: str) -> None:
    """트리거 시각 기록 — 같은 날 중복 발동 방지."""
    conn = get_conn()
    conn.execute(
        "UPDATE daily_routines SET last_triggered = ? WHERE id = ?",
        (datetime.now().isoformat(timespec="seconds"), routine_id),
    )
    conn.commit()
    conn.close()


def get_due_routines(user_id: str) -> list[dict]:
    """
    지금 발동해야 하는 루틴 반환.
    조건: enabled=1, 현재 분(HH:MM) 일치, 오늘 아직 트리거 안 됨, 오늘 요일 해당.
    """
    now = datetime.now()
    current_time = now.strftime("%H:%M")
    today = now.strftime("%Y-%m-%d")
    weekday = str(now.weekday())  # 0=월 … 6=일

    conn = get_conn()
    cur = conn.execute(
        """SELECT * FROM daily_routines
           WHERE user_id = ? AND enabled = 1 AND scheduled_time = ?
             AND (last_triggered IS NULL OR last_triggered NOT LIKE ?)""",
        (user_id, current_time, f"{today}%"),
    )
    rows = _row(cur)
    conn.close()

    result = []
    for r in rows:
        days = r.get("days_of_week") or "all"
        if days == "all" or weekday in days.split(","):
            result.append(r)
    return result
