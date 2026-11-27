"""
공유 사용자 정의 루틴 DB 모듈.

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


def delete_routine(routine_id: str, user_id: str) -> bool:
    """Delete only the requested user's routine, including disabled entries."""
    from .connection import Q

    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            Q("DELETE FROM daily_routines WHERE id = ? AND user_id = ?"),
            (routine_id, user_id),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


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


# ─────────────────────────────────────────────
# 루틴 완료 추적 (routine_logs) — "루틴이 안 무너지게" 지키는 핵심
# ─────────────────────────────────────────────

_LOGS_READY = False


def _ensure_logs_table() -> None:
    global _LOGS_READY
    if _LOGS_READY:
        return
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS routine_logs (
            id           TEXT PRIMARY KEY,
            routine_id   TEXT NOT NULL,
            user_id      TEXT NOT NULL DEFAULT 'default',
            log_date     TEXT NOT NULL,
            triggered_at TEXT,
            done_at      TEXT,
            nudged       INTEGER DEFAULT 0
        )
    """)
    cur.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_routine_logs_day "
        "ON routine_logs(routine_id, log_date)"
    )
    conn.commit()
    conn.close()
    _LOGS_READY = True


def log_trigger(routine_id: str, user_id: str) -> None:
    """루틴 트리거 기록 — 완료 추적의 시작점. 같은 날 중복 무시."""
    _ensure_logs_table()
    now = datetime.now()
    conn = get_conn()
    try:
        conn.execute(
            """INSERT OR IGNORE INTO routine_logs
               (id, routine_id, user_id, log_date, triggered_at)
               VALUES (?, ?, ?, ?, ?)""",
            (str(uuid.uuid4()), routine_id, user_id,
             now.strftime("%Y-%m-%d"), now.isoformat(timespec="seconds")),
        )
        conn.commit()
    finally:
        conn.close()


def mark_done_by_title(user_id: str, title_hint: str) -> dict | None:
    """
    제목이 맞는 활성 루틴을 오늘 완료 처리.
    반환: {"title", "streak"} 또는 매칭 실패 시 None.
    """
    title_hint = (title_hint or "").strip()
    if not title_hint:
        return None
    _ensure_logs_table()
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")

    conn = get_conn()
    cur = conn.execute(
        "SELECT id, title FROM daily_routines "
        "WHERE user_id = ? AND enabled = 1 AND title LIKE ?",
        (user_id, f"%{title_hint}%"),
    )
    rows = _row(cur)
    if not rows:
        conn.close()
        return None
    routine = rows[0]

    # 트리거 전에 미리 완료해도 인정 (upsert)
    conn.execute(
        """INSERT INTO routine_logs (id, routine_id, user_id, log_date, done_at)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(routine_id, log_date) DO UPDATE SET done_at = excluded.done_at""",
        (str(uuid.uuid4()), routine["id"], user_id, today,
         now.isoformat(timespec="seconds")),
    )
    conn.commit()
    conn.close()
    return {"title": routine["title"], "streak": get_streak(routine["id"])}


def get_streak(routine_id: str) -> int:
    """오늘(또는 어제)을 끝점으로 하는 연속 완료 일수."""
    _ensure_logs_table()
    conn = get_conn()
    cur = conn.execute(
        "SELECT log_date FROM routine_logs "
        "WHERE routine_id = ? AND done_at IS NOT NULL ORDER BY log_date DESC",
        (routine_id,),
    )
    dates = [r["log_date"] for r in _row(cur)]
    conn.close()
    if not dates:
        return 0

    from datetime import timedelta
    today = datetime.now().date()
    done = {datetime.strptime(d, "%Y-%m-%d").date() for d in dates}
    # 오늘 아직 안 했으면 어제부터 카운트
    cursor = today if today in done else today - timedelta(days=1)
    streak = 0
    while cursor in done:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


def get_status(user_id: str, date_str: str | None = None) -> list[dict]:
    """
    해당 날짜(기본 오늘)에 예정된 루틴별 완료 현황.
    [{"id", "title", "scheduled_time", "done", "streak"}]
    """
    _ensure_logs_table()
    target = datetime.strptime(date_str, "%Y-%m-%d") if date_str else datetime.now()
    date_key = target.strftime("%Y-%m-%d")
    weekday = str(target.weekday())

    routines = list_routines(user_id)
    if not routines:
        return []

    conn = get_conn()
    cur = conn.execute(
        "SELECT routine_id, done_at FROM routine_logs WHERE user_id = ? AND log_date = ?",
        (user_id, date_key),
    )
    done_map = {r["routine_id"]: bool(r["done_at"]) for r in _row(cur)}
    conn.close()

    result = []
    for r in routines:
        days = r.get("days_of_week") or "all"
        if days != "all" and weekday not in days.split(","):
            continue
        result.append({
            "id": r["id"],
            "title": r["title"],
            "scheduled_time": r["scheduled_time"],
            "done": done_map.get(r["id"], False),
            "streak": get_streak(r["id"]),
        })
    return result


def get_pending_nudges(user_id: str, nudge_after_min: int = 45) -> list[dict]:
    """트리거 후 N분 지났는데 미완료·미넛지인 오늘 루틴."""
    _ensure_logs_table()
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")
    conn = get_conn()
    cur = conn.execute(
        """SELECT l.id AS log_id, l.triggered_at, r.title
           FROM routine_logs l JOIN daily_routines r ON r.id = l.routine_id
           WHERE l.user_id = ? AND l.log_date = ?
             AND l.done_at IS NULL AND l.nudged = 0 AND l.triggered_at IS NOT NULL""",
        (user_id, today),
    )
    rows = _row(cur)
    conn.close()

    due = []
    for row in rows:
        try:
            triggered = datetime.fromisoformat(row["triggered_at"])
            if (now - triggered).total_seconds() >= nudge_after_min * 60:
                due.append(row)
        except Exception:
            continue
    return due


def mark_nudged(log_id: str) -> None:
    _ensure_logs_table()
    conn = get_conn()
    conn.execute("UPDATE routine_logs SET nudged = 1 WHERE id = ?", (log_id,))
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
