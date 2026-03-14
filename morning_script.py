"""
아침 기상 시 TTS용 스크립트 생성 (감성 + 짧게)

- DB(일정, 날씨, 수면) 기반으로 한 문단 멘트 생성.
- 5분 후 재촉용 스크립트는 get_wakeup_followup_scripts().
"""

from __future__ import annotations

from datetime import datetime, timedelta

from config import HOME_ADDRESS
from db.calendar import list_events
from db.sleep_log import get_last_night_sleep_hours
from route_calculator import get_route_times, calculate_departure_time
from weather_client import get_weather_brief


def _format_korean_time(dt: datetime) -> str:
    """오전 9시, 오후 3시 30분 형태."""
    hour, minute = dt.hour, dt.minute
    ampm = "오전" if hour < 12 else "오후"
    h12 = hour % 12
    if h12 == 0:
        h12 = 12
    if minute == 0:
        return f"{ampm} {h12}시"
    return f"{ampm} {h12}시 {minute}분"


def build_morning_wakeup_script(user_id: str = "default") -> str:
    """
    아침 기상 멘트 한 문단 (감성 한 줄 + 날씨 + 첫 일정, 짧게).
    """
    now = datetime.now()
    time_txt = _format_korean_time(now)
    parts = [f"좋은 아침이에요. 지금 {time_txt}예요."]

    # 수면 (있으면 감성 한 줄)
    sleep_h = get_last_night_sleep_hours(user_id)
    if sleep_h is not None:
        if sleep_h >= 6:
            parts.insert(1, "잘 주무셨어요.")
        else:
            parts.insert(1, "잠이 조금 부족하니까 오늘은 무리하지 마세요.")

    # 날씨
    weather = get_weather_brief(hours_ahead=0)
    if weather:
        parts.append(weather)
    else:
        parts.append("오늘 날씨는 확인해 보시고요.")

    # 오늘 첫 일정
    today = now.strftime("%Y-%m-%d")
    start = today + "T00:00:00"
    end = today + "T23:59:59"
    events = list_events(user_id=user_id, start_date=start, end_date=end)
    first_event = None
    for e in events:
        try:
            s = datetime.fromisoformat(e["start_at"])
            if s >= now:
                first_event = e
                break
        except Exception:
            continue

    if first_event:
        title = first_event.get("title") or "일정"
        event_time = _format_korean_time(datetime.fromisoformat(first_event["start_at"]))
        location = first_event.get("location") or ""
        route = get_route_times(origin=HOME_ADDRESS, destination=location, user_text="")
        commute = route.get("driving", 30)
        _, dep_korean = calculate_departure_time(
            first_event["start_at"],
            commute_minutes=commute,
            prep_minutes=10,
        )
        if dep_korean:
            parts.append(f"첫 일정 {event_time} {title}니까 {dep_korean}쯤 나가시면 돼요.")
        else:
            parts.append(f"첫 일정 {event_time} {title}예요.")
    else:
        parts.append("오늘 일정은 비어 있어서 여유 있게 보내시면 돼요.")

    parts.append("1분만 스트레칭해 보세요. 좋은 하루 되세요.")
    return " ".join(parts)


def get_wakeup_followup_scripts() -> list[str]:
    """
    5분 지났을 때 재촉 멘트 후보 (자연스럽고 감성).
    카메라로 기상 감지 안 됐을 때 한 번 더 말해줄 때 사용.
    """
    return [
        "5분 지났어요. 정신 차리고 일어나서 하루를 시작해 보세요.",
        "5분이에요. 어서 일어나요. 오늘도 잘할 수 있어요.",
        "이미 5분 지났어요. 조금만 일어나 보세요. 좋은 하루 보낼 수 있을 거예요.",
    ]
