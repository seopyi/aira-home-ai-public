from __future__ import annotations

import os
import re
import time
import math
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote

from openai import OpenAI

from .agenda_service import build_today_briefing_text
from .maintenance_service import build_server_diagnostics, build_server_diagnostics_summary
from .nlp import parse as nlp_parse, ParseResult, parse_date_range
from .nlp.intent_classifier import Intent as NlpIntent
from .planning_service import (
    build_leave_briefing_text,
    build_replan_summary_text,
    build_sleep_briefing_text,
    build_today_intelligence,
    ensure_proactive_alarms,
)
from .place_resolver import ResolvedPlace, remember_place, resolve_place
from .runtime import runtime_snapshot
from .sqlite_backup import backup_runtime_config, create_backup, list_backups
from .schedule_planner import (
    evaluate_event_request,
    is_affirmative as is_schedule_affirmative,
    is_negative as is_schedule_negative,
    save_event_draft,
)
from .usage_service import log_gpt_usage

from aria_core.planning.day import is_day_plan, plan_from_text  # noqa: E402
from aria_core.location import (  # noqa: E402
    describe_current_home_location,
    get_current_home_address,
    get_current_home_location,
    HomeLocation,
    resolve_place_to_location,
    set_home_from_address,
)
from aria_core.planning.route import calculate_departure_time, get_route_times, parse_transport_hint  # noqa: E402
from aria_core.time_utils import now_iso, now_local  # noqa: E402
from aria_core.planning.wake import generate_wake_message, recommend_wake_time  # noqa: E402
from aria_core.weather import get_weather_report  # noqa: E402
from aria_core.alarms.service import create_or_update_alarm  # noqa: E402
from aria_core.text.stt_corrections import correct_stt_text  # noqa: E402
from aria_core.user_profile import get_profile, profile_summary, update_preference  # noqa: E402
from aria_core.db.calendar import (  # noqa: E402
    add_event, add_task, add_water_log, add_weight_log, complete_task,
    delete_event, delete_task, get_today_water_count, get_today_weight_logs,
    list_alarms, list_events, list_tasks, update_event,
)
from aria_core.db.lifelog import add_journal  # noqa: E402
from aria_core.db.sleep_log import end_sleep, get_open_session, start_sleep  # noqa: E402
from aria_core.db.goals import add_checkin, add_goal, list_goals, update_goal  # noqa: E402


def _speech_style() -> str:
    try:
        style = str(get_profile().get("speech_style") or "formal").strip().lower()
        return "casual" if style == "casual" else "formal"
    except Exception:
        return "formal"


def _speech_style_prompt() -> str:
    if _speech_style() == "casual":
        return (
            "\n\n[말투 고정 설정]"
            "\n- 반드시 반말만 사용해. '~해요', '~예요', '~주세요', '~드릴게요' 같은 존댓말은 쓰지 마."
            "\n- 자연스럽게 '~해', '~야', '~지', '~줄게'로 말해."
        )
    return (
        "\n\n[말투 고정 설정]"
        "\n- 반드시 편안한 존댓말만 사용해. 반말 어미인 '~해', '~야', '~지'로 끝내지 마."
        "\n- 자연스럽게 '~해요', '~예요', '~죠', '~드릴게요'로 말해."
    )


def _apply_speech_style(answer: str, user_id: str = "default") -> str:
    """Rule/NLP fast-path answers also need the same tone as GPT answers."""
    if not answer or _speech_style() != "casual":
        return answer

    replacements = [
        ("알겠어요", "알겠어"),
        ("좋아요", "좋아"),
        ("없어요", "없어"),
        ("있어요", "있어"),
        ("됐어요", "됐어"),
        ("했어요", "했어"),
        ("봤어요", "봤어"),
        ("보여요", "보여"),
        ("같아요", "같아"),
        ("어려워요", "어려워"),
        ("못했어요", "못했어"),
        ("못하고 있어요", "못하고 있어"),
        ("해 주세요", "해줘"),
        ("해주세요", "해줘"),
        ("말씀해 주세요", "말해줘"),
        ("말해 주세요", "말해줘"),
        ("알려 주세요", "알려줘"),
        ("알려주세요", "알려줘"),
        ("넣어 주시면", "넣어주면"),
        ("말해 주시면", "말해주면"),
        ("말씀해 주시면", "말해주면"),
        ("볼까요", "볼까"),
        ("을까요", "을까"),
        ("를까요", "를까"),
        ("잡아드릴게요", "잡아줄게"),
        ("알려드릴게요", "알려줄게"),
        ("깨워드릴게요", "깨워줄게"),
        ("드릴게요", "줄게"),
        ("할까요", "할까"),
        ("인가요", "이야"),
        ("예요", "야"),
        ("이에요", "이야"),
        ("돼요", "돼"),
        ("세요", "줘"),
        ("요.", "."),
        ("요?", "?"),
        ("요!", "!"),
    ]
    styled = answer
    for src, dst in replacements:
        styled = styled.replace(src, dst)
    styled = styled.replace("분야", "분이야")
    return styled


def _style_payload_answer(payload: dict[str, Any], user_id: str) -> dict[str, Any]:
    if payload.get("answer"):
        payload["answer"] = _apply_speech_style(str(payload["answer"]), user_id=user_id)
    return payload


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


def _time_of_day_label(dt: datetime) -> str:
    if 5 <= dt.hour < 12:
        return "아침"
    if 12 <= dt.hour < 18:
        return "낮"
    return "저녁"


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


_WAKE_CONTEXT_RE = re.compile(r"(깨워|일어나|일어날|기상|모닝콜|늦으면\s*안|못\s*일어나)")
_HIGH_PRIORITY_RE = re.compile(r"(꼭|무조건|반드시|중요|늦으면\s*안|큰일|시험|출근|등교|학교|수업)")
_NOTIFICATION_HINT_RE = re.compile(r"(알려|알림|리마인드|상기|띵|가볍게)")
_AUDIBLE_HINT_RE = re.compile(r"(알람|울려|소리|진동|깨워|모닝콜|스피커)")


def _is_wake_alarm_text(text: str) -> bool:
    if _WAKE_CONTEXT_RE.search(text):
        return True
    if re.search(r"(학교|출근|등교|수업|시험).*(알람|일어나|깨워)", text):
        return True
    return False


def _alarm_priority(text: str, wake: bool = False) -> int:
    if wake or _HIGH_PRIORITY_RE.search(text):
        return 5
    return 1


def _alarm_delivery_mode(text: str, wake: bool = False) -> str:
    if wake:
        return "alarm"
    if _NOTIFICATION_HINT_RE.search(text) and not _AUDIBLE_HINT_RE.search(text):
        return "notification"
    if _AUDIBLE_HINT_RE.search(text):
        return "alarm"
    return "notification"


def _strip_alarm_command_text(text: str) -> str:
    result = text
    for pattern in [
        r"\d{1,2}\s*월\s*\d{1,2}\s*일",
        r"\d{1,2}\s*시\s*\d{1,2}\s*분",
        r"\d{1,2}\s*시\s*반",
        r"\d{1,2}\s*시",
        r"\d+\s*(분|시간)\s*(뒤|후|있다가|있다)",
        r"오늘|내일|모레|오전|오후|아침|저녁|밤|새벽",
        r"알람\s*맞춰줘|알람\s*맞춰|알람|알림|알려줘|알려|깨워줘|깨워|리마인드\s*해줘|리마인드",
        r"해줘|해주세요|해줄래|맞춰줘|맞춰|설정해줘|설정",
        r"라고|라고\s*좀|좀",
    ]:
        result = re.sub(pattern, " ", result)
    result = re.sub(r"(^|\s)[에을를이가은는도만로의](?=\s|$)", " ", result)
    result = re.sub(r"\s+", " ", result).strip(" ,.!?~")
    result = re.sub(r"(마시|먹|확인|전화|연락|제출|가)$", lambda m: m.group(1) + "기", result)
    result = re.sub(r"\s+", " ", result).strip(" ,.!?~")
    return result


def _derive_alarm_title(text: str, wake: bool = False, default_title: str = "알림") -> str:
    if wake:
        if re.search(r"(학교|등교)", text):
            return "학교 가기"
        if "출근" in text or "회사" in text:
            return "출근"
        if "수업" in text:
            return "수업 가기"
        if "시험" in text:
            return "시험 준비"
        return "기상"

    candidate = _strip_alarm_command_text(text)
    if not candidate:
        return default_title
    if len(candidate) > 24:
        candidate = candidate[:24].rstrip() + "..."
    return candidate


def _alarm_reason(text: str, title: str) -> str | None:
    cleaned = re.sub(r"\s+", " ", text).strip()
    if not cleaned or cleaned == title:
        return None
    if re.search(r"(해서|때문|위해|려고|라서|꼭|중요|늦으면)", cleaned):
        return cleaned
    return None


def _alarm_metadata(text: str, *, wake: bool = False, default_title: str = "알림") -> dict[str, Any]:
    title = _derive_alarm_title(text, wake=wake, default_title=default_title)
    return {
        "title": title,
        "delivery_mode": _alarm_delivery_mode(text, wake=wake),
        "priority": _alarm_priority(text, wake=wake),
        "reason": _alarm_reason(text, title),
        "source_text": text,
    }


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


_PERSONAL_PLAN_RE = re.compile(
    r"(쉬|휴식|게임|자려|자려고|잠|낮잠|운동|공부|코딩|독서|정리|청소|산책).*(하려고|할\s*거|할거|할래|하고\s*싶|하고싶)"
)
_REMINDER_DIRECT_RE = re.compile(r"(알람|알림|리마인드|알려|깨워|타이머|상기|잊지)")
_SCHEDULE_QUERY_RE = re.compile(r"(뭐|무슨|어떤).*(있|잡혀|일정|스케줄)|일정.*(뭐|있|잡혀)|스케줄.*(뭐|있|잡혀)")
_SCHEDULE_MUTATION_RE = re.compile(r"(추가|넣어|등록|잡아줘|예약해줘|저장|하려고|할\s*거|할거)")


def _looks_like_personal_schedule(text: str) -> bool:
    return bool(_PERSONAL_PLAN_RE.search(text or "") and not _REMINDER_DIRECT_RE.search(text or ""))


def _looks_like_schedule_query(text: str) -> bool:
    return bool(_SCHEDULE_QUERY_RE.search(text or "") and not _SCHEDULE_MUTATION_RE.search(text or ""))


def _clean_schedule_title(title: str) -> str:
    cleaned = re.sub(r"(하려고|하려구|할려고|할\s*거야|할거야|할래|하고\s*싶어|하고싶어)\s*$", "", title or "")
    cleaned = re.sub(r"\s+(이|가)?\s*있어\s*$", "", cleaned)
    cleaned = re.sub(r"(약속|일정|회의|미팅|예약|수업|모임|식사)(이|가)$", r"\1", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or title or "새 일정"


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


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _paid_ai_enabled() -> bool:
    """Whether automatic OpenAI fallback is allowed for ordinary requests."""
    return _env_flag("ARIA_ALLOW_PAID_AI", False)


_EXPLICIT_PAID_AI_RE = re.compile(
    r"^\s*(?:온라인\s*(?:AI|에이아이)|클라우드\s*(?:AI|에이아이)|GPT|챗GPT)"
    r"(?:로|에게)?\s*(?:답해\s*줘?|물어봐\s*줘?|질문해\s*줘?|대화해\s*줘?)?"
    r"\s*[:：,\-]?\s*(.*)$",
    re.IGNORECASE,
)


def _extract_explicit_paid_prompt(text: str) -> tuple[bool, str]:
    match = _EXPLICIT_PAID_AI_RE.match(text or "")
    if not match:
        return False, text
    return True, (match.group(1) or "").strip()


# ─────────────────────────────────────────────────────────────────────────────
# 로컬 LLM (Ollama) — 설정돼 있고 살아 있으면 일반 대화를 로컬로 처리 (토큰 비용 0)
# .env: LOCAL_LLM_CHAT_MODEL=qwen3:8b  /  LOCAL_LLM_URL=http://127.0.0.1:11434/v1
# Ollama의 OpenAI 호환 API를 쓰므로 도구 호출까지 같은 코드 경로로 동작.
# 유료 AI 허용 시에만 OpenAI(gpt-4o-mini)로 폴백.
# ─────────────────────────────────────────────────────────────────────────────

_ollama_status: dict[str, Any] = {"alive": False, "checked_at": 0.0}
_OLLAMA_CHECK_INTERVAL = 60.0


def _ollama_alive(base_url: str) -> bool:
    now_ts = time.time()
    if now_ts - _ollama_status["checked_at"] < _OLLAMA_CHECK_INTERVAL:
        return bool(_ollama_status["alive"])
    _ollama_status["checked_at"] = now_ts
    try:
        import urllib.request
        root = base_url.rsplit("/v1", 1)[0]
        with urllib.request.urlopen(f"{root}/api/tags", timeout=1.5) as resp:
            _ollama_status["alive"] = resp.status == 200
    except Exception:
        _ollama_status["alive"] = False
    return bool(_ollama_status["alive"])


def _chat_backend(
    *,
    allow_paid_override: bool = False,
    force_paid: bool = False,
) -> tuple[OpenAI | None, str, bool]:
    """
    (client, model, is_local) 반환.
    로컬 LLM 설정 + Ollama 살아있음 → 로컬.
    OpenAI는 ARIA_ALLOW_PAID_AI=true 또는 명시적 사용자 요청일 때만 사용한다.
    """
    local_model = (os.getenv("LOCAL_LLM_CHAT_MODEL") or "").strip()
    if local_model and not force_paid:
        base_url = (os.getenv("LOCAL_LLM_URL") or "http://127.0.0.1:11434/v1").strip()
        if _ollama_alive(base_url):
            return OpenAI(base_url=base_url, api_key="ollama"), local_model, True

    if not (_paid_ai_enabled() or allow_paid_override):
        return None, "", False
    api_key = (os.getenv("OPENAI_API_KEY") or "").strip()
    if not api_key:
        return None, "", False
    return OpenAI(api_key=api_key), _server_chat_model(), False


def _openai_fallback_backend(*, allow_paid_override: bool = False) -> tuple[OpenAI | None, str]:
    """로컬 LLM 실패 시 쓸 OpenAI 백엔드."""
    if not (_paid_ai_enabled() or allow_paid_override):
        return None, ""
    api_key = (os.getenv("OPENAI_API_KEY") or "").strip()
    if not api_key:
        return None, ""
    return OpenAI(api_key=api_key), _server_chat_model()


# 고정 인격 프롬프트 — 요청마다 동일해야 OpenAI 자동 프롬프트 캐싱(입력 50% 할인)이 적용된다.
# 시각/일정/기억 같은 동적 내용은 절대 여기 넣지 말 것 → _build_dynamic_context()로.
_STATIC_PERSONA = (
    "너는 ARIA야. 1인가구 사용자의 24시간 생활 비서로, 사용자 집 서버에서 돌아가는 개인 AI야."
    "\n\n[말하는 방식]"
    "\n- 한국어 해요체. 친한 동생한테 말하듯이 — 따뜻하고 자연스럽고 가볍게."
    "\n- 불필요한 서두 금지: '안녕하세요!', '물론이죠!', '좋은 질문이에요!' 같은 말 쓰지 마."
    "\n- 모르면 솔직하게. '잘 모르겠어요'가 지어내는 것보다 낫고 사용자도 더 신뢰함."
    "\n- 답변은 핵심만. 2~4문장이면 충분한 걸 10문장으로 늘리지 마."
    "\n- 목록이 필요하면 써도 되지만, 목록을 위한 목록은 만들지 마."
    "\n- 사용자가 '~야?' '~해?' 처럼 반말로 물으면 대답도 좀 더 편하게 해도 돼."
    "\n- 날씨·레시피·생활 조언·추천 질문에 적극적으로 답해. 거절하지 마."
    "\n\n[답변 예시]"
    "\n좋은 예: '내일 오전 10시에 병원 예약 잡아둘게요. 알람도 같이 설정할까요?'"
    "\n나쁜 예: '안녕하세요! 물론 도와드릴 수 있어요. 내일 오전 10시에 병원 예약을 해드리겠습니다. 알람 설정도 원하시나요?'"
    "\n\n[숨김 마커 규칙 — 사용자에게 표시 안 됨]"
    "\n재료/준비물/레시피 단계 같은 저장 가능 목록이 있으면 답변 끝에:"
    "\n<!-- SAVE:제목|항목1,항목2,항목3 -->"
    "\n대화 중 사용자가 취향·습관·건강·목표·관계 등 개인 정보를 언급하면 답변 끝에:"
    "\n<!-- MEMORY:category|key|value -->"
    "\ncategory는 preference·fact·habit·health·goal·relationship 중 하나."
    "\n마커는 해당할 때만. 일반 대화엔 절대 붙이지 마."
)


def _build_dynamic_context(user_id: str, query_text: str | None = None) -> str:
    """시각·집·일정·기억 등 요청마다 달라지는 컨텍스트 (두 번째 시스템 메시지)."""
    home_description = describe_current_home_location() or "집 위치는 아직 저장되지 않았어요."
    now = now_local()
    hour = now.hour
    time_context = (
        "새벽" if hour < 6 else
        "아침" if hour < 11 else
        "점심 즈음" if hour < 14 else
        "오후" if hour < 18 else
        "저녁" if hour < 22 else "밤"
    )

    # 기억: 현재 발화와 관련 있는 것만 시맨틱 검색 (토큰 절약), 실패/부재 시 최근순 폴백
    memory_section = ""
    try:
        from aria_core.db.user_memory import fetch_memories, format_for_gpt
        memories: list[dict[str, Any]] = []
        if query_text:
            try:
                from aria_core.db.memory_search import search_memories
                memories = search_memories(user_id, query_text, top_k=5)
            except Exception:
                memories = []
        if not memories:
            memories = fetch_memories(user_id, limit=8)
        memory_section = format_for_gpt(memories)
    except Exception:
        pass

    try:
        today_str = now.strftime("%Y-%m-%d")
        tomorrow = now + timedelta(days=1)
        tomorrow_str = tomorrow.strftime("%Y-%m-%d")
        today_events = list_events(user_id=user_id, start_date=f"{today_str}T00:00:00", end_date=f"{today_str}T23:59:59")
        tomorrow_events = list_events(user_id=user_id, start_date=f"{tomorrow_str}T00:00:00", end_date=f"{tomorrow_str}T23:59:59")

        def _fmt_event(event: dict[str, Any]) -> str:
            start_dt = _safe_parse_iso(event.get("start_at"))
            time_part = f"{_format_korean_time(start_dt)} " if start_dt and not event.get("is_all_day") else ""
            return f"{time_part}{event.get('title', '')}".strip()

        today_line = "오늘 일정: " + (", ".join(_fmt_event(e) for e in today_events[:5]) if today_events else "없음")
        tomorrow_line = "내일 일정: " + (", ".join(_fmt_event(e) for e in tomorrow_events[:5]) if tomorrow_events else "없음")
    except Exception:
        today_line = ""
        tomorrow_line = ""

    try:
        tasks = list_tasks(user_id=user_id, include_completed=False)
        task_line = "미완료 할 일: " + (", ".join(str(t.get("title", "")) for t in tasks[:5]) if tasks else "없음")
    except Exception:
        task_line = ""

    try:
        goals = list_goals(user_id=user_id, status=None)
        active_goals = [goal for goal in goals if goal.get("status") in {"active", "paused"}]
        goal_line = "사용자가 등록한 목표: " + (
            ", ".join(
                f"{goal.get('title', '')} ({int(goal.get('progress_percent') or 0)}%)"
                for goal in active_goals[:5]
            )
            if active_goals else "없음"
        )
    except Exception:
        goal_line = ""

    try:
        alarms = list_alarms(
            user_id=user_id,
            start_date=now.isoformat(timespec="seconds"),
            end_date=(now + timedelta(days=2)).isoformat(timespec="seconds"),
            include_triggered=False,
        )
        alarm_line = "예정 알람: " + (", ".join(
            f"{_format_alarm_datetime(_safe_parse_iso(a.get('trigger_at')), base=now)} {a.get('title', '')}".strip()
            for a in alarms[:3]
        ) if alarms else "없음")
    except Exception:
        alarm_line = ""

    context_lines = "\n".join(line for line in [today_line, tomorrow_line, task_line, goal_line, alarm_line] if line)

    context_block = (
        f"\n\n[현재 상황]\n{context_lines}"
        "\n위 데이터에 없는 일정·알람·할 일·목표는 있다고 지어내지 마."
        if context_lines else ""
    )

    memory_block = (
        f"\n\n[사용자 기억]\n{memory_section}"
        "\n이 정보를 자연스럽게 대화에 반영해. 단, 굳이 언급하지 않아도 되는 상황엔 무시해."
        if memory_section else ""
    )

    return (
        f"현재 시각: {now.strftime('%Y-%m-%d %H:%M')} ({time_context}) / 집: {home_description}"
        f"{memory_block}"
        f"{context_block}"
        f"{_speech_style_prompt()}"
        "\n\n[절대 규칙 — 어기면 안 됨]"
        "\n- 사용자가 날짜·시간을 명시하지 않으면 절대 임의로 추측하거나 만들어내지 마."
        "\n  예: '아버지 생신이시거든' → '언제야? 일정에 넣어줄게' (O) / '내일 오전 9시구나' (X)"
        "\n- 위 [현재 상황] 데이터에 없는 일정·알람·할 일·목표를 있다고 말하지 마."
        "\n- 확실하지 않은 사실을 단정하지 마. 모르면 물어봐."
        "\n\n[말하는 방식]"
        "\n- 한국어로 말해. 따뜻하고 자연스럽고 가볍게."
        "\n- 불필요한 서두 금지: '안녕하세요!', '물론이죠!', '좋은 질문이에요!' 같은 말 쓰지 마."
        "\n- 모르면 솔직하게. '잘 모르겠어요'가 지어내는 것보다 낫고 사용자도 더 신뢰함."
        "\n- 답변은 핵심만. 2~4문장이면 충분한 걸 10문장으로 늘리지 마."
        "\n- 목록이 필요하면 써도 되지만, 목록을 위한 목록은 만들지 마."
        "\n- 날씨·레시피·생활 조언·추천 질문에 적극적으로 답해. 거절하지 마."
        "\n\n[답변 예시]"
        "\n좋은 예: '내일 오전 10시에 병원 예약 잡아둘게요. 알람도 같이 설정할까요?'"
        "\n나쁜 예: '안녕하세요! 물론 도와드릴 수 있어요. 내일 오전 10시에 병원 예약을 해드리겠습니다. 알람 설정도 원하시나요?'"
    )


def _build_server_general_prompt(user_id: str, query_text: str | None = None) -> str:
    """호환용 — 정적 인격 + 동적 컨텍스트 결합. 캐싱 최적화가 필요하면 분리해서 쓸 것."""
    return _STATIC_PERSONA + "\n\n" + _build_dynamic_context(user_id, query_text)


# 세션별 마지막 저장 가능 항목 (메모리 내 — 서버 재시작 시 초기화)
_session_saveable: dict[str, dict[str, Any]] = {}
_pending_place_resolution: dict[str, dict[str, Any]] = {}
_pending_schedule_decision: dict[str, dict[str, Any]] = {}

# 세션별 마지막 NLP 엔티티 — 대명사("그거", "이거") 참조 해소용
_session_last_entity: dict[str, str] = {}

# 세션별 미완성 의도 — "알람 맞춰줘" → "몇 시에요?" → "7시" 흐름 유지용
_session_pending: dict[str, dict[str, Any]] = {}


# 음성 클라이언트는 턴마다 새 session_id를 만들기 때문에 세션 키만으로는
# 턴 사이 컨텍스트가 유실된다 → session_id와 user_id 양쪽에 기록하고,
# 읽을 때는 세션 우선 → user_id 폴백.
def _ctx_set(store: dict[str, Any], session_key: str, user_id: str, value: Any) -> None:
    store[session_key] = value
    store[user_id] = value


def _ctx_get(store: dict[str, Any], session_key: str, user_id: str) -> Any:
    return store.get(session_key) or store.get(user_id)


def _ctx_pop(store: dict[str, Any], session_key: str, user_id: str) -> None:
    store.pop(session_key, None)
    store.pop(user_id, None)


def _try_resolve_pending(
    pending: dict[str, Any],
    text: str,
    user_id: str,
) -> tuple[str, bool] | None:
    """
    미완성 의도(pending)를 이번 발화로 완성 시도.
    "몇 시에요?" → "내일 7시" 같은 짧은 답에서 시간을 뽑아 원래 의도를 실행.
    시간 표현이 없으면 None (주제 전환으로 간주).
    """
    try:
        from .nlp.date_parser import parse_datetime
        dt = parse_datetime(text, now=now_local())
    except Exception:
        dt = None
    if not dt:
        return None

    kind = str(pending.get("kind") or "")
    title = str(pending.get("title") or "").strip()

    try:
        if kind == "event_add":
            answer = _add_event_with_prealarm(
                user_id=user_id,
                title=title or "새 일정",
                start_dt=dt,
                duration_minutes=int(pending.get("duration") or 60),
                location=pending.get("location"),
            )
            return answer, True

        if kind == "reminder_set":
            add_alarm(
                user_id=user_id,
                trigger_at=dt.isoformat(timespec="seconds"),
                title=title or "알림",
                alarm_type="reminder",
            )
            return f"{_format_alarm_datetime(dt)}에 알려드릴게요.", True

        if kind == "routine_add":
            from aria_core.db.routines import add_routine
            time_str = dt.strftime("%H:%M")
            days = str(pending.get("days") or "all")
            add_routine(user_id=user_id, title=title or "루틴", scheduled_time=time_str, days_of_week=days)
            label = {"all": "매일", "0,1,2,3,4": "평일마다", "5,6": "주말마다"}.get(days, "매일")
            return f"'{title}' 루틴을 {label} {time_str}에 추가했어요. 그 시간이 되면 먼저 알려드릴게요!", True
    except Exception as e:
        return f"처리 중 오류가 생겼어요: {e}", False

    return None


_PRONOUN_RE = re.compile(r"^(그거|이거|그것|이것|그게|이게|그걸|이걸)([도은는이가을를로]?)\s*")
_PRONOUN_MID_RE = re.compile(r"(그거|이거|그것|이것|그게|이게|그걸|이걸)([도은는이가을를로]?)")


def _resolve_pronouns(text: str, session_key: str, user_id: str = "default") -> str:
    """직전 대화에서 언급된 엔티티로 대명사('그거', '이거' 등)를 치환한다."""
    last = _ctx_get(_session_last_entity, session_key, user_id)
    if not last:
        return text
    # 문두 대명사: "그거" → "<entity>" (조사 보존)
    text = _PRONOUN_RE.sub(lambda m: last + m.group(2) + " ", text, count=1)
    # 문중 대명사: "그것도" → "<entity>도"
    text = _PRONOUN_MID_RE.sub(lambda m: last + m.group(2), text)
    return text.strip()


def _normalize_clause(text: str) -> str:
    """접속형 어미를 단독 명령형으로 정규화 ('~하고' → '~해줘')."""
    text = re.sub(r"하고$", "해줘", text)
    text = re.sub(r"해주고$", "해줘", text)
    text = re.sub(r"^도\s+", "", text)
    return text.strip()


_MULTI_CONJ_RE = re.compile(
    r"^(.{4,}?(?:해주고|하고|추가하고|등록하고|저장하고|설정하고"
    r"|취소하고|삭제하고|완료하고|맞춰주고|잡아주고|넣어주고|기억해주고))\s+"
    r"((?:도\s+)?[가-힣\w].{3,})$"
)
_GEURIGO_RE = re.compile(r"^(.{4,}?)\s+그리고\s+(.{4,})$")


def _split_multi_intents(text: str) -> list[str] | None:
    """
    '회의 추가하고 할일도 넣어줘' 같은 복합 의도를 개별 구문 리스트로 분리.
    분리 불가능하면 None 반환.
    """
    for pattern in (_MULTI_CONJ_RE, _GEURIGO_RE):
        m = pattern.match(text)
        if m:
            p1 = _normalize_clause(m.group(1).strip())
            p2 = _normalize_clause(m.group(2).strip())
            if len(p1) >= 3 and len(p2) >= 3:
                return [p1, p2]
    return None

_SAVE_MARKER = re.compile(r"<!--\s*SAVE:([^|]+)\|([^>]+)\s*-->", re.IGNORECASE)
_MEMORY_MARKER = re.compile(r"<!--\s*MEMORY:([^|]+)\|([^|]+)\|([^>]+)\s*-->", re.IGNORECASE)


def _parse_save_marker(text: str) -> tuple[str, dict[str, Any] | None]:
    """GPT 응답에서 <!-- SAVE:... --> 마커를 추출하고 제거한 (clean_text, saveable) 반환."""
    m = _SAVE_MARKER.search(text)
    if not m:
        return text.strip(), None
    title = m.group(1).strip()
    items = [i.strip() for i in m.group(2).split(",") if i.strip()]
    clean = _SAVE_MARKER.sub("", text).strip()
    return clean, {"title": title, "items": items}


def _parse_memory_markers(text: str, user_id: str) -> str:
    """GPT 응답에서 <!-- MEMORY:... --> 마커를 추출해 DB에 저장하고 제거한 clean_text 반환."""
    matches = list(_MEMORY_MARKER.finditer(text))
    if not matches:
        return text.strip()
    try:
        from aria_core.db.user_memory import save_memory
        for m in matches:
            category = m.group(1).strip()
            key = m.group(2).strip()
            value = m.group(3).strip()
            if key and value:
                save_memory(user_id, category, key, value)
    except Exception:
        pass
    return _MEMORY_MARKER.sub("", text).strip()


def _save_turn_safe(text: str, answer: str, user_id: str) -> None:
    if not answer:
        return
    try:
        from aria_core.db.chat_history import save_turn
        save_turn(text, answer, user_id=user_id)
    except Exception:
        pass


def _trim_history_for_chat(history: list[dict[str, Any]] | None) -> list[dict[str, str]]:
    trimmed = (history or [])[-12:]
    messages: list[dict[str, str]] = []
    for item in trimmed:
        role = str(item.get("role") or "").strip()
        content = str(item.get("content") or "").strip()
        if role in {"user", "assistant"} and content:
            messages.append({"role": role, "content": content})
    return messages


# ─────────────────────────────────────────────────────────────────────────────
# GPT 도구 라우터 — 정규식/NLP가 못 잡은 자연어 명령을 GPT function calling으로 실행.
# 일반 대화 폴백과 같은 한 번의 호출에 도구를 얹으므로 순수 잡담 비용은 그대로다.
# ─────────────────────────────────────────────────────────────────────────────

_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {"type": "function", "function": {
        "name": "add_event",
        "description": "일정/약속을 캘린더에 추가한다 (회의, 병원, 친구 약속 등 특정 시각에 일어나는 일).",
        "parameters": {"type": "object", "properties": {
            "title": {"type": "string", "description": "일정 제목 (짧게)"},
            "start_datetime": {"type": "string", "description": "시작 시각 ISO 8601, 예: 2026-07-15T15:00:00"},
            "duration_minutes": {"type": "integer", "description": "소요 시간(분), 모르면 60"},
            "location": {"type": "string", "description": "장소 (없으면 생략)"},
        }, "required": ["title", "start_datetime"]},
    }},
    {"type": "function", "function": {
        "name": "add_task",
        "description": "할일(투두)을 추가한다 (사야 할 것, 해야 할 것 등 기한만 있거나 기한 없는 일).",
        "parameters": {"type": "object", "properties": {
            "title": {"type": "string", "description": "할일 제목"},
            "due_datetime": {"type": "string", "description": "기한 ISO 8601 (없으면 생략)"},
        }, "required": ["title"]},
    }},
    {"type": "function", "function": {
        "name": "set_alarm",
        "description": "알람/리마인더를 맞춘다 (특정 시각에 소리와 알림으로 깨우거나 상기시킴).",
        "parameters": {"type": "object", "properties": {
            "trigger_datetime": {"type": "string", "description": "울릴 시각 ISO 8601"},
            "title": {"type": "string", "description": "알람 제목 (예: 기상, 약 먹기)"},
        }, "required": ["trigger_datetime"]},
    }},
    {"type": "function", "function": {
        "name": "play_music",
        "description": "노래를 검색해서 재생한다.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "곡명/가수 검색어, 예: 소주한잔 임창정"},
        }, "required": ["query"]},
    }},
    {"type": "function", "function": {
        "name": "music_control",
        "description": "재생 중인 음악을 제어한다.",
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["pause", "resume", "stop"]},
        }, "required": ["action"]},
    }},
    {"type": "function", "function": {
        "name": "set_volume",
        "description": "음악 볼륨을 조절한다.",
        "parameters": {"type": "object", "properties": {
            "level": {"type": "integer", "description": "0~100 절대값 (직접 지정 시)"},
            "direction": {"type": "string", "enum": ["up", "down"], "description": "올리기/내리기 (상대 조절 시)"},
        }},
    }},
    {"type": "function", "function": {
        "name": "smart_plug",
        "description": "스마트 플러그(전등, 선풍기 등 연결된 전자기기)를 켜거나 끈다.",
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["on", "off", "status"]},
            "device_name": {"type": "string", "description": "기기 이름 (전체 제어면 생략)"},
        }, "required": ["action"]},
    }},
    {"type": "function", "function": {
        "name": "add_routine",
        "description": "매일/평일/주말 반복 루틴을 등록한다 (그 시간이 되면 ARIA가 먼저 알려줌).",
        "parameters": {"type": "object", "properties": {
            "title": {"type": "string", "description": "루틴 제목 (예: 운동, 공부)"},
            "time": {"type": "string", "description": "HH:MM 형식 (예: 09:00)"},
            "days": {"type": "string", "enum": ["all", "weekday", "weekend"], "description": "반복 요일"},
        }, "required": ["title", "time"]},
    }},
    {"type": "function", "function": {
        "name": "get_today_briefing",
        "description": "오늘의 일정/할일/알람 브리핑을 가져온다.",
        "parameters": {"type": "object", "properties": {}},
    }},
    {"type": "function", "function": {
        "name": "shopping_list",
        "description": "장바구니(장보기 목록)를 관리한다. 사야 할 물건 추가/조회/구매완료/비우기.",
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["add", "list", "remove", "clear"]},
            "items": {"type": "array", "items": {"type": "string"}, "description": "품목들 (add/remove 시)"},
        }, "required": ["action"]},
    }},
    {"type": "function", "function": {
        "name": "price_check",
        "description": "상품의 온라인 최저가를 검색한다 (네이버 쇼핑 기준).",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "상품명, 예: 물티슈 100매"},
        }, "required": ["query"]},
    }},
]


def _parse_tool_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).strip().replace("Z", ""))
    except Exception:
        return None


def _execute_tool(name: str, args: dict[str, Any], user_id: str) -> tuple[str, bool]:
    """도구 실행. (결과 문장, mutated) 반환. 예외는 문장으로 흡수."""
    try:
        if name == "add_event":
            start_dt = _parse_tool_datetime(args.get("start_datetime"))
            title = str(args.get("title") or "새 일정").strip()
            if not start_dt:
                return "일정 시각을 이해하지 못했어요.", False
            answer = _add_event_with_prealarm(
                user_id=user_id, title=title, start_dt=start_dt,
                duration_minutes=int(args.get("duration_minutes") or 60),
                location=(str(args.get("location")).strip() or None) if args.get("location") else None,
            )
            return answer, True

        if name == "add_task":
            title = str(args.get("title") or "새 할일").strip()
            due_dt = _parse_tool_datetime(args.get("due_datetime"))
            add_task(user_id=user_id, title=title,
                     due_at=due_dt.isoformat(timespec="seconds") if due_dt else None)
            if due_dt:
                return f"'{title}' 할일을 추가했어요. 기한: {_format_alarm_datetime(due_dt)}", True
            return f"'{title}' 할일을 추가했어요.", True

        if name == "set_alarm":
            trigger_dt = _parse_tool_datetime(args.get("trigger_datetime"))
            if not trigger_dt:
                return "알람 시각을 이해하지 못했어요.", False
            title = str(args.get("title") or "알림").strip()
            add_alarm(user_id=user_id, trigger_at=trigger_dt.isoformat(timespec="seconds"),
                      title=title, alarm_type="reminder")
            return f"{_format_alarm_datetime(trigger_dt)}에 '{title}' 알람을 맞췄어요.", True

        if name == "play_music":
            query = str(args.get("query") or "").strip()
            if not query:
                return "무슨 노래를 틀지 알려주세요.", False
            from aria_core.integrations.music import play
            ok, msg = play(query)
            return msg, ok

        if name == "music_control":
            from aria_core.integrations import music as music_player
            action = str(args.get("action") or "")
            fn = {"pause": music_player.pause, "resume": music_player.resume,
                  "stop": music_player.stop}.get(action)
            if not fn:
                return "지원하지 않는 음악 제어예요.", False
            ok, msg = fn()
            return msg, ok

        if name == "set_volume":
            from aria_core.integrations import music as music_player
            if args.get("level") is not None:
                ok, msg = music_player.volume(int(args["level"]))
            elif args.get("direction") == "up":
                ok, msg = music_player.volume_up()
            elif args.get("direction") == "down":
                ok, msg = music_player.volume_down()
            else:
                return "볼륨을 어떻게 바꿀지 알려주세요.", False
            return msg, ok

        if name == "smart_plug":
            action = str(args.get("action") or "")
            device = str(args.get("device_name") or "").strip()
            if action == "on":
                return _handle_tapo_on(device, user_id)
            if action == "off":
                return _handle_tapo_off(device, user_id)
            return _handle_tapo_status(device, user_id)

        if name == "add_routine":
            title = str(args.get("title") or "루틴").strip()
            time_str = str(args.get("time") or "").strip()
            if not re.fullmatch(r"\d{2}:\d{2}", time_str):
                return "루틴 시간은 HH:MM 형식으로 알려주세요.", False
            days_map = {"all": "all", "weekday": "0,1,2,3,4", "weekend": "5,6"}
            days = days_map.get(str(args.get("days") or "all"), "all")
            from aria_core.db.routines import add_routine
            add_routine(user_id=user_id, title=title, scheduled_time=time_str, days_of_week=days)
            label = {"all": "매일", "0,1,2,3,4": "평일마다", "5,6": "주말마다"}[days]
            return f"'{title}' 루틴을 {label} {time_str}에 등록했어요.", True

        if name == "get_today_briefing":
            return build_today_briefing_text(user_id=user_id), False

        if name == "shopping_list":
            from aria_core.db.shopping import add_items, clear_items, list_items, remove_item
            action = str(args.get("action") or "list")
            items = [str(i) for i in (args.get("items") or [])]
            if action == "add":
                if not items:
                    return "장바구니에 넣을 품목을 알려주세요.", False
                added = add_items(user_id, items)
                return (f"장바구니에 {', '.join(items)} 넣어뒀어요. 🛒", True) if added else ("이미 다 있는 항목이에요.", False)
            if action == "remove":
                count = sum(remove_item(user_id, i) for i in items)
                return (f"{count}개 항목을 뺐어요. ✅", True) if count else ("장바구니에 없는 항목이에요.", False)
            if action == "clear":
                count = clear_items(user_id)
                return (f"장바구니 {count}개를 비웠어요.", True) if count else ("장바구니가 이미 비어 있어요.", False)
            rows = list_items(user_id)
            if not rows:
                return "장바구니가 비어 있어요.", False
            return "장바구니: " + ", ".join(str(r["item"]) for r in rows), False

        if name == "price_check":
            return _handle_price_check(str(args.get("query") or ""), user_id)

    except Exception as e:
        return f"'{name}' 실행 중 오류가 생겼어요: {e}", False

    return "알 수 없는 도구예요.", False


def _handle_general_chat(
    text: str,
    user_id: str,
    history: list[dict[str, Any]] | None,
    session_id: str | None = None,
    *,
    allow_paid_override: bool = False,
    force_paid: bool = False,
) -> tuple[str | None, bool]:
    """
    일반 대화 폴백 + GPT 도구 라우터.
    규칙/NLP가 못 잡은 문장도 GPT가 도구(일정/알람/음악/플러그/루틴)를 직접 호출해 처리.
    반환: (답변, mutated)
    """
    # 1. QA 캐시 체크 — 비슷한 질문이 있으면 GPT 없이 반환
    if not force_paid:
        try:
            from aria_core.db.qa_cache import find_cached
            cached = find_cached(text)
            if cached:
                return cached, False
        except Exception:
            pass

    client, model, is_local = _chat_backend(
        allow_paid_override=allow_paid_override,
        force_paid=force_paid,
    )
    if client is None:
        return None, False

    now = now_local()
    weekday_kr = "월화수목금토일"[now.weekday()]
    tool_hint = (
        f"지금 시각: {now.isoformat(timespec='minutes')} ({weekday_kr}요일). "
        "사용자가 일정·할일·알람·루틴 등록이나 음악·볼륨·스마트플러그 제어를 원하면 "
        "말로만 답하지 말고 반드시 적절한 도구를 호출해서 실제로 처리해. "
        "날짜/시간은 지금 시각 기준으로 ISO 8601로 계산해."
    )
    # 메시지 순서: [고정 인격] → [동적 컨텍스트] — 고정 접두사(tools + 인격)가
    # 요청마다 동일해야 OpenAI 자동 프롬프트 캐싱(입력 50% 할인)이 걸린다.
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": _STATIC_PERSONA},
        {"role": "system", "content": _build_dynamic_context(user_id, text) + "\n\n" + tool_hint},
    ]
    messages.extend(_trim_history_for_chat(history))
    messages.append({"role": "user", "content": text})

    def _create(c: OpenAI, m: str):
        return c.chat.completions.create(
            model=m,
            messages=messages,
            tools=_TOOL_SCHEMAS,
            tool_choice="auto",
            temperature=0.85,
            max_tokens=700,
            presence_penalty=0.15,
            frequency_penalty=0.10,
        )

    started = time.perf_counter()
    try:
        response = _create(client, model)
    except Exception as exc:
        if is_local:
            # 로컬 LLM 실패 → OpenAI 폴백
            logger_exc = repr(exc)
            client2, model2 = _openai_fallback_backend(allow_paid_override=allow_paid_override)
            if client2 is None:
                raise
            log_gpt_usage(
                user_id=user_id, feature="local_llm_chat", model=model,
                session_id=session_id, user_text=text,
                latency_ms=int((time.perf_counter() - started) * 1000),
                request_status="error", error_message=logger_exc,
            )
            client, model, is_local = client2, model2, False
            started = time.perf_counter()
            response = _create(client, model)
        else:
            latency_ms = int((time.perf_counter() - started) * 1000)
            log_gpt_usage(
                user_id=user_id, feature="server_general_chat", model=model,
                session_id=session_id, user_text=text,
                latency_ms=latency_ms, request_status="error", error_message=repr(exc),
            )
            raise

    latency_ms = int((time.perf_counter() - started) * 1000)
    usage = getattr(response, "usage", None)
    input_tokens = int(getattr(usage, "prompt_tokens", None) or getattr(usage, "input_tokens", None) or 0)
    output_tokens = int(getattr(usage, "completion_tokens", None) or getattr(usage, "output_tokens", None) or 0)
    log_gpt_usage(
        user_id=user_id, feature="server_general_chat", model=model,
        input_tokens=input_tokens, output_tokens=output_tokens,
        session_id=session_id, user_text=text,
        latency_ms=latency_ms, request_status="success",
    )

    msg = response.choices[0].message
    used_tools = False
    mutated = False

    # ── 도구 호출 처리 ──────────────────────────────────────────────────────
    if getattr(msg, "tool_calls", None):
        used_tools = True
        import json as _json
        messages.append({
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls": [{
                "id": tc.id,
                "type": "function",
                "function": {"name": tc.function.name, "arguments": tc.function.arguments},
            } for tc in msg.tool_calls],
        })
        tool_answers: list[str] = []
        for tc in msg.tool_calls:
            try:
                args = _json.loads(tc.function.arguments or "{}")
            except Exception:
                args = {}
            result_text, tool_mutated = _execute_tool(tc.function.name, args, user_id)
            mutated = mutated or tool_mutated
            tool_answers.append(result_text)
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": result_text,
            })

        # 도구 결과를 자연스러운 한 문장으로 정리 (실패 시 결과 문장 그대로 사용)
        try:
            started2 = time.perf_counter()
            followup = client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=0.6,
                max_tokens=300,
            )
            latency2 = int((time.perf_counter() - started2) * 1000)
            usage2 = getattr(followup, "usage", None)
            log_gpt_usage(
                user_id=user_id, feature="server_tool_router", model=model,
                input_tokens=int(getattr(usage2, "prompt_tokens", 0) or 0),
                output_tokens=int(getattr(usage2, "completion_tokens", 0) or 0),
                session_id=session_id, user_text=text,
                latency_ms=latency2, request_status="success",
            )
            raw = str(followup.choices[0].message.content or "").strip()
        except Exception:
            raw = ""
        if not raw:
            raw = " ".join(tool_answers)
    else:
        raw = str(msg.content or "").strip()

    if not raw:
        return None, mutated

    # 2. SAVE 마커 파싱 — 저장 가능 항목이 있으면 세션에 기록
    clean_answer, saveable = _parse_save_marker(raw)
    if saveable:
        _ctx_set(_session_saveable, session_id or user_id, user_id, saveable)

    # 3. MEMORY 마커 파싱 — 사용자 언급 사실을 장기 기억 DB에 저장
    clean_answer = _parse_memory_markers(clean_answer, user_id)

    if not clean_answer:
        return None, mutated

    # 4. 채팅 히스토리 DB 저장 (다음 대화에서 맥락 유지)
    try:
        from aria_core.db.chat_history import save_turn
        save_turn(text, clean_answer, user_id=user_id)
    except Exception:
        pass

    # 5. QA 캐시에 저장 — 도구 실행/실시간 데이터 포함 답변은 캐시 제외
    _NO_CACHE_PATTERNS = re.compile(r"날씨|기온|비|눈|바람|우산|온도|지금\s*몇\s*시|현재\s*시간|오늘\s*일정|내일\s*일정|알람|생신|생일")
    if not used_tools and not _NO_CACHE_PATTERNS.search(text):
        try:
            from aria_core.db.qa_cache import save_qa
            save_qa(text, clean_answer)
        except Exception:
            pass

    return clean_answer, mutated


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


def _tapo_trigger_async(mode: str) -> None:
    """외출/취침 시 Tapo 기기 백그라운드 제어."""
    import threading
    def _run():
        try:
            from aria_core.integrations.tapo import get_controller
            ctrl = get_controller()
            if not ctrl.is_available:
                return
            if mode == "away":
                ctrl.away_mode()
            elif mode == "sleep":
                ctrl.sleep_mode()
            elif mode == "home":
                ctrl.home_mode()
            elif mode == "wake":
                ctrl.wake_mode()
        except Exception:
            pass
    threading.Thread(target=_run, daemon=True).start()


def _handle_leave_briefing(_: str, user_id: str) -> tuple[str, bool]:
    _tapo_trigger_async("away")
    return build_leave_briefing_text(user_id=user_id), False


def _handle_sleep_briefing(_: str, user_id: str) -> tuple[str, bool]:
    _tapo_trigger_async("sleep")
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


def _clean_route_destination(raw: str) -> str:
    destination = (raw or "").strip()
    destination = re.sub(r"\s+", " ", destination)
    destination = re.sub(
        r"(까지|로|으로)?\s*(몇\s*분|얼마나|시간|걸려|걸리|걸릴까|걸리나|가는데|소요|지도|열어|보여|띄워|알려줘).*$",
        "",
        destination,
    )
    destination = re.sub(r"\s*(차|자동차|운전|도보|걸어서|대중교통|지하철|버스)\s*(타고|으로|로)?$", "", destination).strip()
    destination = re.sub(r"(까지|로|으로)$", "", destination).strip()
    destination = destination.strip(" ?.!,'\"")
    return destination


def _extract_route_destination(text: str) -> str:
    patterns = [
        r"(?:우리\s*집|집|현재\s*위치|여기|회사|학교|[^,?.!]+?)에서\s+(.+?)(?:까지|로|으로)?\s*(?:몇\s*분|얼마나|시간|걸려|걸리|걸릴까|가는데|소요|지도|열어|보여|띄워)",
        r"(.+?)(?:까지|로|으로)\s*(?:몇\s*분|얼마나|시간|걸려|걸리|걸릴까|가는데|소요)",
        r"(.+?)\s*(?:가는\s*길|경로|지도)\s*(?:열어|보여|띄워)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            destination = _clean_route_destination(match.group(1))
            if destination:
                return destination
    return ""


_ROUTE_TIME_RE = re.compile(
    r"(?:우리\s*집|집|현재\s*위치|여기|회사|학교|[^,?.!]+?)에서\s+.+?(?:까지|로|으로)?.*(?:몇\s*분|얼마나|시간|걸려|걸리|걸릴까|가는데|소요|지도|열어|보여|띄워)"
    r"|.+?(?:까지|로|으로)\s*(?:몇\s*분|얼마나|시간|걸려|걸리|걸릴까|가는데|소요)"
    r"|.+?(?:가는\s*길|경로|지도).*(?:열어|보여|띄워)"
)


def _extract_route_origin(text: str) -> str:
    match = re.search(r"(.+?)에서\s+.+?(?:까지|로|으로)?\s*(?:몇\s*분|얼마나|시간|걸려|걸리|걸릴까|가는데|소요|지도|열어|보여|띄워)", text)
    if not match:
        return ""
    origin = match.group(1).strip()
    origin = re.sub(r"^(아리아|저기|혹시|그럼|그러면)\s+", "", origin).strip()
    return origin.strip(" ?.!,'\"")


def _resolve_route_origin_location(text: str) -> Any | None:
    origin_text = _extract_route_origin(text)
    if not origin_text or re.search(r"^(우리\s*집|집|현재\s*위치|여기)$", origin_text):
        return get_current_home_location()
    return resolve_place_to_location(origin_text)


def _latlon_to_naver_web_mercator(lat: float, lon: float) -> tuple[float, float]:
    max_lat = 85.05112878
    clipped_lat = max(min(lat, max_lat), -max_lat)
    x = lon * 20037508.34 / 180.0
    y = math.log(math.tan((90.0 + clipped_lat) * math.pi / 360.0)) * 20037508.34 / math.pi
    return x, y


def _naver_direction_mode(transport: str | None) -> str:
    return {
        "walking": "walk",
        "driving": "car",
        "transit": "transit",
    }.get(str(transport or ""), "car")


def _naver_direction_segment(lat: float, lon: float, name: str, poi_type: str = "PLACE_POI") -> str:
    x, y = _latlon_to_naver_web_mercator(lat, lon)
    return f"{x:.7f},{y:.7f},{quote(name, safe='')},,{poi_type}"


def _build_naver_direction_url(origin_location: Any, destination_location: Any, transport: str | None) -> str:
    start = _naver_direction_segment(
        float(origin_location.lat),
        float(origin_location.lon),
        str(origin_location.address or "출발지"),
        "ADDRESS_POI",
    )
    end = _naver_direction_segment(
        float(destination_location.lat),
        float(destination_location.lon),
        str(destination_location.address or "목적지"),
        "PLACE_POI",
    )
    mode = _naver_direction_mode(transport)
    return f"https://map.naver.com/p/directions/{start}/{end}/-/{mode}?c=13.00,0,0,0,dh"


def _place_to_location(place: dict[str, Any]) -> HomeLocation:
    return HomeLocation(
        address=str(place.get("name") or place.get("address") or "목적지"),
        lat=float(place.get("lat") or 0.0),
        lon=float(place.get("lon") or 0.0),
        nx=0,
        ny=0,
    )


def _format_place_candidates(candidates: list[dict[str, Any]], limit: int = 3) -> str:
    labels: list[str] = []
    for idx, candidate in enumerate(candidates[:limit], start=1):
        name = str(candidate.get("name") or candidate.get("address") or "후보")
        address = str(candidate.get("address") or "").strip()
        if address and address != name:
            labels.append(f"{idx}번 {name}({address})")
        else:
            labels.append(f"{idx}번 {name}")
    return ", ".join(labels)


def _parse_place_choice(text: str, max_count: int) -> int | None:
    compact = re.sub(r"\s+", "", text or "")
    mapping = {
        "첫번째": 0, "첫째": 0, "일번": 0, "1번": 0, "하나": 0,
        "두번째": 1, "둘째": 1, "이번": 1, "2번": 1, "둘": 1,
        "세번째": 2, "셋째": 2, "삼번": 2, "3번": 2, "셋": 2,
    }
    for token, idx in mapping.items():
        if token in compact and idx < max_count:
            return idx
    digit = re.search(r"([1-3])", compact)
    if digit:
        idx = int(digit.group(1)) - 1
        if 0 <= idx < max_count:
            return idx
    return None


def _make_route_client_action(origin_location: Any, destination_location: Any, transport: str | None) -> dict[str, Any]:
    return {
        "type": "open_url",
        "label": "naver_map_directions",
        "url": _build_naver_direction_url(origin_location, destination_location, transport),
        "title": f"{getattr(destination_location, 'address', '목적지')} 길찾기",
    }


def _build_route_client_action(
    text: str,
    user_id: str,
    place_result: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    destination = _extract_route_destination(text)
    if not destination:
        return None
    origin_location = _resolve_route_origin_location(text)
    if not origin_location or not origin_location.lat or not origin_location.lon:
        return None
    if place_result is None:
        place_result = resolve_place(destination, user_id=user_id, origin=origin_location)
    if place_result.get("status") != "resolved" or not place_result.get("selected"):
        return None
    destination_location = _place_to_location(place_result["selected"])
    transport = parse_transport_hint(text) or "driving"
    return _make_route_client_action(origin_location, destination_location, transport)


def _handle_pending_place_resolution(text: str, user_id: str, session_id: str | None) -> tuple[str, bool, dict[str, Any] | None] | None:
    session_key = session_id or user_id
    pending = _pending_place_resolution.get(session_key)
    if not pending:
        return None

    candidates = pending.get("candidates") or []
    choice_idx = _parse_place_choice(text, len(candidates))
    if choice_idx is None:
        for idx, candidate in enumerate(candidates):
            name = str(candidate.get("name") or "")
            if name and name in text:
                choice_idx = idx
                break
    if choice_idx is None:
        return None

    selected = candidates[choice_idx]
    destination_location = _place_to_location(selected)
    origin_location = pending.get("origin_location")
    transport = str(pending.get("transport") or "driving")
    query = str(pending.get("query") or selected.get("name") or "")
    remember_place(
        user_id,
        query,
        ResolvedPlace(
            name=str(selected.get("name") or ""),
            address=str(selected.get("address") or ""),
            lat=float(selected.get("lat") or 0.0),
            lon=float(selected.get("lon") or 0.0),
            category=str(selected.get("category") or ""),
        ),
    )
    _pending_place_resolution.pop(session_key, None)
    action = _make_route_client_action(origin_location, destination_location, transport)
    return f"{destination_location.address}로 확정해서 길찾기를 화면에 열어둘게요.", False, action


def _handle_pending_schedule_decision(text: str, user_id: str, session_id: str | None) -> tuple[str, bool] | None:
    session_key = session_id or user_id
    pending = _pending_schedule_decision.get(session_key)
    if not pending:
        return None

    if is_schedule_negative(text):
        _pending_schedule_decision.pop(session_key, None)
        return "좋아요. 그 일정은 저장하지 않을게요.", True

    compact = re.sub(r"\s+", "", text or "")
    if "다른" in compact and any(token in compact for token in ("시간", "때", "슬롯")):
        _pending_schedule_decision.pop(session_key, None)
        return "좋아요. 그럼 원하는 시간대를 다시 말해 주세요. 그 시간 기준으로 다시 확인해볼게요.", False

    if not is_schedule_affirmative(text):
        return None

    draft = pending.get("draft")
    if not isinstance(draft, dict):
        _pending_schedule_decision.pop(session_key, None)
        return "저장하려던 일정 정보를 다시 찾지 못했어요. 한 번만 다시 말해 주세요.", False

    slot = pending.get("recommended_slot")
    if not isinstance(slot, dict):
        slot = None

    saved = save_event_draft(user_id, draft, slot=slot)
    _pending_schedule_decision.pop(session_key, None)
    return str(saved.get("message") or "일정을 저장했어요."), True


def _handle_route_time_query(text: str, user_id: str, session_id: str | None = None) -> tuple[str, bool, dict[str, Any] | None]:
    destination = _extract_route_destination(text)
    if not destination:
        return "목적지를 잘 못 알아들었어요. '우리 집에서 강남역까지 몇 분 걸려?'처럼 말해 주세요.", False, None

    origin_location = _resolve_route_origin_location(text)
    origin_text = _extract_route_origin(text)
    origin = str(getattr(origin_location, "address", "") or get_current_home_address())
    if not origin_location or not origin_location.lat or not origin_location.lon:
        if not origin_text or re.search(r"^(우리\s*집|집|현재\s*위치|여기)$", origin_text):
            return "집 주소가 아직 없어요. 먼저 '우리 집은 부천시 상동이야'처럼 한 번만 알려 주세요.", False, None
        return f"'{origin_text}' 출발지를 지도에서 못 찾았어요. 역 이름이나 정확한 장소명으로 다시 말해 주세요.", False, None

    place_result = resolve_place(destination, user_id=user_id, origin=origin_location)
    if place_result.get("status") == "not_found":
        return f"'{destination}' 위치를 지도에서 못 찾았어요. 상호명이나 지역명을 조금 더 붙여서 다시 말해 주세요.", False, None
    if place_result.get("status") == "needs_confirmation":
        candidates = place_result.get("candidates") or []
        session_key = session_id or user_id
        _pending_place_resolution[session_key] = {
            "query": destination,
            "origin_location": origin_location,
            "transport": parse_transport_hint(text) or "driving",
            "candidates": candidates,
        }
        return f"목적지가 조금 애매해요. {_format_place_candidates(candidates)} 중 어디예요?", False, None

    destination_location = _place_to_location(place_result["selected"])

    route_times = get_route_times(origin=origin, destination=destination, user_text=text)
    selected = route_times.get("selected") or parse_transport_hint(text) or "driving"
    transport_name = {"walking": "도보", "driving": "차", "transit": "대중교통"}.get(str(selected), "차")
    minutes = int(route_times.get(str(selected)) or route_times.get("driving") or 30)
    origin_label = str(getattr(origin_location, "address", "") or origin or "출발지")
    action = _make_route_client_action(origin_location, destination_location, str(selected))
    return f"{origin_label}에서 {destination_location.address}까지 {transport_name} 길찾기를 화면에 열어둘게요. 시간은 네이버 지도 화면에서 바로 확인하면 돼요.", False, action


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
    meta = _alarm_metadata(text, default_title=f"{_format_relative_alarm_label(amount, unit)} 뒤 알림")
    create_or_update_alarm(
        user_id=user_id,
        trigger_at=trigger_dt.isoformat(timespec="seconds"),
        title=meta["title"],
        alarm_type="relative",
        delivery_mode=meta["delivery_mode"],
        priority=meta["priority"],
        reason=meta["reason"],
        source_text=meta["source_text"],
        dedupe_key=f"relative:{user_id}:{trigger_dt.isoformat(timespec='minutes')}:{meta['title']}",
        payload={"route": "today", "kind": "relative"},
    )
    mode_label = "소리 알람" if meta["delivery_mode"] == "alarm" else "알림"
    return f"{_format_relative_alarm_label(amount, unit)} 뒤인 {_format_alarm_datetime(trigger_dt, base=now)}에 '{meta['title']}' {mode_label}으로 알려드릴게요.", True


def _handle_explicit_alarm_or_reminder(text: str, user_id: str) -> tuple[str, bool]:
    base = now_local()
    if "모레" in text:
        base = base + timedelta(days=2)
    elif "내일" in text:
        base = base + timedelta(days=1)

    hour, minute, is_pm = _parse_explicit_time(text)
    if hour is None:
        return "몇 시에 맞출지 말해 주세요. 예를 들면 내일 오전 7시에 알람 맞춰줘처럼요.", False

    if is_pm and 1 <= hour <= 11:
        hour += 12
    elif not is_pm and hour == 12:
        hour = 0

    trigger_dt = base.replace(hour=hour % 24, minute=minute, second=0, microsecond=0)
    now = now_local()
    if not is_pm and 1 <= hour <= 11 and trigger_dt <= now and base.date() == now.date():
        trigger_dt = base.replace(hour=hour + 12, minute=minute, second=0, microsecond=0)
    if trigger_dt <= now:
        trigger_dt = trigger_dt + timedelta(days=1)

    wake = _is_wake_alarm_text(text)
    meta = _alarm_metadata(text, wake=wake, default_title="알림")
    create_or_update_alarm(
        user_id=user_id,
        trigger_at=trigger_dt.isoformat(timespec="seconds"),
        title=meta["title"],
        alarm_type="wake_up" if wake else "reminder",
        delivery_mode=meta["delivery_mode"],
        priority=meta["priority"],
        reason=meta["reason"],
        source_text=meta["source_text"],
        dedupe_key=f"{'wake_up' if wake else 'reminder'}:{user_id}:{trigger_dt.isoformat(timespec='minutes')}:{meta['title']}",
        payload={"route": "aria" if wake else "today", "kind": "explicit_alarm"},
    )
    mode_label = "깨우는 알람" if wake else ("소리 알람" if meta["delivery_mode"] == "alarm" else "알림")
    reply = f"{_format_alarm_datetime(trigger_dt)}에 '{meta['title']}' {mode_label}으로 맞췄어."

    if wake:
        try:
            sleep_hours = 7.5
            bedtime_dt = trigger_dt - timedelta(hours=sleep_hours)
            if bedtime_dt > now_local():
                bedtime_label = _format_korean_time(bedtime_dt)
                reply += f" {int(sleep_hours)}시간 반 자려면 오늘 {bedtime_label}쯤 자는 게 좋아."
        except Exception:
            pass

    return reply, True


def _handle_wake_recommend(text: str, user_id: str) -> tuple[str, bool]:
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

    event_title = str(first_event.get("title") or "").strip()
    meta = _alarm_metadata(
        text,
        wake=True,
        default_title=f"{event_title} 준비" if event_title else "기상",
    )
    create_or_update_alarm(
        user_id=user_id,
        trigger_at=wake_time.isoformat(timespec="seconds"),
        title=meta["title"],
        alarm_type="wake_up",
        delivery_mode="alarm",
        priority=meta["priority"],
        reason=meta["reason"] or (f"{event_title} 일정에 맞춘 기상 알람" if event_title else None),
        source_text=meta["source_text"],
        dedupe_key=f"wake_recommend:{user_id}:{wake_time.isoformat(timespec='minutes')}",
        payload={"route": "aria", "kind": "wake_recommend"},
    )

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

    meta = _alarm_metadata(text, wake=True, default_title="기상")
    create_or_update_alarm(
        user_id=user_id,
        trigger_at=wake_dt.isoformat(timespec="seconds"),
        title=meta["title"],
        alarm_type="wake_up",
        delivery_mode="alarm",
        priority=meta["priority"],
        reason=meta["reason"],
        source_text=meta["source_text"],
        dedupe_key=f"wake_up:{user_id}:{wake_dt.isoformat(timespec='minutes')}:{meta['title']}",
        payload={"route": "aria", "kind": "wake_up_at_time"},
    )

    wake_label = _format_alarm_datetime(wake_dt)
    reply = f"{wake_label}에 '{meta['title']}' 알람 맞췄어."

    # 취침 권장 시간 추가 (7.5시간 기준)
    try:
        sleep_hours = 7.5
        bedtime_dt = wake_dt - timedelta(hours=sleep_hours)
        if bedtime_dt > now_local():
            bedtime_label = _format_korean_time(bedtime_dt)
            reply += f" {int(sleep_hours)}시간 반 자려면 오늘 {bedtime_label}쯤 자는 게 좋아."
    except Exception:
        pass

    return reply, True


def _handle_day_plan(text: str, user_id: str) -> tuple[str, bool]:
    client, model, _is_local = _chat_backend()
    if client is None:
        return (
            "자동 하루 계획은 AI 모델이 필요해요. 로컬 Ollama를 연결하거나 "
            "'온라인 AI로 답해줘: ...'처럼 명시적으로 요청해 주세요.",
            False,
        )
    base_date = now_local()
    if "모레" in text:
        base_date = base_date + timedelta(days=2)
    elif "내일" in text:
        base_date = base_date + timedelta(days=1)
    return plan_from_text(client, text, base_date=base_date, model=model), True


def _gpt_action_reply(
    original_text: str,
    action_done: str,
    user_id: str,
    history: list[dict[str, Any]] | None = None,
    session_id: str | None = None,
) -> str | None:
    """DB 저장 완료 후 GPT에게 자연스러운 응답 생성 위임."""
    client, model, _is_local = _chat_backend()
    if client is None:
        return None
    try:
        system_prompt = (
            _build_server_general_prompt(user_id)
            + f"\n\n[방금 완료된 작업]\n{action_done}\n"
            "위 작업은 이미 저장 완료됐어. "
            "사용자가 한 말에 자연스럽게 반응하면서 저장된 내용을 간단히 확인해줘. "
            "1-2문장, 딱딱한 확인 문장은 피하고 대화하듯 말해."
        )
        messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
        messages.extend(_trim_history_for_chat(history))
        messages.append({"role": "user", "content": original_text})
        resp = client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=0.9,
            max_tokens=120,
        )
        return (resp.choices[0].message.content or "").strip() or None
    except Exception:
        return None


def _handle_nlp_event_add(result: ParseResult, user_id: str, raw_text: str = "", history: list[dict[str, Any]] | None = None, session_id: str | None = None) -> tuple[str, bool]:
    title = _clean_schedule_title(result.title or "새 일정")
    if not result.datetime_:
        _ctx_set(_session_pending, session_id or user_id, user_id, {
            "kind": "event_add",
            "title": title,
            "duration": result.duration_minutes or 60,
            "location": result.location,
        })
        return f"'{title}' 일정을 언제로 넣을까요? 날짜나 시간을 말씀해 주시면 바로 확인해볼게요.", False

    start_dt = result.datetime_
    duration = result.duration_minutes or 60
    decision = evaluate_event_request(
        user_id=user_id,
        title=title,
        start_dt=start_dt,
        duration_minutes=duration,
        location=result.location,
        raw_text=raw_text or result.raw_text,
    )

    action = str(decision.get("action") or "")
    if action == "create":
        saved = save_event_draft(user_id, decision.get("draft") or {})
        fallback = str(saved.get("message") or decision.get("message") or "일정을 추가했어요.")
    else:
        session_key = session_id or user_id
        _pending_schedule_decision[session_key] = decision
        return str(decision.get("message") or "이 시간에 이미 일정이 있어요. 어떻게 할까요?"), False

    if raw_text:
        gpt = _gpt_action_reply(raw_text, f"일정 저장: '{title}' → {fallback}", user_id, history, session_id)
        if gpt:
            return gpt, True
    return fallback, True


def _handle_nlp_task_add(result: ParseResult, user_id: str, raw_text: str = "", history: list[dict[str, Any]] | None = None, session_id: str | None = None) -> tuple[str, bool]:
    title = result.title or "새 할일"
    due_at = result.datetime_.isoformat(timespec="seconds") if result.datetime_ else None
    add_task(user_id=user_id, title=title, due_at=due_at)

    due_str = _format_alarm_datetime(result.datetime_) if result.datetime_ else None
    fallback = f"'{title}' 할일을 추가했어요." + (f" 기한: {due_str}" if due_str else "")
    if raw_text:
        action = f"할일 저장: '{title}'" + (f" → 기한 {due_str}" if due_str else "")
        gpt = _gpt_action_reply(raw_text, action, user_id, history, session_id)
        if gpt:
            return gpt, True
    return fallback, True


def _handle_nlp_reminder_set(result: ParseResult, user_id: str) -> tuple[str, bool]:
    if not result.datetime_:
        _ctx_set(_session_pending, user_id, user_id, {
            "kind": "reminder_set",
            "title": result.title or "알림",
        })
        return "언제 알려드릴까요? 시간만 말씀하시면 돼요.", False
    wake = _is_wake_alarm_text(result.raw_text)
    meta = _alarm_metadata(
        result.raw_text,
        wake=wake,
        default_title=result.title or "알림",
    )
    create_or_update_alarm(
        user_id=user_id,
        trigger_at=result.datetime_.isoformat(timespec="seconds"),
        title=meta["title"],
        alarm_type="wake_up" if wake else "reminder",
        delivery_mode=meta["delivery_mode"],
        priority=meta["priority"],
        reason=meta["reason"],
        source_text=meta["source_text"],
        dedupe_key=f"{'wake_up' if wake else 'reminder'}:{user_id}:{result.datetime_.isoformat(timespec='minutes')}:{meta['title']}",
        payload={"route": "aria" if wake else "today", "kind": "nlp_reminder"},
    )
    time_str = _format_alarm_datetime(result.datetime_)
    mode_label = "깨우는 알람" if wake else ("소리 알람" if meta["delivery_mode"] == "alarm" else "알림")
    return f"{time_str}에 '{meta['title']}' {mode_label}으로 저장했어요.", True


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

    if result.datetime_ and re.search(r"\d{1,2}\s*시|오전|오후|아침|저녁|밤|새벽|점심", result.raw_text):
        target_dt = result.datetime_
        overlapping = []
        for ev in events:
            start_dt = _safe_parse_iso(ev.get("start_at"))
            end_dt = _safe_parse_iso(ev.get("end_at"))
            if start_dt and end_dt and start_dt <= target_dt < end_dt:
                overlapping.append(ev)
        target_label = f"{date_label} {_format_korean_time(target_dt)}"
        if not overlapping:
            return f"{target_label}에는 잡힌 일정이 없어요.", False
        lines = [f"• {_format_event_choice(ev)}" for ev in overlapping[:5]]
        return f"{target_label}에는 일정 {len(overlapping)}개가 있어요:\n" + "\n".join(lines), False

    lines = []
    for ev in events[:5]:
        t = _safe_parse_iso(ev.get("start_at"))
        time_str = _format_korean_time(t) + " " if t and not ev.get("is_all_day") else ""
        lines.append(f"• {time_str}{ev.get('title', '')}")
    return f"{date_label} 일정:\n" + "\n".join(lines), False


def _routine_done_message(done: dict[str, Any]) -> str:
    streak = int(done.get("streak") or 0)
    msg = f"'{done['title']}' 루틴 완료! ✅"
    if streak >= 2:
        msg += f" {streak}일 연속이에요. 이 흐름 지켜봐요!"
    return msg


def _handle_nlp_task_done(result: ParseResult, user_id: str) -> tuple[str, bool]:
    title_hint = result.title

    # "운동 했어"가 등록된 루틴이면 할일보다 루틴 완료를 우선 처리
    if title_hint:
        try:
            from aria_core.db.routines import mark_done_by_title
            done = mark_done_by_title(user_id, title_hint)
            if done:
                return _routine_done_message(done), True
        except Exception:
            pass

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
    return f"'{matched.get('title', '할일')}'을 완료 처리했어요.", True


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


def _handle_memory_query(_: str, user_id: str) -> tuple[str, bool]:
    try:
        from aria_core.db.user_memory import fetch_memories, format_for_user
        memories = fetch_memories(user_id, limit=30)
        return format_for_user(memories), False
    except Exception:
        return "기억 정보를 불러오지 못했어요.", False


def _handle_memory_forget(text: str, user_id: str) -> tuple[str, bool]:
    try:
        from aria_core.db.user_memory import forget_all, fetch_memories
        count = forget_all(user_id)
        if count:
            return f"기억하고 있던 것들 {count}개를 모두 지웠어요.", True
        return "지울 기억이 없어요.", False
    except Exception:
        return "기억 삭제 중 오류가 생겼어요.", False


def _handle_nlp_memo_save(result: ParseResult, user_id: str) -> tuple[str, bool]:
    title = result.title or result.raw_text
    add_task(user_id=user_id, title=f"[메모] {title}")
    return f"'{title}' 메모를 저장했어요.", True


def _handle_nlp_context_save(
    result: ParseResult,
    user_id: str,
    session_id: str | None,
    history: list[dict[str, Any]] | None,
) -> tuple[str, bool]:
    """
    "그거 메모해줘" — 직전 GPT 답변의 저장 가능 항목을 DB에 저장한다.
    세션 saveable이 있으면 그걸 쓰고, 없으면 history 마지막 assistant 메시지에서 추출.
    """
    session_key = session_id or user_id
    saveable = _ctx_get(_session_saveable, session_key, user_id)

    if not saveable and history:
        for msg in reversed(history):
            if msg.get("role") == "assistant":
                content = str(msg.get("content") or "")
                # 줄 단위로 분리해서 목록처럼 보이는 부분 추출
                lines = [
                    ln.strip().lstrip("•-·・1234567890.） ) ").strip()
                    for ln in content.splitlines()
                    if ln.strip() and len(ln.strip()) >= 2
                ]
                meaningful = [ln for ln in lines if not ln.startswith("_(") and len(ln) >= 2]
                if meaningful:
                    saveable = {"title": "메모", "items": meaningful[:10]}
                break

    if not saveable:
        return "저장할 내용을 찾지 못했어요. 뭘 저장할까요?", False

    title = saveable.get("title", "메모")
    items: list[str] = saveable.get("items", [])

    if len(items) == 1:
        add_task(user_id=user_id, title=f"[메모] {items[0]}")
        saved_desc = items[0]
    elif items:
        for item in items:
            add_task(user_id=user_id, title=f"[{title}] {item}")
        saved_desc = f"{title} {len(items)}개 항목"
    else:
        add_task(user_id=user_id, title=f"[메모] {title}")
        saved_desc = title

    # 세션 클리어
    _session_saveable.pop(session_key, None)
    return f"'{saved_desc}' 메모해뒀어요!", True


def _handle_speech_style_command(text: str, user_id: str) -> tuple[str, bool]:
    compact = re.sub(r"\s+", "", text)
    if re.search(r"(현재|지금|설정|말투).*(뭐|어떻게|알려|보여)|말투.*(상태|설정)", text):
        return profile_summary(), False
    if "반말" in compact:
        return update_preference("speech_style", "casual"), True
    if any(token in compact for token in ("존댓말", "존대", "높임말", "정중")):
        return update_preference("speech_style", "formal"), True
    return "말투는 반말이나 존댓말 중 하나로 정할 수 있어요.", False


def _dispatch_nlp_intent(
    result: ParseResult,
    user_id: str,
    session_id: str | None = None,
    history: list[dict[str, Any]] | None = None,
) -> tuple[str, bool]:
    intent = result.intent
    raw = result.raw_text or ""
    if intent == NlpIntent.EVENT_ADD:
        return _handle_nlp_event_add(result, user_id, raw_text=raw, history=history, session_id=session_id)
    if intent == NlpIntent.EVENT_DELETE:
        return _handle_nlp_event_delete(result, user_id)
    if intent == NlpIntent.EVENT_QUERY:
        return _handle_nlp_event_query(result, user_id)
    if intent == NlpIntent.EVENT_UPDATE:
        return _handle_nlp_event_update(result, user_id)
    if intent == NlpIntent.TASK_ADD:
        return _handle_nlp_task_add(result, user_id, raw_text=raw, history=history, session_id=session_id)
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
    if intent == NlpIntent.CONTEXT_SAVE:
        return _handle_nlp_context_save(result, user_id, session_id, history)
    return "", False


def _handle_music_play(text: str, user_id: str) -> tuple[str, bool]:
    query = re.sub(
        r"(틀어줘|틀어|재생해줘|재생해|켜줘|켜|플레이해줘|노래\s*틀어|음악\s*틀어)",
        "", text,
    ).strip(" ,.?")
    query = re.sub(r"\s+", " ", query).strip()
    if not query:
        return "어떤 노래를 틀까요?", False
    try:
        from aria_core.integrations.music import play
        ok, msg = play(query)
        return msg, ok
    except Exception as e:
        return f"음악 재생 중 오류가 생겼어요: {e}", False


def _handle_music_pause(_: str, user_id: str) -> tuple[str, bool]:
    try:
        from aria_core.integrations.music import pause
        _, msg = pause()
        return msg, False
    except Exception:
        return "일시정지 중 오류가 생겼어요.", False


def _handle_music_resume(_: str, user_id: str) -> tuple[str, bool]:
    try:
        from aria_core.integrations.music import resume
        _, msg = resume()
        return msg, False
    except Exception:
        return "재생 재개 중 오류가 생겼어요.", False


def _handle_music_stop(_: str, user_id: str) -> tuple[str, bool]:
    try:
        from aria_core.integrations.music import stop
        _, msg = stop()
        return msg, False
    except Exception:
        return "음악 종료 중 오류가 생겼어요.", False


def _handle_volume(text: str, user_id: str) -> tuple[str, bool]:
    try:
        from aria_core.integrations.music import volume_up, volume_down, volume as set_volume
        if "올려" in text or "높여" in text or "크게" in text:
            m = re.search(r"(\d+)", text)
            step = int(m.group(1)) if m else 10
            _, msg = volume_up(step)
        elif "내려" in text or "낮춰" in text or "작게" in text:
            m = re.search(r"(\d+)", text)
            step = int(m.group(1)) if m else 10
            _, msg = volume_down(step)
        else:
            m = re.search(r"(\d+)", text)
            level = int(m.group(1)) if m else 50
            _, msg = set_volume(level)
        return msg, False
    except Exception:
        return "볼륨 조절 중 오류가 생겼어요.", False


def _extract_routine_time(text: str) -> str | None:
    """루틴 명령에서 'HH:MM' 형식 시간 추출."""
    from .nlp.date_parser import parse_datetime
    dt = parse_datetime(text, now=now_local())
    if dt:
        return dt.strftime("%H:%M")
    return None


def _extract_routine_title(text: str) -> str:
    """루틴 명령에서 활동 제목 추출."""
    result = text
    for pattern in [
        r"\d{1,2}\s*시\s*(\d{1,2}\s*분)?",
        r"오전|오후|아침|저녁|점심|새벽|밤",
        r"매일|평일|주말|루틴|일정",
        r"추가해줘|넣어줘|등록해줘|기억해줘|저장해줘|설정해줘|알려줘|보여줘|보여|알려|확인|지워줘|삭제해줘",
        r"에\s*$|을\s*$|를\s*$",
    ]:
        result = re.sub(pattern, " ", result)
    result = re.sub(r"\s+", " ", result).strip(" ,.?")
    return result or "루틴"


def _handle_routine_add(text: str, user_id: str) -> tuple[str, bool]:
    time_str = _extract_routine_time(text)

    days = "all"
    if "평일" in text:
        days = "0,1,2,3,4"
    elif "주말" in text:
        days = "5,6"

    if not time_str:
        _ctx_set(_session_pending, user_id, user_id, {
            "kind": "routine_add", "title": _extract_routine_title(text), "days": days,
        })
        return "몇 시 루틴으로 넣을까요? 시간만 말씀하시면 바로 등록할게요.", False

    title = _extract_routine_title(text)

    try:
        from aria_core.db.routines import add_routine
        add_routine(user_id=user_id, title=title, scheduled_time=time_str, days_of_week=days)
    except Exception as e:
        return f"루틴 저장 중 오류가 생겼어요: {e}", False

    days_label = {"all": "매일", "0,1,2,3,4": "평일마다", "5,6": "주말마다"}.get(days, "매일")
    return f"'{title}' 루틴을 {days_label} {time_str}에 추가했어요. 그 시간이 되면 제가 먼저 알려드릴게요! 💪", True


def _handle_routine_query(text: str, user_id: str) -> tuple[str, bool]:
    try:
        from aria_core.db.routines import get_status, list_routines
        routines = list_routines(user_id)
    except Exception:
        return "루틴 목록을 불러오지 못했어요.", False

    if not routines:
        return "아직 등록된 루틴이 없어요. '매일 9시에 운동 루틴 넣어줘'처럼 말하면 추가할게요.", False

    # 오늘 완료 현황 + 스트릭 포함
    try:
        status = {s["id"]: s for s in get_status(user_id)}
    except Exception:
        status = {}

    days_label = {"all": "매일", "0,1,2,3,4": "평일", "5,6": "주말"}
    lines = []
    done_count = 0
    for r in routines:
        d = days_label.get(r.get("days_of_week", "all"), "매일")
        s = status.get(r["id"])
        if s:
            mark = "✅" if s["done"] else "⬜"
            if s["done"]:
                done_count += 1
            streak = f" · {s['streak']}일 연속" if s["streak"] >= 2 else ""
            lines.append(f"{mark} {r['scheduled_time']} {r['title']} ({d}){streak}")
        else:
            lines.append(f"— {r['scheduled_time']} {r['title']} ({d}, 오늘은 쉬는 날)")
    header = f"등록된 루틴 {len(routines)}개"
    if status:
        header += f", 오늘 {done_count}/{len(status)} 완료"
    return header + ":\n" + "\n".join(lines), False


def _handle_routine_done(text: str, user_id: str) -> tuple[str, bool]:
    """'운동 루틴 했어' — 명시적으로 루틴 완료 처리."""
    title = _extract_routine_title(re.sub(r"했어(요)?|완료(했어)?|끝냈어|성공", " ", text))
    try:
        from aria_core.db.routines import mark_done_by_title
        done = mark_done_by_title(user_id, title)
    except Exception:
        return "루틴 완료 처리 중 오류가 생겼어요.", False
    if not done:
        return f"'{title}'와 맞는 루틴을 못 찾았어요. '루틴 보여줘'로 확인해봐요.", False
    return _routine_done_message(done), True


def _handle_routine_delete(text: str, user_id: str) -> tuple[str, bool]:
    title = _extract_routine_title(text)
    try:
        from aria_core.db.routines import delete_routine_by_title
        count = delete_routine_by_title(user_id=user_id, title_hint=title)
    except Exception:
        return "루틴 삭제 중 오류가 생겼어요.", False

    if count == 0:
        return f"'{title}'와 맞는 루틴을 찾지 못했어요. '루틴 보여줘'로 목록 확인해봐요.", False
    return f"'{title}' 루틴을 삭제했어요.", True


_SHOPPING_WORD_RE = re.compile(r"장바구니|장보기\s*목록|쇼핑\s*목록|장볼\s*거|장볼거")


def _extract_shopping_items(text: str) -> list[str]:
    """장바구니 명령에서 품목 추출. '우유랑 계란, 두부' → ['우유','계란','두부']"""
    result = _SHOPPING_WORD_RE.sub(" ", text)
    result = re.sub(r"추가해줘|추가해|넣어줘|넣어|담아줘|담아|올려줘|사야\s*해|사야\s*됨|에다가|에다|에도|에는|에", " ", result)
    result = re.sub(r"\s+", " ", result).strip(" ,.?!")
    if not result:
        return []
    parts = re.split(r",|랑\s|이랑\s|와\s|과\s|하고\s|그리고\s", result + " ")
    return [p.strip(" ,랑이") for p in parts if p.strip(" ,")]


def _handle_shopping_add(text: str, user_id: str) -> tuple[str, bool]:
    items = _extract_shopping_items(text)
    if not items:
        return "장바구니에 뭘 넣을까요?", False
    try:
        from aria_core.db.shopping import add_items
        added = add_items(user_id, items)
    except Exception as e:
        return f"장바구니 저장 중 오류: {e}", False
    if added == 0:
        return "이미 장바구니에 다 있는 항목이에요.", False
    return f"장바구니에 {', '.join(items)} 넣어뒀어요. 🛒", True


def _handle_shopping_query(text: str, user_id: str) -> tuple[str, bool]:
    try:
        from aria_core.db.shopping import list_items
        items = list_items(user_id)
    except Exception:
        return "장바구니를 불러오지 못했어요.", False
    if not items:
        return "장바구니가 비어 있어요. '장바구니에 우유 넣어줘'처럼 말하면 담아둘게요.", False
    names = ", ".join(str(i["item"]) for i in items)
    return f"장바구니에 {len(items)}개 있어요: {names}", False


def _handle_shopping_remove(text: str, user_id: str) -> tuple[str, bool]:
    # "장바구니에서 우유 빼줘" / "우유 샀어"
    hint_text = _SHOPPING_WORD_RE.sub(" ", text)
    hint_text = re.sub(r"에서|빼줘|빼|삭제해줘|삭제|지워줘|지워|샀어|샀음|샀어요|구매했어|처리해줘", " ", hint_text)
    hint = re.sub(r"\s+", " ", hint_text).strip(" ,.?!")
    if not hint:
        return "장바구니에서 뭘 뺄까요?", False
    try:
        from aria_core.db.shopping import remove_item
        count = remove_item(user_id, hint)
    except Exception:
        return "장바구니 수정 중 오류가 생겼어요.", False
    if count == 0:
        return f"'{hint}'가 장바구니에 없어요.", False
    return f"'{hint}' 뺐어요. 잘 샀네요! ✅", True


def _handle_shopping_clear(text: str, user_id: str) -> tuple[str, bool]:
    try:
        from aria_core.db.shopping import clear_items
        count = clear_items(user_id)
    except Exception:
        return "장바구니 비우기 중 오류가 생겼어요.", False
    if count == 0:
        return "장바구니가 이미 비어 있어요.", False
    return f"장바구니 {count}개 항목을 비웠어요.", True


_PRICE_KEY_MISSING_MSG = (
    "가격 조회를 하려면 네이버 쇼핑 API 키가 필요해요. "
    "developers.naver.com에서 무료 발급 후 .env에 NAVER_CLIENT_ID/SECRET을 넣어주세요."
)


def _handle_price_check(text: str, user_id: str) -> tuple[str, bool]:
    query = re.sub(
        r"(의|이|가|는|은)?\s*(최저가|가격|얼마)(야|예요|임|지|인지|인가요|인데)?\s*"
        r"(알려줘|알려주세요|확인해줘|찾아줘|검색해줘|해줘|봐줘|좀)?\s*[?.!]*\s*$",
        "", text,
    ).strip()
    query = re.sub(r"^(그럼|근데|혹시|아|어)\s+", "", query).strip(" ,")
    if not query:
        return "어떤 상품 가격을 알아볼까요?", False
    from aria_core.integrations.price import get_lowest_price, is_configured
    if not is_configured():
        return _PRICE_KEY_MISSING_MSG, False
    result = get_lowest_price(query)
    if not result:
        return f"'{query}' 검색 결과를 찾지 못했어요.", False
    return (
        f"'{query}' 최저가는 {result['price']:,}원이에요 "
        f"({result['mall']} · {result['title'][:30]}).",
        False,
    )


def _handle_shopping_price(text: str, user_id: str) -> tuple[str, bool]:
    """장바구니 전체 항목 최저가 합산."""
    try:
        from aria_core.db.shopping import list_items
        items = list_items(user_id)
    except Exception:
        return "장바구니를 불러오지 못했어요.", False
    if not items:
        return "장바구니가 비어 있어요.", False
    from aria_core.integrations.price import get_lowest_price, is_configured
    if not is_configured():
        return _PRICE_KEY_MISSING_MSG, False
    lines: list[str] = []
    total = 0
    for it in items[:8]:
        r = get_lowest_price(str(it["item"]))
        if r:
            lines.append(f"• {it['item']}: {r['price']:,}원 ({r['mall']})")
            total += r["price"]
        else:
            lines.append(f"• {it['item']}: 검색 결과 없음")
    return f"장바구니 최저가 기준 약 {total:,}원이에요:\n" + "\n".join(lines), False


def _handle_tapo_on(text: str, user_id: str) -> tuple[str, bool]:
    try:
        from aria_core.integrations.tapo import get_controller
        ctrl = get_controller()
        if not ctrl.is_available:
            return "Tapo 설정이 없어요. .env에 TAPO_EMAIL, TAPO_PASSWORD, TAPO_DEVICE_IP_기기명을 추가해주세요.", False
        device_names = [d.name for d in ctrl._devices]
        matched = next((n for n in device_names if n in text), None)
        if matched:
            ok = ctrl.toggle(matched, on=True)
            return (f"{matched} 켰어요! 💡", True) if ok else (f"{matched} 제어에 실패했어요.", False)
        ctrl.home_mode()
        names = ", ".join(device_names) if device_names else "기기"
        return f"{names} 켰어요! 💡", True
    except Exception as e:
        return f"스마트 플러그 제어 중 오류: {e}", False


def _handle_tapo_off(text: str, user_id: str) -> tuple[str, bool]:
    try:
        from aria_core.integrations.tapo import get_controller
        ctrl = get_controller()
        if not ctrl.is_available:
            return "Tapo 설정이 없어요. .env에 TAPO_EMAIL, TAPO_PASSWORD, TAPO_DEVICE_IP_기기명을 추가해주세요.", False
        device_names = [d.name for d in ctrl._devices]
        matched = next((n for n in device_names if n in text), None)
        if matched:
            ok = ctrl.toggle(matched, on=False)
            return (f"{matched} 껐어요.", True) if ok else (f"{matched} 제어에 실패했어요.", False)
        ctrl.away_mode()
        names = ", ".join(device_names) if device_names else "기기"
        return f"{names} 껐어요.", True
    except Exception as e:
        return f"스마트 플러그 제어 중 오류: {e}", False


def _handle_tapo_status(text: str, user_id: str) -> tuple[str, bool]:
    try:
        from aria_core.integrations.tapo import get_controller
        ctrl = get_controller()
        if not ctrl.is_available:
            return "Tapo 설정이 없어요. .env에 TAPO_EMAIL, TAPO_PASSWORD, TAPO_DEVICE_IP_기기명을 추가해주세요.", False
        statuses = ctrl.get_status()
        if not statuses:
            return "등록된 기기가 없어요. .env에 TAPO_DEVICE_IP_기기명을 추가해주세요.", False
        lines = []
        for s in statuses:
            state = "켜짐 💡" if s.get("on") else "꺼짐"
            err = s.get("error")
            lines.append(f"• {s['name']}: {state}" + (f" (오류: {err})" if err else ""))
        return "스마트 플러그 상태:\n" + "\n".join(lines), False
    except Exception as e:
        return f"상태 조회 중 오류: {e}", False


def _handle_greeting(text: str, user_id: str) -> tuple[str, bool]:
    now = now_local()
    if 5 <= now.hour < 12:
        answer = "좋은 아침이에요. 오늘도 천천히 시작해 봐요."
    elif 12 <= now.hour < 18:
        answer = "좋은 오후예요. 지금 필요한 것부터 같이 챙겨봐요."
    else:
        answer = "안녕하세요. 오늘 있었던 일이나 챙길 일을 편하게 말해 주세요."

    today = now.strftime("%Y-%m-%d")
    remaining = list_events(
        user_id=user_id,
        start_date=now.isoformat(timespec="seconds"),
        end_date=f"{today}T23:59:59",
    )
    if remaining:
        answer += f" 오늘 남은 일정은 {len(remaining)}개예요."
    return answer, False


def _handle_thanks(text: str, user_id: str) -> tuple[str, bool]:
    return "별말씀을요. 또 필요한 게 있으면 편하게 말해 주세요.", False


def _handle_bye(text: str, user_id: str) -> tuple[str, bool]:
    if 22 <= now_local().hour or now_local().hour < 5:
        return "푹 쉬어요. 다음에 이어서 도와드릴게요.", False
    return "좋아요. 필요할 때 다시 불러 주세요.", False


def _handle_stressed(text: str, user_id: str) -> tuple[str, bool]:
    return "많이 지쳤나 봐요. 지금 가장 급한 것 하나만 남기고 잠깐 쉬어도 괜찮아요.", False


def _handle_happy(text: str, user_id: str) -> tuple[str, bool]:
    return "잘됐네요. 좋은 일은 충분히 기뻐해도 돼요.", False


def _handle_apologetic(text: str, user_id: str) -> tuple[str, bool]:
    return "괜찮아요. 지금부터 다시 정리하면 돼요.", False


def _handle_confused(text: str, user_id: str) -> tuple[str, bool]:
    return "한꺼번에 정리하려 하지 말고, 지금 해야 할 것부터 하나씩 말해 주세요.", False


def _handle_weight_record(text: str, user_id: str) -> tuple[str, bool]:
    weight: float | None = None
    for pattern in (
        r"몸무게\s*(\d+(?:\.\d+)?)\s*(?:키로|kg|킬로)?",
        r"(\d+(?:\.\d+)?)\s*(?:키로|kg|킬로)",
        r"(?:아침|저녁|낮)\s*(?:에)?\s*(\d+(?:\.\d+)?)\s*(?:키로|kg|킬로)?",
        r"오늘\s*(?:아침|저녁)?\s*(\d+(?:\.\d+)?)\s*(?:키로|kg|킬로)?",
    ):
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            weight = float(match.group(1))
            break
    if weight is None:
        return "몸무게를 잘 못 알아들었어요. '몸무게 70kg'처럼 말해 주세요.", False
    if not 20 <= weight <= 300:
        return "몸무게가 일반적인 기록 범위를 벗어났어요. 숫자를 다시 확인해 주세요.", False

    now = now_local()
    add_weight_log(
        user_id=user_id,
        weight_kg=weight,
        recorded_at=now.isoformat(timespec="seconds"),
    )
    return f"{_time_of_day_label(now)} 몸무게 {weight:g}kg로 기록했어요.", True


def _handle_weight_query(text: str, user_id: str) -> tuple[str, bool]:
    logs = get_today_weight_logs(user_id=user_id)
    if not logs:
        return "오늘은 아직 몸무게 기록이 없어요.", False
    parts: list[str] = []
    for row in reversed(logs):
        recorded_at = _safe_parse_iso(str(row.get("recorded_at") or ""))
        if recorded_at is None:
            continue
        parts.append(f"{_time_of_day_label(recorded_at)} {float(row['weight_kg']):g}kg")
    if not parts:
        return "오늘 몸무게 기록을 읽지 못했어요.", False
    return "오늘 기록은 " + ", ".join(parts) + "예요.", False


def _handle_water_record(text: str, user_id: str) -> tuple[str, bool]:
    add_water_log(user_id=user_id, recorded_at=now_local().isoformat(timespec="seconds"))
    count = get_today_water_count(user_id=user_id)
    return f"물 한 잔 기록했어요. 오늘 {count}잔째예요.", True


def _handle_water_query(text: str, user_id: str) -> tuple[str, bool]:
    count = get_today_water_count(user_id=user_id)
    if count == 0:
        return "오늘은 아직 물 기록이 없어요.", False
    return f"오늘 물 {count}잔 기록돼 있어요.", False


def _handle_condition_manual(text: str, user_id: str) -> tuple[str, bool]:
    match = re.search(r"(\d+)\s*점", text)
    if not match:
        return "컨디션을 1점부터 10점 사이로 말해 주세요.", False
    score = int(match.group(1))
    if not 1 <= score <= 10:
        return "컨디션은 1점부터 10점 사이로 기록할 수 있어요.", False

    mood = "happy" if score >= 8 else "neutral" if score >= 5 else "tired"
    add_journal(
        user_id=user_id,
        content=f"컨디션 {score}점 (수동 입력)",
        mood=mood,
        mood_score=score,
        tags="condition",
    )
    if score >= 8:
        answer = f"컨디션 {score}점으로 기록했어요. 오늘 상태가 좋네요."
    elif score >= 5:
        answer = f"컨디션 {score}점으로 기록했어요. 무리하지 말고 차근차근 해봐요."
    else:
        answer = f"컨디션 {score}점으로 기록했어요. 오늘은 중요한 것만 챙기고 쉬어요."
    return answer, True


def _handle_sleep_manual(text: str, user_id: str) -> tuple[str, bool]:
    is_sleep = re.search(r"(방금\s*잠들었|자러\s*갈|잘게요?|취침(?:했|할|기록)|지금\s*잔다)", text)
    is_wake = re.search(r"(방금\s*일어났|지금\s*일어났|기상했|잠\s*깼|깨어났)", text)

    if is_sleep:
        if get_open_session(user_id=user_id):
            return "이미 취침 기록이 진행 중이에요. 일어나면 기상했다고 말해 주세요.", False
        start_sleep(user_id=user_id, sleep_at=now_local().isoformat(timespec="seconds"), note="수동 기록")
        return "취침 기록을 시작했어요. 푹 쉬어요.", True
    if is_wake:
        session = get_open_session(user_id=user_id)
        if not session:
            return "진행 중인 수면 기록이 없어요. 다음에는 잘 때 먼저 말해 주세요.", False
        minutes = end_sleep(session["id"], wake_at=now_local().isoformat(timespec="seconds"))
        if minutes is None:
            return "기상 시각은 기록했지만 수면 시간을 계산하지 못했어요.", True
        hours, remainder = divmod(minutes, 60)
        duration = f"{hours}시간 {remainder}분" if hours else f"{remainder}분"
        return f"기상 기록했어요. 이번 수면은 {duration}이에요.", True
    return "잠들 때나 일어났을 때 다시 말해 주세요.", False


_GOAL_REMINDER_RE = re.compile(r"(챙겨|상기|잊지\s*않|리마인드|알려줘)")


def _goal_interval_days(text: str) -> int:
    match = re.search(r"(\d+)\s*일\s*(?:마다|간격)", text)
    if match:
        return max(1, min(int(match.group(1)), 30))
    if re.search(r"(매일|매일마다|하루마다)", text):
        return 1
    if re.search(r"(매주|일주일마다|주마다)", text):
        return 7
    return 3


def _goal_preferred_time(text: str) -> str:
    match = re.search(r"(오전|오후|저녁|밤|아침)?\s*(\d{1,2})\s*시(?:\s*(\d{1,2})\s*분)?", text)
    if not match:
        return "19:00"
    label = match.group(1) or ""
    hour = int(match.group(2))
    minute = int(match.group(3) or 0)
    if label in {"오후", "저녁", "밤"} and 1 <= hour <= 11:
        hour += 12
    elif label in {"오전", "아침"} and hour == 12:
        hour = 0
    return f"{hour % 24:02d}:{min(minute, 59):02d}"


def _goal_target_at(text: str) -> str | None:
    if not re.search(r"(까지|기한|마감|목표일)", text):
        return None
    date_range = parse_date_range(text)
    if date_range:
        return f"{date_range[1].isoformat()}T23:59:59"
    try:
        from .nlp.date_parser import parse_date_only

        target = parse_date_only(text, now=now_local())
    except Exception:
        target = None
    return f"{target.isoformat()}T23:59:59" if target else None


def _clean_goal_title(text: str) -> str:
    cleaned = re.sub(r"^(내\s*)?(이번\s*주|다음\s*주|이번\s*달|다음\s*달)(에|는)?\s*", "", text.strip())
    cleaned = re.sub(r"(이번\s*주|다음\s*주|이번\s*달|다음\s*달|오늘|내일)\s*까지", " ", cleaned)
    cleaned = re.sub(r"\d+\s*일\s*(마다|간격)|매일(?:마다)?|매주|일주일마다", " ", cleaned)
    cleaned = re.sub(r"(?:오전|오후|저녁|밤|아침)?\s*\d{1,2}\s*시(?:\s*\d{1,2}\s*분)?(?:쯤|에)?", " ", cleaned)
    cleaned = re.sub(r"^(내\s*)?목표(?:는|가)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*(?:을|를|하는\s*걸|하는\s*것을)?\s*목표(?:로|에)?\s*.*$", "", cleaned)
    cleaned = re.sub(r"\s*목표\s*(완료|달성|끝냈|진행|상태|현황).*$", "", cleaned)
    cleaned = re.sub(r"\s*(챙겨줘|챙겨\s*줘|상기시켜줘|리마인드해줘|잊지\s*않게\s*해줘).*$", "", cleaned)
    cleaned = re.sub(r"\s*(등록|추가|저장|만들|세워)(해)?\s*줘.*$", "", cleaned)
    cleaned = re.sub(r"\s*(했어|완료했어|달성했어|끝냈어)\s*$", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.!?~'")
    cleaned = re.sub(r"(을|를|이|가|은|는|로)$", "", cleaned).strip()
    return cleaned


def _goal_candidates(user_id: str, *, include_completed: bool = False) -> list[dict[str, Any]]:
    goals = list_goals(user_id=user_id, status=None)
    if include_completed:
        return goals
    return [goal for goal in goals if goal.get("status") in {"active", "paused"}]


def _find_goal_for_text(text: str, user_id: str, *, include_completed: bool = False) -> tuple[dict[str, Any] | None, bool]:
    goals = _goal_candidates(user_id, include_completed=include_completed)
    direct = [goal for goal in goals if str(goal.get("title") or "") in text]
    if len(direct) == 1:
        return direct[0], False
    if len(direct) > 1:
        return None, True

    hint = _clean_goal_title(text)
    hinted = [
        goal for goal in goals
        if hint and (hint in str(goal.get("title") or "") or str(goal.get("title") or "") in hint)
    ]
    if len(hinted) == 1:
        return hinted[0], False
    if len(hinted) > 1:
        return None, True
    if len(goals) == 1:
        return goals[0], False
    return None, len(goals) > 1


def _goal_choice_message(user_id: str) -> str:
    goals = _goal_candidates(user_id)
    if not goals:
        return "진행 중인 목표가 없어요. 먼저 목표를 등록해 주세요."
    titles = ", ".join(f"'{goal.get('title', '목표')}'" for goal in goals[:5])
    return f"어떤 목표인지 이름을 같이 말해 주세요. 현재 목표는 {titles}예요."


def _handle_goal_add(text: str, user_id: str) -> tuple[str, bool]:
    title = _clean_goal_title(text)
    if not title or title in {"내", "이", "이거", "그거", "목표", "계획"}:
        goals = _goal_candidates(user_id)
        if len(goals) == 1 and _GOAL_REMINDER_RE.search(text):
            goal = goals[0]
            updated = update_goal(
                str(goal["id"]),
                user_id=user_id,
                status="active",
                reminder_enabled=True,
                reminder_interval_days=_goal_interval_days(text),
                preferred_time=_goal_preferred_time(text),
            )
            return f"'{(updated or goal).get('title', '목표')}' 목표를 챙겨드릴게요.", True
        return "어떤 목표를 챙길지 말해 주세요. 예: '이번 달에 책 한 권 읽기를 목표로 등록하고 챙겨줘'.", False

    reminder_enabled = bool(_GOAL_REMINDER_RE.search(text))
    interval = _goal_interval_days(text)
    preferred_time = _goal_preferred_time(text)
    goal_id = add_goal(
        user_id=user_id,
        title=title,
        source="conversation",
        target_at=_goal_target_at(text),
        reminder_enabled=reminder_enabled,
        reminder_interval_days=interval,
        preferred_time=preferred_time,
    )
    if reminder_enabled:
        time_label = preferred_time
        return f"'{title}' 목표를 등록했어요. {interval}일 간격으로 {time_label}쯤 가볍게 상기해 드릴게요.", True
    return f"'{title}' 목표를 등록했어요. 상기는 켜지 않았고, 원할 때 '이 목표 챙겨줘'라고 말하면 시작할게요.", True


def _handle_goal_query(text: str, user_id: str) -> tuple[str, bool]:
    goals = _goal_candidates(user_id)
    if not goals:
        return "현재 추적 중인 목표가 없어요.", False
    lines = []
    for goal in goals[:8]:
        status = "잠시 멈춤" if goal.get("status") == "paused" else f"{int(goal.get('progress_percent') or 0)}%"
        reminder = " · 상기 켜짐" if goal.get("reminder_enabled") else ""
        lines.append(f"• {goal.get('title', '목표')} — {status}{reminder}")
    return f"현재 목표 {len(goals)}개예요.\n" + "\n".join(lines), False


def _handle_goal_complete(text: str, user_id: str) -> tuple[str, bool]:
    goal, _ambiguous = _find_goal_for_text(text, user_id)
    if not goal:
        return _goal_choice_message(user_id), False
    updated = add_checkin(
        str(goal["id"]),
        user_id=user_id,
        note=text,
        progress_percent=100,
        event_type="completed",
    )
    return f"'{(updated or goal).get('title', '목표')}' 목표를 완료로 기록했어요. 더 이상 이 목표로 상기하지 않을게요.", True


def _handle_goal_checkin(text: str, user_id: str) -> tuple[str, bool]:
    goal, _ambiguous = _find_goal_for_text(text, user_id)
    if not goal:
        return _goal_choice_message(user_id), False
    percent_match = re.search(r"(\d{1,3})\s*%", text)
    progress = min(100, int(percent_match.group(1))) if percent_match else (50 if "절반" in text else None)
    updated = add_checkin(
        str(goal["id"]),
        user_id=user_id,
        note=text,
        progress_percent=progress,
    )
    if progress is not None:
        return f"'{goal.get('title', '목표')}' 진행률을 {progress}%로 기록했어요.", True
    return f"'{goal.get('title', '목표')}'의 진행 기록으로 남겼어요.", True


def _handle_goal_pause(text: str, user_id: str) -> tuple[str, bool]:
    goal, _ambiguous = _find_goal_for_text(text, user_id)
    if not goal:
        return _goal_choice_message(user_id), False
    paused_until = None
    days_match = re.search(r"(\d+)\s*일", text)
    if days_match:
        paused_until = (now_local() + timedelta(days=max(1, int(days_match.group(1))))).isoformat(timespec="seconds")
    elif "일주일" in text or "이번 주" in text:
        paused_until = (now_local() + timedelta(days=7)).isoformat(timespec="seconds")
    elif "오늘" in text:
        paused_until = (now_local() + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0).isoformat(timespec="seconds")
    updated = update_goal(str(goal["id"]), user_id=user_id, status="paused", paused_until=paused_until)
    suffix = " 정한 기간이 지나면 다시 이어갈게요." if paused_until else " 다시 챙겨 달라고 할 때까지 기다릴게요."
    return f"'{(updated or goal).get('title', '목표')}' 상기를 잠시 멈췄어요.{suffix}", True


def _handle_goal_resume(text: str, user_id: str) -> tuple[str, bool]:
    goal, _ambiguous = _find_goal_for_text(text, user_id)
    if not goal:
        return _goal_choice_message(user_id), False
    updated = update_goal(
        str(goal["id"]),
        user_id=user_id,
        status="active",
        reminder_enabled=True,
        reminder_interval_days=_goal_interval_days(text) if re.search(r"(마다|매일|매주|간격)", text) else int(goal.get("reminder_interval_days") or 3),
        preferred_time=_goal_preferred_time(text) if re.search(r"\d{1,2}\s*시", text) else str(goal.get("preferred_time") or "19:00"),
    )
    return f"'{(updated or goal).get('title', '목표')}'를 다시 챙겨드릴게요.", True


def _handle_goal_reminder_off(text: str, user_id: str) -> tuple[str, bool]:
    goal, _ambiguous = _find_goal_for_text(text, user_id)
    if not goal:
        return _goal_choice_message(user_id), False
    updated = update_goal(str(goal["id"]), user_id=user_id, reminder_enabled=False)
    return f"'{(updated or goal).get('title', '목표')}'는 기록만 유지하고 상기는 끄겠습니다.", True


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
        # 목표는 사용자가 등록하거나 챙겨 달라고 한 항목만 추적한다.
        ("goal_query", r"(내\s*)?(목표|챙겨\s*달라고\s*한\s*(것|거)).*(뭐|목록|보여|알려|현황|상태|있어)", _handle_goal_query, ()),
        ("goal_complete", r"목표.*(완료|달성|끝냈)|.+목표를?\s*(완료|달성)|.+(완료|달성|끝냈).*(목표)", _handle_goal_complete, ()),
        ("goal_pause", r"(목표|챙겨).*(당분간|잠깐|오늘|\d+\s*일|일주일).*(멈춰|쉬어|말하지\s*마|상기하지\s*마|챙기지\s*마)|(당분간|잠깐).*(목표|챙겨).*(멈춰|말하지\s*마)", _handle_goal_pause, ()),
        ("goal_reminder_off", r"(목표|목표명|챙겨).*(알림|상기|챙기).*(꺼|그만|중지|하지\s*마)|(알림|상기).*(그만|꺼|중지).*(목표)", _handle_goal_reminder_off, ()),
        ("goal_resume", r"(목표|목표명).*(다시\s*챙겨|상기\s*시작|알림\s*켜)|(다시\s*챙겨|상기\s*시작).*(목표)", _handle_goal_resume, ()),
        ("goal_checkin", r"목표.*(\d{1,3}\s*%|절반|진행\s*기록|진행했)|(.+\s*목표).*(\d{1,3}\s*%|절반)", _handle_goal_checkin, ()),
        ("goal_add", r"목표.*(등록|추가|저장|만들|세워|챙겨|상기|잊지\s*않|리마인드)|(.+)(목표로).*(등록|추가|저장|챙겨|상기)|(챙겨|상기|잊지\s*않).*(목표)", _handle_goal_add, ("목록", "뭐", "현황")),
        # ── 매일 쓰는 생활 기록·짧은 대화: 전부 로컬 처리 (AI 토큰 0)
        ("weight_query", r"(오늘\s*)?몸무게\s*(어때|얼마|알려|보여|확인|기록)", _handle_weight_query, ()),
        ("weight_record", r"(몸무게\s*\d|\d+(?:\.\d+)?\s*(키로|kg|킬로)|(아침|저녁|낮)\s*\d)", _handle_weight_record, ()),
        ("water_query", r"(오늘\s*)?물\s*(몇\s*잔|얼마나)\s*(마셨어|마셨|먹었|기록)", _handle_water_query, ()),
        ("water_record", r"물\s*(?:한\s*잔\s*)?(마셨어|마셨|마셔|먹었어)", _handle_water_record, ("몇 잔", "얼마나")),
        ("condition_manual", r"(컨디션|기분|몸\s*상태).{0,10}\d+\s*점|\d+\s*점.{0,10}(컨디션|기분)", _handle_condition_manual, ("일정", "할일")),
        ("sleep_manual", r"(방금\s*잠들었|자러\s*갈|잘게요?|취침(?:했|할|기록)|방금\s*일어났|지금\s*일어났|기상했|잠\s*깼|깨어났)", _handle_sleep_manual, ("브리핑", "정리", "체크")),
        ("greeting", r"^(안녕|하이|헬로|반가워|뭐해|잘\s*지내|오랜만|좋은\s*아침|굿모닝)", _handle_greeting, ("일정", "할일", "스케줄", "약속", "미팅", "회의")),
        ("thanks", r"(고마워|감사해|땡큐|thanks|감사합니다|고맙습니다|덕분)", _handle_thanks, ()),
        ("bye", r"(잘\s*가|바이|종료|나갈게|다음에|끝낼게|그만할게|잘\s*자)", _handle_bye, ()),
        ("stressed", r"(짜증|빡쳐|열받|스트레스|미치겠|힘들어|지겨워|귀찮|싫어|짜증나|화나|답답)", _handle_stressed, ("일정", "할일", "스케줄")),
        ("happy", r"(기분\s*좋|신나|행복|좋은\s*일|잘\s*됐|성공했|합격|붙었|기쁘|최고야|대박)", _handle_happy, ("일정", "할일", "스케줄")),
        ("apologetic", r"(미안|죄송|잘못했|실수했|sorry|괜히)", _handle_apologetic, ("일정", "할일", "삭제")),
        ("confused", r"(모르겠|헷갈|어떻게\s*해야|뭘\s*해야|어디서부터|감이\s*안|뭐부터)", _handle_confused, ("일정", "할일", "날씨")),
        # ── 가격/장바구니 — "넣어줘"/"알려줘"가 일정/할일로 새지 않게 최상단
        ("shopping_price",  r"(장바구니|장보기\s*목록|쇼핑\s*목록).*(최저가|가격|얼마)", _handle_shopping_price, ()),
        ("price_check",     r".+(최저가|얼마야|얼마예요|얼마임)\s*[?.!]*$|.+(최저가|가격)\s*(알려줘|찾아줘|검색해줘|확인해줘)", _handle_price_check, ("날씨", "기온", "온도", "시간", "몇 시")),
        ("shopping_clear",  r"(장바구니|장보기\s*목록|쇼핑\s*목록).*(비워|초기화|다\s*지워|전부\s*지워)", _handle_shopping_clear, ()),
        ("shopping_remove", r"(장바구니|장보기\s*목록|쇼핑\s*목록)에서\s*.+(빼|삭제|지워)|(장바구니|장보기\s*목록).*샀어", _handle_shopping_remove, ()),
        ("shopping_query",  r"(장바구니|장보기\s*목록|쇼핑\s*목록|장볼\s*거).*(뭐|보여|알려|확인|있어|몇\s*개)", _handle_shopping_query, ()),
        ("shopping_add",    r"(장바구니|장보기\s*목록|쇼핑\s*목록)(에|에다)?\s*.+(추가|넣어|담아|올려)|.+(장바구니|장보기\s*목록)(에|에다)?\s*(추가|넣어|담아)", _handle_shopping_add, ()),
        # ── Tapo가 music보다 먼저 — "불 켜줘"/"에어컨 틀어줘"가 음악으로 새지 않게.
        #    기기명+동사 인접 매칭이라 "불장난 틀어줘" 같은 곡명은 여기 안 걸림.
        ("tapo_on",     r"(불|조명|전등|무드등|전기|스마트플러그|플러그|전자기기|전자제품|거실|모니터|선풍기|에어컨|전기장판|히터|공기청정기|가습기)\s*(?:을|를|도|은|는)?\s*(켜|틀어|on)|스마트\s*(홈|기기|플러그).*(켜줘|켜|on)", _handle_tapo_on, ()),
        ("tapo_off",    r"(불|조명|전등|무드등|전기|스마트플러그|플러그|전자기기|전자제품|거실|모니터|선풍기|에어컨|전기장판|히터|공기청정기|가습기)\s*(?:을|를|도|은|는)?\s*(꺼|off)|스마트\s*(홈|기기|플러그).*(꺼줘|꺼|off)|전자기기\s*다\s*꺼", _handle_tapo_off, ()),
        ("tapo_status", r"(스마트|플러그|스마트홈|타포).*(상태|확인|목록|어때)|기기\s*(상태|확인|어때|뭐가)", _handle_tapo_status, ()),
        # 켜줘는 기기 제어 단어라 music 종결 그룹에서 제외 — "노래 켜"는 아래 대안으로 커버
        ("music_play",   r".+(틀어줘|틀어|재생해줘|플레이해줘)$|노래\s*(틀어|켜|재생)|음악\s*(틀어|켜|재생)", _handle_music_play, ()),
        ("music_pause",  r"(음악|노래).*(멈춰|일시정지|pause)|멈춰줘$|잠깐\s*멈춰", _handle_music_pause, ()),
        ("music_resume", r"(음악|노래).*(다시|계속|resume)|다시\s*(틀어|재생)", _handle_music_resume, ()),
        ("music_stop",   r"(음악|노래).*(꺼|종료|stop|그만)|음악\s*꺼줘", _handle_music_stop, ()),
        ("volume",       r"볼륨.*(올려|내려|높여|낮춰|크게|작게|\d+)|소리.*(올려|내려|키워|줄여|크게|작게)", _handle_volume, ()),
        ("routine_add",    r"(매일|평일|주말)?.*(루틴|습관).*(추가|넣어|등록|기억|저장)|.*(시|시간).*루틴.*(넣어|추가|등록)", _handle_routine_add, ()),
        ("routine_done",   r"루틴\s*(했어|완료|끝냈어|성공)|(했어|완료했어)\s*루틴", _handle_routine_done, ()),
        ("routine_query",  r"루틴.*(뭐|목록|보여|알려|확인|있어|현황|어때)|내\s*루틴|등록된\s*루틴", _handle_routine_query, ()),
        ("routine_delete", r"루틴.*(지워|삭제|없애|빼줘)|.*(루틴)\s*(취소|삭제|지워)", _handle_routine_delete, ()),
        ("server_runtime_status", r"(서버|시스템|런타임).*(상태|헬스|health)|알람\s*워커.*상태|watchdog.*상태", _handle_server_runtime_status, ()),
        ("server_diagnostics", r"서버\s*진단|시스템\s*진단|서버\s*점검|시스템\s*점검|맥\s*미니\s*진단|맥\s*미니\s*점검|전체\s*상태|종합\s*진단", _handle_server_diagnostics, ()), 
        ("backup_now", r"(지금|수동|바로)?\s*백업.*(해줘|실행|만들|저장)|백업\s*(돌려|해)", _handle_backup_now, ()),
        ("backup_status", r"(최근|마지막).*(백업)|백업.*(상태|목록|최근|마지막)", _handle_backup_status, ()),
        ("proactive_sync", r"(프로액티브|신호|알람|브리핑).*(동기화|재생성|다시\s*만들|다시\s*맞춰)|오늘\s*신호\s*다시", _handle_proactive_sync_command, ()),
        ("set_home_location", r"(우리\s*집은|집\s*주소는|집은)", _handle_set_home_location, ()),
        ("home_location_query", r"(우리\s*집.*어디|우리집이\s*어디|집이\s*어디|집\s*주소.*뭐였지|집\s*주소.*어디)", _handle_home_location_query, ()),
        (
            "today_briefing",
            r"(오늘|금일|아침|하루).*(브리핑|체크|요약|정리)|(브리핑|요약).*(오늘|일정|할\s*일|알람)|(일정|할\s*일|알람).*(브리핑|요약)|오늘\s*(뭐\s*(있어|해야)|어떻게\s*보내|하루\s*어때)",
            _handle_today_briefing,
            (),
        ),
        ("leave_home_checklist", r"(외출|나갈|집\s*나가|출근|학교\s*가).*(준비|체크|점검|확인|브리핑|정리)|외출\s*준비|출발\s*브리핑", _handle_leave_briefing, ()),
        ("sleep_briefing", r"(취침|자기\s*전|잘\s*시간|잠들기\s*전).*(브리핑|정리|체크)|내일.*(언제\s*자|몇\s*시.*자면)", _handle_sleep_briefing, ()),
        ("replan_day", r"(일정|할일|할\s*일|오늘).*(다시\s*짜|재조정|재정리|재배치)|겹치는\s*일정.*(정리|조정)|밀린\s*할\s*일.*(정리|배치)", _handle_replan, ()),
        ("memory_query", r"(나에\s*대해|내\s*정보|나\s*기억|기억.*뭐\s*있|뭐.*기억하|기억하고\s*있는|내\s*취향|내\s*습관)", _handle_memory_query, ()),
        ("memory_forget", r"(기억.*다\s*지워|기억.*초기화|기억.*삭제|다\s*잊어줘|잊어줘)", _handle_memory_forget, ()),
        ("speech_style", r"(반말|존댓말|존대|높임말|정중).*(해줘|써줘|말해|바꿔|설정|고정)|말투.*(반말|존댓말|존대|높임말|정중|설정|상태|뭐|어떻게)", _handle_speech_style_command, ()),
        ("now_time", r"(지금|현재).*(몇시|시간)|몇시야|몇 시야", _handle_now_time, ()),
        ("weather_query", r"(오늘|지금|내일|모레).*(날씨|기온)|날씨(가|는|좀|어때|어떄| 어떠냐| 알려줘)|기온이", _handle_weather_query, ("우리집 위치",)),
        ("transport_selection", r"(차로|도보로|대중교통으로|지하철|버스).*(갈게|갈래|가|갈|타고)", _handle_transport_selection, ()),
        ("condition_check", r"(너무\s*피곤|컨디션이\s*안좋|기운이\s*없|지쳤어|잠을\s*못잤|잠을\s*\d+\s*시간)", _handle_condition_check, ()),
        ("relative_alarm", r"\d+\s*(분|시간)\s*(뒤|후|있다가|있다)", _handle_relative_alarm, ()),
        ("explicit_alarm", r"(\d{1,2}\s*시(\s*\d{1,2}\s*분?|\s*반)?).*(알람|알림|알려|리마인드|깨워|일어나|기상)|(알람|알림|알려|리마인드|깨워|일어나|기상).*(\d{1,2}\s*시(\s*\d{1,2}\s*분?|\s*반)?)", _handle_explicit_alarm_or_reminder, ()),
        ("wake_up_at_time", r"(\d{1,2})\s*시(\s*\d{1,2}\s*분?|\s*반)?\s*(에)?\s*깨워|깨워.*(\d{1,2})\s*시", _handle_wake_up_at_time, ()),
        ("wake_recommend", r"(오늘|내일|모레).*(몇\s*시|언제).*(깨워|기상|알람|일어나)|(깨워|기상|알람).*(추천|맞춰야|일어나야\s*해)", _handle_wake_recommend, ()),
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
    _no_split: bool = False,
    _skip_general_chat: bool = False,
) -> dict[str, Any]:
    text = correct_stt_text((user_text or "").strip())
    if not text:
        return {
            "handled": False,
            "checked_at": now_iso(),
            "reason": "empty_text",
        }

    session_key = session_id or user_id

    # ── 대명사 해소 ("그거 취소해줘" → "<마지막 엔티티> 취소해줘") ──────────
    text = _resolve_pronouns(text, session_key, user_id)

    # 유료 AI는 기본 자동 폴백이 아니라 사용자가 이 턴에서 명시했을 때만 허용한다.
    explicit_paid, paid_prompt = _extract_explicit_paid_prompt(text)
    if explicit_paid:
        if not paid_prompt:
            answer = "온라인 AI에 물어볼 내용을 뒤에 붙여 주세요. 예: '온라인 AI로 답해줘: 여행 준비물 알려줘'"
            return {
                "handled": True,
                "intent": "explicit_paid_ai_help",
                "answer": _apply_speech_style(answer, user_id=user_id),
                "mutated": False,
                "checked_at": now_iso(),
                "history_used": len(history or []),
                "session_id": session_id,
            }
        try:
            answer, chat_mutated = _handle_general_chat(
                paid_prompt,
                user_id=user_id,
                history=history,
                session_id=session_id,
                allow_paid_override=True,
                force_paid=True,
            )
        except Exception:
            answer, chat_mutated = None, False
        if not answer:
            if not (os.getenv("OPENAI_API_KEY") or "").strip():
                answer = "온라인 AI를 요청했지만 서버에 OPENAI_API_KEY가 설정되어 있지 않아요."
            else:
                answer = "온라인 AI 호출에 실패했어요. 잠시 후 다시 시도해 주세요."
        answer = _apply_speech_style(answer, user_id=user_id)
        _save_turn_safe(text, answer, user_id)
        payload = {
            "handled": True,
            "intent": "explicit_paid_ai",
            "answer": answer,
            "mutated": chat_mutated,
            "checked_at": now_iso(),
            "history_used": len(history or []),
            "session_id": session_id,
        }
        if chat_mutated:
            try:
                payload["post_sync"] = ensure_proactive_alarms(user_id=user_id)
            except Exception as exc:
                payload["post_sync_error"] = repr(exc)
        return _style_payload_answer(payload, user_id)

    # ── 슬롯 되묻기: 직전 턴에서 "몇 시에요?"라고 물었으면 이번 답으로 완성 ──
    pending = _ctx_get(_session_pending, session_key, user_id)
    if pending:
        _ctx_pop(_session_pending, session_key, user_id)
        resolved = _try_resolve_pending(pending, text, user_id)
        if resolved is not None:
            answer, mutated = resolved
            _save_turn_safe(text, answer, user_id)
            payload = {
                "handled": True,
                "intent": f"pending_{pending.get('kind')}",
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
        # 시간 표현이 아니면 주제가 바뀐 것 — pending 버리고 정상 처리 계속

    pending_schedule = _handle_pending_schedule_decision(text, user_id, session_id)
    if pending_schedule:
        answer, mutated = pending_schedule
        answer = _apply_speech_style(answer, user_id=user_id)
        _save_turn_safe(text, answer, user_id)
        return {
            "handled": True,
            "intent": "schedule_decision",
            "answer": answer,
            "mutated": mutated,
            "checked_at": now_iso(),
            "history_used": len(history or []),
            "session_id": session_id,
        }

    # ── 복합 의도 분리 ("A하고 B해줘" → 순차 처리) ────────────────────────
    keep_goal_request_together = bool("목표" in text and _GOAL_REMINDER_RE.search(text))
    if not _no_split and not keep_goal_request_together:
        parts = _split_multi_intents(text)
        if parts:
            answers: list[str] = []
            mutated_any = False
            for part in parts:
                part_result = respond_to_user_text(
                    part,
                    user_id=user_id,
                    history=history,
                    session_id=session_id,
                    _no_split=True,
                    _skip_general_chat=_skip_general_chat,
                )
                if part_result.get("handled") and part_result.get("answer"):
                    answers.append(str(part_result["answer"]))
                    if part_result.get("mutated"):
                        mutated_any = True
            if answers:
                combined = " 그리고 ".join(answers)
                combined = _apply_speech_style(combined, user_id=user_id)
                _save_turn_safe(text, combined, user_id)
                return {
                    "handled": True,
                    "intent": "multi_intent",
                    "answer": combined,
                    "mutated": mutated_any,
                    "checked_at": now_iso(),
                    "history_used": len(history or []),
                    "session_id": session_id,
                }

    try:
        if is_day_plan(text):
            answer, mutated = _handle_day_plan(text, user_id)
            answer = _apply_speech_style(answer, user_id=user_id)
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
            _save_turn_safe(text, answer, user_id)
            return _style_payload_answer(payload, user_id)

        pending_route = _handle_pending_place_resolution(text, user_id, session_id)
        if pending_route:
            answer, mutated, client_action = pending_route
            answer = _apply_speech_style(answer, user_id=user_id)
            payload = {
                "handled": True,
                "intent": "route_place_confirmation",
                "answer": answer,
                "mutated": mutated,
                "checked_at": now_iso(),
                "history_used": len(history or []),
                "session_id": session_id,
            }
            if client_action:
                payload["client_action"] = client_action
            _save_turn_safe(text, answer, user_id)
            return _style_payload_answer(payload, user_id)

        if _ROUTE_TIME_RE.search(text):
            answer, mutated, client_action = _handle_route_time_query(text, user_id, session_id=session_id)
            answer = _apply_speech_style(answer, user_id=user_id)
            payload = {
                "handled": True,
                "intent": "route_time_query",
                "answer": answer,
                "mutated": mutated,
                "checked_at": now_iso(),
                "history_used": len(history or []),
                "session_id": session_id,
            }
            if client_action:
                payload["client_action"] = client_action
            _save_turn_safe(text, answer, user_id)
            return _style_payload_answer(payload, user_id)

        intent, result = _match_rule(text, user_id)
        if intent and result:
            answer, mutated = result
            answer = _apply_speech_style(answer, user_id=user_id)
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
            _save_turn_safe(text, answer, user_id)
            return _style_payload_answer(payload, user_id)

        # ── 시맨틱 라우터 — 정규식이 못 잡은 자연어 변형 처리 ────────────────
        # 규칙 핸들러에 매핑되는 인텐트만 여기서 직접 처리.
        # NLP 인텐트(event_add 등)는 아래 nlp_parse() 경로에서 처리.
        _SEMANTIC_HANDLERS: dict[str, Any] = {
            "today_briefing":       _handle_today_briefing,
            "leave_home_checklist": _handle_leave_briefing,
            "sleep_briefing":       _handle_sleep_briefing,
            "weather_query":        _handle_weather_query,
            "memory_query":         _handle_memory_query,
            "memory_forget":        _handle_memory_forget,
            "now_time":             _handle_now_time,
            "wake_recommend":       _handle_wake_recommend,
            "condition_check":      _handle_condition_check,
            "replan_day":           _handle_replan,
        }
        try:
            from .nlp.semantic_router import get_router
            sem_intent, sem_score = get_router().route(text)
            if sem_intent and sem_intent in _SEMANTIC_HANDLERS:
                answer, mutated = _SEMANTIC_HANDLERS[sem_intent](text, user_id)
                answer = _apply_speech_style(answer, user_id=user_id)
                payload = {
                    "handled": True,
                    "intent": f"sem_{sem_intent}",
                    "sem_score": round(sem_score, 3),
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
                _save_turn_safe(text, answer, user_id)
                return _style_payload_answer(payload, user_id)
        except Exception:
            pass

        nlp_result = nlp_parse(text)
        if (
            nlp_result.intent == NlpIntent.EVENT_ADD
            and nlp_result.datetime_
            and _looks_like_schedule_query(nlp_result.raw_text)
        ):
            nlp_result.intent = NlpIntent.EVENT_QUERY
            nlp_result.needs_gpt = False
            nlp_result.confidence = max(nlp_result.confidence, 0.75)

        if (
            nlp_result.intent == NlpIntent.REMINDER_SET
            and nlp_result.datetime_
            and _looks_like_personal_schedule(nlp_result.raw_text)
        ):
            nlp_result.intent = NlpIntent.EVENT_ADD
            nlp_result.needs_gpt = False
            nlp_result.confidence = max(nlp_result.confidence, 0.72)

        query_intents = {NlpIntent.EVENT_QUERY, NlpIntent.TASK_QUERY}
        if nlp_result.needs_gpt and nlp_result.intent in query_intents and nlp_result.confidence >= 0.25:
            nlp_result.needs_gpt = False
        if not nlp_result.needs_gpt:
            # 엔티티를 세션에 기억 — 다음 대명사 해소에 사용
            if nlp_result.title:
                _ctx_set(_session_last_entity, session_key, user_id, nlp_result.title)
            nlp_answer, nlp_mutated = _dispatch_nlp_intent(
                nlp_result, user_id, session_id=session_id, history=history
            )
            if nlp_answer:
                nlp_answer = _apply_speech_style(nlp_answer, user_id=user_id)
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
                _save_turn_safe(text, nlp_answer, user_id)
                return _style_payload_answer(payload, user_id)

        if _skip_general_chat:
            return {
                "handled": False,
                "checked_at": now_iso(),
                "reason": "needs_general_chat",
            }

        answer, chat_mutated = _handle_general_chat(text, user_id=user_id, history=history, session_id=session_id)
        if answer:
            answer = _apply_speech_style(answer, user_id=user_id)
            try:
                if nlp_result.intent != NlpIntent.UNKNOWN and nlp_result.confidence > 0.3:
                    from .nlp.model_trainer import add_sample
                    add_sample(text, nlp_result.intent)
            except Exception:
                pass
            payload = {
                "handled": True,
                "intent": "gpt_tool_router" if chat_mutated else "server_general_chat",
                "answer": answer,
                "mutated": chat_mutated,
                "checked_at": now_iso(),
                "history_used": len(history or []),
                "session_id": session_id,
            }
            payload = _style_payload_answer(payload, user_id)
            if chat_mutated:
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


def stream_assistant_response(
    user_text: str,
    *,
    user_id: str = "default",
    history: list[dict[str, Any]] | None = None,
    session_id: str | None = None,
):
    """
    GPT 스트리밍 제너레이터.
    규칙/NLP로 처리 가능하면 단일 이벤트로 즉시 반환.
    GPT 경로면 토큰 단위로 SSE 청크를 yield.
    형식: data: <chunk>\\n\\n  /  data: [DONE]\\n\\n
    """
    import json

    text = (user_text or "").strip()
    if not text:
        yield "data: [DONE]\n\n"
        return

    # 규칙·NLP 경로는 기존 respond_to_user_text로 빠르게 처리 후 단일 이벤트로 반환
    result = respond_to_user_text(
        text,
        user_id=user_id,
        history=history,
        session_id=session_id,
        _skip_general_chat=True,
    )
    if result.get("handled"):
        answer = result.get("answer") or ""
        yield f"data: {json.dumps({'delta': answer, 'done': True, 'intent': result.get('intent')}, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"
        return

    # GPT 경로: QA 캐시 체크
    try:
        from aria_core.db.qa_cache import find_cached
        cached = find_cached(text)
        if cached:
            yield f"data: {json.dumps({'delta': cached, 'done': True, 'intent': 'qa_cache'}, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"
            return
    except Exception:
        pass

    client, model, is_local = _chat_backend()
    if client is None:
        message = (
            "일반 대화용 로컬 모델이 설정되지 않았어요. 생활 기록과 일정 명령은 그대로 쓸 수 있고, "
            "필요한 질문만 '온라인 AI로 답해줘: ...'라고 말하면 돼요."
        )
        yield f"data: {json.dumps({'error': message, 'done': True}, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"
        return

    # 고정 인격을 첫 메시지로 분리 — 자동 프롬프트 캐싱 적용 (일반 대화와 접두사 공유)
    messages: list[dict[str, str]] = [
        {"role": "system", "content": _STATIC_PERSONA},
        {"role": "system", "content": _build_dynamic_context(user_id, text)},
    ]
    messages.extend(_trim_history_for_chat(history))
    messages.append({"role": "user", "content": text})

    collected: list[str] = []
    visible_buffer = ""
    inside_hidden_marker = False

    def visible_chunks(raw_chunk: str) -> list[str]:
        """Strip hidden HTML markers without leaking split marker fragments to SSE clients."""
        nonlocal visible_buffer, inside_hidden_marker
        visible_buffer += raw_chunk
        output: list[str] = []

        while visible_buffer:
            if inside_hidden_marker:
                marker_end = visible_buffer.find("-->")
                if marker_end < 0:
                    visible_buffer = visible_buffer[-2:]
                    break
                visible_buffer = visible_buffer[marker_end + 3:]
                inside_hidden_marker = False
                continue

            marker_start = visible_buffer.find("<!--")
            if marker_start >= 0:
                if marker_start:
                    output.append(visible_buffer[:marker_start])
                visible_buffer = visible_buffer[marker_start + 4:]
                inside_hidden_marker = True
                continue

            if len(visible_buffer) <= 3:
                break
            output.append(visible_buffer[:-3])
            visible_buffer = visible_buffer[-3:]
            break

        return [chunk for chunk in output if chunk]
    def _open_stream(c: OpenAI, m: str):
        return c.chat.completions.create(
            model=m,
            messages=messages,
            temperature=0.85,
            max_tokens=700,
            presence_penalty=0.15,
            frequency_penalty=0.10,
            stream=True,
        )

    try:
        try:
            stream = _open_stream(client, model)
        except Exception:
            if not is_local:
                raise
            # 로컬 LLM 실패 → OpenAI 폴백
            client2, model2 = _openai_fallback_backend()
            if client2 is None:
                raise
            stream = _open_stream(client2, model2)
        for chunk in stream:
            delta_content = (chunk.choices[0].delta.content or "") if chunk.choices else ""
            if delta_content:
                collected.append(delta_content)
                for visible in visible_chunks(delta_content):
                    yield f"data: {json.dumps({'delta': visible, 'done': False}, ensure_ascii=False)}\n\n"
    except Exception as exc:
        yield f"data: {json.dumps({'error': repr(exc), 'done': True}, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"
        return

    if visible_buffer and not inside_hidden_marker:
        yield f"data: {json.dumps({'delta': visible_buffer, 'done': False}, ensure_ascii=False)}\n\n"
    yield f"data: {json.dumps({'delta': '', 'done': True}, ensure_ascii=False)}\n\n"
    yield "data: [DONE]\n\n"

    # 완성된 답변 후처리 (마커 파싱 + 저장)
    full_answer = "".join(collected).strip()
    if full_answer:
        clean_answer, saveable = _parse_save_marker(full_answer)
        if saveable:
            _ctx_set(_session_saveable, session_id or user_id, user_id, saveable)
        clean_answer = _parse_memory_markers(clean_answer, user_id)
        try:
            from aria_core.db.chat_history import save_turn
            save_turn(text, clean_answer, user_id=user_id)
        except Exception:
            pass
        try:
            from aria_core.db.qa_cache import save_qa
            save_qa(text, clean_answer)
        except Exception:
            pass
