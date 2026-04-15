"""
자율 트리거 — 사용자가 말하지 않아도 ARIA가 먼저 말하는 상황들.

트리거 종류:
  weather_departure   비/눈 예보 + 외출 일정 → 날씨 알림
  late_night          밤 11시 이후 + 내일 이른 일정 → 수면 권유
  hydration           수분 기록 기반 개인화 넛지

설계 원칙:
- 사용자가 ARIA에 직접 저장한 데이터(일정·수면기록·수분기록)만 사용
- 위치 추적, 대화 내용 분석 없음
- 메시지는 짧고 부드럽게, 강요 없이
- 같은 트리거는 하루 1회 이하 발동
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta

from time_utils import now_local
from tts_client import deliver_alert

logger = logging.getLogger("autonomous_triggers")

# 중복 발동 방지 캐시 {trigger_key: date}
_fired_today: dict[str, str] = {}
_fired_lock = threading.Lock()


def _already_fired(key: str) -> bool:
    today = now_local().strftime("%Y-%m-%d")
    with _fired_lock:
        return _fired_today.get(key) == today


def _mark_fired(key: str) -> None:
    today = now_local().strftime("%Y-%m-%d")
    with _fired_lock:
        _fired_today[key] = today


def _korean_time(dt: datetime) -> str:
    from intent_handlers import _format_korean_time
    return _format_korean_time(dt)


# ── 트리거 1: 비·눈 예보 + 외출 일정 ──────────────────────────────────────

def _check_weather_departure(client=None) -> None:
    """앞으로 3시간 내 위치 있는 일정 + 비/눈 예보 → 날씨 알림."""
    key = "weather_departure"
    if _already_fired(key):
        return

    try:
        from db.calendar import list_events
        now = now_local()
        events = list_events(
            start_date=now.isoformat(timespec="seconds"),
            end_date=(now + timedelta(hours=3)).isoformat(timespec="seconds"),
        ) or []
        outdoor = [e for e in events if e.get("location")]
        if not outdoor:
            return
    except Exception as exc:
        logger.debug("Event query failed: %s", exc)
        return

    try:
        from weather_client import get_weather_brief
        brief = get_weather_brief()
    except Exception as exc:
        logger.debug("Weather fetch failed: %s", exc)
        return

    is_rain = any(k in brief for k in ("비", "강수", "소나기", "우박"))
    is_snow = any(k in brief for k in ("눈", "설"))
    if not (is_rain or is_snow):
        return

    event = outdoor[0]
    title = event.get("title") or "일정"
    location = (event.get("location") or "").strip()

    if is_snow:
        weather_word = "눈이 올 것 같아요"
        tip = "미끄러울 수 있으니 조심하세요."
    else:
        weather_word = "비가 올 것 같아요"
        tip = "우산 꼭 챙기세요."

    if location:
        msg = f"오늘 {weather_word}. '{title}' 일정에 {location}으로 가실 때 {tip}"
    else:
        msg = f"오늘 {weather_word}. '{title}' 일정 전에 {tip}"

    logger.info("WeatherDeparture trigger fired: %r", msg)
    _mark_fired(key)
    deliver_alert(msg, client)


# ── 트리거 2: 늦은 밤 + 내일 이른 일정 ────────────────────────────────────

def _check_late_night_reminder(client=None) -> None:
    """밤 11시~새벽 1시 + 내일 오전 10시 전 일정 → 수면 권유."""
    key = "late_night"
    if _already_fired(key):
        return

    hour = now_local().hour
    if not (hour >= 23 or hour <= 1):
        return

    try:
        from db.calendar import list_events
        tomorrow = (now_local() + timedelta(days=1)).strftime("%Y-%m-%d")
        events = list_events(
            start_date=f"{tomorrow}T00:00:00",
            end_date=f"{tomorrow}T10:00:00",
        ) or []
        if not events:
            return
        first = events[0]
    except Exception as exc:
        logger.debug("Event query failed: %s", exc)
        return

    title = first.get("title") or "일정"
    try:
        time_str = _korean_time(datetime.fromisoformat(first["start_at"]))
    except Exception:
        time_str = "이른 시간"

    msg = (
        f"내일 {time_str}에 '{title}' 일정이 있어요. "
        "지금 주무시면 충분히 쉬실 수 있을 것 같아요. 잘 주무세요."
    )

    logger.info("LateNight trigger fired: %r", msg)
    _mark_fired(key)
    deliver_alert(msg, client)


# ── 트리거 3: 수분 섭취 넛지 (개인 패턴 기반) ──────────────────────────────

def _check_hydration_nudge(client=None) -> None:
    """오후 1~6시, 오늘 수분이 개인 평균 40% 미만이면 넛지."""
    key = "hydration"
    if _already_fired(key):
        return

    if not (13 <= now_local().hour <= 18):
        return

    try:
        from db.calendar import get_today_water_count
        from db.user_patterns import get_avg_daily_water
        today_count = get_today_water_count()
        avg = get_avg_daily_water() or 4.0
    except Exception as exc:
        logger.debug("Hydration check failed: %s", exc)
        return

    if today_count >= avg * 0.4:
        return

    msg = f"오늘 물을 {today_count}잔 드셨어요. 조금 적은 것 같으니 한 잔 마시는 건 어때요?"
    logger.info("Hydration nudge fired: today=%d avg=%.1f", today_count, avg)
    _mark_fired(key)
    deliver_alert(msg, client)


# ── 메인 루프 ──────────────────────────────────────────────────────────────

def run_loop(client=None, poll_interval: int = 600) -> None:
    """자율 트리거 폴링 루프 (기본 10분마다)."""
    logger.info("Autonomous trigger loop started. interval=%ds", poll_interval)
    while True:
        try:
            _check_weather_departure(client)
            _check_late_night_reminder(client)
            _check_hydration_nudge(client)
        except Exception as exc:
            logger.exception("Trigger loop error: %s", exc)
        time.sleep(poll_interval)


def start_trigger_thread(client=None, poll_interval: int = 600) -> threading.Thread:
    t = threading.Thread(
        target=run_loop,
        kwargs={"client": client, "poll_interval": poll_interval},
        daemon=True,
        name="autonomous-triggers",
    )
    t.start()
    logger.info("Autonomous trigger thread started.")
    return t
