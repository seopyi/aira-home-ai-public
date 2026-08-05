"""
이벤트 알림 동기화 루프 - 별도 스레드 또는 프로세스로 실행

기능:
- 30분 전 / 10분 전 일정 사전 알림을 alarms 테이블에 동기화
- 실제 발송은 alarm_worker.py가 delivery_mode/payload 기준으로 담당
- 예전 event_reminder 직접 FCM 발송 경로의 호환 진입점

실행 방법:
  단독: python event_reminder.py
  통합: from event_reminder import start_reminder_thread; start_reminder_thread()
"""
from __future__ import annotations

import logging
import sys
import threading
import time
from pathlib import Path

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

def run_loop(poll_interval: int = 60) -> None:
    """일정 사전 알림 동기화 루프."""
    logger.info("Event reminder sync started. interval=%ds", poll_interval)

    while True:
        try:
            from alarm_service import sync_schedule_reminders_for_range
            count = sync_schedule_reminders_for_range(days=14)
            logger.info("Schedule reminder sync complete. active_reminders=%d", count)

        except KeyboardInterrupt:
            logger.info("Event reminder sync stopped by KeyboardInterrupt")
            break
        except Exception as e:
            logger.exception("Event reminder sync error: %s", e)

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
