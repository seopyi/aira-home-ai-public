from __future__ import annotations

import re
from datetime import datetime, date, timedelta
from typing import Optional


def parse_date_range(text: str, now: Optional[datetime] = None) -> Optional[tuple[date, date]]:
    """
    "이번 주", "다음 주", "이번 달" 등을 (start_date, end_date) 튜플로 반환.
    단일 날짜 표현이면 None 반환 → parse_datetime 으로 폴백.
    """
    if now is None:
        now = datetime.now()
    today = now.date()

    # ── 월 범위 ──────────────────────────────────
    if "이번달" in text or "이번 달" in text:
        start = today.replace(day=1)
        if start.month == 12:
            end = start.replace(year=start.year + 1, month=1, day=1) - timedelta(days=1)
        else:
            end = start.replace(month=start.month + 1, day=1) - timedelta(days=1)
        return start, end

    if "다음달" in text or "다음 달" in text:
        m = today.month % 12 + 1
        y = today.year + (1 if today.month == 12 else 0)
        start = today.replace(year=y, month=m, day=1)
        if start.month == 12:
            end = start.replace(year=start.year + 1, month=1, day=1) - timedelta(days=1)
        else:
            end = start.replace(month=start.month + 1, day=1) - timedelta(days=1)
        return start, end

    # ── 주말 범위 ─────────────────────────────────
    if "다음주말" in text or "다음 주말" in text:
        days_to_sat = (5 - today.weekday()) % 7 or 7
        sat = today + timedelta(days=days_to_sat + 7)
        return sat, sat + timedelta(days=1)

    if "이번주말" in text or "이번 주말" in text or "주말" in text:
        days_to_sat = (5 - today.weekday()) % 7
        if days_to_sat == 0 and today.weekday() != 5:
            days_to_sat = 7
        sat = today + timedelta(days=days_to_sat)
        return sat, sat + timedelta(days=1)

    # ── 주 범위 ──────────────────────────────────
    week_offset: Optional[int] = None
    if "다음다음주" in text or "다다음주" in text:
        week_offset = 2
    elif "다음주" in text or "다음 주" in text:
        week_offset = 1
    elif "이번주" in text or "이번 주" in text:
        week_offset = 0

    if week_offset is not None and "요일" not in text:
        days_since_mon = today.weekday()
        week_start = today - timedelta(days=days_since_mon) + timedelta(weeks=week_offset)
        return week_start, week_start + timedelta(days=6)

    return None


def parse_datetime(text: str, now: Optional[datetime] = None) -> Optional[datetime]:
    """
    한국어 날짜/시간 표현을 datetime으로 변환한다.

    지원 표현:
      오늘, 내일, 모레, 글피
      이번주/다음주 + 요일
      N월 N일
      오전/오후/저녁/아침/점심/밤 + N시 N분
      N분 후, N시간 후
      이번 주말, 다음 주말
    """
    if now is None:
        now = datetime.now()

    parsed = _extract_all(text, now)
    return _build_datetime(parsed, now)


def parse_date_only(text: str, now: Optional[datetime] = None) -> Optional[date]:
    dt = parse_datetime(text, now)
    return dt.date() if dt else None


# ─────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────

_WEEKDAY_KR = {"월": 0, "화": 1, "수": 2, "목": 3, "금": 4, "토": 5, "일": 6}

_TIME_OF_DAY = {
    "새벽": (2, 0),
    "아침": (8, 0),
    "오전": (10, 0),
    "점심": (12, 0),
    "낮": (13, 0),
    "오후": (15, 0),
    "저녁": (18, 0),
    "밤": (21, 0),
    "자정": (0, 0),
}


def _extract_all(text: str, now: datetime) -> dict:
    result: dict = {}

    # ── 상대 날짜 ──────────────────────────────
    if "글피" in text:
        result["date_offset"] = 3
    elif "모레" in text:
        result["date_offset"] = 2
    elif "내일" in text:
        result["date_offset"] = 1
    elif "오늘" in text:
        result["date_offset"] = 0

    # ── 주 오프셋 ──────────────────────────────
    if "다음다음주" in text or "다다음주" in text:
        result["week_offset"] = 2
    elif "다음주" in text or "다음 주" in text:
        result["week_offset"] = 1
    elif "이번주" in text or "이번 주" in text:
        result["week_offset"] = 0

    # ── 주말 ───────────────────────────────────
    if "주말" in text:
        result["weekend"] = True

    # ── 요일 ───────────────────────────────────
    for kr, num in _WEEKDAY_KR.items():
        if f"{kr}요일" in text:
            result["weekday"] = num
            break

    # ── N월 N일 ────────────────────────────────
    m = re.search(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일", text)
    if m:
        result["month"] = int(m.group(1))
        result["day"] = int(m.group(2))

    # ── 시간대 (오전/오후/저녁...) ─────────────
    for label, (h, mn) in _TIME_OF_DAY.items():
        if label in text:
            result["time_of_day"] = (h, mn)
            result["time_of_day_label"] = label
            break

    # ── N시 ────────────────────────────────────
    m = re.search(r"(\d{1,2})\s*시(?!\s*간)", text)
    if m:
        hour = int(m.group(1))
        # 오후/저녁이면 12 더하기
        label = result.get("time_of_day_label", "")
        if label in ("오후", "저녁", "밤") and hour < 12:
            hour += 12
        elif label in ("새벽",) and hour >= 6:
            pass  # 새벽 7시 같은 경우는 그대로
        result["hour"] = hour

    # ── N분 ────────────────────────────────────
    m = re.search(r"(\d{1,2})\s*분(?!\s*[뒤후])", text)
    if m:
        result["minute"] = int(m.group(1))

    # ── N분 후 / N시간 후 ──────────────────────
    m = re.search(r"(\d+)\s*분\s*[뒤후]", text)
    if m:
        result["relative_minutes"] = int(m.group(1))

    m = re.search(r"(\d+)\s*시간\s*[뒤후]", text)
    if m:
        result["relative_hours"] = int(m.group(1))

    return result


def _build_datetime(p: dict, now: datetime) -> Optional[datetime]:
    # ── 상대 분/시간 → 즉시 반환 ───────────────
    if "relative_minutes" in p:
        return now + timedelta(minutes=p["relative_minutes"])
    if "relative_hours" in p:
        return now + timedelta(hours=p["relative_hours"])

    # ── 날짜 결정 ──────────────────────────────
    target_date: Optional[date] = None

    if "date_offset" in p:
        target_date = (now + timedelta(days=p["date_offset"])).date()

    elif "month" in p and "day" in p:
        try:
            candidate = date(now.year, p["month"], p["day"])
            if candidate < now.date():
                candidate = date(now.year + 1, p["month"], p["day"])
            target_date = candidate
        except ValueError:
            return None

    elif "weekday" in p:
        week_offset = p.get("week_offset", None)
        target_weekday = p["weekday"]
        current_weekday = now.weekday()

        if week_offset is None:
            # 이번주/다음주 미지정 → 앞으로 오는 가장 가까운 요일
            days_ahead = (target_weekday - current_weekday) % 7
            if days_ahead == 0:
                days_ahead = 7
        elif week_offset == 0:
            # 이번주
            days_ahead = (target_weekday - current_weekday) % 7
        else:
            # 다음주+
            days_ahead = (target_weekday - current_weekday) % 7 + 7 * week_offset

        target_date = (now + timedelta(days=days_ahead)).date()

    elif "weekend" in p:
        week_offset = p.get("week_offset", 0)
        days_to_sat = (5 - now.weekday()) % 7
        if days_to_sat == 0 and week_offset == 0:
            days_to_sat = 7
        target_date = (now + timedelta(days=days_to_sat + week_offset * 7)).date()

    elif "week_offset" in p:
        # 요일 없이 "다음주"만 → 다음주 월요일 기본
        week_offset = p["week_offset"]
        days_to_mon = (7 - now.weekday()) % 7 or 7
        target_date = (now + timedelta(days=days_to_mon + (week_offset - 1) * 7)).date()

    # 날짜를 아예 못 잡으면 None
    if target_date is None and "hour" not in p and "time_of_day" not in p:
        return None

    # 날짜 없고 시간만 있으면 오늘로
    if target_date is None:
        target_date = now.date()

    # ── 시간 결정 ──────────────────────────────
    if "hour" in p:
        hour = p["hour"]
        minute = p.get("minute", 0)
    elif "time_of_day" in p:
        hour, minute = p["time_of_day"]
    else:
        hour, minute = 9, 0  # 시간 미지정 → 오전 9시 기본

    try:
        return datetime(target_date.year, target_date.month, target_date.day, hour, minute)
    except ValueError:
        return None
