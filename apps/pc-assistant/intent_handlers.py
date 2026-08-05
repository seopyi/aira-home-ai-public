"""
인텐트 핸들러 모음 — voice_assistant.py에서 분리

로컬 룰 기반 빠른 응답 (_local_fast_response) + 핸들러 40개 + RULES 테이블.
GPT 없이 처리 가능한 모든 인텐트가 여기에 있다.
"""
from __future__ import annotations

import logging
import random
import re
from collections import defaultdict
from datetime import datetime, timedelta

from time_utils import now_local
from config import USE_REMOTE_SERVER
from db.calendar import (
    add_alarm,
    add_weight_log,
    add_water_log,
    delete_event,
    format_tasks_for_gpt,
    get_today_water_count,
    get_today_weight_logs,
    list_events,
    list_tasks,
)
from wake_planner import recommend_wake_time, generate_wake_message
from route_calculator import (
    get_route_times,
    calculate_departure_time,
    format_route_times_message,
    parse_transport_hint,
)
from weather_client import get_weather_brief, get_weather_report
from home_location import (
    describe_current_home_location,
    get_current_home_address,
    set_home_from_address,
)

logger = logging.getLogger("assistant")
error_logger = logging.getLogger("assistant_error")


# ── 캘린더 컨텍스트 판별 ──────────────────────────────────────────────────────

def _needs_calendar_context(user_text: str) -> bool:
    """일정/할일 관련 질문에만 캘린더 컨텍스트 붙이기."""
    kw = ("일정", "스케줄", "할일", "할 일", "미팅", "회의", "약속", "알람", "예약", "출발", "시간", "오늘", "내일")
    return any(k in user_text for k in kw)


# ── 시간 포맷 헬퍼 ────────────────────────────────────────────────────────────

def _format_korean_time(dt: datetime) -> str:
    """2026-02-10T09:00:00 → '오전 9시', '오후 3시 30분' 형태로 변환."""
    hour = dt.hour
    minute = dt.minute
    ampm = "오전" if hour < 12 else "오후"
    h12 = hour % 12 or 12
    if minute == 0:
        return f"{ampm} {h12}시"
    return f"{ampm} {h12}시 {minute}분"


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


def _safe_iso_parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except Exception:
        return None


def _time_of_day_label(dt: datetime) -> str:
    h = dt.hour
    if 5 <= h < 12:
        return "아침"
    if 12 <= h < 17:
        return "낮"
    return "저녁"


def _hours_until_target(target_dt: datetime) -> int:
    delta_seconds = (target_dt - now_local()).total_seconds()
    if delta_seconds <= 0:
        return 0
    return max(1, int((delta_seconds + 3599) // 3600))


# ── 집중 작업 판별 ────────────────────────────────────────────────────────────

_FOCUS_KEYWORDS = (
    "운동", "헬스", "러닝", "조깅", "공부", "스터디", "과제", "숙제",
    "알바", "근무", "업무", "일하기", "일할", "프로젝트", "코딩", "개발",
)


def _is_focus_work_title(title: str) -> bool:
    return any(k in (title or "").strip() for k in _FOCUS_KEYWORDS)


# ── 일정 포맷 (TTS 친화적) ───────────────────────────────────────────────────

def _format_events_for_speech(events: list, base_date: datetime) -> str:
    if not events:
        day = "내일" if base_date.date() > now_local().date() else "오늘"
        return f"{day}은(는) 아직 일정이 없어요."

    lines: list[str] = []
    parsed: list[tuple[dict, datetime, datetime]] = []

    for e in events:
        start = datetime.fromisoformat(e["start_at"])
        end = datetime.fromisoformat(e["end_at"])
        title = e.get("title") or "일정"
        where = e.get("location")
        s_txt = _format_korean_time(start)
        e_txt = _format_korean_time(end)
        if where:
            lines.append(f"{s_txt}부터 {e_txt}까지 '{title}' 일정이 {where}에서 있습니다.")
        else:
            lines.append(f"{s_txt}부터 {e_txt}까지 '{title}' 일정이 있습니다.")
        parsed.append((e, start, end))

    if len(parsed) >= 2:
        tight: list[str] = []
        for (pe, _ps, prev_end), (ce, cur_start, _ce) in zip(parsed, parsed[1:]):
            gap = (cur_start - prev_end).total_seconds() / 60.0
            pt = pe.get("title") or "이전 일정"
            ct = ce.get("title") or "다음 일정"
            if gap < 0:
                tight.append(f"'{pt}' 일정과 '{ct}' 일정의 시간이 서로 겹쳐 있습니다. 확인해 보세요.")
            elif 0 <= gap <= 10:
                tight.append(
                    f"'{pt}'과 '{ct}' 사이 준비 시간이 약 {int(gap)}분밖에 없어요. "
                    "이동 시간을 고려해 일정을 조금 띄우는 것도 좋겠어요."
                )
        if tight:
            lines.append("\n".join(tight))

    return "\n".join(lines)


def _count_event_conflicts(events: list[dict]) -> int:
    ordered = sorted(events, key=lambda e: e.get("start_at") or "")
    count = 0
    for i, cur in enumerate(ordered[:-1]):
        cur_end = _safe_iso_parse(cur.get("end_at"))
        if not cur_end:
            continue
        for other in ordered[i + 1:]:
            other_start = _safe_iso_parse(other.get("start_at"))
            if not other_start:
                continue
            if other_start >= cur_end:
                break
            count += 1
    return count


# ── 가드 응답 ─────────────────────────────────────────────────────────────────

_GUARD_RESPONSES: dict[str, list[str]] = {
    "noise": [
        "잘 못 알아들었어요. 한 번만 더 말씀해 주실래요?",
        "어? 제가 놓친 것 같아요. 다시 한 번 말해 주세요.",
        "음… 잘 안 들렸어요. 조금만 더 크게 말해 주시면 좋겠어요.",
        "혹시 한 번만 더 말해 주실 수 있을까요? 제가 잘 못 들은 것 같아요.",
        "주변이 좀 시끄러운 것 같아요. 다시 한 번만 말씀해 주세요.",
        "이번엔 제가 잘 못 잡았어요. 천천히 다시 말해 주실래요?",
    ],
    "error": [
        "어, 지금 뭔가 막혔네요. 잠시 후에 다시 말씀해 주시면 될 것 같아요.",
        "음, 처리하다가 꼬인 것 같아요. 잠깐 뒤에 다시 시도해 주실래요?",
        "아, 이번에는 제가 좀 헤맸어요. 조금 있다가 다시 말씀해 주세요.",
        "잠깐 삐끗했어요. 한 번 더 해보시면 될 거예요.",
        "일시적으로 좀 꼬인 것 같은데, 잠깐만 기다렸다가 다시 해볼까요?",
    ],
    "greeting_morning": [
        "좋은 아침이에요! 오늘 하루도 잘 보내시죠.",
        "안녕하세요! 오늘 일정 같이 확인해 볼까요?",
        "일어나셨군요! 상쾌한 아침이길 바라요.",
        "굿모닝! 오늘도 힘차게 시작해 봐요.",
        "아침부터 부지런하시네요. 오늘 뭐 도와드릴까요?",
    ],
    "greeting_afternoon": [
        "안녕하세요! 오늘 하루 잘 보내고 계시죠?",
        "반가워요! 뭐 도와드릴까요?",
        "오후도 파이팅이에요! 필요한 거 있으면 말해 주세요.",
        "점심은 드셨어요? 뭐 정리할 거 있으면 같이 해요.",
        "좋은 오후예요! 남은 일정 확인해 볼까요?",
    ],
    "greeting_evening": [
        "안녕하세요! 오늘 하루 고생 많으셨어요.",
        "반가워요! 이제 좀 쉬셔도 돼요.",
        "저녁이네요. 오늘 남은 할일 같이 정리해 볼까요?",
        "수고하셨어요! 편하게 쉬시면서 필요하면 불러 주세요.",
        "오늘도 하루 잘 보내셨죠? 내일 준비할 것도 같이 봐드릴게요.",
    ],
    "greeting_general": [
        "안녕하세요! 뭐라도 도와드릴까요?",
        "네, 편하게 말씀해 주세요.",
        "반가워요! 일정이든 할일이든 뭐든 좋아요.",
        "여기 있어요! 뭐 필요하세요?",
        "불러 주셔서 고마워요. 뭘 도와드릴까요?",
    ],
    "thanks": [
        "천만에요! 또 필요하면 언제든 불러 주세요.",
        "뭘요! 도움이 됐다니 다행이에요.",
        "고맙다니 제가 더 고마워요. 또 부르세요!",
        "별말씀을요. 이 정도는 기본이죠.",
        "도움이 됐으면 됐지, 뭐. 또 말해 주세요.",
        "기꺼이요! 다음에도 편하게 말해 주세요.",
    ],
    "bye": [
        "네, 잘 가세요! 오늘 하루도 화이팅이에요.",
        "그럼 또 불러 주세요. 좋은 하루 되세요!",
        "다녀오세요! 저 여기 있을게요.",
        "네, 나중에 또 봐요! 좋은 시간 보내세요.",
        "잘 다녀오세요. 필요하면 언제든 말 걸어 주세요.",
    ],
    "stressed": [
        "좀 힘드시죠. 잠깐 숨 한 번 고르시고, 제가 도울 수 있는 건 말해 주세요.",
        "많이 지치신 것 같아요. 오늘 일정 좀 줄여볼까요?",
        "무리하지 마세요. 급한 것만 먼저 하고 나머지는 내일로 미뤄도 돼요.",
        "힘든 날도 있죠. 일단 오늘 꼭 해야 할 것만 같이 골라볼까요?",
        "스트레스 받을 땐 잠깐 쉬는 것도 실력이에요. 제가 정리 좀 도와드릴까요?",
    ],
    "happy": [
        "오, 기분 좋은 일 있나 봐요! 좋은 에너지네요.",
        "기분이 좋아 보여요! 이 기세로 오늘도 잘 해봐요.",
        "뭔가 좋은 일 있었죠? 저도 덩달아 기분 좋아지네요.",
        "좋은 소식 있으면 저도 같이 기뻐할 준비 되어 있어요!",
        "활력이 넘치시네요! 오늘 뭔가 잘 풀릴 것 같은 예감이에요.",
    ],
    "apologetic": [
        "괜찮아요, 전혀 신경 쓸 거 없어요!",
        "미안할 거 하나도 없어요. 편하게 말씀하세요.",
        "아니에요, 그럴 수 있죠. 신경 쓰지 마세요.",
        "에이, 뭘요. 그런 건 전혀 걱정 안 해도 돼요.",
    ],
    "confused": [
        "좀 헷갈리시나 봐요. 하나씩 정리해 볼까요?",
        "복잡하죠? 제가 간단하게 정리해 드릴게요.",
        "천천히 생각하셔도 돼요. 뭐가 궁금한지 말해 주시면 같이 풀어봐요.",
        "어디서부터 헷갈리는지 말해 주시면 제가 딱 짚어드릴게요.",
    ],
    "late_night": [
        "벌써 늦은 시간이네요. 내일 일정 생각하면 슬슬 마무리하는 게 좋을 것 같아요.",
        "이 시간까지 수고 많으세요. 급한 거 아니면 내일 이어서 해도 돼요.",
        "밤이 깊어요. 오늘은 이 정도로 하고 푹 주무시는 건 어때요?",
        "늦은 시간인데 괜찮으세요? 내일 일정도 있으니 적당히 쉬어가세요.",
        "야근 모드시군요. 무리하지 마시고, 급한 것만 끝내고 쉬세요.",
    ],
    "overloaded_day": [
        "오늘 일정이 꽤 빡빡해 보여요. 혹시 미룰 수 있는 건 내일로 옮겨볼까요?",
        "하루에 이렇게 많으면 좀 벅찰 수 있어요. 우선순위 정리 도와드릴까요?",
        "일정이 좀 몰려 있네요. 중간에 쉬는 시간 넣어두는 것도 추천해요.",
    ],
    "empty_day": [
        "오늘은 여유로운 날이네요. 뭔가 계획 세워볼까요, 아니면 그냥 쉴까요?",
        "특별히 잡힌 건 없어요. 이럴 때 밀린 할일 좀 정리해 보는 것도 좋죠.",
        "오늘은 프리데이네요! 쉬든 뭘 하든 편하게 말해 주세요.",
    ],
    "quick_confirm": [
        "네, 알겠어요.",
        "그렇게 할게요.",
        "네, 바로 할게요.",
        "오케이, 처리할게요.",
    ],
}


def _get_guard_response(category: str) -> str:
    options = _GUARD_RESPONSES.get(category, _GUARD_RESPONSES["noise"])
    return random.choice(options)


# ── 브리핑 스냅샷 ────────────────────────────────────────────────────────────

def _build_local_today_briefing_snapshot() -> dict[str, object]:
    now = now_local()
    today_start = now.strftime("%Y-%m-%d") + "T00:00:00"
    today_end = now.strftime("%Y-%m-%d") + "T23:59:59"
    events = list_events(start_date=today_start, end_date=today_end)
    tasks = list_tasks(include_completed=False)

    future_events = [
        e for e in events
        if (s := _safe_iso_parse(e.get("start_at"))) and s >= now
    ]
    next_event = future_events[0] if future_events else None

    due_today_count = overdue_task_count = 0
    for task in tasks:
        due_dt = _safe_iso_parse(task.get("due_at"))
        if not due_dt:
            continue
        if due_dt.date() == now.date():
            due_today_count += 1
        elif due_dt < now:
            overdue_task_count += 1

    next_event_weather = None
    if next_event and next_event.get("location"):
        next_event_weather = get_weather_report(
            hours_ahead=_hours_until_target(_safe_iso_parse(next_event.get("start_at"))),
            address=str(next_event.get("location") or "").strip() or None,
        )

    return {
        "next_event": next_event,
        "due_today_count": due_today_count,
        "overdue_task_count": overdue_task_count,
        "conflict_count": _count_event_conflicts(events),
        "weather_now": get_weather_report(hours_ahead=0),
        "next_event_weather": next_event_weather,
    }


def _format_today_briefing_snapshot(snapshot: dict[str, object]) -> str:
    parts: list[str] = []

    weather_now = snapshot.get("weather_now")
    if isinstance(weather_now, dict) and weather_now.get("summary"):
        address = weather_now.get("address") or get_current_home_address()
        parts.append(f"우선 {address} 기준 날씨는 {weather_now['summary']}")

    next_event = snapshot.get("next_event")
    if isinstance(next_event, dict) and next_event.get("start_at"):
        start_dt = _safe_iso_parse(next_event.get("start_at"))
        title = next_event.get("title") or "일정"
        where = next_event.get("location") or ""
        event_part = (
            f"가장 가까운 일정은 {_format_korean_time(start_dt)}에 '{title}'"
            if start_dt else f"가장 가까운 일정은 '{title}'"
        )
        event_part += f"이고 장소는 {where}예요" if where else "예요"
        nw = snapshot.get("next_event_weather")
        if isinstance(nw, dict) and nw.get("summary"):
            event_part += f". 그쪽 날씨는 {nw['summary']}"
        parts.append(event_part)
    else:
        parts.append("오늘 남은 일정은 아직 없어요")

    conflict_count = int(snapshot.get("conflict_count") or 0)
    if conflict_count > 0:
        parts.append(f"겹치는 일정은 {conflict_count}건 있어서 한 번 정리하는 게 좋아 보여요")

    overdue = int(snapshot.get("overdue_task_count") or 0)
    due_today = int(snapshot.get("due_today_count") or 0)
    if overdue > 0:
        parts.append(f"마감이 지난 할 일은 {overdue}개 남아 있어요")
    elif due_today > 0:
        parts.append(f"오늘 안에 볼 할 일은 {due_today}개예요")

    return " ".join(p.strip() for p in parts if p).strip()


# ── 인텐트 핸들러 ────────────────────────────────────────────────────────────

def _handle_today_events(text: str) -> str:
    base = now_local()
    if "내일" in text:
        base = base + timedelta(days=1)
    start = base.strftime("%Y-%m-%d") + "T00:00:00"
    end = base.strftime("%Y-%m-%d") + "T23:59:59"
    events = list_events(start_date=start, end_date=end)
    return _format_events_for_speech(events, base)


def _handle_today_briefing(text: str) -> str:
    if USE_REMOTE_SERVER:
        try:
            from remote_server_client import RemoteServerClient
            remote_client = RemoteServerClient()
            remote_payload = remote_client.briefing_today(user_id="default")
            remote_briefing = str(remote_payload.get("briefing") or "").strip()
            if remote_briefing:
                return remote_briefing
            snapshot = remote_payload.get("snapshot") or remote_client.agenda_today(user_id="default")
            formatted = _format_today_briefing_snapshot(snapshot)
            if formatted:
                return formatted
        except Exception:
            logger.debug("Remote agenda briefing unavailable", exc_info=True)

    formatted = _format_today_briefing_snapshot(_build_local_today_briefing_snapshot())
    return formatted or "오늘 브리핑을 만들 정보가 아직 부족해요. 일정이나 할 일을 조금 더 알려주시면 바로 정리해 드릴게요."


def _handle_task_list(text: str) -> str:
    return format_tasks_for_gpt(list_tasks(include_completed=False))


def _handle_daily_summary(text: str) -> str:
    base = now_local()
    if "내일" in text:
        base += timedelta(days=1)
    elif "어제" in text:
        base -= timedelta(days=1)

    today = now_local().date()
    day_label = "어제" if base.date() == today - timedelta(days=1) else "내일" if base.date() == today + timedelta(days=1) else "오늘"
    date_str = base.strftime("%Y-%m-%d")
    events = list_events(start_date=f"{date_str}T00:00:00", end_date=f"{date_str}T23:59:59")

    now = now_local()
    past = [e for e in events if _safe_iso_parse(e.get("end_at")) and _safe_iso_parse(e["end_at"]) < now]
    future = [e for e in events if _safe_iso_parse(e.get("start_at")) and _safe_iso_parse(e["start_at"]) > now]
    tasks = list_tasks(include_completed=True)
    done = [t for t in tasks if t.get("is_completed")]
    pending = [t for t in tasks if not t.get("is_completed")]

    parts: list[str] = []
    if events:
        parts.append(f"{day_label}은(는) 총 {len(events)}개 일정이 있었고, {len(past)}개는 지나갔고 {len(future)}개가 남아 있어요.")
    else:
        parts.append(f"{day_label}은(는) 일정이 없었어요.")
    if tasks:
        parts.append(f"할일은 {len(tasks)}개 중 {len(done)}개 끝냈고, {len(pending)}개가 남아 있어요.")
    else:
        parts.append("할일은 없었어요.")
    parts.append("남은 일정이랑 할일 같이 정리해 보고 싶으면 말해 주세요.")
    return " ".join(parts)


def _handle_weekly_summary(text: str) -> str:
    weeks_ago = 1 if re.search(r"지난\s*(주|번주)", text) else 0
    try:
        from weekly_report import get_weekly_report_text
        return get_weekly_report_text(weeks_ago=weeks_ago)
    except Exception:
        pass
    today = now_local().date()
    monday = today - timedelta(days=today.weekday()) - timedelta(weeks=weeks_ago)
    sunday = monday + timedelta(days=6)
    events = list_events(
        start_date=f"{monday.strftime('%Y-%m-%d')}T00:00:00",
        end_date=f"{sunday.strftime('%Y-%m-%d')}T23:59:59",
    )
    total_min = focus_min = 0
    for e in events:
        try:
            dur = max(0, int((datetime.fromisoformat(e["end_at"]) - datetime.fromisoformat(e["start_at"])).total_seconds() / 60))
            total_min += dur
            if _is_focus_work_title(e.get("title") or ""):
                focus_min += dur
        except Exception:
            continue
    label = "지난 주" if weeks_ago else "이번 주"
    if not events:
        return f"{label}엔 아직 일정이 없어요. 이번 주 목표 한두 개 정해 보는 것도 좋을 것 같아요."
    return (
        f"{label}는 총 {len(events)}개 일정이 있고, 전체 약 {total_min/60:.1f}시간이에요. "
        f"집중 작업은 약 {focus_min/60:.1f}시간이에요."
    )


def _handle_monthly_summary(text: str) -> str:
    months_ago = 1 if re.search(r"지난\s*(달|월)", text) else 0
    try:
        from weekly_report import get_monthly_report_text
        return get_monthly_report_text(months_ago=months_ago)
    except Exception as e:
        label = "지난 달" if months_ago else "이번 달"
        return f"{label} 리포트를 불러오는 중 오류가 발생했어요: {e}"


def _handle_leave_home_checklist(text: str) -> str:
    if USE_REMOTE_SERVER:
        try:
            from remote_server_client import RemoteServerClient
            payload = RemoteServerClient().briefing_leave(user_id="default")
            briefing = str(payload.get("briefing") or "").strip()
            if briefing:
                return briefing
        except Exception:
            logger.debug("Remote leave briefing unavailable", exc_info=True)

    now = now_local()
    today_str = now.strftime("%Y-%m-%d")
    events = list_events(start_date=now.isoformat(timespec="seconds"), end_date=f"{today_str}T23:59:59")

    next_event = next_start_dt = None
    for e in events:
        s = _safe_iso_parse(e.get("start_at"))
        if s and s >= now and (next_start_dt is None or s < next_start_dt):
            next_start_dt = s
            next_event = e

    parts: list[str] = []
    if next_event and next_start_dt:
        t_txt = _format_korean_time(next_start_dt)
        title = next_event.get("title") or "일정"
        where = next_event.get("location") or ""
        if where:
            route_times = get_route_times(origin=get_current_home_address(), destination=where)
            drive_min = int(route_times.get("driving") or 30)
            dep_iso, dep_korean = calculate_departure_time(next_event["start_at"], commute_minutes=drive_min, prep_minutes=12)
            dep_dt = _safe_iso_parse(dep_iso)
            if dep_dt and dep_dt <= now:
                parts.append(f"오늘 {t_txt}에 '{title}' 일정이 {where}에서 있어요. 출발 시간이 이미 가까워졌으니 바로 움직이세요.")
            elif dep_korean:
                parts.append(f"오늘 {t_txt}에 '{title}' 일정이 {where}에서 있고, {dep_korean}부터 준비하시면 좋아요.")
            else:
                parts.append(f"오늘 {t_txt}에 '{title}' 일정이 {where}에서 예정되어 있어요.")
        else:
            parts.append(f"오늘 {t_txt}에 '{title}' 일정이 예정되어 있어요.")

    parts.append("지갑, 휴대폰, 열쇠, 충전 상태를 한 번만 더 확인해 주세요.")
    parts.append("가스 밸브, 창문, 전기 제품도 같이 점검해 두면 마음이 편해져요.")
    weather_msg = get_weather_brief(hours_ahead=5)
    parts.append(weather_msg if weather_msg else "우산이나 보조 배터리도 챙겨 두면 좋아요.")
    return " ".join(parts)


def _handle_sleep_briefing(text: str) -> str:
    if USE_REMOTE_SERVER:
        try:
            from remote_server_client import RemoteServerClient
            payload = RemoteServerClient().briefing_sleep(user_id="default")
            briefing = str(payload.get("briefing") or "").strip()
            if briefing:
                return briefing
        except Exception:
            logger.debug("Remote sleep briefing unavailable", exc_info=True)

    tomorrow = now_local().date() + timedelta(days=1)
    events = list_events(
        start_date=f"{tomorrow.strftime('%Y-%m-%d')}T00:00:00",
        end_date=f"{tomorrow.strftime('%Y-%m-%d')}T23:59:59",
    )
    if not events:
        return "내일 이른 일정이 아직 안 보여서, 오늘은 평소 리듬대로 너무 늦지 않게 쉬는 쪽을 추천해요."

    next_event = next_start_dt = None
    for e in events:
        c = _safe_iso_parse(e.get("start_at"))
        if c and (next_start_dt is None or c < next_start_dt):
            next_start_dt = c
            next_event = e

    if not next_event or not next_start_dt:
        return "내일 일정 정보를 정리하는 중에 시간이 좀 꼬였어요. 조금 뒤에 다시 물어봐 주세요."

    location = str(next_event.get("location") or "").strip()
    route_times = get_route_times(origin=get_current_home_address(), destination=location)
    commute_min = int(route_times.get("driving") or 30)
    dep_iso, dep_korean = calculate_departure_time(next_event["start_at"], commute_minutes=commute_min, prep_minutes=15)
    dep_dt = _safe_iso_parse(dep_iso)
    bedtime_dt = dep_dt - timedelta(hours=7, minutes=30) if dep_dt else None
    title = next_event.get("title") or "일정"

    parts = [f"내일 가장 이른 일정은 {_format_korean_time(next_start_dt)}에 '{title}'이에요."]
    if bedtime_dt:
        parts.append(f"오늘은 {_format_korean_time(bedtime_dt)} 전후로 쉬는 흐름이 무난하고, {dep_korean}쯤 준비를 시작하면 좋아요.")
    if location:
        parts.append(f"장소는 {location}라서 내일 챙길 물건도 미리 꺼내 두면 좋아요.")
    parts.append("자기 전에 알람이랑 충전 상태만 한 번 더 확인해 주세요.")
    return " ".join(parts)


def _handle_replan_request(text: str) -> str:
    if USE_REMOTE_SERVER:
        try:
            from remote_server_client import RemoteServerClient
            payload = RemoteServerClient().replan_summary(user_id="default")
            summary = str(payload.get("summary") or "").strip()
            if summary:
                return summary
        except Exception:
            logger.debug("Remote replan summary unavailable", exc_info=True)

    snapshot = _build_local_today_briefing_snapshot()
    conflict_count = int(snapshot.get("conflict_count") or 0)
    overdue = int(snapshot.get("overdue_task_count") or 0)
    due_today = int(snapshot.get("due_today_count") or 0)

    parts: list[str] = []
    if conflict_count > 0:
        parts.append(f"지금 겹치는 일정이 {conflict_count}건 보여서 시간 충돌부터 푸는 게 좋아 보여요.")
    if overdue > 0:
        parts.append(f"마감이 지난 할 일은 {overdue}개라서 overdue 항목부터 먼저 정리하는 편이 좋아요.")
    elif due_today > 0:
        parts.append(f"오늘 안에 볼 할 일은 {due_today}개 정도예요.")

    next_event = snapshot.get("next_event")
    if isinstance(next_event, dict):
        start_dt = _safe_iso_parse(next_event.get("start_at"))
        if start_dt:
            parts.append(f"가장 가까운 일정은 {_format_korean_time(start_dt)}에 있어요.")

    return " ".join(parts) or "지금 일정 흐름은 크게 꼬여 보이진 않아요. 중요한 것 하나만 먼저 끝내고 나머지는 가볍게 분산하면 좋을 것 같아요."


def _handle_condition_check(text: str) -> str:
    sleep_hours: float | None = None
    m = re.search(r"(\d+(?:\.\d+)?)\s*시간", text)
    if m:
        try:
            sleep_hours = float(m.group(1))
        except Exception:
            pass

    today = now_local().strftime("%Y-%m-%d")
    events = list_events(start_date=f"{today}T00:00:00", end_date=f"{today}T23:59:59")
    focus_min = 0
    for e in events:
        if not _is_focus_work_title(e.get("title") or ""):
            continue
        try:
            dur = max(0, int((datetime.fromisoformat(e["end_at"]) - datetime.fromisoformat(e["start_at"])).total_seconds() / 60))
            focus_min += dur
        except Exception:
            continue

    focus_hours = focus_min / 60.0
    parts: list[str] = []
    if sleep_hours is not None:
        parts.append(f"어제 {sleep_hours:.1f}시간 정도 주무신 거로 이해했어요.")

    if focus_hours == 0:
        parts.append("오늘은 집중 작업 일정이 없어요. 무리하지 말고 가볍게 쉬어도 괜찮아요.")
    elif focus_hours <= 6:
        parts.append(f"오늘 집중 작업 시간은 약 {focus_hours:.1f}시간이에요. 컨디션 봐가면서 차분히 하시면 될 것 같아요.")
    elif focus_hours <= 10:
        parts.append(f"오늘 집중 작업이 약 {focus_hours:.1f}시간이라 꽤 긴 편이에요. 덜 중요한 건 내일로 미뤄도 괜찮아요.")
    else:
        parts.append(f"오늘 집중 작업이 약 {focus_hours:.1f}시간이라 빡빡해요. 일부는 줄이거나 중간중간 휴식을 꼭 넣어 주세요.")

    parts.append("어떤 걸 줄이거나 옮기면 좋을지 같이 보면서 고민해 줄게요.")
    return " ".join(parts)


def _format_relative_alarm_label(amount: int, unit: str) -> str:
    return f"{amount}{unit}"


def _build_relative_alarm_title(amount: int, unit: str) -> str:
    return f"{_format_relative_alarm_label(amount, unit)} 뒤 알람"


def _legacy_wake_title(text: str) -> str:
    if re.search(r"(학교|등교)", text):
        return "학교 가기"
    if "출근" in text or "회사" in text:
        return "출근"
    if "수업" in text:
        return "수업 가기"
    if "시험" in text:
        return "시험 준비"
    return "기상"


def _handle_relative_alarm(text: str) -> str:
    m = re.search(r"(\d+)\s*(분|시간)\s*(뒤|후|있다가|있다)", text)
    if not m:
        return "시간 표현을 한 번 더 말해 주세요. 예: 30분 뒤에 알람 맞춰줘"
    amount = int(m.group(1))
    unit = m.group(2)
    if amount <= 0:
        return "0분보다는 조금 뒤로 잡아야 해서요. 1분 이상으로 말씀해 주세요."
    if unit == "분" and amount > 24 * 60:
        return "분 단위가 너무 길어서요. 시간이나 날짜로 말씀해 주시면 더 정확하게 잡아드릴 수 있어요."
    if unit == "시간" and amount > 24 * 14:
        return "시간 단위가 너무 길어서요. 날짜나 구체적인 시각으로 말씀해 주시면 더 정확하게 잡아드릴게요."

    delta = timedelta(minutes=amount) if unit == "분" else timedelta(hours=amount)
    now = now_local()
    trigger_dt = now + delta
    add_alarm(
        user_id="default",
        trigger_at=trigger_dt.isoformat(timespec="seconds"),
        title=_build_relative_alarm_title(amount, unit),
        alarm_type="relative",
        delivery_mode="alarm" if "알람" in text else "notification",
        priority=1,
        source_text=text,
    )
    return f"{_format_relative_alarm_label(amount, unit)} 뒤인 {_format_alarm_datetime(trigger_dt, base=now)}에 알람으로 알려드릴게요."


def _handle_wake_recommend(text: str) -> str:
    base = now_local()
    if "모레" in text:
        base += timedelta(days=2)
    elif "내일" in text:
        base += timedelta(days=1)

    commute_minutes = 30
    m = re.search(r"(\d+)\s*분.*(걸려|거리|가는데)", text)
    if m:
        try:
            commute_minutes = int(m.group(1))
        except Exception:
            pass

    wake_time, first_event = recommend_wake_time(base, commute_minutes=commute_minutes, prep_minutes=40, buffer_minutes=10)
    if not wake_time or not first_event:
        return "그 날엔 아직 일정이 없어서 기상 시간 추천이 어렵네요. 일정 먼저 넣어 주시면 계산해 드릴게요."

    add_alarm(
        user_id="default",
        trigger_at=wake_time.isoformat(timespec="seconds"),
        title=_legacy_wake_title(text),
        alarm_type="wake_up",
        delivery_mode="alarm",
        priority=5,
        reason=text,
        source_text=text,
    )

    prev_day = base - timedelta(days=1)
    prev_str = prev_day.strftime("%Y-%m-%d")
    prev_events = list_events(start_date=f"{prev_str}T00:00:00", end_date=f"{prev_str}T23:59:59")
    last_end = None
    for e in prev_events:
        e_dt = _safe_iso_parse(e.get("end_at"))
        if e_dt and (last_end is None or e_dt > last_end):
            last_end = e_dt

    msg = generate_wake_message(wake_time, first_event, base) + " 그 시간에 깨워줄게요."
    if last_end:
        sleep_hours = (wake_time - last_end).total_seconds() / 3600.0
        if sleep_hours < 5:
            msg += f" 다만 예상 수면 시간이 약 {sleep_hours:.1f}시간이라 조금 부족할 수 있어요."
    return msg


def _handle_wake_up_at_time(text: str) -> str:
    base = now_local()
    if "모레" in text:
        base += timedelta(days=2)
    elif "내일" in text:
        base += timedelta(days=1)

    is_pm = bool(re.search(r"(오후|저녁|밤)\s*(\d{1,2})\s*시|(\d{1,2})\s*시\s*(오후|저녁|밤)", text))
    hour = minute = None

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
        return "몇 시에 깨울지 말해 줄래요? 예: 7시에 깨워줘, 오후 7시에 깨워줘"

    if minute is None:
        minute = 0

    if is_pm and 1 <= hour <= 11:
        hour += 12
    elif not is_pm and hour == 12:
        hour = 0

    now = now_local()
    wake_dt = base.replace(hour=hour % 24, minute=minute, second=0, microsecond=0)
    if not is_pm and 1 <= hour <= 11 and wake_dt <= now and base.date() == now.date():
        wake_dt = base.replace(hour=hour + 12, minute=minute, second=0, microsecond=0)
    if wake_dt <= now:
        wake_dt += timedelta(days=1)

    add_alarm(
        user_id="default",
        trigger_at=wake_dt.isoformat(timespec="seconds"),
        title=_legacy_wake_title(text),
        alarm_type="wake_up",
        delivery_mode="alarm",
        priority=5,
        reason=text,
        source_text=text,
    )
    return f"{_format_korean_time(wake_dt)}에 '{_legacy_wake_title(text)}' 알람으로 깨워줄게요."


def _handle_duplicate_events(text: str) -> str:
    today = now_local().strftime("%Y-%m-%d")
    events = list_events(start_date=f"{today}T00:00:00", end_date=f"{today}T23:59:59")
    if not events:
        return "오늘은 일정이 없어요."

    groups: dict[tuple, list[dict]] = defaultdict(list)
    for e in events:
        key = (e.get("title"), e.get("start_at"), e.get("end_at"), e.get("location"))
        groups[key].append(e)

    deleted: list[str] = []
    for items in groups.values():
        if len(items) >= 2:
            delete_event(items[0]["id"])
            deleted.append(items[0].get("title") or "일정")

    if not deleted:
        return "오늘은 중복된 일정이 없어요."
    titles_txt = ", ".join(f"'{t}'" for t in sorted(set(deleted)))
    return f"오늘 중복된 일정 중에서 {titles_txt}에서 각각 하나씩 정리해 뒀어요."


def _handle_now_time(text: str) -> str:
    return f"지금은 {_format_korean_time(now_local())}예요."


def _handle_weight_record(text: str) -> str:
    weight = None
    for pat in (
        r"몸무게\s*(\d+(?:\.\d+)?)\s*(?:키로|kg|킬로)?",
        r"(\d+(?:\.\d+)?)\s*(?:키로|kg|킬로)",
        r"(?:아침|저녁|낮)\s*(?:에)?\s*(\d+(?:\.\d+)?)\s*(?:키로|kg|킬로)?",
        r"(?:오늘)\s*(?:아침|저녁)?\s*(\d+(?:\.\d+)?)\s*(?:키로|kg|킬로)?",
    ):
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            try:
                weight = float(m.group(1))
                break
            except (ValueError, IndexError):
                continue
    if weight is None:
        return "몸무게를 잘 못 알아들었어요. '오늘 70키로야'처럼 말해 줄래요?"
    if not (20 <= weight <= 300):
        return "몸무게가 보통 범위 밖인 것 같아요. 다시 한 번 말해 줄래요?"
    now = now_local()
    add_weight_log(user_id="default", weight_kg=weight, recorded_at=now.isoformat(timespec="seconds"))
    return f"{_time_of_day_label(now)} 몸무게 {weight}kg로 저장해 뒀어요."


def _handle_weight_query(text: str) -> str:
    logs = get_today_weight_logs(user_id="default")
    if not logs:
        return "오늘은 아직 몸무게 기록이 없어요. 재보고 말해 주시면 저장해 줄게요."
    parts = []
    for row in logs:
        at = _safe_iso_parse(row.get("recorded_at"))
        if at:
            parts.append(f"{_time_of_day_label(at)} {row['weight_kg']}kg")
    return "오늘 기록: " + ", ".join(parts) + "." if parts else "오늘 몸무게 기록을 읽는 중 오류가 났어요."


def _handle_water_record(text: str) -> str:
    add_water_log(user_id="default")
    return "물 한 잔 기록해 뒀어요."


def _handle_water_query(text: str) -> str:
    n = get_today_water_count(user_id="default")
    if n == 0:
        return "오늘은 아직 물 기록이 없어요. 마시고 말해 주시면 기록할게요."
    return f"오늘 물 {n}잔 기록돼 있어요."


def _extract_weather_query_location(text: str) -> str | None:
    compact = re.sub(r"\s+", " ", text).strip()
    if any(t in compact for t in ("우리 집", "우리집", "집 기준", "집 날씨")):
        return None
    kw = re.search(r"(날씨|기온)", compact)
    if not kw:
        return None
    candidate = compact[:kw.start()].strip(" ,.?")
    if not candidate:
        return None
    candidate = re.sub(r"\d+\s*(분|시간)\s*(뒤|후)", " ", candidate)
    candidate = re.sub(r"(오늘|내일|모레|지금|현재|아침|오전|점심|오후|저녁|밤|새벽)", " ", candidate)
    candidate = re.sub(r"\s+", " ", candidate).strip(" ,.?")
    return None if candidate in {"", "날씨", "기온"} else candidate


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


def _extract_weather_horizon_hours(text: str) -> int:
    m = re.search(r"(\d+)\s*시간\s*(뒤|후)", text)
    if m:
        return max(1, int(m.group(1)))
    m = re.search(r"(\d+)\s*분\s*(뒤|후)", text)
    if m:
        minutes = int(m.group(1))
        return 0 if minutes < 45 else max(1, int((minutes + 59) // 60))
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


def _handle_weather_query(text: str) -> str:
    address = _extract_weather_query_location(text)
    hours_ahead = _extract_weather_horizon_hours(text)
    report = get_weather_report(hours_ahead=hours_ahead, address=address)
    address_label = address or get_current_home_address()
    if not report:
        return f"{address_label} 기준으로 날씨 정보를 가져오지 못했어요. 잠시 후에 다시 물어봐 줄래요?"
    return f"{report.get('address') or address_label} 기준으로 {report.get('summary') or ''}"


def _handle_set_home_location(text: str) -> str:
    m = re.search(r"(우리\s*집은|집\s*주소는|집은)\s*(.+)", text)
    if m:
        addr = m.group(2)
    else:
        parts = re.split(r"집은", text, maxsplit=1)
        addr = parts[1] if len(parts) == 2 else text

    addr = addr.strip()
    splitter = re.search(r"(현재|지금|오늘|내일|모레|날씨|기온)", addr)
    if splitter:
        addr = addr[:splitter.start()].strip()
    m_end = re.search(r"(야|이야)\s", addr)
    if m_end:
        addr = addr[:m_end.start()].strip()
    addr = re.sub(r"(야|이야|입니다|에요|예요)[.!?]*$", "", addr).strip()

    if not addr:
        return "집 위치를 잘 못 알아들었어요. '우리 집은 부천시 ○○동이야'처럼 말해 줄래요?"

    msg = set_home_from_address(addr)
    if "날씨" in text or "기온" in text:
        report = get_weather_report(hours_ahead=_extract_weather_horizon_hours(text))
        if report and report.get("summary"):
            msg += f" 그리고 {report['address']} 기준으로 {report['summary']}"
    return msg


def _handle_home_location_query(text: str) -> str:
    desc = describe_current_home_location()
    return desc or "아직 집 주소를 저장해 두지 않았어요. '우리 집은 ○○동이야'처럼 한 번만 알려주면 기억해 둘게요."


def _handle_transport_selection(text: str) -> str:
    transport = parse_transport_hint(text)
    if not transport:
        return "어떤 교통수단으로 가실 건가요? 도보, 차, 대중교통 중에 말씀해 주세요."

    now = now_local()
    today_str = now.strftime("%Y-%m-%d")
    events = list_events(start_date=now.isoformat(timespec="seconds"), end_date=f"{today_str}T23:59:59")
    if not events:
        return "오늘 남은 일정이 없어서 출발 시간 추천이 어렵네요."

    next_event = next_start_dt = None
    for e in events:
        s = _safe_iso_parse(e.get("start_at"))
        if s and s >= now and (next_start_dt is None or s < next_start_dt):
            next_start_dt = s
            next_event = e

    if not next_event or not next_start_dt:
        return "오늘 남은 일정이 없어서 출발 시간 추천이 어렵네요."

    route_times = get_route_times(origin=get_current_home_address(), destination=next_event.get("location") or "", user_text=text)
    commute_min = route_times.get(transport, 30)
    dep_iso, dep_korean = calculate_departure_time(next_event["start_at"], commute_minutes=commute_min, prep_minutes=10)
    if not dep_korean:
        return "출발 시간을 계산하는 중 문제가 생겼어요."

    title = next_event.get("title") or "일정"
    transport_name = {"walking": "도보", "driving": "차", "transit": "대중교통"}.get(transport, "그 교통수단")
    dep_dt = _safe_iso_parse(dep_iso)

    if dep_dt and dep_dt < now_local():
        return (
            f"지금 시간 기준으로는 {dep_korean}에 출발해야 하는데, 이미 지나서 약간 늦을 수 있어요. "
            "가능하면 빠르게 준비하거나 일정 시간을 조정해 보세요."
        )
    return (
        f"'{title}' 일정({_format_korean_time(next_start_dt)})까지 {transport_name}로 약 {commute_min}분 걸리니까, "
        f"{dep_korean}쯤 출발하시면 여유 있을 것 같아요."
    )


def _handle_greeting(text: str) -> str:
    now = now_local()
    hour = now.hour
    if 5 <= hour < 12:
        base = _get_guard_response("greeting_morning")
    elif 12 <= hour < 18:
        base = _get_guard_response("greeting_afternoon")
    elif 18 <= hour or hour < 2:
        base = _get_guard_response("greeting_evening")
    else:
        base = _get_guard_response("greeting_general")

    today_str = now.strftime("%Y-%m-%d")
    events = list_events(start_date=now.isoformat(timespec="seconds"), end_date=f"{today_str}T23:59:59")
    if events and len(events) >= 3:
        base += f" 참고로 오늘 남은 일정이 {len(events)}개나 있어요. 확인해 볼까요?"
    elif events:
        base += f" 오늘 남은 일정이 {len(events)}개 있어요."

    try:
        from routine_learner import RoutineLearner
        suggestion = RoutineLearner().get_suggestions_text()
        if suggestion:
            base += " " + suggestion
    except Exception:
        pass
    return base


def _handle_thanks(text: str) -> str:
    return _get_guard_response("thanks")


def _handle_bye(text: str) -> str:
    base = _get_guard_response("bye")
    if 22 <= now_local().hour or now_local().hour < 5:
        base += " 늦은 시간이니 푹 주무세요!"
    return base


def _handle_stressed(text: str) -> str:
    base = _get_guard_response("stressed")
    today = now_local().strftime("%Y-%m-%d")
    events = list_events(start_date=f"{today}T00:00:00", end_date=f"{today}T23:59:59")
    focus_min = 0
    for e in events:
        if _is_focus_work_title(e.get("title") or ""):
            try:
                dur = max(0, int((datetime.fromisoformat(e["end_at"]) - datetime.fromisoformat(e["start_at"])).total_seconds() / 60))
                focus_min += dur
            except Exception:
                continue
    if focus_min > 360:
        base += f" 오늘 집중 작업이 약 {focus_min // 60}시간이라 좀 많긴 해요. 덜 급한 건 내일로 미뤄도 괜찮아요."
    elif focus_min > 0:
        base += f" 오늘 집중 작업은 약 {focus_min // 60}시간 정도예요. 무리하지 않는 선에서 해봐요."
    return base


def _handle_happy(text: str) -> str:
    return _get_guard_response("happy")


def _handle_apologetic(text: str) -> str:
    return _get_guard_response("apologetic")


def _handle_confused(text: str) -> str:
    return _get_guard_response("confused")


def _handle_condition_manual(text: str) -> str:
    m = re.search(r"(\d+)\s*점", text)
    if not m:
        return "몇 점인지 말해 줄래요? 예: 오늘 컨디션 7점이야"
    score = int(m.group(1))
    if not (1 <= score <= 10):
        return "컨디션은 1~10점 사이로 말해 줄래요."
    from db.lifelog import add_journal
    mood = "happy" if score >= 8 else "neutral" if score >= 5 else "tired"
    add_journal(content=f"컨디션 {score}점 (수동 입력)", mood=mood, mood_score=score, tags="condition")
    if score >= 9:
        return f"컨디션 {score}점! 오늘 최상이네요. 기록해 뒀어요."
    if score >= 7:
        return f"컨디션 {score}점, 좋아요! 기록해 뒀어요."
    if score >= 5:
        return f"컨디션 {score}점이군요. 무리하지 말고 차근차근 해봐요."
    if score >= 3:
        return f"컨디션 {score}점, 좀 떨어졌네요. 중요한 것만 처리하고 쉬어요."
    return f"컨디션 {score}점… 오늘은 푹 쉬는 게 최우선이에요."


def _handle_sleep_manual(text: str) -> str:
    from db.sleep_log import start_sleep, end_sleep, get_open_session
    is_sleep = re.search(r"(방금\s*잠들었|자러\s*갈|잘게요?|취침|지금\s*잔다)", text)
    is_wake = re.search(r"(방금\s*일어났|지금\s*일어났|기상했|잠\s*깼|깨어났)", text)

    if is_sleep:
        start_sleep(note="수동 기록")
        return "취침 기록했어요. 잘 자요! 일어나면 말해 줄래요?"
    if is_wake:
        session = get_open_session()
        if session:
            mins = end_sleep(session["id"])
            if mins is not None:
                h, m = divmod(mins, 60)
                duration = f"{h}시간 {m}분" if h > 0 else f"{m}분"
                return f"기상 기록했어요. {duration} 주무셨네요. 오늘도 힘내요!"
            return "기상 기록했어요."
        return "진행 중인 수면 기록이 없어요. '방금 잠들었어'라고 말하면 다음부터 자동으로 기록할게요."
    return "잠들었어요, 또는 일어났어요 라고 말해 줄래요?"


# ── RULES 테이블 ────────────────────────────────────────────────────────────

RULES = [
    {"name": "greeting", "pattern": r"^(안녕|하이|헬로|반가워|뭐해|잘\s*지내|오랜만|좋은\s*아침|굿모닝)", "exclude": ("일정", "할일", "스케줄", "약속", "미팅", "회의"), "handler": _handle_greeting},
    {"name": "thanks", "pattern": r"(고마워|감사해|땡큐|thanks|감사합니다|고맙습니다|잘\s*됐어|덕분)", "handler": _handle_thanks},
    {"name": "bye", "pattern": r"(잘\s*가|바이|종료|나갈게|다음에|끝낼게|그만할게|잘\s*자)", "handler": _handle_bye},
    {"name": "stressed", "pattern": r"(짜증|빡쳐|열받|스트레스|미치겠|힘들어|지겨워|귀찮|싫어|짜증나|화나|답답)", "exclude": ("일정", "할일", "스케줄"), "handler": _handle_stressed},
    {"name": "happy", "pattern": r"(기분\s*좋|신나|행복|좋은\s*일|잘\s*됐|성공했|합격|붙었|기쁘|최고야|대박)", "exclude": ("일정", "할일", "스케줄"), "handler": _handle_happy},
    {"name": "apologetic", "pattern": r"(미안|죄송|잘못했|실수했|sorry|괜히)", "exclude": ("일정", "할일", "삭제"), "handler": _handle_apologetic},
    {"name": "confused", "pattern": r"(모르겠|헷갈|어떻게\s*해야|뭘\s*해야|어디서부터|감이\s*안|뭐부터)", "exclude": ("일정", "할일", "날씨"), "handler": _handle_confused},
    {"name": "now_time", "pattern": r"(지금|현재).*(몇시|시간)|몇시야|몇 시야", "handler": _handle_now_time},
    {"name": "weight_query", "pattern": r"(오늘\s*)?몸무게\s*(어때|얼마|알려|보여|확인)", "handler": _handle_weight_query},
    {"name": "weight_record", "pattern": r"(몸무게\s*\d|\d+\s*(키로|kg|킬로)|(아침|저녁|낮)\s*\d)", "handler": _handle_weight_record},
    {"name": "weather_query", "pattern": r"(오늘|지금).*(날씨|기온)|날씨(가|는|좀|어때|어떄| 어떠냐| 알려줘)|기온이", "exclude": ("우리집", "우리 집", "집은", "집 주소"), "handler": _handle_weather_query},
    {"name": "set_home_location", "pattern": r"(우리\s*집은|집\s*주소는|집은)", "handler": _handle_set_home_location},
    {"name": "home_location_query", "pattern": r"(우리\s*집.*어디|우리집이\s*어디|집이\s*어디|집\s*주소.*뭐였지|집\s*주소.*어디)", "handler": _handle_home_location_query},
    {"name": "daily_summary", "pattern": r"(오늘|어제|내일).*(정리|요약|리뷰|회고)|하루\s*(정리|요약|리뷰|회고)", "handler": _handle_daily_summary},
    {"name": "weekly_summary", "pattern": r"(이번\s*주|지난\s*주|이번주|지난주).*(정리|요약|리포트|리뷰|회고|알려줘|보여줘)", "handler": _handle_weekly_summary},
    {"name": "monthly_summary", "pattern": r"(이번\s*달|지난\s*달|이번달|지난달|이번\s*월|지난\s*월).*(정리|요약|리포트|리뷰|회고|알려줘|보여줘)", "handler": _handle_monthly_summary},
    {"name": "leave_home_checklist", "pattern": r"(외출|나갈|집\s*나가|출근|학교\s*가).*(준비|체크|점검|확인|브리핑|정리)|외출\s*준비|출발\s*브리핑", "handler": _handle_leave_home_checklist},
    {"name": "sleep_briefing", "pattern": r"(취침|자기\s*전|잘\s*시간|잠들기\s*전).*(브리핑|정리|체크)|내일.*(언제\s*자|몇\s*시.*자면)", "handler": _handle_sleep_briefing},
    {"name": "condition_check", "pattern": r"(너무\s*피곤|컨디션이\s*안좋|기운이\s*없|지쳤어|잠을\s*.*\s*시간|잠을\s*못잤)", "handler": _handle_condition_check},
    {"name": "replan_day", "pattern": r"(일정|할일|할\s*일|오늘).*(다시\s*짜|재조정|재정리|재배치)|겹치는\s*일정.*(정리|조정)|밀린\s*할\s*일.*(정리|배치)", "handler": _handle_replan_request},
    {"name": "duplicate_events_delete", "pattern": r"(중복|겹치).*(일정)", "handler": _handle_duplicate_events},
    {"name": "relative_alarm", "pattern": r"\d+\s*(분|시간)\s*(뒤|후|있다가|있다)", "handler": _handle_relative_alarm},
    {"name": "wake_up_at_time", "pattern": r"(\d{1,2})\s*시(\s*\d{1,2}\s*분?|\s*반)?\s*(에)?\s*깨워|깨워.*(\d{1,2})\s*시", "handler": _handle_wake_up_at_time},
    {"name": "wake_recommend", "pattern": r"(오늘|내일).*(깨워|기상|알람)", "handler": _handle_wake_recommend},
    {"name": "water_record", "pattern": r"물\s*(마셨어|마셔|한\s*잔\s*마셔)", "handler": _handle_water_record},
    {"name": "water_query", "pattern": r"(오늘\s*)?물\s*(몇\s*잔|얼마나)\s*(마셨어|드셨어)", "handler": _handle_water_query},
    {"name": "today_briefing", "pattern": r"(오늘|지금|아침).*(브리핑|체크)|브리핑.*(오늘|일정|알람|할일)", "handler": _handle_today_briefing},
    {"name": "today_events_simple", "pattern": r"(오늘|내일).*(일정|스케줄|약속|미팅|회의)", "exclude": ("브리핑", "요약", "정리", "삭제", "중복", "겹치"), "handler": _handle_today_events},
    {"name": "task_list", "pattern": r"(할일|할 일)", "handler": _handle_task_list},
    {"name": "transport_selection", "pattern": r"(차로|도보로|대중교통으로|지하철|버스).*(갈게|갈래|가|갈|타고)", "handler": _handle_transport_selection},
    {"name": "condition_manual", "pattern": r"(컨디션|기분|몸\s*상태).{0,10}\d+\s*점|\d+\s*점.{0,10}(컨디션|기분)", "exclude": ("일정", "할일"), "handler": _handle_condition_manual},
    {"name": "sleep_manual", "pattern": r"(방금\s*잠들었|자러\s*갈|잘게요?|취침|방금\s*일어났|지금\s*일어났|기상했|잠\s*깼|깨어났)", "handler": _handle_sleep_manual},
]


# ── 로컬 빠른 응답 ────────────────────────────────────────────────────────────

def _local_fast_response(user_text: str) -> str | None:
    """LLM 없이 로컬로 빠르게 응답 가능한 케이스 (RULES 기반)."""
    text = user_text.strip()
    if not text:
        return None
    for rule in RULES:
        if not re.search(rule["pattern"], text):
            continue
        excludes = rule.get("exclude", ())
        if excludes and any(k in text for k in excludes):
            continue
        try:
            result = rule["handler"](text)
            logger.info("Rule %s handled text=%r", rule["name"], text)
            return result
        except Exception as e:
            error_logger.exception("Rule %s failed: %s", rule["name"], e)
            return _get_guard_response("error")
    return None


def _enrich_response(answer: str, user_text: str) -> str:
    """GPT 또는 로컬 응답에 늦은 시간 경고를 자연스럽게 덧붙이는 후처리."""
    hour = now_local().hour
    if (0 <= hour < 5) and _needs_calendar_context(user_text):
        late_msg = random.choice(_GUARD_RESPONSES["late_night"])
        answer = answer.rstrip() + " " + late_msg
    return answer
