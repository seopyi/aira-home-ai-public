from __future__ import annotations

from datetime import datetime
from typing import Any

from .bootstrap import ensure_pc_assistant_on_path

ensure_pc_assistant_on_path()

from db.calendar import list_events, list_pending_alarms, list_tasks  # noqa: E402
from db.sleep_log import get_sleep_stats  # noqa: E402
from home_location import describe_current_home_location  # noqa: E402
from time_utils import now_iso, now_local  # noqa: E402
from weather_client import get_weather_report  # noqa: E402


def _safe_parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except Exception:
        return None


def _sort_by_start(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(events, key=lambda event: event.get("start_at") or "")


def _build_event_conflicts(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    conflicts: list[dict[str, Any]] = []
    ordered = _sort_by_start(events)
    for index, current in enumerate(ordered[:-1]):
        current_start = _safe_parse_iso(current.get("start_at"))
        current_end = _safe_parse_iso(current.get("end_at"))
        if not current_start or not current_end:
            continue

        for other in ordered[index + 1 :]:
            other_start = _safe_parse_iso(other.get("start_at"))
            other_end = _safe_parse_iso(other.get("end_at"))
            if not other_start or not other_end:
                continue
            if other_start >= current_end:
                break
            overlap_minutes = int((min(current_end, other_end) - other_start).total_seconds() // 60)
            conflicts.append(
                {
                    "first": current,
                    "second": other,
                    "overlap_minutes": max(1, overlap_minutes),
                }
            )
    return conflicts


def _hours_until(target_dt: datetime | None, *, base_dt: datetime) -> int:
    if not target_dt:
        return 0
    delta_seconds = (target_dt - base_dt).total_seconds()
    if delta_seconds <= 0:
        return 0
    return max(1, int((delta_seconds + 3599) // 3600))


def build_today_schedule_snapshot(user_id: str = "default") -> dict[str, Any]:
    now = now_local()
    today_start = now.strftime("%Y-%m-%dT00:00:00")
    today_end = now.strftime("%Y-%m-%dT23:59:59")

    events = _sort_by_start(list_events(user_id=user_id, start_date=today_start, end_date=today_end))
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

    conflict_items = _build_event_conflicts(events)
    weather_now = get_weather_report(hours_ahead=0)
    weather_later = get_weather_report(hours_ahead=3)
    next_event_weather = None
    if next_event and next_event.get("location"):
        next_event_weather = get_weather_report(
            hours_ahead=_hours_until(_safe_parse_iso(next_event.get("start_at")), base_dt=now),
            address=str(next_event.get("location") or "").strip() or None,
        )

    return {
        "generated_at": now_iso(),
        "date": now.strftime("%Y-%m-%d"),
        "event_count": len(events),
        "task_count": len(tasks),
        "alarm_count": len(alarms),
        "due_today_count": len(due_today),
        "overdue_task_count": len(overdue_tasks),
        "conflict_count": len(conflict_items),
        "home_location": describe_current_home_location(),
        "weather_now": weather_now,
        "weather_later": weather_later,
        "next_event_weather": next_event_weather,
        "next_event": next_event,
        "next_alarm": next_alarm,
        "today_events": events,
        "today_conflicts": conflict_items,
        "due_today_tasks": due_today,
        "overdue_tasks": overdue_tasks,
        "pending_alarms": alarms,
        "sleep_stats": sleep_stats,
    }