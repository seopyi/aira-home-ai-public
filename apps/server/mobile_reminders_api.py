"""Upcoming phone reminders; read-only and scoped to the selected user."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Query

from aria_core.db.calendar import list_alarms
from aria_core.db.goals import list_goals
from aria_core.goals.service import goal_nudge_message
from aria_core.db.home_mode import get_home_mode
from aria_core.notifications.routing import alarm_channels, goal_channels
from aria_core.time_utils import now_local

router = APIRouter()


@router.get("/mobile/reminders")
def mobile_reminders(user_id: str = "default", days: int = Query(default=7, ge=1, le=30)):
    now = now_local()
    mode = get_home_mode(user_id)["mode"]
    rows = list_alarms(user_id=user_id, start_date=now.isoformat(timespec="seconds"),
                       end_date=(now + timedelta(days=days)).isoformat(timespec="seconds"))
    reminders = []
    for alarm in rows:
        try:
            payload = json.loads(alarm.get("payload_json") or "{}")
        except (ValueError, TypeError):
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        kind = alarm.get("alarm_type") or "reminder"
        day = alarm["trigger_at"][:10]
        if kind == "goal_nudge":
            continue  # Derived from authoritative goal settings below, including stale due dates.
        _, mobile = alarm_channels(alarm, mode)
        follows_home_mode = alarm.get("delivery_mode") in {"auto", "alarm"}
        if not mobile:
            continue
        route = str(payload.get("route") or "today")
        message = str(payload.get("message") or alarm["title"])
        if kind == "wake_up":
            from aria_core.db.daily_plan import briefing
            message = "좋은 아침이에요. 일어날 시간이에요. " + briefing(user_id, day)
        reminders.append({
            "id": alarm["id"], "user_id": user_id, "trigger_at": alarm["trigger_at"],
            "title": "ARIA · " + alarm["title"],
            "body": message,
            "alarm_type": kind, "action": "open_" + route,
            "goal_id": str(payload.get("goal_id") or ""), "recorded_on": day,
            "follows_home_mode": follows_home_mode,
        })
    # Phone delivery has no server acknowledgment. Derive future occurrences
    # without falsely marking a push delivered or moving an interval's anchor.
    # Gentle goals reserve one occurrence; scheduled activities reserve the horizon.
    horizon = now + timedelta(days=days)
    for goal in list_goals(user_id=user_id, status="active"):
        if (not goal["reminder_enabled"]
                or not goal.get("next_reminder_at")
                or not goal_channels(goal, mode)[1]):
            continue
        weekdays = goal.get("reminder_weekdays") or []
        scheduled = goal.get("reminder_kind") == "scheduled"
        interval = max(1, int(goal.get("reminder_interval_days") or 3))
        next_day = date.fromisoformat(goal["next_reminder_at"][:10])
        for offset in range(days + 1):
            day = (now + timedelta(days=offset)).date()
            key = day.isoformat()
            if goal.get("source_ref") == "daily-check:wake":
                from aria_core.db.daily_plan import has_wake_override
                if has_wake_override(user_id, key):
                    continue
            if ((weekdays and day.weekday() not in weekdays)
                    or (not weekdays and (day - next_day).days % interval != 0)
                    or (goal.get("starts_on") and key < goal["starts_on"])
                    or (goal.get("ends_on") and key > goal["ends_on"])
                    or (offset == 0 and (goal["practice_summary"]["today_status"] or str(goal.get("last_reminded_at") or "")[:10] == key))):
                continue
            stamp = f"{key}T{goal['preferred_time']}:00"
            if not scheduled and day == next_day:
                stamp = goal["next_reminder_at"]
            if stamp < goal["next_reminder_at"] or not now < datetime.fromisoformat(stamp) <= horizon:
                continue
            reminders.append({"id": f"practice:{goal['id']}:{key}", "user_id": user_id,
                "trigger_at": stamp, "title": "ARIA · " + goal["title"] if scheduled else "오늘의 작은 실천", "body": goal_nudge_message(goal, day=key),
                "alarm_type": "goal_nudge", "action": "open_goals", "goal_id": goal["id"],
                "recorded_on": key, "follows_home_mode": goal["reminder_delivery_mode"] == "auto"})
            if not scheduled:
                break
    reminders.sort(key=lambda row: (row["trigger_at"], row["id"]))
    return {"mode": mode, "reminders": reminders}
