"""
캘린더 CRUD - events, tasks
"""

import sqlite3
import uuid
from datetime import datetime
from pathlib import Path

from config import DB_PATH

DEFAULT_USER = "default"


def _get_conn():
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(DB_PATH)


def _row_to_dict(cursor, row):
    cols = [d[0] for d in cursor.description]
    return dict(zip(cols, row))


# ========== Events ==========

def list_events(user_id: str = DEFAULT_USER, start_date: str = None, end_date: str = None):
    """일정 조회 (날짜 범위)"""
    conn = _get_conn()
    conn.row_factory = lambda c, r: _row_to_dict(c, r)
    cur = conn.cursor()

    sql = "SELECT * FROM events WHERE user_id = ? AND is_completed = 0"
    params = [user_id]

    if start_date:
        sql += " AND start_at >= ?"
        params.append(start_date)
    if end_date:
        sql += " AND start_at <= ?"
        params.append(end_date)

    sql += " ORDER BY start_at"
    cur.execute(sql, params)
    rows = cur.fetchall()
    conn.close()
    return rows


def add_event(
    user_id: str,
    title: str,
    start_at: str,
    end_at: str,
    description: str = None,
    location: str = None,
    category: str = None,
    priority: int = 1,
    is_all_day: int = 0,
):
    """일정 추가"""
    conn = _get_conn()
    cur = conn.cursor()
    eid = str(uuid.uuid4())
    now = datetime.now().isoformat()
    cur.execute(
        """INSERT INTO events (id, user_id, title, description, start_at, end_at,
           location, category, priority, is_all_day, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            eid, user_id, title, description, start_at, end_at,
            location, category, priority, is_all_day, now, now,
        ),
    )
    conn.commit()
    conn.close()
    return eid


def update_event(event_id: str, **kwargs):
    """일정 수정"""
    allowed = ("title", "description", "start_at", "end_at", "location", "category", "priority", "is_all_day", "is_completed")
    updates = [(k, v) for k, v in kwargs.items() if k in allowed and v is not None]
    if not updates:
        return
    conn = _get_conn()
    cur = conn.cursor()
    set_clause = ", ".join(f"{k} = ?" for k, _ in updates)
    set_clause += ", updated_at = ?"
    vals = [v for _, v in updates] + [datetime.now().isoformat()]
    cur.execute(f"UPDATE events SET {set_clause} WHERE id = ?", vals + [event_id])
    conn.commit()
    conn.close()


def delete_event(event_id: str):
    """일정 삭제"""
    conn = _get_conn()
    conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
    conn.commit()
    conn.close()


# ========== Tasks ==========

def list_tasks(user_id: str = DEFAULT_USER, include_completed: bool = False):
    """할일 조회"""
    conn = _get_conn()
    conn.row_factory = lambda c, r: _row_to_dict(c, r)
    cur = conn.cursor()
    sql = "SELECT * FROM tasks WHERE user_id = ?"
    if not include_completed:
        sql += " AND is_completed = 0"
    sql += " ORDER BY due_at IS NULL, due_at ASC"
    cur.execute(sql, [user_id])
    rows = cur.fetchall()
    conn.close()
    return rows


def add_task(
    user_id: str,
    title: str,
    due_at: str = None,
    description: str = None,
    priority: int = 1,
):
    """할일 추가"""
    conn = _get_conn()
    cur = conn.cursor()
    tid = str(uuid.uuid4())
    now = datetime.now().isoformat()
    cur.execute(
        """INSERT INTO tasks (id, user_id, title, description, due_at, priority, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (tid, user_id, title, description, due_at, priority, now, now),
    )
    conn.commit()
    conn.close()
    return tid


def complete_task(task_id: str):
    """할일 완료"""
    conn = _get_conn()
    now = datetime.now().isoformat()
    conn.execute(
        "UPDATE tasks SET is_completed = 1, completed_at = ?, updated_at = ? WHERE id = ?",
        (now, now, task_id),
    )
    conn.commit()
    conn.close()


def delete_task(task_id: str):
    """할일 삭제"""
    conn = _get_conn()
    conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
    conn.commit()
    conn.close()


    # ========== 알람 (Alarms) ==========


def add_alarm(
    user_id: str,
    trigger_at: str,
    title: str,
    alarm_type: str = "custom",
    event_id: str | None = None,
    task_id: str | None = None,
):
    """알람 추가"""
    conn = _get_conn()
    cur = conn.cursor()
    aid = str(uuid.uuid4())
    now = datetime.now().isoformat()
    cur.execute(
        """INSERT INTO alarms (id, user_id, event_id, task_id, trigger_at,
           alarm_type, title, is_triggered, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)""",
        (aid, user_id, event_id, task_id, trigger_at, alarm_type, title, now),
    )
    conn.commit()
    conn.close()
    return aid


def list_pending_alarms(
    now_iso: str,
    user_id: str | None = None,
) -> list[dict]:
    """아직 울리지 않았고, now 이전/동일인 알람 조회"""
    conn = _get_conn()
    conn.row_factory = lambda c, r: _row_to_dict(c, r)
    cur = conn.cursor()
    sql = "SELECT * FROM alarms WHERE is_triggered = 0 AND trigger_at <= ?"
    params = [now_iso]
    if user_id:
        sql += " AND user_id = ?"
        params.append(user_id)
    sql += " ORDER BY trigger_at"
    cur.execute(sql, params)
    rows = cur.fetchall()
    conn.close()
    return rows


def mark_alarm_triggered(alarm_id: str):
    """알람을 울린 상태로 표시"""
    conn = _get_conn()
    conn.execute(
        "UPDATE alarms SET is_triggered = 1 WHERE id = ?",
        (alarm_id,),
    )
    conn.commit()
    conn.close()


# ========== 포맷 (GPT 전달용) ==========


def format_events_for_gpt(events: list) -> str:
    """일정 목록을 GPT에 전달할 텍스트로 변환"""
    if not events:
        return "등록된 일정이 없습니다."
    lines = []
    for e in events:
        lines.append(
            f"- {e['start_at'][:16]} ~ {e['end_at'][:16]}: {e['title']}"
            + (f" ({e.get('location')})" if e.get('location') else "")
        )
    return "\n".join(lines)


def format_tasks_for_gpt(tasks: list) -> str:
    """할일 목록을 GPT에 전달할 텍스트로 변환"""
    if not tasks:
        return "등록된 할일이 없습니다."
    lines = []
    for t in tasks:
        due = f" (마감: {t['due_at'][:16]})" if t.get("due_at") else ""
        lines.append(f"- {t['title']}{due}")
    return "\n".join(lines)
