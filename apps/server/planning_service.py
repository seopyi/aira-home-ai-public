from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from .agenda_service import build_today_schedule_snapshot
from aria_core.alarms.service import create_or_update_alarm
from aria_core.db.calendar import list_alarms, list_events
from aria_core.insights.condition import get_today_score
from aria_core.location import get_current_home_address
from aria_core.planning.route import calculate_departure_time, get_route_times
from aria_core.time_utils import now_iso, now_local


def _safe_parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except Exception:
        return None


def _format_korean_time(dt: datetime) -> str:
    ampm = "오전" if dt.hour < 12 else "오후"
    hour12 = dt.hour % 12 or 12
    if dt.minute == 0:
        return f"{ampm} {hour12}시"
    return f"{ampm} {hour12}시 {dt.minute}분"


def _format_slot(start_dt: datetime, end_dt: datetime) -> str:
    return f"{_format_korean_time(start_dt)}부터 {_format_korean_time(end_dt)}까지"


def _event_duration_minutes(event: dict[str, Any]) -> int:
    start_dt = _safe_parse_iso(event.get("start_at"))
    end_dt = _safe_parse_iso(event.get("end_at"))
    if not start_dt or not end_dt:
        return 60
    return max(15, int((end_dt - start_dt).total_seconds() // 60))


def _sort_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(events, key=lambda item: item.get("start_at") or "")


def _build_free_windows(
    events: list[dict[str, Any]],
    *,
    base_dt: datetime,
    end_dt: datetime,
    minimum_minutes: int = 25,
) -> list[dict[str, Any]]:
    windows: list[dict[str, Any]] = []
    cursor = base_dt

    for event in _sort_events(events):
        start_dt = _safe_parse_iso(event.get("start_at"))
        end_event_dt = _safe_parse_iso(event.get("end_at"))
        if not start_dt or not end_event_dt:
            continue
        if end_event_dt <= base_dt:
            continue
        if start_dt > cursor:
            minutes = int((start_dt - cursor).total_seconds() // 60)
            if minutes >= minimum_minutes:
                windows.append(
                    {
                        "start_at": cursor.isoformat(timespec="seconds"),
                        "end_at": start_dt.isoformat(timespec="seconds"),
                        "duration_minutes": minutes,
                        "label": _format_slot(cursor, start_dt),
                    }
                )
        if end_event_dt > cursor:
            cursor = end_event_dt

    if end_dt > cursor:
        minutes = int((end_dt - cursor).total_seconds() // 60)
        if minutes >= minimum_minutes:
            windows.append(
                {
                    "start_at": cursor.isoformat(timespec="seconds"),
                    "end_at": end_dt.isoformat(timespec="seconds"),
                    "duration_minutes": minutes,
                    "label": _format_slot(cursor, end_dt),
                }
            )
    return windows


def _pick_slot(
    windows: list[dict[str, Any]],
    needed_minutes: int,
    *,
    not_before: datetime | None = None,
) -> dict[str, Any] | None:
    adjusted: list[dict[str, Any]] = []
    for window in windows:
        start_dt = _safe_parse_iso(window.get("start_at"))
        end_dt = _safe_parse_iso(window.get("end_at"))
        if not start_dt or not end_dt:
            continue
        effective_start = start_dt
        if not_before and effective_start < not_before:
            effective_start = not_before
        if end_dt <= effective_start:
            continue
        duration = int((end_dt - effective_start).total_seconds() // 60)
        if duration < max(15, needed_minutes):
            continue
        adjusted.append(
            {
                "start_dt": effective_start,
                "end_dt": end_dt,
                "duration_minutes": duration,
                "label": _format_slot(effective_start, end_dt),
            }
        )

    if not adjusted:
        return None

    adjusted.sort(key=lambda item: (item["start_dt"], item["duration_minutes"]))
    for item in adjusted:
        if item["duration_minutes"] >= needed_minutes:
            return item
    return max(adjusted, key=lambda item: item["duration_minutes"])


def _reserve_slot(
    windows: list[dict[str, Any]],
    *,
    start_dt: datetime,
    duration_minutes: int,
) -> list[dict[str, Any]]:
    reserved_end = start_dt + timedelta(minutes=duration_minutes)
    updated: list[dict[str, Any]] = []

    for window in windows:
        window_start = _safe_parse_iso(window.get("start_at"))
        window_end = _safe_parse_iso(window.get("end_at"))
        if not window_start or not window_end:
            continue
        if reserved_end <= window_start or start_dt >= window_end:
            updated.append(window)
            continue

        if start_dt > window_start:
            before_minutes = int((start_dt - window_start).total_seconds() // 60)
            if before_minutes >= 25:
                updated.append(
                    {
                        "start_at": window_start.isoformat(timespec="seconds"),
                        "end_at": start_dt.isoformat(timespec="seconds"),
                        "duration_minutes": before_minutes,
                        "label": _format_slot(window_start, start_dt),
                    }
                )

        if reserved_end < window_end:
            after_minutes = int((window_end - reserved_end).total_seconds() // 60)
            if after_minutes >= 25:
                updated.append(
                    {
                        "start_at": reserved_end.isoformat(timespec="seconds"),
                        "end_at": window_end.isoformat(timespec="seconds"),
                        "duration_minutes": after_minutes,
                        "label": _format_slot(reserved_end, window_end),
                    }
                )
    updated.sort(key=lambda item: item.get("start_at") or "")
    return updated


def _estimate_task_minutes(task: dict[str, Any]) -> int:
    title = str(task.get("title") or "")
    description = str(task.get("description") or "")
    priority = int(task.get("priority") or 1)

    minutes = 25
    if priority >= 3:
        minutes += 35
    elif priority == 2:
        minutes += 15

    if any(keyword in title for keyword in ("보고서", "발표", "면접", "프로젝트", "과제", "정리", "준비")):
        minutes += 20
    if len(description) >= 80:
        minutes += 10
    return min(120, max(20, minutes))


def _choose_conflict_move_target(first: dict[str, Any], second: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    first_priority = int(first.get("priority") or 1)
    second_priority = int(second.get("priority") or 1)
    if first_priority > second_priority:
        return second, first
    if second_priority > first_priority:
        return first, second

    first_duration = _event_duration_minutes(first)
    second_duration = _event_duration_minutes(second)
    if first_duration <= second_duration:
        return first, second
    return second, first


def _choose_transport(route_times: dict[str, Any]) -> str:
    options = []
    for mode in ("driving", "transit", "walking"):
        minutes = int(route_times.get(mode) or 0)
        if minutes > 0:
            options.append((minutes, mode))
    if not options:
        return "driving"
    options.sort()
    return options[0][1]


def _hours_until(target_dt: datetime | None, *, base_dt: datetime) -> int:
    if not target_dt:
        return 0
    seconds = (target_dt - base_dt).total_seconds()
    if seconds <= 0:
        return 0
    return max(1, int((seconds + 3599) // 3600))


def _build_departure_plan(snapshot: dict[str, Any], *, user_id: str, score) -> dict[str, Any] | None:
    now = now_local()
    next_event = snapshot.get("next_event")
    if not isinstance(next_event, dict):
        return None

    start_dt = _safe_parse_iso(next_event.get("start_at"))
    location = str(next_event.get("location") or "").strip()
    if not start_dt or not location:
        return None

    origin = get_current_home_address(user_id)
    route_times = get_route_times(origin=origin, destination=location)
    transport = _choose_transport(route_times)
    commute_minutes = int(route_times.get(transport) or 30)

    prep_minutes = 12
    weather = snapshot.get("next_event_weather")
    if isinstance(weather, dict):
        weather_summary = str(weather.get("summary") or "")
        if any(token in weather_summary for token in ("비", "눈", "소나기")):
            prep_minutes += 8
    if (score.total is not None and score.total < 55):
        prep_minutes += 10
    elif (score.total is not None and score.total < 70):
        prep_minutes += 5

    departure_iso, departure_label = calculate_departure_time(
        next_event.get("start_at"),
        commute_minutes=commute_minutes,
        prep_minutes=prep_minutes,
    )
    departure_dt = _safe_parse_iso(departure_iso)
    if not departure_dt:
        return None

    minutes_until_departure = int((departure_dt - now).total_seconds() // 60)
    return {
        "event_id": next_event.get("id"),
        "event_title": next_event.get("title") or "일정",
        "event_location": location,
        "event_start_at": next_event.get("start_at"),
        "event_start_label": _format_korean_time(start_dt),
        "origin": origin,
        "transport": transport,
        "commute_minutes": commute_minutes,
        "prep_minutes": prep_minutes,
        "departure_at": departure_dt.isoformat(timespec="seconds"),
        "departure_label": departure_label,
        "minutes_until_departure": minutes_until_departure,
        "weather": weather,
    }


def _build_conflict_suggestions(
    snapshot: dict[str, Any],
    *,
    free_windows: list[dict[str, Any]],
    now: datetime,
) -> list[dict[str, Any]]:
    suggestions: list[dict[str, Any]] = []
    conflicts = snapshot.get("today_conflicts") if isinstance(snapshot, dict) else []
    if not isinstance(conflicts, list):
        return suggestions

    movable_windows = list(free_windows)
    for conflict in conflicts[:3]:
        first = conflict.get("first") if isinstance(conflict, dict) else None
        second = conflict.get("second") if isinstance(conflict, dict) else None
        if not isinstance(first, dict) or not isinstance(second, dict):
            continue

        move_event, keep_event = _choose_conflict_move_target(first, second)
        keep_end = _safe_parse_iso(keep_event.get("end_at")) or now
        duration = _event_duration_minutes(move_event)
        slot = _pick_slot(movable_windows, duration, not_before=max(now, keep_end))
        title = move_event.get("title") or "일정"
        keep_title = keep_event.get("title") or "다른 일정"

        suggestion: dict[str, Any] = {
            "type": "conflict_replan",
            "event_id": move_event.get("id"),
            "keep_event_id": keep_event.get("id"),
            "event_title": title,
            "keep_event_title": keep_title,
            "overlap_minutes": int(conflict.get("overlap_minutes") or 0),
        }

        if slot:
            new_start = slot["start_dt"]
            new_end = new_start + timedelta(minutes=duration)
            suggestion.update(
                {
                    "status": "suggested",
                    "proposed_start_at": new_start.isoformat(timespec="seconds"),
                    "proposed_end_at": new_end.isoformat(timespec="seconds"),
                    "slot_label": _format_slot(new_start, new_end),
                    "message": f"'{title}' 일정을 {slot['label']} 안쪽으로 옮기면 '{keep_title}'과 충돌을 줄일 수 있어요.",
                }
            )
            movable_windows = _reserve_slot(movable_windows, start_dt=new_start, duration_minutes=duration)
        else:
            suggestion.update(
                {
                    "status": "attention",
                    "message": f"'{title}'과 '{keep_title}'이 겹치는데 오늘 안에 바로 옮길 빈 시간이 충분하지 않아요. 우선순위를 다시 정하는 게 좋아 보여요.",
                }
            )
        suggestions.append(suggestion)
    return suggestions


def _build_task_replan_suggestions(
    snapshot: dict[str, Any],
    *,
    free_windows: list[dict[str, Any]],
    now: datetime,
) -> list[dict[str, Any]]:
    overdue = snapshot.get("overdue_tasks") if isinstance(snapshot, dict) else []
    due_today = snapshot.get("due_today_tasks") if isinstance(snapshot, dict) else []
    candidates = []
    if isinstance(overdue, list):
        candidates.extend(overdue)
    if isinstance(due_today, list):
        candidates.extend(due_today)

    candidates = sorted(
        [task for task in candidates if isinstance(task, dict)],
        key=lambda task: (
            _safe_parse_iso(task.get("due_at")) or datetime.max,
            -int(task.get("priority") or 1),
        ),
    )

    suggestions: list[dict[str, Any]] = []
    movable_windows = list(free_windows)
    for task in candidates[:4]:
        needed_minutes = _estimate_task_minutes(task)
        slot = _pick_slot(movable_windows, needed_minutes, not_before=now + timedelta(minutes=10))
        due_dt = _safe_parse_iso(task.get("due_at"))
        title = task.get("title") or "할 일"
        if not slot:
            suggestions.append(
                {
                    "type": "task_replan",
                    "task_id": task.get("id"),
                    "task_title": title,
                    "status": "attention",
                    "estimated_minutes": needed_minutes,
                    "message": f"'{title}'은 오늘 안에 넣을 여유 시간이 부족해서 일정 일부를 덜어내거나 내일 첫 슬롯으로 넘기는 게 좋아 보여요.",
                }
            )
            continue

        start_dt = slot["start_dt"]
        end_dt = start_dt + timedelta(minutes=needed_minutes)
        urgency = "overdue" if due_dt and due_dt < now else "today"
        suggestions.append(
            {
                "type": "task_replan",
                "task_id": task.get("id"),
                "task_title": title,
                "status": "suggested",
                "urgency": urgency,
                "estimated_minutes": needed_minutes,
                "proposed_start_at": start_dt.isoformat(timespec="seconds"),
                "proposed_end_at": end_dt.isoformat(timespec="seconds"),
                "slot_label": _format_slot(start_dt, end_dt),
                "message": f"'{title}'은 { _format_slot(start_dt, end_dt) }에 묶어서 처리하면 밀린 흐름을 조금 회복할 수 있어요.",
            }
        )
        movable_windows = _reserve_slot(movable_windows, start_dt=start_dt, duration_minutes=needed_minutes)
    return suggestions


def _build_load_guidance(snapshot: dict[str, Any], score) -> dict[str, Any]:
    focus_hours = float(getattr(score, "focus_hours", 0.0) or 0.0)
    conflict_count = int(snapshot.get("conflict_count") or 0)
    overdue_count = int(snapshot.get("overdue_task_count") or 0)

    if (score.total is not None and score.total < 45) and (focus_hours >= 5 or conflict_count > 0):
        return {
            "level": "high",
            "message": "오늘 컨디션이 많이 떨어져 있어서 중요한 일정 외에는 미루거나 강도를 낮추는 편이 좋아 보여요.",
        }
    if (score.total is not None and score.total < 60) and focus_hours >= 6:
        return {
            "level": "medium",
            "message": "집중 작업 시간이 긴 편이라서, 오후에는 회복용 빈 시간을 하나 꼭 남겨 두는 게 좋아 보여요.",
        }
    if overdue_count >= 3:
        return {
            "level": "medium",
            "message": "밀린 할 일이 꽤 있어서 새 일정을 더 넣기보다 overdue 항목부터 정리하는 게 흐름상 유리해요.",
        }
    return {
        "level": "normal",
        "message": score.advice,
    }


DAWN_END_HOUR = 5


def _day_after_sleep(user_id: str, now: datetime):
    """The day the person wakes into. Still up before 5 a.m. with no wake today → today."""
    if now.hour < DAWN_END_HOUR:
        try:
            from aria_core.db.sleep_log import list_sleep_timeline
            stamp = now.isoformat(timespec="seconds")
            woke = any(row["kind"] == "wake" and row["recorded_at"] <= stamp
                       for row in list_sleep_timeline(user_id, now.date()))
        except Exception:
            woke = True  # Unknown: keep the plain calendar rule.
        if not woke:
            return now.date()
    return now.date() + timedelta(days=1)


def _get_tomorrow_first_event(user_id: str) -> dict[str, Any] | None:
    now = now_local()
    tomorrow = _day_after_sleep(user_id, now)
    start = f"{tomorrow.strftime('%Y-%m-%d')}T00:00:00"
    end = f"{tomorrow.strftime('%Y-%m-%d')}T23:59:59"
    events = [event for event in list_events(user_id=user_id, start_date=start, end_date=end) if isinstance(event, dict)]
    if tomorrow == now.date():
        # Waking into the current date: only what is still ahead counts.
        stamp = now.isoformat(timespec="seconds")
        events = [event for event in events if str(event.get("start_at") or "") > stamp]
    ordered = _sort_events(events)
    return ordered[0] if ordered else None


def _build_sleep_plan(*, user_id: str, score) -> dict[str, Any] | None:
    tomorrow_event = _get_tomorrow_first_event(user_id)
    if not tomorrow_event:
        return None

    start_dt = _safe_parse_iso(tomorrow_event.get("start_at"))
    if not start_dt:
        return None

    location = str(tomorrow_event.get("location") or "").strip()
    route_times = get_route_times(origin=get_current_home_address(user_id), destination=location)
    transport = _choose_transport(route_times)
    commute_minutes = int(route_times.get(transport) or 20)
    prep_minutes = 20 if (score.total is not None and score.total < 55) else 15
    wake_dt = start_dt - timedelta(minutes=commute_minutes + prep_minutes)

    sleep_hours = 8.0 if (score.total is not None and score.total < 55) else 7.5 if (score.total is not None and score.total < 75) else 7.0
    bedtime_dt = wake_dt - timedelta(hours=sleep_hours)

    tomorrow_start = start_dt.replace(hour=0, minute=0, second=0, microsecond=0)
    tomorrow_end = start_dt.replace(hour=23, minute=59, second=59, microsecond=0)
    wake_alarms = list_alarms(
        user_id=user_id,
        start_date=tomorrow_start.isoformat(timespec="seconds"),
        end_date=tomorrow_end.isoformat(timespec="seconds"),
        include_triggered=False,
        alarm_type="wake_up",
    )
    wake_alarm_exists = False
    for alarm in wake_alarms:
        alarm_dt = _safe_parse_iso(alarm.get("trigger_at"))
        if not alarm_dt:
            continue
        if abs((alarm_dt - wake_dt).total_seconds()) <= 45 * 60:
            wake_alarm_exists = True
            break

    return {
        "event_id": tomorrow_event.get("id"),
        "event_title": tomorrow_event.get("title") or "일정",
        "event_location": location,
        "event_start_at": tomorrow_event.get("start_at"),
        "event_start_label": _format_korean_time(start_dt),
        "transport": transport,
        "commute_minutes": commute_minutes,
        "prep_minutes": prep_minutes,
        "recommended_wake_at": wake_dt.isoformat(timespec="seconds"),
        "recommended_wake_label": _format_korean_time(wake_dt),
        "recommended_bedtime_at": bedtime_dt.isoformat(timespec="seconds"),
        "recommended_bedtime_label": _format_korean_time(bedtime_dt),
        "recommended_sleep_hours": sleep_hours,
        "wake_alarm_exists": wake_alarm_exists,
    }


def build_today_intelligence(user_id: str = "default") -> dict[str, Any]:
    now = now_local()
    snapshot = build_today_schedule_snapshot(user_id=user_id)
    today_end = now.replace(hour=23, minute=59, second=59, microsecond=0)
    free_windows = _build_free_windows(
        list(snapshot.get("today_events") or []),
        base_dt=now,
        end_dt=today_end,
    )
    score = get_today_score(user_id=user_id)
    departure_plan = _build_departure_plan(snapshot, user_id=user_id, score=score)
    conflict_suggestions = _build_conflict_suggestions(snapshot, free_windows=free_windows, now=now)
    task_replan_suggestions = _build_task_replan_suggestions(snapshot, free_windows=free_windows, now=now)
    sleep_plan = _build_sleep_plan(user_id=user_id, score=score)
    load_guidance = _build_load_guidance(snapshot, score)

    signals: list[dict[str, Any]] = []
    if conflict_suggestions:
        signals.append(
            {
                "kind": "schedule_conflict",
                "severity": "high",
                "message": conflict_suggestions[0]["message"],
            }
        )
    if task_replan_suggestions:
        signals.append(
            {
                "kind": "task_overdue",
                "severity": "medium" if int(snapshot.get("overdue_task_count") or 0) < 3 else "high",
                "message": task_replan_suggestions[0]["message"],
            }
        )
    if departure_plan:
        mins = int(departure_plan.get("minutes_until_departure") or 0)
        if mins <= 0:
            signals.append(
                {
                    "kind": "departure_window",
                    "severity": "high",
                    "message": f"'{departure_plan['event_title']}' 일정 준비 출발 시간이 이미 지났어요. 바로 움직이는 게 좋겠어요.",
                }
            )
        elif mins <= 90:
            signals.append(
                {
                    "kind": "departure_window",
                    "severity": "medium",
                    "message": f"다음 일정은 {departure_plan['departure_label']}부터 준비를 시작하는 흐름이 좋아 보여요.",
                }
            )
    if (score.total is not None and score.total < 55) and (float(getattr(score, "focus_hours", 0.0) or 0.0) >= 5 or int(snapshot.get("event_count") or 0) >= 4):
        signals.append(
            {
                "kind": "low_condition_high_load",
                "severity": "medium",
                "message": "컨디션에 비해 오늘 부하가 큰 편이라서 일정 강도를 조금 낮추는 편이 안전해 보여요.",
            }
        )
    if sleep_plan and not sleep_plan.get("wake_alarm_exists"):
        signals.append(
            {
                "kind": "wake_alarm_missing",
                "severity": "medium",
                "message": f"내일 첫 일정 기준 권장 기상 시각은 {sleep_plan['recommended_wake_label']}인데 아직 가까운 기상 알람이 안 보여요.",
            }
        )

    return {
        "generated_at": now_iso(),
        "snapshot": snapshot,
        "condition": {
            "score": score.total,
            "label": score.label,
            "advice": score.advice,
            "sleep_hours": score.sleep_hours if score.total is not None else None,
            "focus_hours": float(getattr(score, "focus_hours", 0.0) or 0.0),
            "water_cups": int(getattr(score, "water_cups", 0) or 0),
        },
        "free_windows": free_windows,
        "conflict_suggestions": conflict_suggestions,
        "task_replan_suggestions": task_replan_suggestions,
        "departure_plan": departure_plan,
        "sleep_plan": sleep_plan,
        "load_guidance": load_guidance,
        "signals": signals,
    }


def build_replan_summary_text(user_id: str = "default") -> str:
    intelligence = build_today_intelligence(user_id=user_id)
    snapshot = intelligence.get("snapshot") or {}
    parts: list[str] = []

    conflict_suggestions = intelligence.get("conflict_suggestions") or []
    if conflict_suggestions:
        parts.append(str(conflict_suggestions[0].get("message") or ""))

    task_suggestions = intelligence.get("task_replan_suggestions") or []
    if task_suggestions:
        parts.append(str(task_suggestions[0].get("message") or ""))

    load_guidance = intelligence.get("load_guidance") or {}
    guidance_message = str(load_guidance.get("message") or "").strip()
    if guidance_message:
        parts.append(guidance_message)

    if not parts:
        event_count = int(snapshot.get("event_count") or 0)
        due_today_count = int(snapshot.get("due_today_count") or 0)
        return (
            f"오늘 일정은 {event_count}개이고 큰 충돌은 아직 안 보여요. "
            f"오늘 안에 볼 할 일은 {due_today_count}개 정도라서 지금 흐름대로 가도 괜찮아 보여요."
        )

    return " ".join(part.strip() for part in parts if part).strip()


def build_leave_briefing_text(user_id: str = "default") -> str:
    intelligence = build_today_intelligence(user_id=user_id)
    departure_plan = intelligence.get("departure_plan")
    snapshot = intelligence.get("snapshot") or {}
    if not isinstance(departure_plan, dict):
        return "지금 기준으로는 바로 챙겨야 할 외출 일정이 뚜렷하지 않아요. 그래도 지갑, 휴대폰, 열쇠, 충전 상태 정도만 가볍게 확인해 두면 좋아요."

    transport_names = {
        "driving": "차",
        "transit": "대중교통",
        "walking": "도보",
    }
    transport_name = transport_names.get(str(departure_plan.get("transport") or ""), "이동")
    parts = [
        f"가장 가까운 일정은 {departure_plan['event_start_label']}에 '{departure_plan['event_title']}'이고 장소는 {departure_plan['event_location']}예요.",
        f"지금 흐름이면 {transport_name} 기준 약 {departure_plan['commute_minutes']}분 걸리고, {departure_plan['departure_label']}부터 준비를 시작하는 편이 좋아 보여요.",
    ]

    weather = departure_plan.get("weather")
    if isinstance(weather, dict) and weather.get("summary"):
        parts.append(f"그쪽 날씨는 {weather['summary']}라서 우산이나 겉옷이 필요할지 같이 확인해 주세요.")

    if int(snapshot.get("overdue_task_count") or 0) > 0:
        parts.append("밀린 할 일이 있다면 외출 전엔 중요한 것 하나만 정리하고 나가는 편이 부담이 덜해요.")

    parts.append("마지막으로 지갑, 휴대폰, 열쇠, 충전 상태, 문단속만 한 번 더 보면 충분해요.")
    return " ".join(parts)


def build_sleep_briefing_text(user_id: str = "default") -> str:
    intelligence = build_today_intelligence(user_id=user_id)
    sleep_plan = intelligence.get("sleep_plan")
    if not isinstance(sleep_plan, dict):
        return "내일 아침 기준으로 꼭 맞춰야 할 첫 일정 정보가 아직 부족해서, 오늘은 평소 리듬대로 너무 늦지 않게 쉬는 쪽을 추천해요."

    parts = [
        f"내일 가장 이른 일정은 {sleep_plan['event_start_label']}에 '{sleep_plan['event_title']}'이에요.",
        f"그 일정 기준으로는 {sleep_plan['recommended_wake_label']}쯤 일어나고, 오늘은 {sleep_plan['recommended_bedtime_label']} 전후로 쉬는 흐름이 가장 무난해 보여요.",
    ]
    if not sleep_plan.get("wake_alarm_exists"):
        parts.append("아직 가까운 기상 알람이 안 보여서, 자기 전에 알람만 한 번 더 맞춰 두는 게 안전해요.")
    if sleep_plan.get("event_location"):
        parts.append(f"내일 장소는 {sleep_plan['event_location']}라서 아침 준비물도 미리 챙겨 두면 좋아요.")
    return " ".join(parts)


def _has_similar_alarm(
    user_id: str,
    *,
    alarm_type: str,
    target_dt: datetime,
    event_id: str | None = None,
    window_minutes: int = 20,
) -> bool:
    start = (target_dt - timedelta(minutes=window_minutes)).isoformat(timespec="seconds")
    end = (target_dt + timedelta(minutes=window_minutes)).isoformat(timespec="seconds")
    alarms = list_alarms(
        user_id=user_id,
        start_date=start,
        end_date=end,
        include_triggered=False,
        alarm_type=alarm_type,
    )
    for alarm in alarms:
        if event_id and alarm.get("event_id") and alarm.get("event_id") != event_id:
            continue
        return True
    return False


def ensure_proactive_alarms(user_id: str = "default") -> dict[str, Any]:
    intelligence = build_today_intelligence(user_id=user_id)
    now = now_local()
    created: list[dict[str, Any]] = []

    departure_plan = intelligence.get("departure_plan")
    if isinstance(departure_plan, dict):
        departure_dt = _safe_parse_iso(departure_plan.get("departure_at"))
        event_id = departure_plan.get("event_id")
        if departure_dt:
            reminder_dt = departure_dt - timedelta(minutes=10)
            if reminder_dt > now and not _has_similar_alarm(
                user_id,
                alarm_type="departure_reminder",
                target_dt=reminder_dt,
                event_id=str(event_id) if event_id else None,
            ):
                create_or_update_alarm(
                    user_id=user_id,
                    trigger_at=reminder_dt.isoformat(timespec="seconds"),
                    title=f"출발 준비: {departure_plan['event_title']}",
                    alarm_type="departure_reminder",
                    delivery_mode="auto",
                    priority=3,
                    reason=f"{departure_plan['event_title']} 출발 10분 전 준비 알림",
                    source_text="proactive_departure_plan",
                    event_id=event_id,
                    dedupe_key=f"departure_reminder:{event_id or departure_plan['event_title']}:{reminder_dt.isoformat(timespec='minutes')}",
                    payload={
                        "route": "briefing",
                        "briefing_type": "leave",
                        "event_id": event_id,
                        "event_title": departure_plan["event_title"],
                    },
                )
                created.append(
                    {
                        "alarm_type": "departure_reminder",
                        "trigger_at": reminder_dt.isoformat(timespec="seconds"),
                        "event_id": event_id,
                    }
                )

    sleep_plan = intelligence.get("sleep_plan")
    if isinstance(sleep_plan, dict):
        bedtime_dt = _safe_parse_iso(sleep_plan.get("recommended_bedtime_at"))
        event_id = sleep_plan.get("event_id")
        if bedtime_dt and bedtime_dt > now and not _has_similar_alarm(
            user_id,
            alarm_type="sleep_briefing",
            target_dt=bedtime_dt,
            event_id=str(event_id) if event_id else None,
            window_minutes=30,
        ):
            create_or_update_alarm(
                user_id=user_id,
                trigger_at=bedtime_dt.isoformat(timespec="seconds"),
                title="취침 브리핑",
                alarm_type="sleep_briefing",
                delivery_mode="auto",
                priority=2,
                reason="내일 일정과 수면 계획을 위한 취침 전 브리핑",
                source_text="proactive_sleep_plan",
                event_id=event_id,
                dedupe_key=f"sleep_briefing:{event_id or bedtime_dt.date().isoformat()}",
                payload={
                    "route": "briefing",
                    "briefing_type": "sleep",
                    "event_id": event_id,
                },
            )
            created.append(
                {
                    "alarm_type": "sleep_briefing",
                    "trigger_at": bedtime_dt.isoformat(timespec="seconds"),
                    "event_id": event_id,
                }
            )

    return {
        "ok": True,
        "checked_at": now_iso(),
        "created": created,
        "created_count": len(created),
        "signal_count": len(intelligence.get("signals") or []),
    }
