"""Opt-in goal tracking shared by voice, web, and mobile clients."""
from __future__ import annotations

import json
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from typing import Any

from aria_core.db.connection import Q, fetchall, fetchone, get_conn, now_iso, transactional, atomic
from aria_core.time_utils import APP_TIMEZONE, now_local

DEFAULT_USER = "default"
VALID_STATUSES = {"active", "paused", "completed", "archived"}
VALID_SOURCES = {"conversation", "ios", "android", "website", "obsidian", "api"}
VALID_DELIVERY_MODES = {"auto", "notification", "home_voice", "both"}


def _safe_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.astimezone(APP_TIMEZONE).replace(tzinfo=None) if parsed.tzinfo else parsed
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


def _weekdays(value: Any) -> list[int]:
    if isinstance(value, str):
        value = json.loads(value)
    if value is None:
        return []
    if not isinstance(value, list) or any(type(day) is not int or day not in range(7) for day in value):
        raise ValueError("알림 요일은 월요일(0)부터 일요일(6) 사이에서 골라 주세요.")
    return sorted(set(value))


def _supplement_names(value: Any) -> list[str]:
    if isinstance(value, str):
        value = json.loads(value)
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 30:
        raise ValueError("영양제는 30개까지 추가할 수 있어요.")
    result: list[str] = []
    for name in value:
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 80 or "\n" in name or "\r" in name:
            raise ValueError("영양제 이름은 한 줄로 1~80자까지 적어 주세요.")
        clean = name.strip()
        if clean not in result:
            result.append(clean)
    return result


def _next_reminder_at(*, interval_days: int, preferred_time: str, base: datetime | None = None,
                      weekdays: list[int] | None = None, skip_today: bool = False,
                      starts_on: str | None = None, ends_on: str | None = None) -> str | None:
    base = base or now_local()
    if starts_on and base.date().isoformat() < starts_on:
        base = datetime.fromisoformat(starts_on) - timedelta(seconds=1)
        skip_today = False
    hour, minute = map(int, _safe_preferred_time(preferred_time).split(":"))
    if weekdays:
        for offset in range(8):
            candidate = (base + timedelta(days=offset)).replace(hour=hour, minute=minute, second=0, microsecond=0)
            if candidate > base and candidate.weekday() in weekdays and (not skip_today or offset > 0):
                return candidate.isoformat(timespec="seconds") if not ends_on or candidate.date().isoformat() <= ends_on else None
    candidate = (base + timedelta(days=_safe_interval(interval_days))).replace(
        hour=hour,
        minute=minute,
        second=0,
        microsecond=0,
    )
    return candidate.isoformat(timespec="seconds") if not ends_on or candidate.date().isoformat() <= ends_on else None


def _validate_period(starts_on: str | None, ends_on: str | None) -> None:
    for value in (starts_on, ends_on):
        if value is not None:
            date.fromisoformat(value)
    if starts_on and ends_on and starts_on > ends_on:
        raise ValueError("종료일은 시작일 이후로 선택해 주세요.")


def _decorate_goals(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Count explicit practice days only. A missing report is never a failure."""
    if not rows:
        return rows
    owner = rows[0]["user_id"]
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(Q("SELECT goal_id, event_type, recorded_on, note, created_at, checked_at, performed_at FROM goal_checkins WHERE user_id = ? ORDER BY created_at"), (owner,))
    records = fetchall(cur)
    conn.close()
    by_goal: dict[str, list[dict]] = {}
    for record in records:
        by_goal.setdefault(record["goal_id"], []).append(record)
    today = now_local().date()
    month = today.strftime("%Y-%m")
    week_start = today - timedelta(days=today.weekday())
    for row in rows:
        row["reminder_weekdays"] = _weekdays(row.get("reminder_weekdays"))
        row["supplement_names"] = _supplement_names(row.get("supplement_names"))
        days: dict[str, dict] = {}
        for record in by_goal.get(row["id"], []):
            if record["event_type"] not in {"practice", "rest"}:
                continue
            stamp = _safe_datetime(record.get("recorded_on") or record.get("created_at"))
            if stamp is None or stamp.date() > today:
                continue
            day = stamp.date().isoformat()
            if days.get(day, {}).get("status") == "practice" and record["event_type"] == "rest":
                continue
            days[day] = {"date": day, "status": record["event_type"], "note": record.get("note"),
                         "checked_at": record.get("checked_at"), "performed_at": record.get("performed_at")}
        practiced = sorted(day for day, entry in days.items() if entry["status"] == "practice")
        current = days.get(today.isoformat(), {})
        month_count = sum(day.startswith(month) for day in practiced)
        this_week = any(day >= week_start.isoformat() for day in practiced)
        last_week = any((week_start - timedelta(days=7)).isoformat() <= day < week_start.isoformat() for day in practiced)
        message = "하고 싶은 날, 한 번씩 남겨 보세요."
        if current.get("status") == "practice":
            previous = [day for day in practiced if day < today.isoformat()]
            returning = previous and (today - datetime.fromisoformat(previous[-1]).date()).days >= 3
            message = "다시 다녀왔네요. 오늘 기록도 남겨둘게요." if returning else "오늘도 나를 위한 하루를 쌓았어요."
        elif current.get("status") == "rest":
            message = "오늘은 편하게 쉬어요. 쌓아온 날들은 그대로 있어요."
        elif this_week and last_week:
            message = "지난주에도 이번 주에도 이어가고 있어요."
        elif month_count:
            message = f"이번 달 {month_count}일, 나를 위한 시간을 남겼어요."
        row["practice_summary"] = {
            "today": today.isoformat(), "month": month, "month_days": month_count,
            "total_days": len(practiced), "last_practiced_on": practiced[-1] if practiced else None,
            "today_status": current.get("status"), "today_note": current.get("note"),
            "today_checked_at": current.get("checked_at"),
            "today_performed_at": current.get("performed_at"),
            "days": [entry for day, entry in sorted(days.items()) if day.startswith(month)],
            "encouragement": message,
        }
    return rows


def _sync_reminder_safely(goal_id: str) -> None:
    try:
        from aria_core.goals.service import sync_goal_reminder

        sync_goal_reminder(goal_id)
    except Exception:
        # Goal persistence must not fail just because notification delivery is unavailable.
        pass


@contextmanager
def goal_delivery_slot(goal_id: str):
    """Claim a short lease without keeping a DB transaction open during audio."""
    token = str(uuid.uuid4())
    stamp = now_local()
    with atomic():
        conn = get_conn()
        cur = conn.cursor()
        cur.execute(Q("""INSERT INTO goal_delivery_claims (goal_id, token, claimed_at)
            VALUES (?, ?, ?) ON CONFLICT (goal_id) DO UPDATE
            SET token = excluded.token, claimed_at = excluded.claimed_at
            WHERE goal_delivery_claims.claimed_at <= ?"""),
            (goal_id, token, stamp.isoformat(timespec="seconds"),
             (stamp - timedelta(minutes=5)).isoformat(timespec="seconds")))
        claimed = cur.rowcount == 1
        conn.close()
    try:
        yield claimed
    finally:
        if claimed:
            conn = get_conn()
            try:
                cur = conn.cursor()
                cur.execute(Q("DELETE FROM goal_delivery_claims WHERE goal_id = ? AND token = ?"), (goal_id, token))
                conn.commit()
            finally:
                conn.close()


def add_goal(
    *,
    user_id: str = DEFAULT_USER,
    title: str,
    description: str | None = None,
    supplement_names: list[str] | None = None,
    source: str = "conversation",
    source_ref: str | None = None,
    target_at: str | None = None,
    reminder_enabled: bool = False,
    reminder_interval_days: int = 3,
    preferred_time: str = "19:00",
    next_reminder_at: str | None = None,
    reminder_delivery_mode: str = "notification",
    reminder_weekdays: list[int] | None = None,
    starts_on: str | None = None,
    ends_on: str | None = None,
    reminder_kind: str = "gentle",
) -> str:
    clean_title = str(title or "").strip()
    if not clean_title:
        raise ValueError("goal title is required")
    if reminder_delivery_mode not in VALID_DELIVERY_MODES:
        raise ValueError("목표 확인 방식을 선택해 주세요.")
    weekdays = _weekdays(reminder_weekdays)
    names = _supplement_names(supplement_names)
    _validate_period(starts_on, ends_on)
    if reminder_kind not in {"gentle", "scheduled"}:
        raise ValueError("알림 종류를 확인해 주세요.")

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
                reminder_weekdays=weekdays,
                starts_on=starts_on, ends_on=ends_on, reminder_kind=reminder_kind,
                **({"supplement_names": names} if supplement_names is not None else {}),
            )
            return str((updated or existing)["id"])

    interval = _safe_interval(reminder_interval_days)
    reminder_time = _safe_preferred_time(preferred_time)
    source_name = source if source in VALID_SOURCES else "api"
    parsed_next_at = _safe_datetime(next_reminder_at)
    next_at = parsed_next_at.isoformat(timespec="seconds") if parsed_next_at else None
    if reminder_enabled and (not _safe_datetime(next_at) or (starts_on and next_at[:10] < starts_on) or (ends_on and next_at[:10] > ends_on)):
        next_at = _next_reminder_at(interval_days=interval, preferred_time=reminder_time, weekdays=weekdays,
                                    starts_on=starts_on, ends_on=ends_on)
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
               preferred_time, next_reminder_at, reminder_delivery_mode, reminder_weekdays, created_at, updated_at,
               starts_on, ends_on, reminder_kind, supplement_names
               ) VALUES (?, ?, ?, ?, ?, ?, ?, 'active', 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"""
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
            json.dumps(weekdays),
            timestamp,
            timestamp,
            starts_on, ends_on, reminder_kind,
            json.dumps(names, ensure_ascii=False),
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
    return _decorate_goals([row])[0] if row else None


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
    return _decorate_goals(rows)


def update_goal(goal_id: str, *, user_id: str | None = None, **changes: Any) -> dict[str, Any] | None:
    existing = get_goal(goal_id, user_id=user_id)
    if not existing:
        return None

    allowed = {
        "title",
        "description",
        "supplement_names",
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
        "reminder_weekdays",
        "starts_on", "ends_on", "reminder_kind",
    }
    values = {key: value for key, value in changes.items() if key in allowed}
    starts_on = values.get("starts_on", existing.get("starts_on"))
    ends_on = values.get("ends_on", existing.get("ends_on"))
    _validate_period(starts_on, ends_on)
    if values.get("reminder_kind", existing.get("reminder_kind", "gentle")) not in {"gentle", "scheduled"}:
        raise ValueError("알림 종류를 확인해 주세요.")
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
    if "reminder_weekdays" in values:
        values["reminder_weekdays"] = _weekdays(values["reminder_weekdays"])
    if "supplement_names" in values:
        values["supplement_names"] = _supplement_names(values["supplement_names"])
    if "next_reminder_at" in values:
        parsed_next_at = _safe_datetime(values["next_reminder_at"])
        values["next_reminder_at"] = parsed_next_at.isoformat(timespec="seconds") if parsed_next_at else None
    if any(key in values and values[key]!=existing.get(key) for key in ("preferred_time","reminder_interval_days","reminder_delivery_mode","reminder_weekdays")):
        values["pending_checkin_at"]=None
    if values.get("reminder_delivery_mode",existing.get("reminder_delivery_mode")) not in VALID_DELIVERY_MODES:
        raise ValueError("목표 확인 방식을 선택해 주세요.")

    resulting_enabled = bool(values.get("reminder_enabled", existing.get("reminder_enabled")))
    interval = int(values.get("reminder_interval_days", existing.get("reminder_interval_days") or 3))
    preferred = str(values.get("preferred_time", existing.get("preferred_time") or "19:00"))
    weekdays = values.get("reminder_weekdays", existing.get("reminder_weekdays") or [])
    skip_today = bool(existing["practice_summary"]["today_status"])
    if not resulting_enabled:
        values["next_reminder_at"] = None
    elif (not _safe_datetime(values.get("next_reminder_at", existing.get("next_reminder_at")))
          or any(key in values and values[key]!=existing.get(key) for key in ("preferred_time","reminder_interval_days","reminder_weekdays","starts_on","ends_on"))
          or ("reminder_enabled" in values and not existing.get("reminder_enabled"))):
        values["next_reminder_at"] = _next_reminder_at(
            interval_days=interval,
            preferred_time=preferred,
            weekdays=weekdays, skip_today=skip_today, starts_on=starts_on, ends_on=ends_on,
        )

    status = str(values.get("status", existing.get("status") or "active"))
    if not resulting_enabled or status!="active":values["pending_checkin_at"]=None
    progress = int(values.get("progress_percent", existing.get("progress_percent") or 0))
    if status == "completed" or (progress >= 100 and status != "archived"):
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
                weekdays=weekdays, skip_today=skip_today, starts_on=starts_on, ends_on=ends_on,
            )

    if not values:
        return existing
    values["updated_at"] = now_iso()
    if "reminder_weekdays" in values:
        values["reminder_weekdays"] = json.dumps(values["reminder_weekdays"])
    if "supplement_names" in values:
        values["supplement_names"] = json.dumps(values["supplement_names"], ensure_ascii=False)
    assignments = ", ".join(f"{key} = ?" for key in values)
    params = list(values.values()) + [goal_id]
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(Q(f"UPDATE tracked_goals SET {assignments} WHERE id = ?"), params)
    conn.commit()
    conn.close()
    _sync_reminder_safely(goal_id)
    return get_goal(goal_id, user_id=user_id)


@transactional
def add_checkin(
    goal_id: str,
    *,
    user_id: str = DEFAULT_USER,
    note: str | None = None,
    progress_percent: int | None = None,
    event_type: str = "checkin",
    recorded_on: str | None = None,
) -> dict[str, Any] | None:
    goal = get_goal(goal_id, user_id=user_id)
    if not goal:
        return None
    if event_type not in {"practice", "rest", "checkin", "completed"}:
        raise ValueError("기록 종류를 확인해 주세요.")
    if event_type in {"practice", "rest"} and goal.get("status") in {"archived", "completed"}:
        raise ValueError("남겨둔 실천에는 새 기록을 추가할 수 없어요.")
    if event_type in {"practice", "rest"} and (
        (goal.get("starts_on") and now_local().date().isoformat() < goal["starts_on"])
        or (goal.get("ends_on") and now_local().date().isoformat() > goal["ends_on"])
    ):
        raise ValueError("계획 기간 안에서 오늘의 실천을 기록해 주세요.")
    if recorded_on is not None and recorded_on != now_local().date().isoformat():
        raise ValueError("지난 알림이에요. 꾸준히 탭에서 오늘의 실천을 남겨 주세요.")
    progress = _safe_progress(progress_percent) if progress_percent is not None else None
    conn = get_conn()
    cur = conn.cursor()
    if event_type in {"practice", "rest"}:
        cur.execute(Q("""INSERT INTO goal_checkins
            (id, goal_id, user_id, note, progress_percent, event_type, recorded_on, created_at, checked_at)
            VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?)
            ON CONFLICT (goal_id, user_id, recorded_on)
            WHERE event_type IN ('practice', 'rest') AND recorded_on IS NOT NULL
            DO UPDATE SET
                checked_at = CASE WHEN goal_checkins.event_type = 'rest' AND excluded.event_type = 'practice'
                             THEN excluded.checked_at ELSE goal_checkins.checked_at END,
                event_type = CASE WHEN goal_checkins.event_type = 'practice' THEN 'practice' ELSE excluded.event_type END,
                note = CASE WHEN goal_checkins.event_type = 'practice' AND excluded.event_type = 'rest'
                       THEN goal_checkins.note
                       WHEN goal_checkins.event_type = 'rest' AND excluded.event_type = 'practice'
                       THEN excluded.note
                       ELSE COALESCE(excluded.note, goal_checkins.note) END
            """), (str(uuid.uuid4()), goal_id, user_id, note, event_type, now_local().date().isoformat(), now_iso(),
                    now_local().isoformat(timespec="seconds")))
    else:
        cur.execute(
            Q("""INSERT INTO goal_checkins
                   (id, goal_id, user_id, note, progress_percent, event_type, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)"""),
            (str(uuid.uuid4()), goal_id, user_id, note, progress, event_type, now_iso()),
        )
    conn.commit()
    conn.close()
    changes: dict[str, Any] = {"pending_checkin_at":None}
    if goal.get("source_ref") == "daily-check:wake" and event_type == "practice":
        from aria_core.goals.wake import ensure_record_from_check
        ensure_record_from_check(user_id, at=now_local())
    if goal.get("source_ref") == "daily-check:wake" and event_type in {"practice", "rest"}:
        from aria_core.db.calendar import delete_alarms
        from aria_core.goals.wake import stop
        stop(user_id)
        delete_alarms(user_id=user_id, dedupe_key=f"day-plan:wake:{now_local().date().isoformat()}")
    if goal.get("reminder_enabled"):
        changes["next_reminder_at"] = _next_reminder_at(
            interval_days=int(goal.get("reminder_interval_days") or 3),
            preferred_time=str(goal.get("preferred_time") or "19:00"),
            weekdays=goal.get("reminder_weekdays"), skip_today=True,
            starts_on=goal.get("starts_on"), ends_on=goal.get("ends_on"))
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
        weekdays=goal.get("reminder_weekdays"), skip_today=True,
        starts_on=goal.get("starts_on"), ends_on=goal.get("ends_on"),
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
