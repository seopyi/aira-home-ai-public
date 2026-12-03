from __future__ import annotations

import re
from datetime import datetime, date, time, timedelta
from typing import Optional

from aria_core.text.domain import LATE_NIGHT_HOURS
from aria_core.time_utils import now_local


# 한국어 숫자 → 정수 변환
_KR_NUM: dict[str, int] = {
    "한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5,
    "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9, "열": 10,
}

# 한국어 요일 오프셋 단어
_KR_DAY_OFFSET: dict[str, int] = {
    "이틀": 2, "사흘": 3, "나흘": 4, "닷새": 5, "엿새": 6,
}


def _kr_num(text: str, fallback: int = 1) -> int:
    """텍스트에서 한국어 숫자 또는 아라비아 숫자를 찾아 반환."""
    m = re.search(r"(\d+)", text)
    if m:
        return int(m.group(1))
    for kr, val in _KR_NUM.items():
        if kr in text:
            return val
    return fallback


def parse_date_range(text: str, now: Optional[datetime] = None) -> Optional[tuple[date, date]]:
    """
    "이번 주", "다음 주", "지난 주", "이번 달" 등을 (start_date, end_date) 튜플로 반환.
    단일 날짜 표현이면 None 반환 → parse_datetime 으로 폴백.
    """
    if now is None:
        now = now_local()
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

    if "지난달" in text or "지난 달" in text:
        m = today.month - 1 or 12
        y = today.year - (1 if today.month == 1 else 0)
        start = today.replace(year=y, month=m, day=1)
        if start.month == 12:
            end = start.replace(year=start.year + 1, month=1, day=1) - timedelta(days=1)
        else:
            end = start.replace(month=start.month + 1, day=1) - timedelta(days=1)
        return start, end

    # ── 주말 범위 ─────────────────────────────────
    if "다음주말" in text or "다음 주말" in text:
        sat = today - timedelta(days=today.weekday()) + timedelta(days=12)
        return sat, sat + timedelta(days=1)

    if "이번주말" in text or "이번 주말" in text or "주말" in text:
        sat = today - timedelta(days=today.weekday()) + timedelta(days=5)
        return sat, sat + timedelta(days=1)

    # ── 주 범위 ──────────────────────────────────
    week_offset: Optional[int] = None
    if "다음다음주" in text or "다다음주" in text:
        week_offset = 2
    elif "다음주" in text or "다음 주" in text:
        week_offset = 1
    elif "이번주" in text or "이번 주" in text:
        week_offset = 0
    elif "지난주" in text or "지난 주" in text:
        week_offset = -1

    if week_offset is not None and "요일" not in text:
        days_since_mon = today.weekday()
        week_start = today - timedelta(days=days_since_mon) + timedelta(weeks=week_offset)
        return week_start, week_start + timedelta(days=6)

    return None


def parse_datetime(text: str, now: Optional[datetime] = None) -> Optional[datetime]:
    """
    한국어 날짜/시간 표현을 datetime으로 변환한다.

    지원 표현:
      오늘, 내일, 모레, 글피, 이틀후, 사흘후
      이번주/다음주/지난주 + 요일
      N월 N일 / N일 (당월)
      오전/오후/저녁/아침/점심/밤 + N시 N분
      N분 후, N시간 후, N시간 M분 후
      한 시간 반, 두 시간 반
      밤 12시, 밤 1~4시 → 그날 밤이 지난 다음 날 새벽
      이번 주말, 다음 주말
    """
    if now is None:
        now = now_local()

    time_range = parse_time_range(text, now=now)
    if time_range:
        return time_range[0]

    parsed = _extract_all(text, now)
    return _build_datetime(parsed, now)


_CLOCK = r"(?:(?:오전|오후|아침|저녁|밤|새벽)\s*)?(?:\d{1,2}\s*시(?!간)(?:\s*(?:\d{1,2}\s*분|반))?|\d{1,2}:\d{2})"
TIME_RANGE_PATTERN = rf"(?P<start>{_CLOCK})\s*(?:부터|[~～])\s*(?P<end>{_CLOCK})(?:\s*까지)?"


def parse_time_range(text: str, now: Optional[datetime] = None) -> Optional[tuple[datetime, datetime]]:
    """Keep a clock range's start and end separate; inherit an omitted AM/PM."""
    now = now or now_local()
    match = re.search(TIME_RANGE_PATTERN, text)
    if not match:
        return None
    start_parts = _extract_all(text[:match.start()] + match.group("start"), now)
    start = _build_datetime(start_parts, now)
    if start is None:
        return None
    end_text = match.group("end")
    explicit_period = bool(re.search(r"오전|오후|아침|저녁|밤|새벽", end_text))
    if not explicit_period:
        # 밤 12시부터 6시: the end is already past midnight, not 밤 6시 (18:00).
        inherited = "새벽" if start_parts.get("midnight_rollover") else start_parts.get("time_of_day_label", "")
        end_text = str(inherited) + end_text
    end_parts = _extract_all(end_text, start)
    end = _build_datetime(end_parts, start)
    if end is None:
        return None
    if end <= start:
        # 11시부터 1시: cross noon. Explicit 밤→오전: cross midnight.
        end += timedelta(hours=24 if explicit_period else 12)
        if end <= start:
            end += timedelta(hours=12)
    return start, end


def parse_date_only(text: str, now: Optional[datetime] = None) -> Optional[date]:
    """The spoken calendar day: "오늘 밤 12시까지" is still 오늘."""
    now = now or now_local()
    parsed = _extract_all(text, now)
    parsed.pop("midnight_rollover", None)
    dt = _build_datetime(parsed, now)
    return dt.date() if dt else None


def move_to_date(dt: datetime, base: date, text: str) -> datetime:
    """Put a parsed clock on the day of `base`, with "밤 12시" ending that day.

    A `base` datetime that is itself past midnight (01:00) already belongs to
    that night, so moving it to "밤 2시" stays on the same date.
    """
    past_midnight = isinstance(base, datetime) and base.hour < 5
    moved = datetime.combine(base.date() if isinstance(base, datetime) else base, dt.time())
    if not past_midnight and any(_is_late_night(m) and int(m.group(1)) % 12 == dt.hour for m in re.finditer(_NIGHT_CLOCK, text)):
        moved += timedelta(days=1)
    return moved


def parse_change_datetime(text: str, now: Optional[datetime] = None) -> Optional[datetime]:
    """Choose the destination clock in '9시 대신 10시로 바꿔줘'."""
    now=now or now_local()
    parsed=parse_datetime(text,now=now)
    if not parsed:return None
    clocks=list(re.finditer(_CLOCK,text))
    if len(clocks)<2:return parsed
    destination=None
    for clock in clocks:
        tail=text[clock.end():]
        if re.match(r"\s*(?:으로|로)\s*(?:바꿔|옮겨|변경|수정|미뤄|늦춰|당겨|맞춰)",tail):destination=clock
    if destination is None and re.search(r"대신|말고|인데|이었다가|였는데",text):destination=clocks[-1]
    if destination is None:
        return None  # Multiple clocks without a destination need clarification.
    expression=destination[0]
    if not re.search(r"오전|오후|아침|저녁|밤|새벽",expression):
        labels=re.findall(r"오전|오후|아침|저녁|밤|새벽",text[:destination.start()])
        if labels:expression=labels[-1]+" "+expression
    # The source clock ("밤 12시 대신 9시") must not shift the destination's date.
    day=parse_date_only(text,now=now) or parsed.date()
    return parse_datetime(expression,now=now if day==now.date() else datetime.combine(day,time.max))


def has_time_expression(text: str) -> bool:
    return bool(re.search(r"\d{1,2}:\d{2}|\d+\s*(?:시|분\s*[뒤후])|(?:한|두|세|네|다섯)\s*시간\s*[뒤후반]|오전|오후|아침|점심|낮|저녁|밤|새벽|자정", text))


def has_date_expression(text: str) -> bool:
    return bool(re.search(r"\d{4}-\d{2}-\d{2}|오늘|내일|모레|글피|이틀|사흘|나흘|닷새|엿새|주말|요일|이번\s*주|다음\s*주|지난\s*주|\d+\s*(?:월|일)", text))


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


# Only a clock right after 밤 is a night clock: "2시에 밤 사기" stays 2시.
_NIGHT_CLOCK = r"밤\s*(?:에|늦게)?\s*(\d{1,2})\s*(?:시(?!\s*간)|:\d{2})"


def _is_late_night(match: re.Match[str]) -> bool:
    return int(match.group(1)) in LATE_NIGHT_HOURS


def _extract_all(text: str, now: datetime) -> dict:
    result: dict = {}
    iso = re.search(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)",text)
    year = re.search(r"(\d{4})\s*년",text)
    if iso:
        result.update(year=int(iso[1]),month=int(iso[2]),day=int(iso[3]))
    elif year:
        result["year"]=int(year[1])

    # ── 한국어 날 단위 오프셋 (이틀, 사흘 등) ──────
    for word, offset in _KR_DAY_OFFSET.items():
        pattern = rf"{word}\s*[뒤후]?"
        if re.search(pattern, text):
            result["date_offset"] = offset
            break

    # ── 상대 날짜 ──────────────────────────────
    if "date_offset" not in result:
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
    elif "지난주" in text or "지난 주" in text:
        result["week_offset"] = -1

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

    # ── N일 (월 없이 일만) — 당월 또는 다음달 ──
    elif "month" not in result:
        m = re.search(r"(?<!\d)(\d{1,2})\s*일(?!\s*[뒤후])", text)
        if m:
            day_val = int(m.group(1))
            if 1 <= day_val <= 31:
                result["day_only"] = day_val

    # ── 시간대 (오전/오후/저녁...) ─────────────
    for label, (h, mn) in _TIME_OF_DAY.items():
        if label in text:
            result["time_of_day"] = (h, mn)
            result["time_of_day_label"] = label
            break

    # ── N시간 M분 뒤/후 ────────────────────────
    hour_minute_match = re.search(
        r"(한|두|세|네|다섯|\d+)\s*시간\s*(\d+)\s*분\s*[뒤후있]", text
    )
    if hour_minute_match:
        hours = _kr_num(hour_minute_match.group(1))
        result["relative_minutes"] = hours * 60 + int(hour_minute_match.group(2))

    # ── N시간 반 (한국어 숫자 포함) ────────────
    half_hour_match = re.search(
        r"(한|두|세|네|다섯|\d+)\s*시간\s*반", text
    )
    if half_hour_match and "relative_minutes" not in result:
        hours = _kr_num(half_hour_match.group(1))
        result["relative_minutes"] = hours * 60 + 30

    # ── N시간 뒤/후 ────────────────────────────
    if "relative_minutes" not in result:
        m_rel_h = re.search(r"(한|두|세|네|다섯|\d+)\s*시간\s*[뒤후있]", text)
        if m_rel_h:
            result["relative_hours"] = _kr_num(m_rel_h.group(1))

    # ── N분 뒤/후 ──────────────────────────────
    m_rel_m = re.search(r"(\d+)\s*분\s*[뒤후있]", text)
    if m_rel_m and "relative_minutes" not in result:
        result["relative_minutes"] = int(m_rel_m.group(1))

    # ── 밤 12시, 밤 1~4시 (자정을 넘긴 시각) ────
    late_night = {m.start(1) for m in re.finditer(_NIGHT_CLOCK, text) if _is_late_night(m)}

    # ── N시 ────────────────────────────────────
    m_h = re.search(r"(\d{1,2})\s*시(?!\s*간)", text)
    if m_h:
        hour = int(m_h.group(1))
        label = result.get("time_of_day_label", "")
        if m_h.start(1) in late_night:
            hour %= 12
            result["midnight_rollover"] = True
        elif label in ("오전", "아침", "새벽") and hour == 12:
            hour = 0
        elif label in ("오후", "저녁", "밤") and hour < 12:
            hour += 12
        result["hour"] = hour

    # ── N시 반 ─────────────────────────────────
    m_half = re.search(r"(\d{1,2})\s*시\s*반", text)
    if m_half and "minute" not in result:
        result["minute"] = 30

    # ── N분 ────────────────────────────────────
    m_min = re.search(r"\d{1,2}\s*시\s*(\d{1,2})\s*분", text)
    if m_min:
        result["minute"] = int(m_min.group(1))
    colon = re.search(r"(?<!\d)(\d{1,2}):(\d{2})(?!\d)",text)
    if colon:
        hour=int(colon[1]);label=result.get("time_of_day_label","")
        result.pop("midnight_rollover",None)
        if colon.start(1) in late_night:
            hour%=12;result["midnight_rollover"]=True
        elif label in ("오전","아침","새벽") and hour==12:hour=0
        elif label in ("오후","저녁","밤") and hour<12:hour+=12
        result.update(hour=hour,minute=int(colon[2]))

    return result


def _build_datetime(p: dict, now: datetime) -> Optional[datetime]:
    # ── 상대 분 → 즉시 반환 ──────────────────────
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
            candidate = date(p.get("year",now.year), p["month"], p["day"])
            if candidate < now.date() and "year" not in p:
                candidate = date(now.year + 1, p["month"], p["day"])
            target_date = candidate
        except ValueError:
            return None

    elif "day_only" in p:
        # 당월 기준 — 이미 지났으면 다음달
        try:
            candidate = now.date().replace(day=p["day_only"])
            if candidate < now.date():
                # 다음달
                m = now.month % 12 + 1
                y = now.year + (1 if now.month == 12 else 0)
                candidate = date(y, m, p["day_only"])
            target_date = candidate
        except ValueError:
            return None

    elif "weekday" in p:
        week_offset = p.get("week_offset", None)
        target_weekday = p["weekday"]
        current_weekday = now.weekday()

        if week_offset is None:
            days_ahead = (target_weekday - current_weekday) % 7
            if days_ahead == 0:
                days_ahead = 7
        else:
            days_ahead = target_weekday - current_weekday + 7 * week_offset

        target_date = (now + timedelta(days=days_ahead)).date()

    elif "weekend" in p:
        week_offset = p.get("week_offset", 0)
        days_to_sat = 5 - now.weekday()
        target_date = (now + timedelta(days=days_to_sat + week_offset * 7)).date()

    elif "week_offset" in p:
        week_offset = p["week_offset"]
        if week_offset < 0:
            # 지난주 월요일
            days_to_mon = now.weekday() + 7
            target_date = (now - timedelta(days=days_to_mon)).date()
        else:
            days_to_mon = (7 - now.weekday()) % 7 or 7
            target_date = (now + timedelta(days=days_to_mon + (week_offset - 1) * 7)).date()

    # 날짜를 아예 못 잡으면 None
    if target_date is None and "hour" not in p and "time_of_day" not in p:
        return None

    # 날짜 없고 시간만 있으면 오늘로
    date_omitted = target_date is None
    if date_omitted:
        target_date = now.date()

    # ── 시간 결정 ──────────────────────────────
    if "hour" in p:
        hour = p["hour"]
        minute = p.get("minute", 0)
    elif "time_of_day" in p:
        hour, minute = p["time_of_day"]
        if "minute" in p:
            minute = p["minute"]
    else:
        hour, minute = 9, 0

    try:
        result = datetime(target_date.year, target_date.month, target_date.day, hour, minute)
    except ValueError:
        return None
    # 새벽 0시 30분에 말한 "밤 1시"는 내일이 아니라 곧 올 1시다.
    if p.get("midnight_rollover") and not (date_omitted and result > now):
        result += timedelta(days=1)
    return result
