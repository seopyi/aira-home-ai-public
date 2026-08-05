"""
기상 알람 추천 + 설명 생성 모듈

- DB에서 일정 가져오기
- 첫 일정 기준으로 기상 시간 계산
- 필요하면 GPT로 '왜 이 시간이 좋은지' 설명 문장 생성
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional, Tuple

from aria_core.db.calendar import list_events


def get_first_event_of_day(day: datetime) -> Optional[dict]:
    """해당 날짜의 첫 번째 일정 반환 (없으면 None)"""
    date_str = day.strftime("%Y-%m-%d")
    start = f"{date_str}T00:00:00"
    end = f"{date_str}T23:59:59"
    events = list_events(start_date=start, end_date=end)
    if not events:
        return None
    # start_at 기준으로 정렬되어 온다고 가정 (calendar.py에서 ORDER BY)
    return events[0]


def recommend_wake_time(
    target_day: datetime,
    commute_minutes: int = 30,
    prep_minutes: int = 40,
    buffer_minutes: int = 10,
) -> Tuple[Optional[datetime], Optional[dict]]:
    """
    첫 일정 기준으로 기상 시간 추천.

    - commute_minutes: 집→장소 이동 시간
    - prep_minutes: 준비 시간(씻기, 아침 등)
    - buffer_minutes: 여유 시간

    반환: (wake_time, first_event)
    """
    first_event = get_first_event_of_day(target_day)
    if not first_event:
        return None, None

    start_at = datetime.fromisoformat(first_event["start_at"])
    total_before = timedelta(
        minutes=commute_minutes + prep_minutes + buffer_minutes
    )
    wake_time = start_at - total_before
    return wake_time, first_event


def generate_wake_message(
    wake_time: datetime,
    first_event: dict,
    target_day: datetime,
) -> str:
    """
    GPT 호출 없이, 로컬에서 기상 알람 멘트 생성 (토큰 비용 0원).
    """
    title = first_event["title"]
    location = first_event.get("location") or ""
    when = wake_time.strftime("%H시 %M분").replace(" 00분", "시 정각")
    base = f"{when}에 일어나면 '{title}' 일정에 여유 있게 도착할 수 있어요."
    if location:
        base += f" 장소는 {location}입니다."
    return base


if __name__ == "__main__":
    today = datetime.now()  # 내일 기상 알람이면 + timedelta(days=1) 사용

    wake_time, first_event = recommend_wake_time(today)
    if not wake_time:
        print("해당 날짜에 일정이 없습니다. 기상 알람 추천 불가.")
    else:
        msg = generate_wake_message(wake_time, first_event, today)
        print("추천 기상 시각:", wake_time)
        print("알람 멘트 예시:", msg)
