from __future__ import annotations

from datetime import datetime
from typing import Any

from .bootstrap import ensure_pc_assistant_on_path

ensure_pc_assistant_on_path()

from db.calendar import list_events, list_pending_alarms, list_tasks  # noqa: E402
from db.sleep_log import get_sleep_stats  # noqa: E402
from time_utils import now_iso, now_local  # noqa: E402


def _safe_parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except Exception:
        return None


def build_today_schedule_snapshot(user_id: str = "default") -> dict[str, Any]:
    now = now_local()
    today_start = now.strftime("%Y-%m-%dT00:00:00")
    today_end = now.strftime("%Y-%m-%dT23:59:59")

    events = list_events(user_id=user_id, start_date=today_start, end_date=today_end)
    tasks = list_tasks(user_id=user_id, include_completed=False)
    alarms = list_pending_alarms(now_iso=now_iso(), user_id=user_id)
    sleep_stats = get_sleep_stats(user_id=user_id, days=7)

    future_events = []
    for event in events:
        start_dt = _safe_parse_iso(event.get("start_at"))
        if start_dt and start_dt >= now:
            future_events.append(event)

    next_event = future_events[0] if future_events else None
    next_alarm = alarms[0] if alarms else None

    due_today = []
    overdue_tasks = []
    for task in tasks:
        due_dt = _safe_parse_iso(task.get("due_at"))
        if not due_dt:
            continue
        if due_dt.date() == now.date():
            due_today.append(task)
        elif due_dt < now:
            overdue_tasks.append(task)

    return {
        "generated_at": now_iso(),
        "date": now.strftime("%Y-%m-%d"),
        "event_count": len(events),
        "task_count": len(tasks),
        "alarm_count": len(alarms),
        "due_today_count": len(due_today),
        "overdue_task_count": len(overdue_tasks),
        "next_event": next_event,
        "next_alarm": next_alarm,
        "today_events": events,
        "due_today_tasks": due_today,
        "overdue_tasks": overdue_tasks,
        "pending_alarms": alarms,
        "sleep_stats": sleep_stats,
    }
