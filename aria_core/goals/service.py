"""Create exactly one opt-in reminder alarm per tracked goal."""
from __future__ import annotations

import json
from typing import Any

from aria_core.alarms.service import create_or_update_alarm
from aria_core.db.calendar import delete_alarms
from aria_core.db.goals import get_goal, list_goals, resume_elapsed_pauses


def goal_reminder_key(goal_id: str) -> str:
    return f"goal_nudge:{goal_id}"


def sync_goal_reminder(goal_id: str) -> str | None:
    goal = get_goal(goal_id)
    key = goal_reminder_key(goal_id)
    if not goal:
        return None

    if (
        goal.get("status") != "active"
        or not goal.get("reminder_enabled")
        or not goal.get("next_reminder_at")
    ):
        delete_alarms(user_id=str(goal.get("user_id") or "default"), dedupe_key=key)
        return None

    title = str(goal.get("title") or "목표")
    return create_or_update_alarm(
        user_id=str(goal.get("user_id") or "default"),
        trigger_at=str(goal["next_reminder_at"]),
        title=f"목표 확인: {title}",
        alarm_type="goal_nudge",
        delivery_mode="notification",
        priority=1,
        reason=f"사용자가 직접 챙겨 달라고 설정한 목표: {title}",
        source_text="goal_reminder_sync",
        dedupe_key=key,
        payload={
            "route": "goals",
            "kind": "goal_nudge",
            "goal_id": goal_id,
            "goal_title": title,
            "goal_delivery_mode": goal.get("reminder_delivery_mode") or "notification",
        },
    )


def ensure_goal_reminders(*, user_id: str = "default") -> dict[str, Any]:
    resumed = resume_elapsed_pauses(user_id=user_id)
    synced: list[str] = []
    for goal in list_goals(user_id=user_id, status="active"):
        if not goal.get("reminder_enabled"):
            continue
        alarm_id = sync_goal_reminder(str(goal["id"]))
        if alarm_id:
            synced.append(alarm_id)
    return {"resumed_count": resumed, "synced_count": len(synced), "alarm_ids": synced}


def goal_id_from_alarm(alarm: dict[str, Any]) -> str | None:
    try:
        payload = json.loads(str(alarm.get("payload_json") or "{}"))
    except (TypeError, ValueError):
        return None
    goal_id = str(payload.get("goal_id") or "").strip()
    return goal_id or None
