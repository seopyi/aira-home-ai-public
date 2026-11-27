"""Durable, short home wake checks, linked to the existing daily practice.

Only a successfully spoken morning briefing starts a cycle. Its single alarm
row survives restarts; nothing backfills a cycle from an old morning delivery.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
import uuid

from aria_core.alarms.service import create_or_update_alarm
from aria_core.db.calendar import (
    delete_alarms, get_alarm, get_alarm_by_dedupe_key, list_alarms, update_alarm,
)
from aria_core.db.connection import Q, get_conn, transactional
from aria_core.db.goals import get_goal, list_goals
from aria_core.time_utils import now_local


def payload(alarm: dict) -> dict:
    try:
        value = json.loads(alarm.get("payload_json") or "{}")
        return value if isinstance(value, dict) else {}
    except (ValueError, TypeError):
        return {}


def is_followup(alarm: dict) -> bool:
    return alarm.get("alarm_type") == "goal_nudge" and payload(alarm).get("kind") == "wake_check"


def key(day: str) -> str:
    return f"wake-check:{day}"


def wake_goal(user_id: str) -> dict | None:
    return next((g for g in list_goals(user_id=user_id, status="active")
                 if g.get("source_ref") == "daily-check:wake"), None)


def next_time(start: datetime, after: datetime) -> datetime:
    boundary = start + timedelta(minutes=30)
    return min(after + timedelta(minutes=5), boundary) if after < boundary else after + timedelta(minutes=10)


def stop(user_id: str, day: str | None = None) -> None:
    delete_alarms(user_id=user_id, dedupe_key=key(day or now_local().date().isoformat()))


@transactional
def discard(alarm: dict) -> None:
    row = get_alarm(str(alarm["id"]))
    if row and row.get("trigger_at") == alarm.get("trigger_at") and row.get("payload_json") == alarm.get("payload_json"):
        delete_alarms(user_id=str(row["user_id"]), dedupe_key=str(row["dedupe_key"]))


def current(alarm: dict) -> tuple[dict, dict] | None:
    """Re-read cancellation, snooze, source edits, practice and home state."""
    from aria_core.db.home_mode import get_home_mode
    from aria_core.notifications.routing import goal_channels, alarm_channels
    row = get_alarm(str(alarm["id"]))
    if (not row or row.get("is_triggered") or row.get("trigger_at") != alarm.get("trigger_at")
            or row.get("payload_json") != alarm.get("payload_json")):
        return None
    data = payload(row)
    owner = str(row["user_id"])
    today = now_local().date().isoformat()
    goal = get_goal(str(data.get("goal_id") or ""), user_id=owner)
    if (not is_followup(row) or data.get("day") != today or not goal
            or goal.get("source_ref") != "daily-check:wake" or goal.get("status") != "active"
            or not goal.get("reminder_enabled")
            or goal["practice_summary"]["today_status"]):
        return None
    presence = get_home_mode(owner)
    if presence["mode"] != "home" or str(presence.get("updated_at") or "") > data["started_at"]:
        return None
    if data.get("dated"):
        source = get_alarm(str(data.get("source_alarm_id") or ""))
        if (not source or source.get("trigger_at") != data.get("started_at")
                or not alarm_channels(source, presence["mode"])[0]):
            return None
    else:
        from aria_core.db.daily_plan import has_wake_override
        if (not goal_channels(goal, presence["mode"])[0]
                or goal.get("preferred_time") != data.get("preferred_time")
                or (goal.get("reminder_weekdays") or []) != data.get("weekdays")
                or has_wake_override(owner, today)):
            return None
    if ((goal.get("starts_on") and today < goal["starts_on"])
            or (goal.get("ends_on") and today > goal["ends_on"])):
        return None
    return row, goal


@transactional
def start(goal: dict, source: dict, *, dated: bool = False) -> None:
    owner = str(goal["user_id"])
    today = now_local().date().isoformat()
    started = str(source["trigger_at"])
    if started[:10] != today or get_alarm_by_dedupe_key(owner, key(today), include_triggered=True):
        return
    # The regular goal alarm is immediately moved to tomorrow after delivery;
    # its original trigger is retained in this payload, not read from that row.
    data = {"kind": "wake_check", "route": "goals", "action": "open_goals",
            "goal_id": str(goal["id"]), "day": today, "started_at": started,
            "source_alarm_id": str(source["id"]), "dated": dated,
            "preferred_time": goal.get("preferred_time"), "weekdays": goal.get("reminder_weekdays") or []}
    due = next_time(datetime.fromisoformat(started), datetime.fromisoformat(started))
    if due <= now_local():
        due = next_time(datetime.fromisoformat(started), now_local())
    identity = create_or_update_alarm(user_id=owner, trigger_at=due.isoformat(timespec="seconds"),
        title="기상 확인", alarm_type="goal_nudge", delivery_mode="notification", priority=1,
        source_text="wake_check", dedupe_key=key(today), payload=data)
    row = get_alarm(identity)
    if not current(row):
        stop(owner, today)


@transactional
def advance(alarm: dict) -> None:
    if not current(alarm):
        return
    start_at = datetime.fromisoformat(payload(alarm)["started_at"])
    due = next_time(start_at, datetime.fromisoformat(alarm["trigger_at"]))
    if due <= now_local():
        due = next_time(start_at, now_local())
    if due.date() != start_at.date():
        stop(str(alarm["user_id"]), start_at.date().isoformat())
    else:
        update_alarm(alarm["id"], trigger_at=due.isoformat(timespec="seconds"))


@transactional
def snooze(user_id: str, minutes: int = 10) -> str | None:
    row = get_alarm_by_dedupe_key(user_id, key(now_local().date().isoformat()))
    if not row or not current(row):
        return None
    due = now_local() + timedelta(minutes=minutes)
    if due.date().isoformat() != payload(row)["day"]:
        return None
    update_alarm(row["id"], trigger_at=due.isoformat(timespec="seconds"))
    return due.strftime("%H:%M")


def reconcile(goal: dict) -> None:
    """Practice/settings writes also cancel a pending repeat immediately."""
    if goal.get("source_ref") != "daily-check:wake":
        return
    for row in list_alarms(user_id=str(goal["user_id"]), alarm_type="goal_nudge"):
        if is_followup(row) and not current(row):
            discard(row)


@transactional
def confirm(user_id: str, *, at: datetime, note: str) -> tuple[dict | None, bool]:
    """Spoken 'I'm up' checks the same practice and keeps its first timestamp."""
    from aria_core.db.goals import add_checkin
    from aria_core.db.sleep_log import get_open_session, record_wake
    goal = wake_goal(user_id)
    day = at.date().isoformat()
    if goal and ((goal.get("starts_on") and day < goal["starts_on"])
                 or (goal.get("ends_on") and day > goal["ends_on"])):
        goal = None
    if goal and goal["practice_summary"]["today_status"] == "practice" and not get_open_session(user_id):
        from aria_core.db.sleep_log import list_sleep_timeline
        if not any(row['kind'] == 'wake' for row in list_sleep_timeline(user_id, at.date())):
            # A pre-update button check may have no sleep-side counterpart.
            # Repair it when the user explicitly reports waking again.
            stamp = goal['practice_summary'].get('today_performed_at') or goal['practice_summary'].get('today_checked_at')
            recorded = record_wake(user_id=user_id, wake_at=stamp or at.isoformat(timespec="seconds"), note=note)
            stop(user_id)
            return recorded, True
        stop(user_id)
        return None, False
    recorded = record_wake(user_id=user_id, wake_at=at.isoformat(timespec="seconds"), note=note)
    if goal:
        add_checkin(str(goal["id"]), user_id=user_id, event_type="practice")
    stop(user_id)
    return recorded, True


@transactional
def sync_report(user_id: str, day: str, *, checked_at: str | None = None) -> bool:
    """Project the day's first actual wake into the existing daily practice.

    Later naps do not move the morning wake. Corrections re-read the source
    records. The submission timestamp and notes survive a corrected clock.
    """
    from aria_core.db.sleep_log import list_sleep_timeline
    from aria_core.db.goals import _next_reminder_at, update_goal
    goal = wake_goal(user_id)
    if not goal or (goal.get("starts_on") and day < goal["starts_on"]) or (goal.get("ends_on") and day > goal["ends_on"]):
        return False
    entries = [row for row in list_sleep_timeline(user_id, datetime.fromisoformat(day).date()) if row["kind"] == "wake"]
    if not entries:
        return False
    actual = entries[0]["recorded_at"]
    if actual > now_local().isoformat(timespec="seconds"):
        return False
    stamp = checked_at or now_local().isoformat(timespec="seconds")
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("SELECT event_type, performed_at FROM goal_checkins WHERE goal_id = ? AND user_id = ? AND recorded_on = ? AND event_type IN ('practice', 'rest')"), (goal["id"], user_id, day))
        before = cur.fetchone()
        changed = not before or before[0] != "practice" or before[1] != actual
        cur.execute(Q("""INSERT INTO goal_checkins
            (id, goal_id, user_id, event_type, recorded_on, checked_at, performed_at, created_at)
            VALUES (?, ?, ?, 'practice', ?, ?, ?, ?)
            ON CONFLICT (goal_id, user_id, recorded_on)
            WHERE event_type IN ('practice', 'rest') AND recorded_on IS NOT NULL
            DO UPDATE SET event_type = 'practice', performed_at = excluded.performed_at,
                checked_at = CASE WHEN goal_checkins.event_type = 'rest' THEN excluded.checked_at
                                  ELSE goal_checkins.checked_at END"""),
            (str(uuid.uuid4()), goal["id"], user_id, day, stamp, actual, stamp))
        conn.commit()
    finally:
        conn.close()
    if day == now_local().date().isoformat():
        stop(user_id, day)
        delete_alarms(user_id=user_id, dedupe_key=f"day-plan:wake:{day}")
        changes = {"pending_checkin_at": None}
        if goal.get("reminder_enabled"):
            changes["next_reminder_at"] = _next_reminder_at(
                interval_days=int(goal.get("reminder_interval_days") or 3), preferred_time=goal["preferred_time"],
                weekdays=goal.get("reminder_weekdays"), skip_today=True,
                starts_on=goal.get("starts_on"), ends_on=goal.get("ends_on"))
        update_goal(str(goal["id"]), user_id=user_id, **changes)
    return changed


@transactional
def ensure_record_from_check(user_id: str, *, at: datetime) -> dict:
    """A wake button means 'I woke up'; reuse an earlier stated wake clock."""
    from aria_core.db.sleep_log import get_open_session, list_sleep_timeline, record_wake
    entries = [row for row in list_sleep_timeline(user_id, at.date()) if row["kind"] == "wake"]
    if entries and not get_open_session(user_id):
        sync_report(user_id, at.date().isoformat(), checked_at=at.isoformat(timespec="seconds"))
        return entries[0]
    return record_wake(user_id, wake_at=at.isoformat(timespec="seconds"), note="꾸준히 기상 체크")
