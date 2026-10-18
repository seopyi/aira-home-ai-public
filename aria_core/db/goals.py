"""Opt-in goal tracking shared by voice, web, and mobile clients."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from aria_core.db.connection import Q, fetchall, fetchone, get_conn, now_iso
from aria_core.time_utils import now_local

DEFAULT_USER = "default"
VALID_STATUSES = {"active", "paused", "completed", "archived"}
VALID_SOURCES = {"conversation", "ios", "android", "website", "obsidian", "api"}
VALID_DELIVERY_MODES = {"notification", "home_voice", "both"}


def _safe_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=None)
    except (TypeError, ValueError):
        return None


def _safe_interval(value: int | None) -> int:
    return max(1, min(int(value or 3), 30))


def _safe_progress(value: int | None) -> int:
    return max(0, min(int(value or 0), 100))


def _safe_preferred_time(value: str | None) -> str:
    raw = str(value or "19:00").strip()
    try:
        parsed = datetime.strptime(raw, "%H:%M")
    except ValueError:
        return "19:00"
    return parsed.strftime("%H:%M")


def _next_reminder_at(*, interval_days: int, preferred_time: str, base: datetime | None = None) -> str:
    base = base or now_local()
    hour, minute = map(int, _safe_preferred_time(preferred_time).split(":"))
    candidate = (base + timedelta(days=_safe_interval(interval_days))).replace(
        hour=hour,
        minute=minute,
        second=0,
        microsecond=0,
    )
    return candidate.isoformat(timespec="seconds")


def _sync_reminder_safely(goal_id: str) -> None:
    try:
        from aria_core.goals.service import sync_goal_reminder

        sync_goal_reminder(goal_id)
    except Exception:
        # Goal persistence must not fail just because notification delivery is unavailable.
        pass


def add_goal(
    *,
    user_id: str = DEFAULT_USER,
    title: str,
    description: str | None = None,
    source: str = "conversation",
    source_ref: str | None = None,
    target_at: str | None = None,
    reminder_enabled: bool = False,
    reminder_interval_days: int = 3,
    preferred_time: str = "19:00",
    next_reminder_at: str | None = None,
    reminder_delivery_mode: str = "notification",
) -> str:
    clean_title = str(title or "").strip()
    if not clean_title:
        raise ValueError("goal title is required")
    if reminder_delivery_mode not in VALID_DELIVERY_MODES:
        raise ValueError("목표 확인 방식을 선택해 주세요.")

    if source_ref:
        existing = get_goal_by_source_ref(
            user_id=user_id,
            source=source if source in VALID_SOURCES else "api",
            source_ref=source_ref,
        )
        if existing:
            updated = update_goal(
                str(existing["id"]),
                user_id=user_id,
                title=clean_title,
                description=description,
                target_at=target_at,
                reminder_enabled=reminder_enabled,
                reminder_interval_days=reminder_interval_days,
                preferred_time=preferred_time,
                next_reminder_at=next_reminder_at,
                reminder_delivery_mode=reminder_delivery_mode,
            )
            return str((updated or existing)["id"])

    interval = _safe_interval(reminder_interval_days)
    reminder_time = _safe_preferred_time(preferred_time)
    source_name = source if source in VALID_SOURCES else "api"
    next_at = next_reminder_at
    if reminder_enabled and not _safe_datetime(next_at):
        next_at = _next_reminder_at(interval_days=interval, preferred_time=reminder_time)
    if not reminder_enabled:
        next_at = None

    goal_id = str(uuid.uuid4())
    timestamp = now_iso()
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        Q(
            """INSERT INTO tracked_goals (
               id, user_id, title, description, source, source_ref, target_at,
               status, progress_percent, reminder_enabled, reminder_interval_days,
               preferred_time, next_reminder_at, reminder_delivery_mode, created_at, updated_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, 'active', 0, ?, ?, ?, ?, ?, ?, ?)"""
        ),
        (
            goal_id,
            user_id,
            clean_title,
            description,
            source_name,
            source_ref,
            target_at,
            int(bool(reminder_enabled)),
            interval,
            reminder_time,
            next_at,
            reminder_delivery_mode,
            timestamp,
            timestamp,
        ),
    )
    conn.commit()
    conn.close()
    if reminder_enabled:
        _sync_reminder_safely(goal_id)
    return goal_id


def get_goal(goal_id: str, *, user_id: str | None = None) -> dict[str, Any] | None:
    conn = get_conn()
    cur = conn.cursor()
    sql = "SELECT * FROM tracked_goals WHERE id = ?"
    params: list[Any] = [goal_id]
    if user_id:
        sql += " AND user_id = ?"
        params.append(user_id)
    cur.execute(Q(sql), params)
    row = fetchone(cur)
    conn.close()
    return row


def get_goal_by_source_ref(*, user_id: str, source: str, source_ref: str) -> dict[str, Any] | None:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        Q(
            """SELECT * FROM tracked_goals
               WHERE user_id = ? AND source = ? AND source_ref = ?"""
        ),
        (user_id, source, source_ref),
    )
    row = fetchone(cur)
    conn.close()
    return row


def list_goals(
    *,
    user_id: str = DEFAULT_USER,
    status: str | None = "active",
    include_archived: bool = False,
) -> list[dict[str, Any]]:
    conn = get_conn()
    cur = conn.cursor()
    sql = "SELECT * FROM tracked_goals WHERE user_id = ?"
    params: list[Any] = [user_id]
    if status:
        sql += " AND status = ?"
        params.append(status)
    elif not include_archived:
        sql += " AND status != 'archived'"
    sql += " ORDER BY CASE status WHEN 'active' THEN 0 WHEN 'paused' THEN 1 ELSE 2 END, target_at IS NULL, target_at, created_at DESC"
    cur.execute(Q(sql), params)
    rows = fetchall(cur)
    conn.close()
    return rows


def update_goal(goal_id: str, *, user_id: str | None = None, **changes: Any) -> dict[str, Any] | None:
    existing = get_goal(goal_id, user_id=user_id)
    if not existing:
        return None

    allowed = {
        "title",
        "description",
        "source_ref",
        "target_at",
        "status",
        "progress_percent",
        "reminder_enabled",
        "reminder_interval_days",
        "preferred_time",
        "next_reminder_at",
        "paused_until",
        "reminder_delivery_mode",
        "pending_checkin_at",
    }
    values = {key: value for key, value in changes.items() if key in allowed}
    if "title" in values:
        values["title"] = str(values["title"] or "").strip()
        if not values["title"]:
            raise ValueError("goal title is required")
    if "status" in values and values["status"] not in VALID_STATUSES:
        raise ValueError("unsupported goal status")
    if "progress_percent" in values:
        values["progress_percent"] = _safe_progress(values["progress_percent"])
    if "reminder_enabled" in values:
        values["reminder_enabled"] = int(bool(values["reminder_enabled"]))
    if "reminder_interval_days" in values:
        values["reminder_interval_days"] = _safe_interval(values["reminder_interval_days"])
    if "preferred_time" in values:
        values["preferred_time"] = _safe_preferred_time(values["preferred_time"])
    if any(key in values and values[key]!=existing.get(key) for key in ("preferred_time","reminder_interval_days","reminder_delivery_mode")):
        values["pending_checkin_at"]=None
    if values.get("reminder_delivery_mode",existing.get("reminder_delivery_mode")) not in VALID_DELIVERY_MODES:
        raise ValueError("목표 확인 방식을 선택해 주세요.")

    resulting_enabled = bool(values.get("reminder_enabled", existing.get("reminder_enabled")))
    interval = int(values.get("reminder_interval_days", existing.get("reminder_interval_days") or 3))
    preferred = str(values.get("preferred_time", existing.get("preferred_time") or "19:00"))
    if not resulting_enabled:
        values["next_reminder_at"] = None
    elif (not _safe_datetime(values.get("next_reminder_at", existing.get("next_reminder_at")))
          or any(key in values and values[key]!=existing.get(key) for key in ("preferred_time","reminder_interval_days"))
          or ("reminder_enabled" in values and not existing.get("reminder_enabled"))):
        values["next_reminder_at"] = _next_reminder_at(
            interval_days=interval,
            preferred_time=preferred,
        )

    status = str(values.get("status", existing.get("status") or "active"))
    if not resulting_enabled or status!="active":values["pending_checkin_at"]=None
    progress = int(values.get("progress_percent", existing.get("progress_percent") or 0))
    if status == "completed" or progress >= 100:
        values["status"] = "completed"
        values["progress_percent"] = 100
        values["completed_at"] = now_iso()
        values["pending_checkin_at"] = None
        values["reminder_enabled"] = 0
        values["next_reminder_at"] = None
    elif status == "active":
        values["paused_until"] = None
        next_value = _safe_datetime(values.get("next_reminder_at", existing.get("next_reminder_at")))
        if resulting_enabled and (next_value is None or next_value <= now_local()):
            values["next_reminder_at"] = _next_reminder_at(
                interval_days=interval,
                preferred_time=preferred,
            )

    if not values:
        return existing
    values["updated_at"] = now_iso()
    assignments = ", ".join(f"{key} = ?" for key in values)
    params = list(values.values()) + [goal_id]
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(Q(f"UPDATE tracked_goals SET {assignments} WHERE id = ?"), params)
    conn.commit()
    conn.close()
    _sync_reminder_safely(goal_id)
    return get_goal(goal_id, user_id=user_id)


def add_checkin(
    goal_id: str,
    *,
    user_id: str = DEFAULT_USER,
    note: str | None = None,
    progress_percent: int | None = None,
    event_type: str = "checkin",
) -> dict[str, Any] | None:
    goal = get_goal(goal_id, user_id=user_id)
    if not goal:
        return None
    progress = _safe_progress(progress_percent) if progress_percent is not None else None
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        Q(
            """INSERT INTO goal_checkins
               (id, goal_id, user_id, note, progress_percent, event_type, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)"""
        ),
        (str(uuid.uuid4()), goal_id, user_id, note, progress, event_type, now_iso()),
    )
    conn.commit()
    conn.close()
    changes: dict[str, Any] = {"pending_checkin_at":None}
    if goal.get("reminder_enabled"):
        changes["next_reminder_at"]=_next_reminder_at(interval_days=int(goal.get("reminder_interval_days") or 3),preferred_time=str(goal.get("preferred_time") or "19:00"))
    if progress is not None:
        changes["progress_percent"] = progress
    if progress == 100 or event_type == "completed":
        changes["status"] = "completed"
    if changes:
        return update_goal(goal_id, user_id=user_id, **changes)
    return get_goal(goal_id, user_id=user_id)


def request_checkin(goal_id: str, *, user_id: str, requested_at: str) -> None:
    conn=get_conn()
    try:
        cur=conn.cursor()
        cur.execute(Q("UPDATE tracked_goals SET pending_checkin_at = COALESCE(pending_checkin_at, ?) WHERE id = ? AND user_id = ? AND status = 'active' AND reminder_enabled = 1"),(requested_at,goal_id,user_id))
        conn.commit()
    finally:conn.close()


def list_checkins(goal_id: str, *, user_id: str = DEFAULT_USER, limit: int = 30) -> list[dict[str, Any]]:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        Q(
            """SELECT * FROM goal_checkins
               WHERE goal_id = ? AND user_id = ?
               ORDER BY created_at DESC LIMIT ?"""
        ),
        (goal_id, user_id, max(1, min(int(limit), 100))),
    )
    rows = fetchall(cur)
    conn.close()
    return rows


def mark_reminder_delivered(goal_id: str, *, delivered_at: str | None = None) -> dict[str, Any] | None:
    goal = get_goal(goal_id)
    if not goal or goal.get("status") != "active" or not goal.get("reminder_enabled"):
        return goal
    delivered_dt = _safe_datetime(delivered_at) or now_local()
    next_at = _next_reminder_at(
        interval_days=int(goal.get("reminder_interval_days") or 3),
        preferred_time=str(goal.get("preferred_time") or "19:00"),
        base=delivered_dt,
    )
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        Q(
            """UPDATE tracked_goals
               SET last_reminded_at = ?, next_reminder_at = ?, updated_at = ?
               WHERE id = ?"""
        ),
        (delivered_dt.isoformat(timespec="seconds"), next_at, now_iso(), goal_id),
    )
    conn.commit()
    conn.close()
    _sync_reminder_safely(goal_id)
    return get_goal(goal_id)


def resume_elapsed_pauses(*, user_id: str = DEFAULT_USER) -> int:
    now = now_iso()
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        Q(
            """UPDATE tracked_goals
               SET status = 'active', paused_until = NULL, updated_at = ?
               WHERE user_id = ? AND status = 'paused'
                 AND paused_until IS NOT NULL AND paused_until <= ?"""
        ),
        (now, user_id, now),
    )
    count = max(0, int(cur.rowcount or 0))
    conn.commit()
    conn.close()
    return count
