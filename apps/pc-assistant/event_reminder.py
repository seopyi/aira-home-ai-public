"""
이벤트 알림 스케줄러 - 별도 스레드 또는 프로세스로 실행

기능:
- 30분 전 / 10분 전 FCM 푸시 알림
- 이미 발송한 알림은 재발송하지 않음 (메모리 내 캐시)
- alarm_worker.py와 독립적으로 동작 (캘린더 이벤트 기반)

실행 방법:
  단독: python event_reminder.py
  통합: from event_reminder import start_reminder_thread; start_reminder_thread()
"""
from __future__ import annotations

import logging
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Set

logger = logging.getLogger("event_reminder")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    log_dir = Path(__file__).parent / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    fh = logging.FileHandler(log_dir / "event_reminder.log", encoding="utf-8")
    fh.setFormatter(fmt)
    fh.setLevel(logging.INFO)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    sh.setLevel(logging.INFO)
    logger.addHandler(fh)
    logger.addHandler(sh)

# FCM 초기화 (선택적)
try:
    from fcm_sender import FCMSender as _FCMSender
    _fcm = _FCMSender()
    _HAS_FCM = True
except Exception:
    _fcm = None
    _HAS_FCM = False

# 알림을 보낼 기준 시간 (분 단위) - 이벤트 시작 N분 전
REMIND_BEFORE_MINUTES = [30, 10]

# 이미 발송된 알림 캐시: "event_id:minutes_before" 형태
_sent_cache: Set[str] = set()
_cache_lock = threading.Lock()


def _get_upcoming_events(within_minutes: int = 35) -> list[dict]:
    """within_minutes 내에 시작하는 이벤트 목록 반환"""
    try:
        from db.calendar import list_events
        now = datetime.now()
        start = now.isoformat(timespec="seconds")
        end = (now + timedelta(minutes=within_minutes)).isoformat(timespec="seconds")
        events = list_events(start_date=start, end_date=end)
        return events or []
    except Exception as e:
        logger.error("이벤트 조회 실패: %s", e)
        return []


def _cache_key(event_id: str, minutes_before: int) -> str:
    return f"{event_id}:{minutes_before}"


def _already_sent(event_id: str, minutes_before: int) -> bool:
    with _cache_lock:
        return _cache_key(event_id, minutes_before) in _sent_cache


def _mark_sent(event_id: str, minutes_before: int) -> None:
    with _cache_lock:
        _sent_cache.add(_cache_key(event_id, minutes_before))


def _send_reminder(event: dict, minutes_before: int) -> None:
    """단일 이벤트에 대한 FCM 알림 발송"""
    title = event.get("title") or "일정"
    event_id = event.get("id", "")

    if _already_sent(event_id, minutes_before):
        return

    _mark_sent(event_id, minutes_before)
    logger.info("이벤트 알림 발송: '%s' %d분 전 (id=%s)", title, minutes_before, event_id)

    if _HAS_FCM:
        try:
            _fcm.event_reminder(event_title=title, minutes_before=minutes_before)
        except Exception as e:
            logger.warning("FCM 발송 실패: %s", e)
    else:
        logger.info("[FCM 없음] 알림: %d분 후 '%s' 일정", minutes_before, title)


def _prune_old_cache() -> None:
    """매 시간 캐시 정리 - 오늘 날짜 이전 항목 삭제 (메모리 누수 방지)"""
    # 간단하게: 캐시가 500개 초과하면 전체 초기화
    with _cache_lock:
        if len(_sent_cache) > 500:
            _sent_cache.clear()
            logger.info("알림 캐시 초기화 (크기 초과)")


def run_loop(poll_interval: int = 60) -> None:
    """이벤트 알림 폴링 루프 (메인 진입점)"""
    logger.info("Event reminder started. interval=%ds, remind_before=%s min",
                poll_interval, REMIND_BEFORE_MINUTES)

    prune_counter = 0

    while True:
        try:
            now = datetime.now()
            events = _get_upcoming_events(within_minutes=max(REMIND_BEFORE_MINUTES) + 5)

            for event in events:
                start_str = event.get("start_at") or event.get("start_time") or ""
                if not start_str:
                    continue
                try:
                    start_dt = datetime.fromisoformat(start_str.replace("Z", "+00:00"))
                    # timezone-aware → naive 변환
                    if start_dt.tzinfo is not None:
                        import datetime as _dt
                        start_dt = start_dt.replace(tzinfo=None)
                except ValueError:
                    continue

                diff_minutes = (start_dt - now).total_seconds() / 60

                for remind_before in REMIND_BEFORE_MINUTES:
                    # 발송 윈도우: remind_before±1분 이내
                    if abs(diff_minutes - remind_before) <= 1.0:
                        _send_reminder(event, remind_before)

            # 캐시 정리 (60번 폴링마다 = 1시간)
            prune_counter += 1
            if prune_counter >= 60:
                _prune_old_cache()
                prune_counter = 0

        except KeyboardInterrupt:
            logger.info("Event reminder stopped by KeyboardInterrupt")
            break
        except Exception as e:
            logger.exception("Event reminder loop error: %s", e)

        time.sleep(poll_interval)


def start_reminder_thread(poll_interval: int = 60) -> threading.Thread:
    """
    백그라운드 스레드로 이벤트 알림 루프 실행.
    voice_assistant.py 또는 web_app.py 시작 시 호출.
    """
    t = threading.Thread(target=run_loop, args=(poll_interval,), daemon=True, name="EventReminderThread")
    t.start()
    logger.info("Event reminder thread started (daemon)")
    return t


if __name__ == "__main__":
    run_loop()
