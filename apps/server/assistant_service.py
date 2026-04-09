from __future__ import annotations

import os
import re
from datetime import datetime, timedelta
from typing import Any

from openai import OpenAI

from .agenda_service import build_today_briefing_text
from .bootstrap import ensure_pc_assistant_on_path
from .planning_service import (
    build_leave_briefing_text,
    build_replan_summary_text,
    build_sleep_briefing_text,
    build_today_intelligence,
    ensure_proactive_alarms,
)

ensure_pc_assistant_on_path()

from day_planner import is_day_plan, plan_from_text  # noqa: E402
from home_location import describe_current_home_location, get_current_home_address, set_home_from_address  # noqa: E402
from route_calculator import calculate_departure_time, get_route_times, parse_transport_hint  # noqa: E402
from time_utils import now_iso, now_local  # noqa: E402
from wake_planner import generate_wake_message, recommend_wake_time  # noqa: E402
from weather_client import get_weather_report  # noqa: E402
from db.calendar import add_alarm, list_events  # noqa: E402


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


def _format_alarm_datetime(dt: datetime, base: datetime | None = None) -> str:
    base = base or now_local()
    day_diff = (dt.date() - base.date()).days
    if day_diff == 0:
        return _format_korean_time(dt)
    if day_diff == 1:
        return f"내일 {_format_korean_time(dt)}"
    if day_diff == 2:
        return f"모레 {_format_korean_time(dt)}"
    return f"{dt.month}월 {dt.day}일 {_format_korean_time(dt)}"


def _hours_until_target(target_dt: datetime) -> int:
    delta_seconds = (target_dt - now_local()).total_seconds()
    if delta_seconds <= 0:
        return 0
    return max(1, int((delta_seconds + 3599) // 3600))


def _guess_weather_target_hour(text: str) -> int | None:
    if "새벽" in text:
        return 6
    if "아침" in text or "오전" in text:
        return 9
    if "점심" in text:
        return 12
    if "오후" in text:
        return 15
    if "저녁" in text:
        return 19
    if "밤" in text:
        return 21
    return None


def _extract_weather_query_location(text: str) -> str | None:
    compact = re.sub(r"\s+", " ", text).strip()
    if not compact:
        return None
    if any(token in compact for token in ("우리 집", "우리집", "집 기준", "집 날씨", "우리 집 날씨", "우리집 날씨")):
        return None

    keyword_match = re.search(r"(날씨|기온)", compact)
    if not keyword_match:
        return None

    candidate = compact[: keyword_match.start()].strip(" ,.?")
    if not candidate:
        return None

    candidate = re.sub(r"\d+\s*(분|시간)\s*(뒤|후)", " ", candidate)
    candidate = re.sub(r"(오늘|내일|모레|지금|현재|아침|오전|점심|오후|저녁|밤|새벽)", " ", candidate)
    candidate = re.sub(r"\s+", " ", candidate).strip(" ,.?")
    if candidate in {"", "날씨", "기온"}:
        return None
    return candidate


def _extract_weather_horizon_hours(text: str) -> int:
    relative_hours = re.search(r"(\d+)\s*시간\s*(뒤|후)", text)
    if relative_hours:
        return max(1, int(relative_hours.group(1)))

    relative_minutes = re.search(r"(\d+)\s*분\s*(뒤|후)", text)
    if relative_minutes:
        minutes = int(relative_minutes.group(1))
        if minutes < 45:
            return 0
        return max(1, int((minutes + 59) // 60))

    now = now_local()
    target_hour = _guess_weather_target_hour(text)
    day_offset = None
    if "모레" in text:
        day_offset = 2
    elif "내일" in text:
        day_offset = 1
    elif "오늘" in text or target_hour is not None:
        day_offset = 0

    if day_offset is None:
        return 0

    if target_hour is None:
        target_hour = 9 if day_offset > 0 else 0

    target_dt = now.replace(hour=target_hour, minute=0, second=0, microsecond=0) + timedelta(days=day_offset)
    if day_offset == 0 and target_dt <= now:
        return 0
    return _hours_until_target(target_dt)


def _handle_now_time(_: str, user_id: str) -> tuple[str, bool]:
    now = now_local()
    return f"지금은 {_format_korean_time(now)}예요.", False


def _handle_today_briefing(_: str, user_id: str) -> tuple[str, bool]:
    return build_today_briefing_text(user_id=user_id), False


def _handle_leave_briefing(_: str, user_id: str) -> tuple[str, bool]:
    return build_leave_briefing_text(user_id=user_id), False


def _handle_sleep_briefing(_: str, user_id: str) -> tuple[str, bool]:
    return build_sleep_briefing_text(user_id=user_id), False


def _handle_replan(_: str, user_id: str) -> tuple[str, bool]:
    return build_replan_summary_text(user_id=user_id), False


def _handle_weather_query(text: str, user_id: str) -> tuple[str, bool]:
    address = _extract_weather_query_location(text)
    hours_ahead = _extract_weather_horizon_hours(text)
    report = get_weather_report(hours_ahead=hours_ahead, address=address)
    address_label = address or get_current_home_address()
    if not report:
        return (
            f"{address_label} 기준으로 날씨 정보를 가져오지 못했어요. 잠시 후에 다시 한 번만 물어봐 줄래요?",
            False,
        )
    resolved_address = str(report.get("address") or address_label)
    summary = str(report.get("summary") or "").strip()
    return f"{resolved_address} 기준으로 {summary}", False


def _handle_set_home_location(text: str, user_id: str) -> tuple[str, bool]:
    m = re.search(r"(우리\s*집은|집\s*주소는|집은)\s*(.+)", text)
    if m:
        addr = m.group(2)
    else:
        parts = re.split(r"집은", text, maxsplit=1)
        addr = parts[1] if len(parts) == 2 else text

    addr = addr.strip()
    splitter = re.search(r"(현재|지금|오늘|내일|모레|날씨|기온)", addr)
    if splitter:
        addr = addr[: splitter.start()].strip()
    m_end = re.search(r"(야|이야)\s", addr)
    if m_end:
        addr = addr[: m_end.start()].strip()
    addr = re.sub(r"(야|이야|입니다|에요|예요)[.!?]*$", "", addr).strip()
    if not addr:
        return "집 위치를 잘 못 알아들었어요. '우리 집은 부천시 ○○동이야'처럼 말해 줄래요?", False

    msg = set_home_from_address(addr)
    if "날씨" in text or "기온" in text:
        weather_hours = _extract_weather_horizon_hours(text)
        report = get_weather_report(hours_ahead=weather_hours)
        if report and report.get("summary"):
            msg += f" 그리고 {report['address']} 기준으로 {report['summary']}"
    return msg, True


def _handle_home_location_query(_: str, user_id: str) -> tuple[str, bool]:
    description = describe_current_home_location()
    if description:
        return description, False
    return "아직 집 주소를 제대로 저장해 두지 않았어요. '우리 집은 경기도 부천시 ○○동이야'처럼 한 번만 알려주면 기억해 둘게요.", False


def _handle_transport_selection(text: str, user_id: str) -> tuple[str, bool]:
    transport = parse_transport_hint(text)
    if not transport:
        return "어떤 교통수단으로 가실 건가요? 도보, 차, 대중교통 중에 말씀해 주세요.", False

    now = now_local()
    today_str = now.strftime("%Y-%m-%d")
    start = now.isoformat(timespec="seconds")
    end = f"{today_str}T23:59:59"
    events = list_events(user_id=user_id, start_date=start, end_date=end)
    if not events:
        return "오늘 남은 일정이 없어서 출발 시간 추천이 어렵네요.", False

    next_event = None
    next_start_dt: datetime | None = None
    for event in events:
        candidate = _safe_parse_iso(event.get("start_at"))
        if not candidate or candidate < now:
            continue
        if next_start_dt is None or candidate < next_start_dt:
            next_start_dt = candidate
            next_event = event

    if not next_event or not next_start_dt:
        return "오늘 남은 일정이 없어서 출발 시간 추천이 어렵네요.", False

    location = next_event.get("location") or ""
    route_times = get_route_times(origin=get_current_home_address(), destination=location, user_text=text)
    commute_min = int(route_times.get(transport) or 30)
    dep_iso, dep_korean = calculate_departure_time(next_event["start_at"], commute_minutes=commute_min, prep_minutes=10)
    if not dep_korean:
        return "출발 시간을 계산하는 중 문제가 생겼어요.", False

    title = next_event.get("title") or "일정"
    event_time = _format_korean_time(next_start_dt)
    transport_name = {"walking": "도보", "driving": "차", "transit": "대중교통"}.get(transport, "그 교통수단")
    dep_dt = _safe_parse_iso(dep_iso)
    if dep_dt and dep_dt < now:
        return (
            f"지금 시간 기준으로는 {dep_korean}에 출발해야 하는데, 이미 시간이 지나서 약간 늦을 수 있어요. 가능하면 빠르게 준비하시거나 일정 시간을 조정하는 것도 고려해 보세요.",
            False,
        )
    return f"'{title}' 일정({event_time})까지 {transport_name}로 약 {commute_min}분 걸리니까, {dep_korean}쯤 출발하시면 여유 있을 것 같아요.", False


def _handle_condition_check(text: str, user_id: str) -> tuple[str, bool]:
    intelligence = build_today_intelligence(user_id=user_id)
    condition = intelligence.get("condition") or {}
    load_guidance = intelligence.get("load_guidance") or {}
    score = int(condition.get("score") or 0)
    label = str(condition.get("label") or "보통")
    focus_hours = float(condition.get("focus_hours") or 0.0)

    sleep_hours_hint: float | None = None
    m = re.search(r"(\d+(?:\.\d+)?)\s*시간", text)
    if m:
        try:
            sleep_hours_hint = float(m.group(1))
        except Exception:
            sleep_hours_hint = None

    parts: list[str] = []
    if sleep_hours_hint is not None:
        parts.append(f"어제 {sleep_hours_hint:.1f}시간 정도 주무신 거로 이해했어요.")
    parts.append(f"지금 컨디션 흐름은 {score}점 정도로 {label} 쪽에 가깝고, 오늘 집중 일정은 약 {focus_hours:.1f}시간으로 보여요.")
    guidance = str(load_guidance.get("message") or "").strip()
    if guidance:
        parts.append(guidance)
    else:
        parts.append("무리하지 말고 중요한 것부터 천천히 처리하는 편이 좋아 보여요.")
    return " ".join(parts), False


def _format_relative_alarm_label(amount: int, unit: str) -> str:
    return f"{amount}{unit}"


def _handle_relative_alarm(text: str, user_id: str) -> tuple[str, bool]:
    m = re.search(r"(\d+)\s*(분|시간)\s*(뒤|후|있다가|있다)", text)
    if not m:
        return "시간 표현을 한 번 더 말해 주세요. 예를 들면 30분 뒤에 알람 맞춰줘처럼 말씀하시면 돼요.", False
    amount = int(m.group(1))
    unit = m.group(2)
    if amount <= 0:
        return "0분보다는 조금 뒤로 잡아야 해서요. 1분 이상으로 말씀해 주세요.", False
    if unit == "분" and amount > 24 * 60:
        return "분 단위가 너무 길어서요. 그 정도면 시간이나 날짜로 말씀해 주시면 더 정확하게 잡아드릴 수 있어요.", False
    if unit == "시간" and amount > 24 * 14:
        return "시간 단위가 너무 길어서요. 날짜나 구체적인 시각으로 말씀해 주시면 더 정확하게 잡아드릴게요.", False

    delta = timedelta(minutes=amount) if unit == "분" else timedelta(hours=amount)
    now = now_local()
    trigger_dt = now + delta
    add_alarm(
        user_id=user_id,
        trigger_at=trigger_dt.isoformat(timespec="seconds"),
        title=f"{_format_relative_alarm_label(amount, unit)} 뒤 알람",
        alarm_type="relative",
    )
    return f"{_format_relative_alarm_label(amount, unit)} 뒤인 {_format_alarm_datetime(trigger_dt, base=now)}에 알람으로 알려드릴게요.", True


def _handle_wake_recommend(text: str, user_id: str) -> tuple[str, bool]:
    base = now_local()
    if "모레" in text:
        base = base + timedelta(days=2)
    elif "내일" in text:
        base = base + timedelta(days=1)

    commute_minutes = 30
    m = re.search(r"(\d+)\s*분.*(걸려|거리|가는데)", text)
    if m:
        try:
            commute_minutes = int(m.group(1))
        except Exception:
            commute_minutes = 30

    wake_time, first_event = recommend_wake_time(base, commute_minutes=commute_minutes, prep_minutes=40, buffer_minutes=10)
    if not wake_time or not first_event:
        return "그 날엔 아직 일정이 없어서 기상 시간 추천이 어렵네요. 일정 먼저 넣어 주시면 계산해 드릴게요.", False

    add_alarm(user_id=user_id, trigger_at=wake_time.isoformat(timespec="seconds"), title="기상", alarm_type="wake_up")

    prev_day = base - timedelta(days=1)
    prev_str = prev_day.strftime("%Y-%m-%d")
    prev_events = list_events(user_id=user_id, start_date=f"{prev_str}T00:00:00", end_date=f"{prev_str}T23:59:59")
    last_end = None
    for event in prev_events:
        e_dt = _safe_parse_iso(event.get("end_at"))
        if e_dt and ((last_end is None) or (e_dt > last_end)):
            last_end = e_dt

    msg = generate_wake_message(wake_time, first_event, base) + " 그 시간에 깨워줄게요."
    if last_end is not None:
        sleep_hours = (wake_time - last_end).total_seconds() / 3600.0
        if sleep_hours < 5:
            msg += f" 다만 이전 일정 기준으로 예상 수면 시간이 약 {sleep_hours:.1f}시간이라 조금 부족할 수 있어요. 가능하다면 조금 더 늦게 일어나거나, 오늘 일정을 줄이는 것도 고려해 보세요."
    return msg, True


def _handle_wake_up_at_time(text: str, user_id: str) -> tuple[str, bool]:
    base = now_local()
    if "모레" in text:
        base = base + timedelta(days=2)
    elif "내일" in text:
        base = base + timedelta(days=1)

    hour, minute = None, 0
    is_pm = bool(re.search(r"(오후|저녁|밤)\s*(\d{1,2})\s*시|(\d{1,2})\s*시\s*(오후|저녁|밤)", text))
    if "반" in text:
        m = re.search(r"(\d{1,2})\s*시\s*반", text)
        if m:
            hour = int(m.group(1))
            minute = 30
    if hour is None:
        m = re.search(r"(\d{1,2})\s*시\s*(\d{1,2})?\s*분?", text)
        if m:
            hour = int(m.group(1))
            minute = int(m.group(2)) if m.group(2) else 0
        if hour is None:
            m = re.search(r"깨워.*(\d{1,2})\s*시", text)
            if m:
                hour = int(m.group(1))
                minute = 0
    if hour is None:
        return "몇 시에 깨울지 말해 줄래요? 예: 7시에 깨워줘, 오후 7시에 깨워줘, 내일 6시 30분에 깨워줘.", False

    if is_pm and 1 <= hour <= 11:
        hour += 12
    elif is_pm and hour == 12:
        hour = 12
    elif not is_pm and hour == 12:
        hour = 0

    wake_dt = base.replace(hour=hour % 24, minute=minute, second=0, microsecond=0)
    now = now_local()
    if not is_pm and 1 <= hour <= 11 and wake_dt <= now and base.date() == now.date():
        wake_dt = base.replace(hour=hour + 12, minute=minute, second=0, microsecond=0)
    if wake_dt <= now:
        wake_dt = wake_dt + timedelta(days=1)

    add_alarm(user_id=user_id, trigger_at=wake_dt.isoformat(timespec="seconds"), title="기상", alarm_type="wake_up")
    return f"{_format_korean_time(wake_dt)}에 깨워줄게요.", True


def _handle_day_plan(text: str, user_id: str) -> tuple[str, bool]:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return "서버에 OPENAI_API_KEY가 없어서 하루 계획을 아직 자동으로 짜지 못하고 있어요.", False
    client = OpenAI(api_key=api_key)
    base_date = now_local()
    if "모레" in text:
        base_date = base_date + timedelta(days=2)
    elif "내일" in text:
        base_date = base_date + timedelta(days=1)
    return plan_from_text(client, text, base_date=base_date), True


def _match_rule(text: str, user_id: str) -> tuple[str | None, tuple[str, bool] | None]:
    rules: list[tuple[str, str, Any, tuple[str, ...]]] = [
        ("set_home_location", r"(우리\s*집은|집\s*주소는|집은)", _handle_set_home_location, ()),
        ("home_location_query", r"(우리\s*집.*어디|우리집이\s*어디|집이\s*어디|집\s*주소.*뭐였지|집\s*주소.*어디)", _handle_home_location_query, ()),
        ("today_briefing", r"(오늘|지금|아침).*(브리핑|체크)|브리핑.*(오늘|일정|알람|할일)", _handle_today_briefing, ()),
        ("leave_home_checklist", r"(외출|나갈|집\s*나가|출근|학교\s*가).*(준비|체크|점검|확인|브리핑|정리)|외출\s*준비|출발\s*브리핑", _handle_leave_briefing, ()),
        ("sleep_briefing", r"(취침|자기\s*전|잘\s*시간|잠들기\s*전).*(브리핑|정리|체크)|내일.*(언제\s*자|몇\s*시.*자면)", _handle_sleep_briefing, ()),
        ("replan_day", r"(일정|할일|할\s*일|오늘).*(다시\s*짜|재조정|재정리|재배치)|겹치는\s*일정.*(정리|조정)|밀린\s*할\s*일.*(정리|배치)", _handle_replan, ()),
        ("now_time", r"(지금|현재).*(몇시|시간)|몇시야|몇 시야", _handle_now_time, ()),
        ("weather_query", r"(오늘|지금).*(날씨|기온)|날씨(가|는|좀|어때|어떄| 어떠냐| 알려줘)|기온이", _handle_weather_query, ("우리집", "우리 집", "집은", "집 주소")),
        ("transport_selection", r"(차로|도보로|대중교통으로|지하철|버스).*(갈게|갈래|가|갈|타고)", _handle_transport_selection, ()),
        ("condition_check", r"(너무\s*피곤|컨디션이\s*안좋|기운이\s*없|지쳤어|잠을\s*.*\s*시간|잠을\s*못잤)", _handle_condition_check, ()),
        ("relative_alarm", r"\d+\s*(분|시간)\s*(뒤|후|있다가|있다)", _handle_relative_alarm, ()),
        ("wake_up_at_time", r"(\d{1,2})\s*시(\s*\d{1,2}\s*분?|\s*반)?\s*(에)?\s*깨워|깨워.*(\d{1,2})\s*시", _handle_wake_up_at_time, ()),
        ("wake_recommend", r"(오늘|내일).*(깨워|기상|알람)", _handle_wake_recommend, ()),
    ]

    for name, pattern, handler, excludes in rules:
        if not re.search(pattern, text):
            continue
        if excludes and any(token in text for token in excludes):
            continue
        return name, handler(text, user_id)
    return None, None


def respond_to_user_text(
    user_text: str,
    *,
    user_id: str = "default",
    history: list[dict[str, Any]] | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    text = (user_text or "").strip()
    if not text:
        return {
            "handled": False,
            "checked_at": now_iso(),
            "reason": "empty_text",
        }

    try:
        if is_day_plan(text):
            answer, mutated = _handle_day_plan(text, user_id)
            payload = {
                "handled": True,
                "intent": "day_plan",
                "answer": answer,
                "mutated": mutated,
                "checked_at": now_iso(),
                "history_used": len(history or []),
                "session_id": session_id,
            }
            if mutated:
                try:
                    payload["post_sync"] = ensure_proactive_alarms(user_id=user_id)
                except Exception as exc:
                    payload["post_sync_error"] = repr(exc)
            return payload

        intent, result = _match_rule(text, user_id)
        if intent and result:
            answer, mutated = result
            payload = {
                "handled": True,
                "intent": intent,
                "answer": answer,
                "mutated": mutated,
                "checked_at": now_iso(),
                "history_used": len(history or []),
                "session_id": session_id,
            }
            if mutated:
                try:
                    payload["post_sync"] = ensure_proactive_alarms(user_id=user_id)
                except Exception as exc:
                    payload["post_sync_error"] = repr(exc)
            return payload

        return {
            "handled": False,
            "checked_at": now_iso(),
            "reason": "no_server_fast_rule",
        }
    except Exception as exc:
        return {
            "handled": False,
            "checked_at": now_iso(),
            "reason": "server_fast_error",
            "error": repr(exc),
        }
