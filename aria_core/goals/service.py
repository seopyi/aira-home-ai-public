"""Create exactly one opt-in reminder alarm per tracked goal."""
from __future__ import annotations

import json
import re
from typing import Any

from aria_core.alarms.service import create_or_update_alarm
from aria_core.db.calendar import delete_alarms
from aria_core.db.goals import get_goal, list_goals, resume_elapsed_pauses, update_goal, _next_reminder_at


def reports_full_supplement_bundle(goal: dict, text: str) -> bool:
    """A report of one item must not complete the user's entire bundle."""
    compact = re.sub(r"\s+", "", text)
    if re.search(r"만(?:먹|챙|복용)", compact):
        return False
    names = {re.sub(r"\s+", "", name) for name in goal.get("supplement_names", [])}
    mentioned = {name for name in names if name in compact}
    return not mentioned or mentioned == names


def goal_nudge_message(goal: dict, *, day: str | None = None) -> str:
    title = str(goal.get("title") or "나를 위한 일")
    if goal.get("source_ref") == "daily-check:wake":
        if day:
            from aria_core.db.daily_plan import briefing
            return "좋은 아침이에요. 일어날 시간이에요. " + briefing(str(goal["user_id"]), day)
        from aria_core.alarms.worker import build_morning_wakeup_script
        return build_morning_wakeup_script(str(goal["user_id"]))
    if goal.get("reminder_kind") == "scheduled":
        from aria_core.content.lifestyle_reset import reset_reminder_message
        # Free-form notes may contain informal prose, Markdown or old times.
        # Keep them in the detail screen instead of reading them as speech.
        return reset_reminder_message(goal) or f"'{title}', 시작할 시간이에요."
    return f"'{title}', 오늘 해보셨나요? 아직이라면 가볍게 시작해 볼까요?"


def defer_goal_reminder(goal: dict) -> None:
    update_goal(str(goal["id"]), user_id=str(goal["user_id"]), pending_checkin_at=None,
                next_reminder_at=_next_reminder_at(
                    interval_days=int(goal.get("reminder_interval_days") or 3),
                    preferred_time=str(goal.get("preferred_time") or "19:00"),
                    weekdays=goal.get("reminder_weekdays"), skip_today=True,
                    starts_on=goal.get("starts_on"), ends_on=goal.get("ends_on")))


def goal_reminder_key(goal_id: str) -> str:
    return f"goal_nudge:{goal_id}"


def sync_goal_reminder(goal_id: str) -> str | None:
    goal = get_goal(goal_id)
    key = goal_reminder_key(goal_id)
    if not goal:
        return None

    from aria_core.goals.wake import reconcile
    reconcile(goal)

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
        title=f"꾸준히: {title}",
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
            "message": goal_nudge_message(goal, day=str(goal["next_reminder_at"])[:10]),
            "action": "open_goals",
            "user_id": str(goal["user_id"]),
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
    if not isinstance(payload, dict):
        return None
    goal_id = str(payload.get("goal_id") or "").strip()
    return goal_id or None
