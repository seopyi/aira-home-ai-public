from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from typing import Any

from aria_core.db.calendar import add_event, list_events
from aria_core.time_utils import now_local


FIXED_KEYWORDS = (
    "약속", "회의", "미팅", "수업", "학교", "출근", "면접", "예약", "병원", "치과",
    "안과", "생신", "생일", "기념일", "식사", "모임", "회식", "상담", "검진",
)
FLEXIBLE_KEYWORDS = (
    "쉬", "휴식", "게임", "자려고", "잠", "낮잠", "운동", "공부", "코딩", "독서",
    "정리", "청소", "산책", "혼자", "개인",
)
HIGH_PRIORITY_KEYWORDS = ("꼭", "중요", "반드시", "늦으면 안", "필수")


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


def _format_korean_date(dt: datetime) -> str:
    today = now_local().date()
    diff = (dt.date() - today).days
    if diff == 0:
        return "오늘"
    if diff == 1:
        return "내일"
    if diff == 2:
        return "모레"
    return f"{dt.month}월 {dt.day}일"


def _format_range(start_dt: datetime, end_dt: datetime) -> str:
    return f"{_format_korean_time(start_dt)}부터 {_format_korean_time(end_dt)}까지"


def _day_bounds(target_date: date, *, start_hour: int = 7, end_hour: int = 23) -> tuple[datetime, datetime]:
    start_dt = datetime.combine(target_date, time(hour=start_hour, minute=0))
    end_dt = datetime.combine(target_date, time(hour=end_hour, minute=30))
    now = now_local()
    if target_date == now.date() and start_dt < now:
        rounded_minute = 15 * ((now.minute + 14) // 15)
        if rounded_minute >= 60:
            start_dt = now.replace(hour=now.hour, minute=0, second=0, microsecond=0) + timedelta(hours=1)
        else:
            start_dt = now.replace(minute=rounded_minute, second=0, microsecond=0)
    return start_dt, end_dt


def _event_interval(event: dict[str, Any]) -> tuple[datetime, datetime] | None:
    start_dt = _safe_parse_iso(event.get("start_at"))
    end_dt = _safe_parse_iso(event.get("end_at"))
    if not start_dt or not end_dt:
        return None
    return start_dt, end_dt


def _overlaps(start_dt: datetime, end_dt: datetime, event: dict[str, Any]) -> bool:
    interval = _event_interval(event)
    if not interval:
        return False
    event_start, event_end = interval
    return start_dt < event_end and end_dt > event_start


def _event_priority_score(event: dict[str, Any]) -> int:
    title = str(event.get("title") or "")
    score = int(event.get("priority") or 1)
    if any(token in title for token in HIGH_PRIORITY_KEYWORDS):
        score += 3
    if any(token in title for token in FIXED_KEYWORDS):
        score += 2
    if any(token in title for token in FLEXIBLE_KEYWORDS):
        score -= 1
    return score


def classify_event_request(title: str, raw_text: str = "") -> str:
    text = f"{title} {raw_text}"
    if any(token in text for token in HIGH_PRIORITY_KEYWORDS):
        return "fixed"
    if any(token in text for token in FIXED_KEYWORDS):
        return "fixed"
    if any(token in text for token in FLEXIBLE_KEYWORDS):
        return "flexible"
    return "fixed"


def list_events_for_day(user_id: str, target_date: date) -> list[dict[str, Any]]:
    start = datetime.combine(target_date, time.min).isoformat(timespec="seconds")
    end = datetime.combine(target_date, time.max).isoformat(timespec="seconds")
    return list_events(user_id=user_id, start_date=start, end_date=end)


def find_conflicts(
    events: list[dict[str, Any]],
    *,
    start_dt: datetime,
    end_dt: datetime,
) -> list[dict[str, Any]]:
    conflicts = [event for event in events if _overlaps(start_dt, end_dt, event)]
    conflicts.sort(key=lambda event: (event.get("start_at") or "", -_event_priority_score(event)))
    return conflicts


def build_free_windows(
    events: list[dict[str, Any]],
    *,
    target_date: date,
    minimum_minutes: int,
) -> list[dict[str, Any]]:
    day_start, day_end = _day_bounds(target_date)
    busy: list[tuple[datetime, datetime]] = []
    for event in events:
        interval = _event_interval(event)
        if not interval:
            continue
        start_dt, end_dt = interval
        if end_dt <= day_start or start_dt >= day_end:
            continue
        busy.append((max(start_dt, day_start), min(end_dt, day_end)))

    busy.sort(key=lambda item: item[0])
    merged: list[tuple[datetime, datetime]] = []
    for start_dt, end_dt in busy:
        if not merged or start_dt > merged[-1][1]:
            merged.append((start_dt, end_dt))
        elif end_dt > merged[-1][1]:
            merged[-1] = (merged[-1][0], end_dt)

    windows: list[dict[str, Any]] = []
    cursor = day_start
    for busy_start, busy_end in merged:
        if busy_start > cursor:
            minutes = int((busy_start - cursor).total_seconds() // 60)
            if minutes >= minimum_minutes:
                windows.append(_window(cursor, busy_start))
        if busy_end > cursor:
            cursor = busy_end

    if day_end > cursor:
        minutes = int((day_end - cursor).total_seconds() // 60)
        if minutes >= minimum_minutes:
            windows.append(_window(cursor, day_end))
    return windows


def _window(start_dt: datetime, end_dt: datetime) -> dict[str, Any]:
    return {
        "start_at": start_dt.isoformat(timespec="seconds"),
        "end_at": end_dt.isoformat(timespec="seconds"),
        "duration_minutes": int((end_dt - start_dt).total_seconds() // 60),
        "label": _format_range(start_dt, end_dt),
    }


def _slot_from_window(window: dict[str, Any], duration_minutes: int, *, not_before: datetime | None = None) -> dict[str, Any] | None:
    start_dt = _safe_parse_iso(window.get("start_at"))
    end_dt = _safe_parse_iso(window.get("end_at"))
    if not start_dt or not end_dt:
        return None
    if not_before and start_dt < not_before:
        start_dt = not_before
        rounded_minute = 15 * ((start_dt.minute + 14) // 15)
        if rounded_minute >= 60:
            start_dt = start_dt.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        else:
            start_dt = start_dt.replace(minute=rounded_minute, second=0, microsecond=0)
    proposed_end = start_dt + timedelta(minutes=duration_minutes)
    if proposed_end > end_dt:
        return None
    return {
        "start_at": start_dt.isoformat(timespec="seconds"),
        "end_at": proposed_end.isoformat(timespec="seconds"),
        "duration_minutes": duration_minutes,
        "label": _format_range(start_dt, proposed_end),
        "window_label": str(window.get("label") or _format_range(start_dt, end_dt)),
    }


def recommend_slot(
    events: list[dict[str, Any]],
    *,
    requested_start: datetime,
    duration_minutes: int,
) -> dict[str, Any] | None:
    windows = build_free_windows(
        events,
        target_date=requested_start.date(),
        minimum_minutes=max(25, duration_minutes),
    )
    not_before = requested_start + timedelta(minutes=duration_minutes)
    later_slots = [
        slot
        for window in windows
        if (slot := _slot_from_window(window, duration_minutes, not_before=not_before))
    ]
    if later_slots:
        return sorted(later_slots, key=lambda item: item["start_at"])[0]

    all_slots = [
        slot
        for window in windows
        if (slot := _slot_from_window(window, duration_minutes))
    ]
    if not all_slots:
        return None
    return sorted(all_slots, key=lambda item: item["start_at"])[0]


def _format_conflict_names(conflicts: list[dict[str, Any]]) -> str:
    names: list[str] = []
    for event in conflicts[:3]:
        title = str(event.get("title") or "일정")
        start_dt = _safe_parse_iso(event.get("start_at"))
        time_label = _format_korean_time(start_dt) if start_dt else ""
        names.append(f"{time_label} '{title}'".strip())
    return ", ".join(names)


def _draft(
    *,
    title: str,
    start_dt: datetime,
    end_dt: datetime,
    location: str | None,
    raw_text: str,
    flexibility: str,
) -> dict[str, Any]:
    return {
        "title": title,
        "start_at": start_dt.isoformat(timespec="seconds"),
        "end_at": end_dt.isoformat(timespec="seconds"),
        "location": location,
        "raw_text": raw_text,
        "flexibility": flexibility,
    }


def evaluate_event_request(
    *,
    user_id: str,
    title: str,
    start_dt: datetime,
    duration_minutes: int = 60,
    location: str | None = None,
    raw_text: str = "",
) -> dict[str, Any]:
    end_dt = start_dt + timedelta(minutes=duration_minutes)
    events = list_events_for_day(user_id, start_dt.date())
    conflicts = find_conflicts(events, start_dt=start_dt, end_dt=end_dt)
    flexibility = classify_event_request(title, raw_text)
    draft = _draft(
        title=title,
        start_dt=start_dt,
        end_dt=end_dt,
        location=location,
        raw_text=raw_text,
        flexibility=flexibility,
    )

    if not conflicts:
        return {
            "action": "create",
            "draft": draft,
            "conflicts": [],
            "message": f"'{title}' 일정을 {_format_korean_date(start_dt)} {_format_korean_time(start_dt)}에 추가했어요.",
        }

    conflict_names = _format_conflict_names(conflicts)
    if flexibility == "flexible":
        slot = recommend_slot(events, requested_start=start_dt, duration_minutes=duration_minutes)
        if slot:
            return {
                "action": "recommend_slot",
                "draft": draft,
                "conflicts": conflicts,
                "recommended_slot": slot,
                "message": (
                    f"{_format_korean_date(start_dt)} {_format_korean_time(start_dt)}에는 {conflict_names} 일정이 있어요. "
                    f"'{title}'은 {slot['label']} 하는 게 좋아 보여요. 이 시간으로 넣을까요?"
                ),
            }
        return {
            "action": "needs_confirmation",
            "draft": draft,
            "conflicts": conflicts,
            "message": (
                f"{_format_korean_date(start_dt)} {_format_korean_time(start_dt)}에는 {conflict_names} 일정이 있고, "
                f"오늘 안에 충분한 빈 시간이 잘 안 보여요. 그래도 '{title}'을 같은 시간에 넣을까요?"
            ),
        }

    return {
        "action": "needs_confirmation",
        "draft": draft,
        "conflicts": conflicts,
        "message": (
            f"{_format_korean_date(start_dt)} {_format_korean_time(start_dt)}에는 {conflict_names} 일정이 있어요. "
            f"그래도 '{title}'을 같은 시간에 넣을까요, 아니면 다른 시간을 볼까요?"
        ),
    }


def save_event_draft(user_id: str, draft: dict[str, Any], *, slot: dict[str, Any] | None = None) -> dict[str, Any]:
    title = str(draft.get("title") or "새 일정")
    start_at = str((slot or draft).get("start_at") or draft.get("start_at"))
    end_at = str((slot or draft).get("end_at") or draft.get("end_at"))
    event_id = add_event(
        user_id=user_id,
        title=title,
        start_at=start_at,
        end_at=end_at,
        location=draft.get("location"),
        is_all_day=0,
    )
    start_dt = _safe_parse_iso(start_at) or now_local()
    return {
        "event_id": event_id,
        "title": title,
        "start_at": start_at,
        "end_at": end_at,
        "message": f"'{title}' 일정을 {_format_korean_date(start_dt)} {_format_korean_time(start_dt)}에 추가했어요.",
    }


def is_affirmative(text: str) -> bool:
    compact = re.sub(r"\s+", "", text or "")
    return bool(re.search(r"^(응|어|그래|좋아|ㅇㅇ|오케이|ok|okay|그렇게|그때로|추천한시간|넣어|추가|저장|그래도)", compact, re.I))


def is_negative(text: str) -> bool:
    compact = re.sub(r"\s+", "", text or "")
    return bool(re.search(r"^(아니|ㄴㄴ|취소|하지마|넣지마|됐어|그만)", compact))
