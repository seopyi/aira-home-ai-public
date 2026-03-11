"""
알람 스케줄러 - 별도 프로세스로 실행

실행: python alarm_worker.py

- alarms 테이블에서 trigger_at <= now AND is_triggered = 0 인 것들을 찾아
  TTS로 멘트를 말해주고 is_triggered = 1 로 업데이트.
"""

from __future__ import annotations

import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from openai import OpenAI

from config import TTS_ENABLED
from db.calendar import list_pending_alarms, mark_alarm_triggered
from init_db import init_db
from voice_assistant import speak_tts


logger = logging.getLogger("alarm_worker")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    log_dir = Path(__file__).parent / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")

    fh = logging.FileHandler(log_dir / "alarms.log", encoding="utf-8")
    fh.setFormatter(fmt)
    fh.setLevel(logging.INFO)

    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    sh.setLevel(logging.INFO)

    logger.addHandler(fh)
    logger.addHandler(sh)


def _build_alarm_message(alarm: dict) -> str:
    """알람 DB 레코드 기반으로 기본 멘트 생성"""
    title = alarm.get("title") or "알람 시간입니다."
    t = alarm.get("trigger_at") or ""
    when = t.replace("T", " ")[:16]
    return f"{when} 알람입니다. {title}"


def run_loop(poll_interval: int = 10):
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        logger.error("OPENAI_API_KEY가 설정되어 있지 않습니다.")
        return

    init_db()
    client = OpenAI(api_key=api_key)

    logger.info("Alarm worker started. interval=%s sec", poll_interval)

    while True:
        try:
            now_iso = datetime.now().isoformat(timespec="seconds")
            pending = list_pending_alarms(now_iso)
            if pending:
                logger.info("Found %d pending alarms (<= %s)", len(pending), now_iso)
            for alarm in pending:
                msg = _build_alarm_message(alarm)
                logger.info("Trigger alarm id=%s title=%r", alarm["id"], alarm.get("title"))
                if TTS_ENABLED:
                    try:
                        speak_tts(client, msg)
                    except Exception as e:
                        logger.error("TTS 실패: %s", e)
                mark_alarm_triggered(alarm["id"])
            time.sleep(poll_interval)
        except KeyboardInterrupt:
            logger.info("Alarm worker stopped by KeyboardInterrupt")
            break
        except Exception as e:
            logger.exception("Alarm worker loop error: %s", e)
            time.sleep(poll_interval)


if __name__ == "__main__":
    run_loop()

