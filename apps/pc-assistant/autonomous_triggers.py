"""
자율 트리거 — 사용자가 말하지 않아도 ARIA가 먼저 말하는 상황들.

트리거 종류:
  WeatherDepartureTrigger   비/눈 예보 + 외출 일정 → 우산 알림
  LateNightReminderTrigger  밤 11시 이후 + 내일 이른 일정 → 수면 권유
  HydrationNudgeTrigger     수분 기록 기반 개인화 넛지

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


def _deliver(text: str, client=None) -> None:
    """TTS + FCM 동시 발송"""
    try:
        from tts_client import speak_tts
        speak_tts(client, text)
    except Exception as exc:
        logger.error("TTS delivery failed: %s", exc)
    try:
        from fcm_sender import FCMSender
        FCMSender().send_notification(title="ARIA", body=text)
    except Exception:
        pass


# ── 트리거 1: 비·눈 예보 + 외출 일정 ──────────────────────────────────────

def _check_weather_departure(client=None) -> None:
    """
    앞으로 3시간 내 위치가 있는 일정이 있고,
    오늘 비 또는 눈 예보가 있으면 우산 알림.
    """
    key = "weather_departure"
    if _already_fired(key):
        return

    try:
        from db.calendar import list_events
        now = now_local()
        start = now.isoformat(timespec="seconds")
        end = (now + timedelta(hours=3)).isoformat(timespec="seconds")
        events = list_events(start_date=start, end_date=end) or []
        outdoor_events = [e for e in events if e.get("location")]
        if not outdoor_events:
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

    rain_keywords = ("비", "눈", "강수", "소나기", "우박")
    if not any(k in brief for k in rain_keywords):
        return

    event = outdoor_events[0]
    title = event.get("title") or "일정"
    location = event.get("location") or ""

    msg = f"오늘 날씨에 비가 예보돼 있어요."
    if location:
        msg += f" '{title}' 일정에 {location}으로 가실 때 우산 꼭 챙기세요."
    else:
        msg += f" '{title}' 일정 전에 우산 확인해 주세요."

    logger.info("WeatherDeparture trigger fired: %r", msg)
    _mark_fired(key)
    _deliver(msg, client)


# ── 트리거 2: 늦은 밤 + 내일 이른 일정 ────────────────────────────────────

def _check_late_night_reminder(client=None) -> None:
    """
    밤 11시~새벽 1시 사이, 내일 오전 10시 전 일정이 있으면
    수면 권유 메시지. 단, 너무 잔소리스럽지 않게 하루 1회.
    """
    key = "late_night"
    if _already_fired(key):
        return

    now = now_local()
    hour = now.hour
    if not (23 <= hour or hour <= 1):  # 23시~01시만
        return

    try:
        from db.calendar import list_events
        tomorrow = (now + timedelta(days=1)).strftime("%Y-%m-%d")
        start = f"{tomorrow}T00:00:00"
        end = f"{tomorrow}T10:00:00"
        events = list_events(start_date=start, end_date=end) or []
        if not events:
            return
        first = events[0]
    except Exception as exc:
        logger.debug("Event query failed: %s", exc)
        return

    title = first.get("title") or "일정"
    try:
        start_dt = datetime.fromisoformat(first["start_at"])
        time_str = f"오전 {start_dt.hour}시" if start_dt.hour < 12 else f"오후 {start_dt.hour - 12}시"
    except Exception:
        time_str = "이른 시간"

    msg = (
        f"내일 {time_str}에 '{title}' 일정이 있어요. "
        "지금 주무시면 충분히 쉬실 수 있을 것 같아요. 잘 주무세요."
    )

    logger.info("LateNight trigger fired: %r", msg)
    _mark_fired(key)
    _deliver(msg, client)


# ── 트리거 3: 수분 섭취 넛지 (개인 패턴 기반) ──────────────────────────────

def _check_hydration_nudge(client=None) -> None:
    """
    오늘 물 기록이 개인 평균 대비 현저히 적고,
    오후 1~6시 사이이며 아직 넛지 안 했으면 알림.
    """
    key = "hydration"
    if _already_fired(key):
        return

    now = now_local()
    if not (13 <= now.hour <= 18):  # 오후 1~6시만
        return

    try:
        from db.calendar import get_today_water_count
        from db.user_patterns import get_avg_daily_water
        today_count = get_today_water_count()
        avg = get_avg_daily_water()
    except Exception as exc:
        logger.debug("Hydration check failed: %s", exc)
        return

    # 평균이 없으면 기본값 4잔 기준
    target = avg if avg else 4.0
    # 오후 기준으로 하루치의 절반 이상 마셨어야 함
    half_target = target * 0.4
    if today_count >= half_target:
        return

    msg = f"오늘 물을 {today_count}잔 드셨어요. 조금 적은 것 같으니 한 잔 마시는 건 어때요?"
    logger.info("Hydration nudge fired: today=%d avg=%.1f", today_count, target)
    _mark_fired(key)
    _deliver(msg, client)


# ── 메인 루프 ──────────────────────────────────────────────────────────────

def run_loop(client=None, poll_interval: int = 600) -> None:
    """
    자율 트리거 폴링 루프 (기본 10분마다).
    voice_assistant.py 시작 시 daemon 스레드로 실행.
    """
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
