"""
아침 기상 시 TTS용 스크립트 생성 (감성 + 짧게)

- DB(일정, 날씨, 수면) 기반으로 한 문단 멘트 생성.
- 5분 후 재촉용 스크립트는 get_wakeup_followup_scripts().
"""

from __future__ import annotations

from datetime import datetime

from aria_core.db.calendar import list_events
from aria_core.db.sleep_log import get_last_night_sleep_hours
from aria_core.location import HomeLocation
from aria_core.time_utils import now_local
from aria_core.weather import get_weather_brief


_WONMI_WEATHER_LOCATION = HomeLocation(
    address="부천시 원미구", lat=37.49660, lon=126.78702, nx=57, ny=125,
)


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
    now = now_local()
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
    weather = get_weather_brief(location=_WONMI_WEATHER_LOCATION)
    if weather:
        parts.append(f"부천시 원미구 날씨예요. {weather}")
    else:
        parts.append("부천시 원미구 날씨를 확인하지 못했어요.")

    # 오늘 첫 일정
    today = now.strftime("%Y-%m-%d")
    start = today + "T00:00:00"
    end = today + "T23:59:59"
    events = list_events(user_id=user_id, start_date=start, end_date=end)
    for event in events:
        try:
            start_at = datetime.fromisoformat(event["start_at"])
            if start_at < now:
                continue
        except (KeyError, TypeError, ValueError):
            continue
        title = event.get("title") or "일정"
        parts.append(f"오늘 첫 일정은 {_format_korean_time(start_at)} {title}입니다.")
        break
    else:
        parts.append("오늘 남은 일정은 없어요.")

    parts.append("좋은 하루 되세요.")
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
