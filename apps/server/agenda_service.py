from __future__ import annotations

from datetime import date, datetime
from typing import Any


from aria_core.db.calendar import list_alarms, list_events, list_tasks  # noqa: E402
from aria_core.db.sleep_log import get_sleep_stats  # noqa: E402
from aria_core.db.daily_plan import briefing as daily_plan_briefing
from aria_core.location import describe_current_home_location
from aria_core.time_utils import now_iso, now_local
from aria_core.weather import get_weather_report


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


def _format_korean_time(dt: datetime) -> str:
    hour = dt.hour
    minute = dt.minute
    ampm = "오전" if hour < 12 else "오후"
    hour12 = hour % 12 or 12
    if minute == 0:
        return f"{ampm} {hour12}시"
    return f"{ampm} {hour12}시 {minute}분"


def _format_alarm_datetime(dt: datetime, base_dt: datetime) -> str:
    day_diff = (dt.date() - base_dt.date()).days
    if day_diff == 0:
        return _format_korean_time(dt)
    if day_diff == 1:
        return f"내일 {_format_korean_time(dt)}"
    if day_diff == 2:
        return f"모레 {_format_korean_time(dt)}"
    return f"{dt.month}월 {dt.day}일 {_format_korean_time(dt)}"


def build_today_schedule_snapshot(user_id: str = "default") -> dict[str, Any]:
    now = now_local()
    today_start = now.strftime("%Y-%m-%dT00:00:00")
    today_end = now.strftime("%Y-%m-%dT23:59:59")

    events = _sort_by_start(list_events(user_id=user_id, start_date=today_start, end_date=today_end))
    tasks = [task for task in list_tasks(user_id=user_id, include_completed=False)
             if not str(task.get("title") or "").startswith(("[메모]", "[캡처]"))]
    # Briefing needs future alarms. list_pending_alarms() is for the alarm
    # worker and intentionally returns alarms whose trigger time has passed.
    alarms = list_alarms(
        user_id=user_id,
        start_date=now_iso(),
        end_date=today_end,
        include_triggered=False,
    )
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
    weather_now = get_weather_report(hours_ahead=0, user_id=user_id)
    weather_later = get_weather_report(hours_ahead=3, user_id=user_id)
    next_event_weather = None
    if next_event and next_event.get("location"):
        next_event_weather = get_weather_report(
            hours_ahead=_hours_until(_safe_parse_iso(next_event.get("start_at")), base_dt=now),
            address=str(next_event.get("location") or "").strip() or None,
        )

    return {
        "generated_at": now_iso(),
        "date": now.strftime("%Y-%m-%d"),
        "day_plan_briefing": daily_plan_briefing(user_id),
        "event_count": len(events),
        "task_count": len(tasks),
        "alarm_count": len(alarms),
        "due_today_count": len(due_today),
        "overdue_task_count": len(overdue_tasks),
        "conflict_count": len(conflict_items),
        "home_location": describe_current_home_location(user_id),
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


def format_today_briefing(snapshot: dict[str, Any]) -> str:
    now = now_local()
    parts: list[str] = []
    if plan := snapshot.get("day_plan_briefing"):
        parts.append(str(plan))

    weather_now = snapshot.get("weather_now") if isinstance(snapshot, dict) else None
    if isinstance(weather_now, dict) and weather_now.get("summary"):
        address = weather_now.get("address") or "집"
        parts.append(f"우선 {address} 기준 날씨는 {weather_now['summary']}")

    future_events = []
    if isinstance(snapshot, dict):
        for event in snapshot.get("today_events") or []:
            if not isinstance(event, dict):
                continue
            start_dt = _safe_parse_iso(event.get("start_at"))
            if start_dt and start_dt >= now:
                future_events.append(event)

    next_event = snapshot.get("next_event") if isinstance(snapshot, dict) else None
    if isinstance(next_event, dict) and next_event.get("start_at"):
        start_dt = _safe_parse_iso(next_event.get("start_at"))
        title = next_event.get("title") or "일정"
        where = next_event.get("location") or ""
        if len(future_events) > 1:
            parts.append(f"오늘 남은 일정은 {len(future_events)}개예요")
        if start_dt:
            event_part = f"가장 가까운 일정은 {_format_korean_time(start_dt)}에 '{title}'"
        else:
            event_part = f"가장 가까운 일정은 '{title}'"
        if where:
            event_part += f"이고 장소는 {where}예요"
        else:
            event_part += "예요"
        next_event_weather = snapshot.get("next_event_weather")
        if isinstance(next_event_weather, dict) and next_event_weather.get("summary"):
            event_part += f". 그쪽 날씨는 {next_event_weather['summary']}"
        parts.append(event_part)
        if len(future_events) > 1:
            second = future_events[1]
            second_dt = _safe_parse_iso(second.get("start_at"))
            second_title = second.get("title") or "다음 일정"
            if second_dt:
                parts.append(f"그다음은 {_format_korean_time(second_dt)}에 '{second_title}'예요")
    else:
        parts.append("오늘 남은 일정은 아직 없어요")

    conflict_count = int(snapshot.get("conflict_count") or 0) if isinstance(snapshot, dict) else 0
    if conflict_count > 0:
        parts.append(f"겹치는 일정은 {conflict_count}건 있어서 한 번 정리하는 게 좋아 보여요")

    overdue_task_count = int(snapshot.get("overdue_task_count") or 0) if isinstance(snapshot, dict) else 0
    due_today_count = int(snapshot.get("due_today_count") or 0) if isinstance(snapshot, dict) else 0
    if overdue_task_count > 0:
        parts.append(f"마감이 지난 할 일은 {overdue_task_count}개 남아 있어요")
    elif due_today_count > 0:
        parts.append(f"오늘 안에 볼 할 일은 {due_today_count}개예요")
    else:
        task_count = int(snapshot.get("task_count") or 0) if isinstance(snapshot, dict) else 0
        if task_count > 0:
            parts.append(f"마감일 없는 할 일은 {task_count}개 남아 있어요")
    due_titles = [str(task.get("title") or "할 일") for task in (snapshot.get("due_today_tasks") or [])[:2]]
    if due_titles:
        parts.append("오늘 챙길 마감은 " + ", ".join(due_titles) + "예요")

    next_alarm = snapshot.get("next_alarm") if isinstance(snapshot, dict) else None
    if isinstance(next_alarm, dict) and next_alarm.get("trigger_at"):
        alarm_dt = _safe_parse_iso(next_alarm.get("trigger_at"))
        if alarm_dt:
            parts.append(f"가장 가까운 알람은 {_format_alarm_datetime(alarm_dt, now)}에 '{next_alarm.get('title') or '알림'}'으로 예정돼 있어요")

    return " ".join(part.strip() for part in parts if part).strip()


def build_today_briefing_text(user_id: str = "default") -> str:
    snapshot = build_today_schedule_snapshot(user_id=user_id)
    from aria_core.integrations.my_website import briefing_addition
    return " ".join(part for part in (format_today_briefing(snapshot), briefing_addition()) if part)


def build_date_briefing_text(target: date, user_id: str = "default") -> str:
    """Read the live shared DB for a requested day, including mobile edits."""
    offset = (target - now_local().date()).days
    label = {0: "오늘", 1: "내일", 2: "모레"}.get(offset, f"{target.month}월 {target.day}일")
    day = target.isoformat()
    events = list_events(user_id=user_id, start_date=f"{day}T00:00:00", end_date=f"{day}T23:59:59")
    parts = [f"{label} 일정은 {len(events)}개예요." if events else f"{label} 등록된 일정은 없어요."]
    for event in events:
        start = _safe_parse_iso(event.get("start_at"))
        time = "종일" if event.get("is_all_day") else _format_korean_time(start) if start else "시간 미정"
        location = f", 장소는 {event['location']}" if event.get("location") else ""
        parts.append(f"{time} {event['title']}{location}.")
    tasks = [task for task in list_tasks(user_id=user_id) if str(task.get("due_at") or "").startswith(day)]
    if tasks:
        parts.append(f"{label} 마감인 할 일은 " + ", ".join(task["title"] for task in tasks) + "예요.")
    return " ".join(parts)
