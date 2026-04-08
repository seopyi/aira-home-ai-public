"""
알람 스케줄러 - 별도 프로세스로 실행

실행: python alarm_worker.py

- alarms 테이블에서 trigger_at <= now AND is_triggered = 0 인 것들을 찾아
  TTS로 멘트를 말해주고 is_triggered = 1 로 업데이트.
"""

from __future__ import annotations

import logging
import os
import random
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from openai import OpenAI

from config import TTS_ENABLED
from db.calendar import add_alarm, list_pending_alarms, mark_alarm_triggered, mark_alarm_escalation
from init_db import init_db
from morning_script import build_morning_wakeup_script, get_wakeup_followup_scripts
from time_utils import now_iso, now_local
from voice_assistant import speak_tts

# FCM 푸시 (선택적 - firebase-admin 미설치 시 자동 비활성화)
try:
    from fcm_sender import FCMSender as _FCMSender
    _fcm = _FCMSender()
    _HAS_FCM = True
except Exception:
    _fcm = None
    _HAS_FCM = False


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


def _format_korean_time(dt: datetime) -> str:
    hour = dt.hour
    minute = dt.minute
    period = "오전" if hour < 12 else "오후"
    hour12 = hour % 12 or 12
    if minute == 0:
        return f"{period} {hour12}시"
    return f"{period} {hour12}시 {minute}분"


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


def _build_relative_alarm_message(alarm: dict) -> str:
    title = (alarm.get("title") or "").strip()
    match = re.search(r"(\d+\s*(?:분|시간))\s*뒤 알람", title)
    if match:
        return f"{match.group(1)} 지났어요. 알람이에요."
    trigger_at = alarm.get("trigger_at") or ""
    try:
        when = _format_alarm_datetime(datetime.fromisoformat(trigger_at))
        return f"{when} 알람이에요."
    except Exception:
        return "설정한 시간이 되었어요. 알람이에요."


def _build_alarm_message(alarm: dict) -> str:
    """알람 DB 레코드 기반으로 기본 멘트 생성"""
    atype = (alarm.get("alarm_type") or "").strip()
    if atype == "wake_up":
        return build_morning_wakeup_script(user_id="default")
    if atype == "wake_up_follow":
        return random.choice(get_wakeup_followup_scripts())
    if atype == "relative":
        return _build_relative_alarm_message(alarm)
    title = alarm.get("title") or "알람 시간입니다."
    trigger_at = alarm.get("trigger_at") or ""
    try:
        when = _format_alarm_datetime(datetime.fromisoformat(trigger_at))
        return f"{when} 알람이에요. {title}"
    except Exception:
        return f"알람이에요. {title}"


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
            current_iso = now_iso()
            pending = list_pending_alarms(current_iso)
            if pending:
                logger.info("Found %d pending alarms (<= %s)", len(pending), current_iso)
            for alarm in pending:
                msg = _build_alarm_message(alarm)
                atype = (alarm.get("alarm_type") or "").strip()
                logger.info("Trigger alarm id=%s type=%r title=%r", alarm["id"], atype, alarm.get("title"))
                if TTS_ENABLED:
                    try:
                        speak_tts(client, msg)
                    except Exception as e:
                        logger.error("TTS 실패: %s", e)
                # FCM 푸시 발송 (TTS와 병행)
                if _HAS_FCM:
                    try:
                        if atype == "wake_up":
                            _fcm.wake_up_alarm(alarm_id=alarm["id"])
                        else:
                            _fcm.alarm(
                                alarm_title=alarm.get("title") or "알람",
                                alarm_id=alarm["id"],
                            )
                    except Exception as fe:
                        logger.warning("FCM 발송 실패: %s", fe)

                if atype == "wake_up":
                    esc = int(alarm.get("escalation_count") or 0)
                    done = mark_alarm_escalation(alarm["id"], current_iso, max_escalations=3)
                    if not done:
                        logger.info("wake_up 알람 %s: 10분 후 재울림 예정 (escalation)", alarm["id"])
                    # 첫 울림일 때만 5분 후 재촉 (카메라로 기상 감지 안 됐을 때 한 번 더)
                    if esc == 0:
                        follow_at = (now_local() + timedelta(minutes=5)).isoformat(timespec="seconds")
                        add_alarm(
                            user_id="default",
                            trigger_at=follow_at,
                            title="기상 재촉",
                            alarm_type="wake_up_follow",
                        )
                elif atype == "wake_up_follow":
                    mark_alarm_triggered(alarm["id"])
                else:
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
