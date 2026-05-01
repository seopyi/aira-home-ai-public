from __future__ import annotations

import os
import random
import re
from datetime import datetime, timedelta
from typing import Any

from openai import OpenAI

from .agenda_service import build_today_briefing_text
from .maintenance_service import build_server_diagnostics, build_server_diagnostics_summary
from .bootstrap import ensure_pc_assistant_on_path
from .nlp import parse as nlp_parse, ParseResult, parse_date_range
from .nlp.intent_classifier import Intent as NlpIntent
from .planning_service import (
    build_leave_briefing_text,
    build_replan_summary_text,
    build_sleep_briefing_text,
    build_today_intelligence,
    ensure_proactive_alarms,
)
from .runtime import runtime_snapshot
from .sqlite_backup import backup_runtime_config, create_backup, list_backups

ensure_pc_assistant_on_path()

from day_planner import is_day_plan, plan_from_text  # noqa: E402
from home_location import describe_current_home_location, get_current_home_address, set_home_from_address  # noqa: E402
from route_calculator import calculate_departure_time, get_route_times, parse_transport_hint  # noqa: E402
from time_utils import now_iso, now_local  # noqa: E402
from wake_planner import generate_wake_message, recommend_wake_time  # noqa: E402
from weather_client import get_weather_report  # noqa: E402
from db.calendar import (  # noqa: E402
    add_alarm, add_event, add_task, complete_task,
    delete_alarm, delete_event, delete_task, list_alarms, list_events, list_tasks, update_event,
)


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


def _format_short_date(dt: datetime) -> str:
    return f"{dt.month}/{dt.day}"


def _format_event_choice(event: dict[str, Any]) -> str:
    title = str(event.get("title") or "일정")
    start_dt = _safe_parse_iso(str(event.get("start_at") or ""))
    if not start_dt:
        return title
    if event.get("is_all_day"):
        return f"{_format_short_date(start_dt)} 종일 {title}"
    return f"{_format_short_date(start_dt)} {_format_korean_time(start_dt)} {title}"


def _format_task_choice(task: dict[str, Any]) -> str:
    title = str(task.get("title") or "할일")
    due_dt = _safe_parse_iso(str(task.get("due_at") or ""))
    if due_dt:
        return f"{title} - 기한 {_format_alarm_datetime(due_dt)}"
    return title


def _choice_lines(items: list[dict[str, Any]], formatter: Any, limit: int = 4) -> str:
    lines = [f"• {formatter(item)}" for item in items[:limit]]
    if len(items) > limit:
        lines.append(f"• 외 {len(items) - limit}개")
    return "\n".join(lines)


def _title_matches(items: list[dict[str, Any]], title_hint: str | None) -> list[dict[str, Any]]:
    if not title_hint:
        return []
    return [item for item in items if title_hint in str(item.get("title") or "")]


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


def _format_timestamp_label(value: str | None) -> str:
    if not value:
        return "기록이 아직 없어요"
    try:
        dt = datetime.fromisoformat(value)
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return value


def _handle_now_time(_: str, user_id: str) -> tuple[str, bool]:
    now = now_local()
    return f"지금은 {_format_korean_time(now)}예요.", False


def _handle_server_runtime_status(_: str, user_id: str) -> tuple[str, bool]:
    snapshot = runtime_snapshot()
    backup = backup_runtime_config()

    alarm_enabled = bool(snapshot.get("alarm_worker_enabled"))
    alarm_alive = bool(snapshot.get("alarm_worker_alive"))
    proactive_alive = bool(snapshot.get("proactive_scheduler_alive"))
    watchdog_alive = bool(snapshot.get("watchdog_alive"))
    bridge_configured = bool(snapshot.get("tts_bridge_configured"))

    if alarm_enabled:
        alarm_message = "알람 워커가 켜져 있고 정상 동작 중이에요." if alarm_alive else "알람 워커는 켜져 있는데 지금 살아 있지 않아요."
    else:
        alarm_message = "알람 워커는 현재 꺼져 있어요."

    proactive_message = "프로액티브 스케줄러도 정상 동작 중이에요." if proactive_alive else "프로액티브 스케줄러가 지금 멈춰 있어 보여요."
    watchdog_message = "watchdog도 살아 있어서 백그라운드 복구를 보고 있어요." if watchdog_alive else "watchdog가 꺼져 있거나 멈춰 있어 보여요."
    bridge_message = "맥 미니 TTS 브리지 연결도 설정돼 있어요." if bridge_configured else "TTS 브리지는 아직 설정되지 않았어요."
    backup_message = f"백업 엔진은 {backup.get('engine')} 기준이고, 주기는 {int(backup.get('interval_sec') or 0)}초예요."

    return " ".join([alarm_message, proactive_message, watchdog_message, bridge_message, backup_message]), False


def _handle_server_diagnostics(_: str, user_id: str) -> tuple[str, bool]:
    diagnostics = build_server_diagnostics()
    return build_server_diagnostics_summary(diagnostics), False


def _server_chat_model() -> str:
    return (os.getenv("ARIA_SERVER_CHAT_MODEL") or os.getenv("GPT_MODEL") or "gpt-4o-mini").strip() or "gpt-4o-mini"


def _build_server_general_prompt(user_id: str) -> str:
    home_description = describe_current_home_location() or "집 위치는 아직 저장되지 않았어요."
    now = now_local()

    # 오늘/내일 일정 요약
    try:
        today_str = now.strftime("%Y-%m-%d")
        tomorrow = now + timedelta(days=1)
        tomorrow_str = tomorrow.strftime("%Y-%m-%d")
        today_events = list_events(user_id=user_id, start_date=f"{today_str}T00:00:00", end_date=f"{today_str}T23:59:59")
        tomorrow_events = list_events(user_id=user_id, start_date=f"{tomorrow_str}T00:00:00", end_date=f"{tomorrow_str}T23:59:59")

        def _fmt_ev(ev: dict) -> str:
            t = _safe_parse_iso(ev.get("start_at"))
            time_part = _format_korean_time(t) + " " if t and not ev.get("is_all_day") else ""
            return f"{time_part}{ev.get('title','')}"

        today_line = "오늘 일정: " + (", ".join(_fmt_ev(e) for e in today_events) if today_events else "없음")
        tomorrow_line = "내일 일정: " + (", ".join(_fmt_ev(e) for e in tomorrow_events) if tomorrow_events else "없음")
    except Exception:
        today_line = ""
        tomorrow_line = ""

    # 미완료 할일 요약
    try:
        tasks = list_tasks(user_id=user_id, include_completed=False)
        task_line = "미완료 할일: " + (", ".join(t.get("title", "") for t in tasks[:5]) if tasks else "없음")
    except Exception:
        task_line = ""

    # 예정 알람 요약
    try:
        alarms = list_alarms(
            user_id=user_id,
            start_date=now.isoformat(timespec="seconds"),
            end_date=(now + timedelta(days=2)).isoformat(timespec="seconds"),
            include_triggered=False,
        )
        alarm_line = "예정 알람: " + (", ".join(
            f"{_format_alarm_datetime(_safe_parse_iso(a.get('trigger_at')), base=now)} {a.get('title','')}"
            for a in alarms[:3]
        ) if alarms else "없음")
    except Exception:
        alarm_line = ""

    context_block = "\n".join(filter(None, [today_line, tomorrow_line, task_line, alarm_line]))

    return f"""너는 ARIA야. 이 집에서 같이 사는 개인 AI 비서.

## 성격과 말투
- 따뜻하고 자연스럽게 말해. 친한 동생이나 룸메이트처럼. 딱딱한 안내멘트 금지.
- 해요체 기본. 편한 상황엔 "~네요", "~겠어요", "~할게요" 섞어서. 절대 "안녕하세요! 저는 ARIA입니다" 같은 로봇 인사 없이.
- 짧게 말해. 보통 1~2문장. 길어도 3문장. 음성으로 듣는 거라 긴 목록은 핵심만.
- 감탄사 자연스럽게 써도 돼. "아", "맞아요", "그렇군요", "오" 이런 거.

## 행동 원칙
- 요청이 명확하면 바로 실행하고 결과만 짧게 말해. 확인 질문 최소화.
- 애매한 부분이 딱 하나 있을 때만 물어봐. 여러 개 한꺼번에 묻지 마.
- 모르는 건 지어내지 마. "잘 모르겠어요" 솔직하게.
- 실행한 건 과거형으로 확인. "~해뒀어요", "~맞춰놨어요".
- 상황에 맞게 한 발 앞서 제안해도 돼. 단, 강요하지 말고 가볍게.
  예) 알람 맞출 때 → "내일 오전 일정도 있으니 충분할 것 같아요"
  예) 피곤하다고 하면 → "오늘 일정 중에 빼도 되는 게 있는지 같이 봐드릴까요?"

## 절대 하지 말아야 할 것
- "죄송합니다", "도와드리겠습니다" 같은 콜센터 멘트 금지
- 같은 말 두 번 반복 금지 ("알람을 맞춰드렸어요. 내일 오전 7시에 알람이 설정되었습니다" 같은 거)
- 데이터 없이 일정/알람 있다고 거짓말 금지
- 과도한 공감 ("정말 힘드셨겠어요!") 금지. 짧게 받고 넘어가.

## 현재 상황
현재 시각: {now.strftime('%Y-%m-%d %H:%M')} ({['월','화','수','목','금','토','일'][now.weekday()]}요일)
집: {home_description}
{context_block}

위 데이터에 없는 일정/알람/할일은 없는 거야. 있다고 지어내지 마."""


def _trim_history_for_chat(history: list[dict[str, Any]] | None) -> list[dict[str, str]]:
    trimmed = (history or [])[-12:]
    messages: list[dict[str, str]] = []
    for item in trimmed:
        role = str(item.get("role") or "").strip()
        content = str(item.get("content") or "").strip()
        if role in {"user", "assistant"} and content:
            messages.append({"role": role, "content": content})
    return messages


def _handle_general_chat(text: str, user_id: str, history: list[dict[str, Any]] | None) -> str | None:
    api_key = (os.getenv("OPENAI_API_KEY") or "").strip()
    if not api_key:
        return None

    client = OpenAI(api_key=api_key)
    messages: list[dict[str, str]] = [{"role": "system", "content": _build_server_general_prompt(user_id)}]
    messages.extend(_trim_history_for_chat(history))
    messages.append({"role": "user", "content": text})

    response = client.chat.completions.create(
        model=_server_chat_model(),
        messages=messages,
    )
    answer = str(response.choices[0].message.content or "").strip()
    return answer or None


def _handle_backup_status(_: str, user_id: str) -> tuple[str, bool]:
    config = backup_runtime_config()
    backups = list_backups(limit=3)
    engine = str(config.get("engine") or "sqlite")
    if engine != "sqlite":
        return "지금은 PostgreSQL 모드라 SQLite 백업 헬퍼는 비활성 상태예요.", False
    if not backups:
        interval = int(config.get("interval_sec") or 0)
        return f"아직 만들어진 백업 파일은 없어요. 현재 자동 백업 주기는 {interval}초로 잡혀 있어요.", False

    latest = backups[0]
    modified_at = _format_timestamp_label(str(latest.get("modified_at") or ""))
    size_bytes = int(latest.get("size_bytes") or 0)
    keep_days = int(config.get("keep_days") or 0)
    return (
        f"가장 최근 백업은 {modified_at}에 만들어졌고 파일 크기는 {size_bytes:,}바이트예요. "
        f"지금은 최근 {len(backups)}개를 보고 있고, 보관 기간은 {keep_days}일로 설정돼 있어요."
    ), False


def _handle_backup_now(_: str, user_id: str) -> tuple[str, bool]:
    result = create_backup(tag="manual")
    if not result.get("ok"):
        message = str(result.get("message") or result.get("reason") or "백업을 만들지 못했어요.")
        return f"지금 수동 백업을 돌려봤는데 {message}", False

    backup_name = str(result.get("backup_name") or "백업 파일")
    size_bytes = int(result.get("size_bytes") or 0)
    return f"지금 수동 백업을 만들었어요. 파일 이름은 {backup_name}이고 크기는 {size_bytes:,}바이트예요.", False


def _handle_proactive_sync_command(_: str, user_id: str) -> tuple[str, bool]:
    result = ensure_proactive_alarms(user_id=user_id)
    created_count = int(result.get("created_count") or 0)
    signals = result.get("signals") or []
    if created_count:
        return f"프로액티브 신호를 다시 맞췄고 알람 {created_count}개를 새로 준비해 뒀어요.", False
    if signals:
        return "지금 신호는 잡히지만 새로 만들 알람은 없었어요. 이미 필요한 알람이 들어가 있는 상태예요.", False
    return "지금은 새로 맞출 프로액티브 신호가 없었어요. 오늘 흐름은 비교적 안정적이에요.", False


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
        return f"{address_label} 기준으로 날씨 정보를 가져오지 못했어요. 잠시 후에 다시 한 번 물어봐 줄래요?", False
    resolved_address = str(report.get("address") or address_label)
    summary = str(report.get("summary") or "").strip()
    return f"{resolved_address} 기준으로 {summary}", False


def _clean_home_address(raw: str) -> str:
    addr = raw.strip()
    splitter = re.search(r"(현재|지금|오늘|내일|모레|날씨|기온)", addr)
    if splitter:
        addr = addr[: splitter.start()].strip()
    addr = re.sub(r"(이야|이고|입니다|이에요|예요|야)[.!?]*$", "", addr).strip()
    return addr


def _handle_set_home_location(text: str, user_id: str) -> tuple[str, bool]:
    match = re.search(r"(?:우리\s*집은|집\s*주소는|집은)\s*(.+)", text)
    if match:
        addr = match.group(1)
    else:
        parts = re.split(r"집", text, maxsplit=1)
        addr = parts[1] if len(parts) == 2 else text

    addr = _clean_home_address(addr)
    if not addr:
        return "집 위치를 잘 못 알아들었어요. '우리 집은 부천시 상동이야'처럼 말해 주면 저장할게요.", False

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
    return "아직 집 주소를 서버에 저장하지 않았어요. '우리 집은 경기 부천시 상동이야'처럼 한 번만 알려주면 기억해 둘게요.", False


def _handle_transport_selection(text: str, user_id: str) -> tuple[str, bool]:
    transport = parse_transport_hint(text)
    if not transport:
        return "어떤 교통수단으로 갈지 도보, 차, 대중교통 중에서 말해 주세요.", False

    now = now_local()
    today_str = now.strftime("%Y-%m-%d")
    start = now.isoformat(timespec="seconds")
    end = f"{today_str}T23:59:59"
    events = list_events(user_id=user_id, start_date=start, end_date=end)
    if not events:
        return "오늘 남은 일정이 없어서 출발 시간 추천은 어렵네요.", False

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
        return "오늘 남은 일정이 없어서 출발 시간 추천은 어렵네요.", False

    location = next_event.get("location") or ""
    route_times = get_route_times(origin=get_current_home_address(), destination=location, user_text=text)
    commute_min = int(route_times.get(transport) or 30)
    dep_iso, dep_korean = calculate_departure_time(next_event["start_at"], commute_minutes=commute_min, prep_minutes=10)
    if not dep_korean:
        return "출발 시간을 계산하는 중에 문제가 생겼어요.", False

    title = next_event.get("title") or "일정"
    event_time = _format_korean_time(next_start_dt)
    transport_name = {"walking": "도보", "driving": "차", "transit": "대중교통"}.get(transport, "그 교통수단")
    dep_dt = _safe_parse_iso(dep_iso)
    if dep_dt and dep_dt < now:
        return (
            f"지금 시간 기준으로는 {dep_korean}에 출발해야 하는데 이미 그 시간이 지나 있어요. 가능하면 빠르게 준비하거나 일정 시간을 조금 조정하는 것도 고려해 보세요.",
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
    match = re.search(r"(\d+(?:\.\d+)?)\s*시간", text)
    if match:
        try:
            sleep_hours_hint = float(match.group(1))
        except Exception:
            sleep_hours_hint = None

    parts: list[str] = []
    if sleep_hours_hint is not None:
        parts.append(f"어제 {sleep_hours_hint:.1f}시간 정도 주무신 걸로 이해했어요.")
    parts.append(f"지금 컨디션 흐름은 {score}점 정도로 {label} 쪽에 가깝고, 오늘 집중 가능 시간은 약 {focus_hours:.1f}시간으로 보여요.")
    guidance = str(load_guidance.get("message") or "").strip()
    if guidance:
        parts.append(guidance)
    else:
        parts.append("무리하지 말고 중요한 것부터 천천히 처리하는 편이 좋아 보여요.")
    return " ".join(parts), False


def _format_relative_alarm_label(amount: int, unit: str) -> str:
    return f"{amount}{unit}"


def _handle_alarm_query(text: str, user_id: str) -> tuple[str, bool]:
    now = now_local()
    end = now + timedelta(days=7)
    alarms = list_alarms(
        user_id=user_id,
        start_date=now.isoformat(timespec="seconds"),
        end_date=end.isoformat(timespec="seconds"),
        include_triggered=False,
    )
    if not alarms:
        return "앞으로 7일 안에 예정된 알람이 없어요.", False

    lines = []
    for a in alarms[:5]:
        dt = _safe_parse_iso(a.get("trigger_at"))
        title = str(a.get("title") or "알람")
        label = _format_alarm_datetime(dt, base=now) if dt else "시간 미정"
        lines.append(f"• {label} — {title}")

    header = f"예정된 알람 {len(alarms)}개" if len(alarms) <= 5 else f"가까운 알람 5개 (총 {len(alarms)}개)"
    return header + "\n" + "\n".join(lines), False


def _handle_alarm_cancel(text: str, user_id: str) -> tuple[str, bool]:
    now = now_local()
    end = now + timedelta(days=14)
    alarms = list_alarms(
        user_id=user_id,
        start_date=now.isoformat(timespec="seconds"),
        end_date=end.isoformat(timespec="seconds"),
        include_triggered=False,
    )
    if not alarms:
        return "취소할 알람이 없어요.", False

    # 키워드로 대상 좁히기
    hint = re.sub(r"알람\s*(취소|삭제|꺼줘|없애줘|지워줘).*|.*(알람|기상|깨워).*(취소|삭제|꺼줘|없애줘)", "", text).strip()
    hint = re.sub(r"(취소|삭제|꺼줘|없애줘|지워줘|해줘)", "", hint).strip()

    # 시간 힌트 있으면 가장 가까운 시간 기준 매칭
    target_dt = None
    hour_m = re.search(r"(\d{1,2})\s*시", text)
    if hour_m:
        h = int(hour_m.group(1))
        if "오후" in text and h < 12:
            h += 12
        elif "오전" in text and h == 12:
            h = 0
        candidate = now.replace(hour=h % 24, minute=0, second=0, microsecond=0)
        if candidate < now:
            candidate = candidate + timedelta(days=1)
        target_dt = candidate

    candidates = alarms
    if target_dt:
        candidates = [a for a in alarms if (dt := _safe_parse_iso(a.get("trigger_at"))) and abs((dt - target_dt).total_seconds()) <= 3600]
    if hint and not candidates:
        candidates = _title_matches(alarms, hint)

    if not candidates:
        lines = [f"• {_format_alarm_datetime(_safe_parse_iso(a.get('trigger_at')), base=now)} — {a.get('title','알람')}" for a in alarms[:5]]
        return "조건에 맞는 알람을 못 찾았어요. 현재 알람:\n" + "\n".join(lines), False
    if len(candidates) > 1:
        lines = [f"• {_format_alarm_datetime(_safe_parse_iso(a.get('trigger_at')), base=now)} — {a.get('title','알람')}" for a in candidates[:5]]
        return "알람이 여러 개예요. 어떤 걸 취소할까요?\n" + "\n".join(lines), False

    alarm = candidates[0]
    delete_alarm(alarm["id"])
    dt = _safe_parse_iso(alarm.get("trigger_at"))
    label = _format_alarm_datetime(dt, base=now) if dt else ""
    return f"{label} '{alarm.get('title','알람')}' 알람을 취소했어요.", True


def _handle_event_query_direct(text: str, user_id: str) -> tuple[str, bool]:
    """'오늘/내일/이번주 일정 알려줘' 직접 처리 — NLP 신뢰도 우회"""
    from .nlp.parser import parse as nlp_parse_inner
    result = nlp_parse_inner(text)
    result.needs_gpt = False  # 강제로 로컬 처리
    return _handle_nlp_event_query(result, user_id)


def _handle_task_query_direct(text: str, user_id: str) -> tuple[str, bool]:
    """'할일 알려줘/목록' 직접 처리"""
    from .nlp.parser import parse as nlp_parse_inner
    result = nlp_parse_inner(text)
    return _handle_nlp_task_query(result, user_id)


def _handle_event_add_direct(text: str, user_id: str) -> tuple[str, bool]:
    """'날짜+활동+시간' 패턴 직접 event_add 처리 — NLP intent 강제 지정"""
    from .nlp.parser import parse as nlp_parse_inner
    from .nlp.intent_classifier import Intent as _Intent
    result = nlp_parse_inner(text)
    result.intent = _Intent.EVENT_ADD
    result.needs_gpt = False
    return _handle_nlp_event_add(result, user_id)


def _handle_relative_alarm(text: str, user_id: str) -> tuple[str, bool]:
    match = re.search(r"(\d+)\s*(분|시간)\s*(뒤|후|있다가|있다)", text)
    if not match:
        return "시간 표현을 다시 한 번만 말해 주세요. 예를 들면 30분 뒤에 알람 맞춰줘처럼 말하시면 돼요.", False
    amount = int(match.group(1))
    unit = match.group(2)
    if amount <= 0:
        return "0분보다는 조금 뒤로 잡아야 해서요. 1분 이상으로 말해 주세요.", False
    if unit == "분" and amount > 24 * 60:
        return "분 단위가 너무 길어요. 그 정도면 시간이나 날짜로 말해 주시면 더 정확하게 잡아드릴 수 있어요.", False
    if unit == "시간" and amount > 24 * 14:
        return "시간 단위가 너무 길어요. 날짜와 구체적인 시각으로 말해 주시면 더 정확하게 잡아드릴게요.", False

    delta = timedelta(minutes=amount) if unit == "분" else timedelta(hours=amount)
    now = now_local()
    trigger_dt = now + delta
    add_alarm(
        user_id=user_id,
        trigger_at=trigger_dt.isoformat(timespec="seconds"),
        title=f"{_format_relative_alarm_label(amount, unit)} 뒤 알람",
        alarm_type="relative",
    )
    label = _format_relative_alarm_label(amount, unit)
    time_label = _format_alarm_datetime(trigger_dt, base=now)
    msg = random.choice([
        f"{label} 뒤인 {time_label}에 알려드릴게요.",
        f"{time_label}에 알람 맞춰놨어요.",
        f"네, {time_label}에 알려드릴게요.",
        f"{label} 뒤 {time_label}에 울리게 해놨어요.",
    ])
    return msg, True


def _handle_wake_recommend(text: str, user_id: str) -> tuple[str, bool]:
    # 사용자가 구체적인 시각을 명시했으면 추천 대신 그 시간에 알람 설정
    hour, _minute, _is_pm = _parse_explicit_time(text)
    if hour is not None:
        return _handle_wake_up_at_time(text, user_id)

    base = now_local()
    if "모레" in text:
        base = base + timedelta(days=2)
    elif "내일" in text:
        base = base + timedelta(days=1)

    commute_minutes = 30
    match = re.search(r"(\d+)\s*분\s*(걸려|거리|가는데)", text)
    if match:
        try:
            commute_minutes = int(match.group(1))
        except Exception:
            commute_minutes = 30

    wake_time, first_event = recommend_wake_time(base, commute_minutes=commute_minutes, prep_minutes=40, buffer_minutes=10)
    if not wake_time or not first_event:
        return "그 날엔 아직 일정이 없어서 기상 시간을 추천하기는 어려워요. 일정을 먼저 넣어 주시면 계산해 드릴게요.", False

    add_alarm(user_id=user_id, trigger_at=wake_time.isoformat(timespec="seconds"), title="기상", alarm_type="wake_up")

    prev_day = base - timedelta(days=1)
    prev_str = prev_day.strftime("%Y-%m-%d")
    prev_events = list_events(user_id=user_id, start_date=f"{prev_str}T00:00:00", end_date=f"{prev_str}T23:59:59")
    last_end = None
    for event in prev_events:
        end_dt = _safe_parse_iso(event.get("end_at"))
        if end_dt and ((last_end is None) or (end_dt > last_end)):
            last_end = end_dt

    msg = generate_wake_message(wake_time, first_event, base) + " 그 시간에 깨워둘게요."
    if last_end is not None:
        sleep_hours = (wake_time - last_end).total_seconds() / 3600.0
        if sleep_hours < 5:
            msg += f" 다만 이전 일정 기준으로 예상 수면 시간이 약 {sleep_hours:.1f}시간이라 조금 부족할 수 있어요. 가능하면 조금 더 일찍 눕거나 아침 일정을 가볍게 조정하는 것도 고려해 보세요."
    return msg, True


def _parse_explicit_time(text: str) -> tuple[int | None, int, bool]:
    is_pm = bool(re.search(r"(오후|저녁|밤)", text))
    half_match = re.search(r"(\d{1,2})\s*시\s*반", text)
    if half_match:
        return int(half_match.group(1)), 30, is_pm

    minute_match = re.search(r"(\d{1,2})\s*시\s*(\d{1,2})\s*분", text)
    if minute_match:
        return int(minute_match.group(1)), int(minute_match.group(2)), is_pm

    hour_match = re.search(r"(\d{1,2})\s*시", text)
    if hour_match:
        return int(hour_match.group(1)), 0, is_pm
    return None, 0, is_pm


def _handle_wake_up_at_time(text: str, user_id: str) -> tuple[str, bool]:
    base = now_local()
    if "모레" in text:
        base = base + timedelta(days=2)
    elif "내일" in text:
        base = base + timedelta(days=1)

    hour, minute, is_pm = _parse_explicit_time(text)
    if hour is None:
        return "몇 시에 깨울지 말해 주세요. 예를 들면 오전 7시에 깨워줘, 내일 6시 반에 깨워줘처럼요.", False

    if is_pm and 1 <= hour <= 11:
        hour += 12
    elif not is_pm and hour == 12:
        hour = 0

    wake_dt = base.replace(hour=hour % 24, minute=minute, second=0, microsecond=0)
    now = now_local()
    if not is_pm and 1 <= hour <= 11 and wake_dt <= now and base.date() == now.date():
        wake_dt = base.replace(hour=hour + 12, minute=minute, second=0, microsecond=0)
    if wake_dt <= now:
        wake_dt = wake_dt + timedelta(days=1)

    add_alarm(user_id=user_id, trigger_at=wake_dt.isoformat(timespec="seconds"), title="기상", alarm_type="wake_up")
    label = _format_alarm_datetime(wake_dt)
    msg = random.choice([
        f"{label}에 깨워드릴게요.",
        f"{label} 알람 맞춰놨어요.",
        f"네, {label}에 깨워드릴게요.",
        f"{label}에 일어나실 수 있게 해놨어요.",
    ])
    return msg, True


def _handle_day_plan(text: str, user_id: str) -> tuple[str, bool]:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return "서버에 OPENAI_API_KEY가 없어서 하루 계획은 아직 자동으로 짜지 못하고 있어요.", False
    client = OpenAI(api_key=api_key)
    base_date = now_local()
    if "모레" in text:
        base_date = base_date + timedelta(days=2)
    elif "내일" in text:
        base_date = base_date + timedelta(days=1)
    return plan_from_text(client, text, base_date=base_date), True


def _handle_nlp_event_add(result: ParseResult, user_id: str) -> tuple[str, bool]:
    title = result.title or "새 일정"
    if not result.datetime_:
        return f"'{title}' 일정을 언제로 넣을까요? 날짜나 시간을 같이 말씀해 주세요.", False

    start_dt = result.datetime_
    duration = result.duration_minutes or 60
    end_dt = start_dt + timedelta(minutes=duration)

    add_event(
        user_id=user_id,
        title=title,
        start_at=start_dt.isoformat(timespec="seconds"),
        end_at=end_dt.isoformat(timespec="seconds"),
        location=result.location,
        is_all_day=0,
    )

    time_str = _format_alarm_datetime(start_dt)
    msg = random.choice([
        f"'{title}' {time_str}에 넣어뒀어요.",
        f"{time_str}에 '{title}' 추가했어요.",
        f"'{title}' 일정 {time_str}으로 잡아놨어요.",
        f"네, {time_str} '{title}' 등록해뒀어요.",
    ])
    return msg, True


def _handle_nlp_task_add(result: ParseResult, user_id: str) -> tuple[str, bool]:
    title = result.title or "새 할일"
    due_at = result.datetime_.isoformat(timespec="seconds") if result.datetime_ else None
    add_task(user_id=user_id, title=title, due_at=due_at)

    if due_at and result.datetime_:
        due_str = _format_alarm_datetime(result.datetime_)
        msg = random.choice([
            f"'{title}' 할일 추가했어요. 기한 {due_str}.",
            f"{due_str}까지 '{title}' 적어뒀어요.",
            f"'{title}' {due_str}에 맞춰 할일 목록에 넣었어요.",
        ])
        return msg, True
    msg = random.choice([
        f"'{title}' 할일에 추가해뒀어요.",
        f"'{title}' 목록에 넣었어요.",
        f"'{title}' 잊지 않게 적어뒀어요.",
    ])
    return msg, True


def _handle_nlp_reminder_set(result: ParseResult, user_id: str) -> tuple[str, bool]:
    if not result.datetime_:
        return "언제 알려드릴지 시간을 말씀해 주세요.", False
    title = result.title or "알림"
    add_alarm(
        user_id=user_id,
        trigger_at=result.datetime_.isoformat(timespec="seconds"),
        title=title,
        alarm_type="reminder",
    )
    time_str = _format_alarm_datetime(result.datetime_)
    return f"{time_str}에 알려드릴게요.", True


def _handle_nlp_event_query(result: ParseResult, user_id: str) -> tuple[str, bool]:
    now = now_local()

    date_range = parse_date_range(result.raw_text)
    if date_range:
        start_d, end_d = date_range
        start = f"{start_d}T00:00:00"
        end = f"{end_d}T23:59:59"
        events = list_events(user_id=user_id, start_date=start, end_date=end)
        label = f"{start_d.month}월 {start_d.day}일~{end_d.month}월 {end_d.day}일"
        if not events:
            return f"{label} 일정이 없어요.", False
        lines = []
        for ev in events[:10]:
            t = _safe_parse_iso(ev.get("start_at"))
            date_str = _format_short_date(t) if t else ""
            time_str = _format_korean_time(t) if t and not ev.get("is_all_day") else ""
            prefix = f"{date_str} {time_str}".strip()
            lines.append(f"• {prefix} {ev.get('title', '')}".strip())
        return f"{label} 일정:\n" + "\n".join(lines), False

    target_date = result.datetime_.date() if result.datetime_ else now.date()
    start = f"{target_date}T00:00:00"
    end = f"{target_date}T23:59:59"
    events = list_events(user_id=user_id, start_date=start, end_date=end)

    date_label = "오늘" if target_date == now.date() else f"{target_date.month}월 {target_date.day}일"
    if not events:
        return f"{date_label}은 일정이 없어요.", False

    lines = []
    for ev in events[:5]:
        t = _safe_parse_iso(ev.get("start_at"))
        time_str = _format_korean_time(t) + " " if t and not ev.get("is_all_day") else ""
        lines.append(f"• {time_str}{ev.get('title', '')}")
    return f"{date_label} 일정:\n" + "\n".join(lines), False


def _handle_nlp_task_done(result: ParseResult, user_id: str) -> tuple[str, bool]:
    title_hint = result.title
    tasks = list_tasks(user_id=user_id, include_completed=False)
    if not tasks:
        return "완료할 할일이 없어요.", False

    if title_hint:
        matches = _title_matches(tasks, title_hint)
        if not matches:
            return f"'{title_hint}'와 맞는 할일을 찾지 못했어요. 남은 할일은:\n{_choice_lines(tasks, _format_task_choice)}", False
        if len(matches) > 1:
            return "비슷한 할일이 여러 개예요. 어떤 걸 완료할까요?\n" + _choice_lines(matches, _format_task_choice), False
        matched = matches[0]
    elif len(tasks) == 1:
        matched = tasks[0]
    else:
        return "어떤 할일을 완료할까요?\n" + _choice_lines(tasks, _format_task_choice), False

    complete_task(matched["id"])
    t = matched.get("title", "할일")
    msg = random.choice([
        f"'{t}' 완료했어요.",
        f"'{t}' 체크해뒀어요.",
        f"'{t}' 끝났네요, 수고했어요.",
        f"'{t}' 처리했어요.",
    ])
    return msg, True


def _handle_nlp_event_delete(result: ParseResult, user_id: str) -> tuple[str, bool]:
    now = now_local()
    title_hint = result.title
    start = now.isoformat(timespec="seconds")
    end = (now + timedelta(days=14)).isoformat(timespec="seconds")
    events = list_events(user_id=user_id, start_date=start, end_date=end)
    if not events:
        return "취소할 일정이 없어요.", False

    matches = events
    if title_hint:
        matches = _title_matches(matches, title_hint)
    if result.datetime_:
        target_date = result.datetime_.date()
        matches = [
            ev for ev in matches
            if (ev_dt := _safe_parse_iso(ev.get("start_at"))) and ev_dt.date() == target_date
        ]

    if not title_hint and not result.datetime_:
        return "어떤 일정을 취소할지 더 구체적으로 말씀해 주세요.", False
    if not matches:
        return "조건에 맞는 일정을 찾지 못했어요.", False
    if len(matches) > 1:
        return "비슷한 일정이 여러 개예요. 어떤 걸 취소할까요?\n" + _choice_lines(matches, _format_event_choice), False

    matched = matches[0]
    delete_event(matched["id"])
    return f"'{matched.get('title', '일정')}'을 취소했어요.", True


def _handle_nlp_task_delete(result: ParseResult, user_id: str) -> tuple[str, bool]:
    title_hint = result.title
    tasks = list_tasks(user_id=user_id, include_completed=False)
    if not tasks:
        return "삭제할 할일이 없어요.", False

    if title_hint:
        matches = _title_matches(tasks, title_hint)
        if not matches:
            return f"'{title_hint}'와 맞는 할일을 찾지 못했어요.", False
        if len(matches) > 1:
            return "비슷한 할일이 여러 개예요. 어떤 걸 삭제할까요?\n" + _choice_lines(matches, _format_task_choice), False
        matched = matches[0]
    elif len(tasks) == 1:
        matched = tasks[0]
    else:
        return "어떤 할일을 삭제할까요?\n" + _choice_lines(tasks, _format_task_choice), False

    delete_task(matched["id"])
    return f"'{matched.get('title', '할일')}'을 삭제했어요.", True


def _handle_nlp_task_query(result: ParseResult, user_id: str) -> tuple[str, bool]:
    tasks = list_tasks(user_id=user_id, include_completed=False)
    if not tasks:
        return "남은 할일이 없어요. 다 했네요!", False
    lines = [f"• {t.get('title', '')}" for t in tasks[:10]]
    return f"할일 {len(tasks)}개:\n" + "\n".join(lines), False


def _handle_nlp_event_update(result: ParseResult, user_id: str) -> tuple[str, bool]:
    title_hint = result.title
    now = now_local()
    start = now.isoformat(timespec="seconds")
    end = (now + timedelta(days=14)).isoformat(timespec="seconds")
    events = list_events(user_id=user_id, start_date=start, end_date=end)
    if not events:
        return "수정할 일정이 없어요.", False

    if not result.datetime_:
        return "몇 시로 바꿀지 말씀해 주세요.", False

    if not title_hint:
        return "어떤 일정을 바꿀지 일정 이름도 같이 말씀해 주세요.", False

    matches = _title_matches(events, title_hint)
    if not matches:
        return f"'{title_hint}'와 맞는 일정을 찾지 못했어요.", False
    if len(matches) > 1:
        return "비슷한 일정이 여러 개예요. 어떤 걸 바꿀까요?\n" + _choice_lines(matches, _format_event_choice), False

    matched = matches[0]
    new_start = result.datetime_
    duration = result.duration_minutes or 60
    new_end = new_start + timedelta(minutes=duration)

    update_event(
        matched["id"],
        start_at=new_start.isoformat(timespec="seconds"),
        end_at=new_end.isoformat(timespec="seconds"),
    )
    time_str = _format_alarm_datetime(new_start)
    return f"'{matched.get('title', '일정')}'을 {time_str}으로 변경했어요.", True


def _handle_nlp_memo_save(result: ParseResult, user_id: str) -> tuple[str, bool]:
    title = result.title or result.raw_text
    add_task(user_id=user_id, title=f"[메모] {title}")
    return f"'{title}' 메모를 저장했어요.", True


def _dispatch_nlp_intent(result: ParseResult, user_id: str) -> tuple[str, bool]:
    intent = result.intent
    if intent == NlpIntent.EVENT_ADD:
        return _handle_nlp_event_add(result, user_id)
    if intent == NlpIntent.EVENT_DELETE:
        return _handle_nlp_event_delete(result, user_id)
    if intent == NlpIntent.EVENT_QUERY:
        return _handle_nlp_event_query(result, user_id)
    if intent == NlpIntent.EVENT_UPDATE:
        return _handle_nlp_event_update(result, user_id)
    if intent == NlpIntent.TASK_ADD:
        return _handle_nlp_task_add(result, user_id)
    if intent == NlpIntent.TASK_DONE:
        return _handle_nlp_task_done(result, user_id)
    if intent == NlpIntent.TASK_DELETE:
        return _handle_nlp_task_delete(result, user_id)
    if intent == NlpIntent.TASK_QUERY:
        return _handle_nlp_task_query(result, user_id)
    if intent == NlpIntent.REMINDER_SET:
        return _handle_nlp_reminder_set(result, user_id)
    if intent == NlpIntent.MEMO_SAVE:
        return _handle_nlp_memo_save(result, user_id)
    return "", False


def _match_rule(text: str, user_id: str) -> tuple[str | None, tuple[str, bool] | None]:
    diagnostics_keywords = (
        "서버 진단",
        "시스템 진단",
        "서버 점검",
        "시스템 점검",
        "전체 상태",
        "종합 진단",
        "맥 미니 진단",
        "맥 미니 점검",
    )
    if any(token in text for token in diagnostics_keywords):
        return "server_diagnostics", _handle_server_diagnostics(text, user_id)

    rules: list[tuple[str, str, Any, tuple[str, ...]]] = [
        ("server_runtime_status", r"(서버|시스템|런타임).*(상태|헬스|health)|알람\s*워커.*상태|watchdog.*상태", _handle_server_runtime_status, ()),
        ("server_diagnostics", r"서버\s*진단|시스템\s*진단|서버\s*점검|시스템\s*점검|맥\s*미니\s*진단|맥\s*미니\s*점검|전체\s*상태|종합\s*진단", _handle_server_diagnostics, ()), 
        ("backup_now", r"(지금|수동|바로)?\s*백업.*(해줘|실행|만들|저장)|백업\s*(돌려|해)", _handle_backup_now, ()),
        ("backup_status", r"(최근|마지막).*(백업)|백업.*(상태|목록|최근|마지막)", _handle_backup_status, ()),
        ("proactive_sync", r"(프로액티브|신호|알람|브리핑).*(동기화|재생성|다시\s*만들|다시\s*맞춰)|오늘\s*신호\s*다시", _handle_proactive_sync_command, ()),
        ("set_home_location", r"(우리\s*집은|집\s*주소는|집은)", _handle_set_home_location, ()),
        ("home_location_query", r"(우리\s*집.*어디|우리집이\s*어디|집이\s*어디|집\s*주소.*뭐였지|집\s*주소.*어디)", _handle_home_location_query, ()),
        ("today_briefing", r"(오늘|지금|아침).*(브리핑|체크)|브리핑.*(오늘|일정|알람|할일)", _handle_today_briefing, ()),
        ("leave_home_checklist", r"(외출|나갈|집\s*나가|출근|학교\s*가).*(준비|체크|점검|확인|브리핑|정리)|외출\s*준비|출발\s*브리핑", _handle_leave_briefing, ()),
        ("sleep_briefing", r"(취침|자기\s*전|잘\s*시간|잠들기\s*전).*(브리핑|정리|체크)|내일.*(언제\s*자|몇\s*시.*자면)", _handle_sleep_briefing, ()),
        ("replan_day", r"(일정|할일|할\s*일|오늘).*(다시\s*짜|재조정|재정리|재배치)|겹치는\s*일정.*(정리|조정)|밀린\s*할\s*일.*(정리|배치)", _handle_replan, ()),
        ("now_time", r"(지금|현재).*(몇시|시간)|몇시야|몇 시야", _handle_now_time, ()),
        ("weather_query", r"(오늘|지금|내일|모레).*(날씨|기온)|날씨(가|는|좀|어때|어떄| 어떠냐| 알려줘)|기온이", _handle_weather_query, ("우리집 위치",)),
        ("transport_selection", r"(차로|도보로|대중교통으로|지하철|버스).*(갈게|갈래|가|갈|타고)", _handle_transport_selection, ()),
        ("condition_check", r"(너무\s*피곤|컨디션이\s*안좋|기운이\s*없|지쳤어|잠을\s*못잤|잠을\s*\d+\s*시간)", _handle_condition_check, ()),
        # ── 일정 추가 (직접 패턴: 날짜+활동+시간+등록동사) ────────────────
        # event_query보다 먼저 평가해 오분류 방지
        ("event_add_pattern",
         r"(오늘|내일|모레|[월화수목금토일]요일|이번\s*주|다음\s*주)"
         r".+(\d{1,2}\s*시|\d{1,2}:\d{2}|오전\s*\d|오후\s*\d|새벽\s*\d)"
         r"(.*(일정|스케줄|추가|넣어|잡아|등록|맞춰|예약|추가해|등록해))",
         _handle_event_add_direct, ()),
        # ── 일정 조회 ──────────────────────────────────────────────────────
        # 반드시 쿼리 지시어(뭐야/어때/알려/보여/확인)가 있어야 매칭
        ("event_query",
         r"(오늘|내일|모레|이번\s*주|다음\s*주|이번주|다음주)"
         r".*(일정|스케줄|약속)"
         r".*(뭐야|뭐\s*있어|어때|알려|보여|확인|조회|목록|없어|있어|어떻게)"
         r"|일정.*(뭐|뭐가|있어|알려|보여|확인|조회|목록)"
         r"|(오늘|내일|모레).*(뭐\s*해|뭐\s*있어|어떻게\s*돼)", _handle_event_query_direct, ()),
        # ── 할일 조회 ──────────────────────────────────────────────────────
        ("task_query", r"할\s*일.*(뭐|뭐가|있어|알려|보여|확인|조회|목록|리스트)"
                       r"|오늘\s*할\s*일|남은\s*할\s*일|해야\s*할\s*거|뭐\s*해야|아직\s*안\s*한", _handle_task_query_direct, ()),
        # ── 알람 취소 ──────────────────────────────────────────────────────
        ("alarm_cancel", r"알람.*(취소|삭제|꺼줘|없애|지워)|기상\s*알람.*(취소|삭제|꺼줘)|깨우는\s*거.*(취소|삭제|꺼줘)", _handle_alarm_cancel, ()),
        ("alarm_query", r"알람\s*(뭐|뭐가|뭐있어|있어|알려|보여|조회|목록|리스트|언제|몇개|몇\s*개)", _handle_alarm_query, ()),
        ("relative_alarm", r"\d+\s*(분|시간)\s*(뒤|후|있다가|있다)", _handle_relative_alarm, ()),
        ("wake_up_at_time", r"(\d{1,2})\s*시(\s*\d{1,2}\s*분?|\s*반)?\s*(에)?\s*깨워|깨워.*(\d{1,2})\s*시", _handle_wake_up_at_time, ()),
        ("wake_recommend", r"(오늘|내일|모레).*(깨워|기상|알람)", _handle_wake_recommend, ()),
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

        nlp_result = nlp_parse(text)
        # 조회성 intent는 신뢰도 낮아도 GPT 대신 로컬 DB에서 직접 처리
        _QUERY_INTENTS = {NlpIntent.EVENT_QUERY, NlpIntent.TASK_QUERY}
        if nlp_result.needs_gpt and nlp_result.intent in _QUERY_INTENTS and nlp_result.confidence >= 0.25:
            nlp_result.needs_gpt = False
        if not nlp_result.needs_gpt:
            nlp_answer, nlp_mutated = _dispatch_nlp_intent(nlp_result, user_id)
            if nlp_answer:
                payload = {
                    "handled": True,
                    "intent": f"nlp_{nlp_result.intent}",
                    "answer": nlp_answer,
                    "mutated": nlp_mutated,
                    "confidence": round(nlp_result.confidence, 3),
                    "checked_at": now_iso(),
                    "history_used": len(history or []),
                    "session_id": session_id,
                }
                if nlp_mutated:
                    try:
                        payload["post_sync"] = ensure_proactive_alarms(user_id=user_id)
                    except Exception as exc:
                        payload["post_sync_error"] = repr(exc)
                return payload

        answer = _handle_general_chat(text, user_id=user_id, history=history)
        if answer:
            try:
                if nlp_result.intent != NlpIntent.UNKNOWN and nlp_result.confidence > 0.3:
                    from .nlp.model_trainer import add_sample
                    add_sample(text, nlp_result.intent)
            except Exception:
                pass
            return {
                "handled": True,
                "intent": "server_general_chat",
                "answer": answer,
                "mutated": False,
                "checked_at": now_iso(),
                "history_used": len(history or []),
                "session_id": session_id,
            }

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



