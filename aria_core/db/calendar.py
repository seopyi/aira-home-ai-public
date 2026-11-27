"""
캘린더 CRUD - events, tasks, alarms, weight_logs, water_logs
SQLite / PostgreSQL 공통 (db.connection 추상화 사용)
"""

import logging
import uuid
from datetime import datetime

from aria_core.db.connection import get_conn, Q, fetchall, fetchone, now_iso as _now_iso, transactional, in_transaction
from aria_core.time_utils import now_local

DEFAULT_USER = "default"
logger = logging.getLogger(__name__)


def _get_conn():
    return get_conn()


def _row_to_dict(cursor, row):
    cols = [d[0] for d in cursor.description]
    return dict(zip(cols, row))


def _sync_event_reminders_safely(event_id: str, user_id: str | None = None) -> None:
    try:
        from aria_core.alarms.service import sync_schedule_reminders_for_event
        sync_schedule_reminders_for_event(event_id, user_id=user_id)
    except Exception:
        logger.exception("Failed to synchronize reminders for event %s", event_id)
        if in_transaction():raise


def _delete_event_reminders_safely(event_id: str, user_id: str | None = None) -> None:
    try:
        from aria_core.alarms.service import delete_event_linked_alarms
        delete_event_linked_alarms(event_id, user_id=user_id)
    except Exception:
        logger.exception("Failed to delete reminders for event %s", event_id)
        if in_transaction():raise


# ========== Events ==========

def list_events(user_id: str = DEFAULT_USER, start_date: str = None, end_date: str = None, include_completed: bool = False):
    """일정 조회 (날짜 범위)"""
    conn = _get_conn()
    cur = conn.cursor()

    sql = "SELECT * FROM events WHERE user_id = ?"
    if not include_completed:
        sql += " AND is_completed = 0"
    params = [user_id]

    if start_date:
        sql += " AND start_at >= ?"
        params.append(start_date)
    if end_date:
        sql += " AND start_at <= ?"
        params.append(end_date)

    sql += " ORDER BY start_at"
    cur.execute(Q(sql), params)
    rows = fetchall(cur)
    conn.close()
    return rows


@transactional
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
    recurrence_rule: str | None = None,
):
    """일정 추가"""
    conn = _get_conn()
    cur = conn.cursor()
    eid = str(uuid.uuid4())
    now = _now_iso()
    cur.execute(
        Q("""INSERT INTO events (id, user_id, title, description, start_at, end_at,
           location, category, priority, is_all_day, recurrence_rule, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"""),
        (eid, user_id, title, description, start_at, end_at,
         location, category, priority, is_all_day, recurrence_rule, now, now),
    )
    conn.commit()
    conn.close()
    _sync_event_reminders_safely(eid, user_id=user_id)
    return eid


@transactional
def update_event(event_id: str, **kwargs):
    """일정 수정"""
    allowed = ("title", "description", "start_at", "end_at", "location",
               "category", "priority", "is_all_day", "is_completed")
    updates = [(k, v) for k, v in kwargs.items() if k in allowed and v is not None]
    if not updates:
        return
    conn = _get_conn()
    cur = conn.cursor()
    set_clause = ", ".join(f"{k} = ?" for k, _ in updates)
    set_clause += ", updated_at = ?"
    vals = [v for _, v in updates] + [_now_iso()]
    cur.execute(Q(f"UPDATE events SET {set_clause} WHERE id = ?"), vals + [event_id])
    conn.commit()
    conn.close()
    updated = get_event(event_id)
    _sync_event_reminders_safely(event_id, user_id=str(updated.get("user_id")) if updated else None)


@transactional
def delete_event(event_id: str):
    """일정 삭제"""
    event = get_event(event_id)
    _delete_event_reminders_safely(event_id, user_id=str(event.get("user_id")) if event else None)
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute(Q("DELETE FROM events WHERE id = ?"), (event_id,))
    conn.commit()
    conn.close()


def get_event(event_id: str) -> dict | None:
    """일정 ID로 단건 조회."""
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute(Q("SELECT * FROM events WHERE id = ?"), (event_id,))
    row = fetchone(cur)
    conn.close()
    return row


# ========== Tasks ==========

def list_tasks(user_id: str = DEFAULT_USER, include_completed: bool = False):
    """할일 조회"""
    conn = _get_conn()
    cur = conn.cursor()
    sql = "SELECT * FROM tasks WHERE user_id = ?"
    if not include_completed:
        sql += " AND is_completed = 0"
    sql += " ORDER BY due_at IS NULL, due_at ASC"
    cur.execute(Q(sql), [user_id])
    rows = fetchall(cur)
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
    now = _now_iso()
    cur.execute(
        Q("""INSERT INTO tasks (id, user_id, title, description, due_at, priority, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)"""),
        (tid, user_id, title, description, due_at, priority, now, now),
    )
    conn.commit()
    conn.close()
    return tid


@transactional
def complete_task(task_id: str):
    """할일 완료"""
    conn = _get_conn()
    cur = conn.cursor()
    now = _now_iso()
    cur.execute(Q("DELETE FROM alarms WHERE task_id = ? AND is_triggered = 0"), (task_id,))
    cur.execute(
        Q("UPDATE tasks SET is_completed = 1, completed_at = ?, updated_at = ? WHERE id = ?"),
        (now, now, task_id),
    )
    conn.commit()
    conn.close()

@transactional
def update_task(task_id: str, **kwargs):
    """할일 수정."""
    allowed = ("title", "description", "due_at", "priority", "is_completed", "completed_at")
    updates = [(k, v) for k, v in kwargs.items() if k in allowed]
    if not updates:
        return
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute(Q("SELECT due_at FROM tasks WHERE id = ?"), (task_id,))
    original = fetchone(cur)
    set_clause = ", ".join(f"{k} = ?" for k, _ in updates)
    set_clause += ", updated_at = ?"
    values = [v for _, v in updates] + [_now_iso(), task_id]
    cur.execute(Q(f"UPDATE tasks SET {set_clause} WHERE id = ?"), values)
    if original and "due_at" in kwargs and kwargs["due_at"] != original["due_at"]:
        cur.execute(Q("SELECT id, trigger_at FROM alarms WHERE task_id = ? AND is_triggered = 0"),(task_id,))
        linked = fetchall(cur)
        old_due = datetime.fromisoformat(original["due_at"]) if original["due_at"] else None
        new_due = datetime.fromisoformat(kwargs["due_at"]) if kwargs["due_at"] else None
        for alarm in linked:
            trigger = datetime.fromisoformat(alarm["trigger_at"]) + (new_due-old_due) if old_due and new_due else None
            if trigger is None or trigger <= now_local():
                cur.execute(Q("DELETE FROM alarms WHERE id = ?"),(alarm["id"],))
            else:
                cur.execute(Q("UPDATE alarms SET trigger_at = ?, updated_at = ? WHERE id = ?"),(trigger.isoformat(timespec="seconds"),_now_iso(),alarm["id"]))
    conn.commit()
    conn.close()



@transactional
def delete_task(task_id: str):
    """할일 삭제"""
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute(Q("DELETE FROM alarms WHERE task_id = ?"), (task_id,))
    cur.execute(Q("DELETE FROM tasks WHERE id = ?"), (task_id,))
    conn.commit()
    conn.close()


def list_alarms(
    user_id: str = DEFAULT_USER,
    start_date: str | None = None,
    end_date: str | None = None,
    include_triggered: bool = False,
    alarm_type: str | None = None,
    event_id: str | None = None,
    dedupe_key: str | None = None,
) -> list[dict]:
    """알람 조회."""
    conn = _get_conn()
    cur = conn.cursor()
    sql = "SELECT * FROM alarms WHERE user_id = ?"
    params = [user_id]
    if not include_triggered:
        sql += " AND is_triggered = 0"
    if start_date:
        sql += " AND trigger_at >= ?"
        params.append(start_date)
    if end_date:
        sql += " AND trigger_at <= ?"
        params.append(end_date)
    if alarm_type:
        sql += " AND alarm_type = ?"
        params.append(alarm_type)
    if event_id:
        sql += " AND event_id = ?"
        params.append(event_id)
    if dedupe_key:
        sql += " AND dedupe_key = ?"
        params.append(dedupe_key)
    sql += " ORDER BY trigger_at"
    cur.execute(Q(sql), params)
    rows = fetchall(cur)
    conn.close()
    return rows

# ========== 알람 (Alarms) ==========

def add_alarm(
    user_id: str,
    trigger_at: str,
    title: str,
    alarm_type: str = "custom",
    event_id: str | None = None,
    task_id: str | None = None,
    delivery_mode: str = "notification",
    priority: int = 1,
    reason: str | None = None,
    source_text: str | None = None,
    dedupe_key: str | None = None,
    payload_json: str | None = None,
):
    """알람 추가"""
    conn = _get_conn()
    cur = conn.cursor()
    aid = str(uuid.uuid4())
    now = _now_iso()
    cur.execute(
        Q("""INSERT INTO alarms (id, user_id, event_id, task_id, trigger_at,
           alarm_type, delivery_mode, title, reason, source_text, priority,
           dedupe_key, payload_json, is_triggered, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)"""),
        (
            aid,
            user_id,
            event_id,
            task_id,
            trigger_at,
            alarm_type,
            delivery_mode,
            title,
            reason,
            source_text,
            priority,
            dedupe_key,
            payload_json,
            now,
            now,
        ),
    )
    conn.commit()
    conn.close()
    return aid


def get_alarm(alarm_id: str) -> dict | None:
    """알람 ID로 단건 조회."""
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute(Q("SELECT * FROM alarms WHERE id = ?"), (alarm_id,))
    row = fetchone(cur)
    conn.close()
    return row


def get_alarm_by_dedupe_key(
    user_id: str,
    dedupe_key: str,
    include_triggered: bool = False,
) -> dict | None:
    """중복 방지 키로 알람 조회."""
    alarms = list_alarms(
        user_id=user_id,
        include_triggered=include_triggered,
        dedupe_key=dedupe_key,
    )
    return alarms[0] if alarms else None


def update_alarm(alarm_id: str, **kwargs):
    """알람 수정."""
    allowed = (
        "event_id",
        "task_id",
        "trigger_at",
        "alarm_type",
        "delivery_mode",
        "title",
        "reason",
        "source_text",
        "priority",
        "dedupe_key",
        "payload_json",
        "is_triggered",
        "escalation_count",
        "last_escalation_at",
    )
    updates = [(k, v) for k, v in kwargs.items() if k in allowed]
    if not updates:
        return
    conn = _get_conn()
    cur = conn.cursor()
    set_clause = ", ".join(f"{k} = ?" for k, _ in updates)
    set_clause += ", updated_at = ?"
    values = [v for _, v in updates] + [_now_iso(), alarm_id]
    cur.execute(Q(f"UPDATE alarms SET {set_clause} WHERE id = ?"), values)
    conn.commit()
    conn.close()


def delete_alarms(
    user_id: str | None = None,
    event_id: str | None = None,
    alarm_type: str | None = None,
    dedupe_key: str | None = None,
):
    """조건에 맞는 알람 삭제."""
    clauses = []
    params = []
    if user_id:
        clauses.append("user_id = ?")
        params.append(user_id)
    if event_id:
        clauses.append("event_id = ?")
        params.append(event_id)
    if alarm_type:
        clauses.append("alarm_type = ?")
        params.append(alarm_type)
    if dedupe_key:
        clauses.append("dedupe_key = ?")
        params.append(dedupe_key)
    if not clauses:
        return
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute(Q("DELETE FROM alarms WHERE " + " AND ".join(clauses)), params)
    conn.commit()
    conn.close()


def list_pending_alarms(
    now_iso: str,
    user_id: str | None = None,
) -> list[dict]:
    """
    아직 울리지 않았고, now 이전/동일인 알람 조회.
    wake_up 타입은 escalation_count < 3 이고, 마지막 울림 후 10분 지났을 때만 다시 울림.
    """
    conn = _get_conn()
    cur = conn.cursor()
    sql = "SELECT * FROM alarms WHERE is_triggered = 0 AND trigger_at <= ?"
    params = [now_iso]
    if user_id:
        sql += " AND user_id = ?"
        params.append(user_id)
    sql += " ORDER BY trigger_at"
    cur.execute(Q(sql), params)
    rows = fetchall(cur)
    conn.close()

    now_dt = datetime.fromisoformat(now_iso)
    out = []
    for r in rows:
        atype = (r.get("alarm_type") or "").strip()
        esc = int(r.get("escalation_count") or 0)
        last_at = r.get("last_escalation_at")

        if atype == "wake_up":
            if esc >= 3:
                continue
            if last_at is None:
                out.append(r)
                continue
            try:
                last_dt = datetime.fromisoformat(last_at)
                if (now_dt - last_dt).total_seconds() >= 600:
                    out.append(r)
            except Exception:
                out.append(r)
            continue
        out.append(r)
    return out


def delete_alarm(alarm_id: str):
    """알람 삭제"""
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute(Q("SELECT alarm_type, dedupe_key FROM alarms WHERE id = ?"),(alarm_id,))
    alarm=fetchone(cur)
    if alarm and alarm["alarm_type"]=="schedule_reminder" and str(alarm["dedupe_key"] or "").startswith("schedule_reminder:"):
        # Keep a hidden cancellation record so calendar synchronization does
        # not recreate a reminder the owner explicitly removed.
        cur.execute(Q("UPDATE alarms SET is_triggered = 1, source_text = ?, updated_at = ? WHERE id = ?"),("cancelled_by_user",_now_iso(),alarm_id))
    else:
        cur.execute(Q("DELETE FROM alarms WHERE id = ?"), (alarm_id,))
    conn.commit()
    conn.close()


def mark_alarm_triggered(alarm_id: str):
    """알람을 울린 상태로 표시"""
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute(Q("UPDATE alarms SET is_triggered = 1 WHERE id = ?"), (alarm_id,))
    conn.commit()
    conn.close()


def mark_alarm_escalation(alarm_id: str, now_iso: str, max_escalations: int = 3) -> bool:
    """
    wake_up 알람이 한 번 울렸을 때 호출. escalation_count 증가, last_escalation_at 갱신.
    escalation_count >= max_escalations 이면 is_triggered = 1 로 완료.
    반환: True면 이번에 완료 처리됨, False면 아직 재울림 예정.
    """
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute(
        Q("SELECT alarm_type, escalation_count FROM alarms WHERE id = ?"),
        (alarm_id,),
    )
    row = fetchone(cur)
    if not row:
        conn.close()
        return True
    atype, esc = (row["alarm_type"] or "").strip(), int(row["escalation_count"] or 0)
    esc += 1
    if atype == "wake_up" and esc < max_escalations:
        cur.execute(
            Q("UPDATE alarms SET escalation_count = ?, last_escalation_at = ? WHERE id = ?"),
            (esc, now_iso, alarm_id),
        )
        conn.commit()
        conn.close()
        return False
    cur.execute(
        Q("UPDATE alarms SET is_triggered = 1, escalation_count = ?, last_escalation_at = ? WHERE id = ?"),
        (esc, now_iso, alarm_id),
    )
    conn.commit()
    conn.close()
    return True


# ========== 몸무게 기록 (weight_logs) ==========

def add_weight_log(
    user_id: str,
    weight_kg: float,
    recorded_at: str | None = None,
    note: str | None = None,
) -> str:
    """몸무게 기록 추가."""
    conn = _get_conn()
    cur = conn.cursor()
    wid = str(uuid.uuid4())
    now = _now_iso()
    at = recorded_at or now
    cur.execute(
        Q("""INSERT INTO weight_logs (id, user_id, recorded_at, weight_kg, note, created_at)
           VALUES (?, ?, ?, ?, ?, ?)"""),
        (wid, user_id, at, float(weight_kg), note, now),
    )
    conn.commit()
    conn.close()
    return wid


def list_weight_logs(
    user_id: str = DEFAULT_USER,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 100,
) -> list[dict]:
    """몸무게 기록 조회."""
    conn = _get_conn()
    cur = conn.cursor()
    sql = "SELECT * FROM weight_logs WHERE user_id = ?"
    params = [user_id]
    if start_date:
        sql += " AND recorded_at >= ?"
        params.append(start_date)
    if end_date:
        sql += " AND recorded_at <= ?"
        params.append(end_date)
    sql += " ORDER BY recorded_at DESC LIMIT ?"
    params.append(limit)
    cur.execute(Q(sql), params)
    rows = fetchall(cur)
    conn.close()
    return rows


def get_today_weight_logs(user_id: str = DEFAULT_USER) -> list[dict]:
    """오늘 날짜의 몸무게 기록."""
    today = now_local().strftime("%Y-%m-%d")
    return list_weight_logs(user_id=user_id, start_date=today + "T00:00:00",
                            end_date=today + "T23:59:59", limit=10)


# ========== 물 기록 (water_logs) ==========

def add_water_log(user_id: str = DEFAULT_USER, recorded_at: str | None = None, amount_ml: int | None = None) -> str:
    """수분 기록. 기존 잔 단위 기록은 용량을 추정하지 않고 NULL로 보존한다."""
    if amount_ml is not None and (isinstance(amount_ml, bool) or not isinstance(amount_ml, int) or not 1 <= amount_ml <= 5000):
        raise ValueError("물 용량은 1~5000mL 정수여야 합니다.")
    conn = _get_conn()
    cur = conn.cursor()
    wid = str(uuid.uuid4())
    now = _now_iso()
    at = recorded_at or now
    cur.execute(
        Q("INSERT INTO water_logs (id, user_id, recorded_at, amount_ml, created_at) VALUES (?, ?, ?, ?, ?)"),
        (wid, user_id, at, amount_ml, now),
    )
    conn.commit()
    conn.close()
    return wid


def get_water_summary(user_id: str, start: str, end: str) -> dict:
    """[start, end) 범위의 실제 mL와 용량 없는 이전 잔 기록을 구분한다."""
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("""SELECT COUNT(*) AS records,
            COALESCE(SUM(amount_ml), 0) AS total_ml,
            COALESCE(SUM(CASE WHEN amount_ml IS NULL THEN 1 ELSE 0 END), 0) AS legacy_cups
            FROM water_logs WHERE user_id = ? AND recorded_at >= ? AND recorded_at < ?"""),
            (user_id, start, end))
        return fetchone(cur)
    finally:
        conn.close()


def get_today_water_summary(user_id: str = DEFAULT_USER) -> dict:
    from datetime import timedelta
    today = now_local().date()
    return get_water_summary(user_id, f"{today}T00:00:00", f"{today + timedelta(days=1)}T00:00:00")


def get_today_water_count(user_id: str = DEFAULT_USER) -> int:
    """오늘 기록된 물 잔 수."""
    today = now_local().strftime("%Y-%m-%d")
    start = today + "T00:00:00"
    end = today + "T23:59:59"
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute(
        Q("SELECT COUNT(*) FROM water_logs WHERE user_id = ? AND recorded_at >= ? AND recorded_at <= ?"),
        (user_id, start, end),
    )
    row = cur.fetchone()
    conn.close()
    # SQLite → tuple, PostgreSQL → tuple/RealDictRow
    if row is None:
        return 0
    return int(row[0] if not isinstance(row, dict) else list(row.values())[0])


# ========== 포맷 (GPT 전달용) ==========

def format_events_for_gpt(events: list) -> str:
    if not events:
        return "등록된 일정이 없습니다."
    lines = []
    for e in events:
        lines.append(
            f"- {e['start_at'][:16]} ~ {e['end_at'][:16]}: {e['title']}"
            + (f" ({e.get('location')})" if e.get("location") else "")
        )
    return "\n".join(lines)


def format_tasks_for_gpt(tasks: list) -> str:
    if not tasks:
        return "등록된 할일이 없습니다."
    lines = []
    for t in tasks:
        due = f" (마감: {t['due_at'][:16]})" if t.get("due_at") else ""
        lines.append(f"- {t['title']}{due}")
    return "\n".join(lines)
