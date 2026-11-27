from __future__ import annotations

import json
import logging
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from openai import OpenAI

from aria_core.db.calendar import (
    add_alarm,
    get_event,
    list_pending_alarms,
    mark_alarm_escalation,
    mark_alarm_triggered,
)
from aria_core.db.bootstrap import init_db
from aria_core.runtime_config import data_dir
from aria_core.time_utils import APP_TIMEZONE, now_iso, now_local


def _env_flag(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


ARIA_TTS_BRIDGE_FALLBACK = _env_flag("ARIA_TTS_BRIDGE_FALLBACK", True)
ARIA_TTS_BRIDGE_TIMEOUT_SEC = float(os.getenv("ARIA_TTS_BRIDGE_TIMEOUT_SEC", "8"))
ARIA_TTS_BRIDGE_TOKEN = os.getenv("ARIA_TTS_BRIDGE_TOKEN", "").strip()
ARIA_TTS_BRIDGE_URL = os.getenv("ARIA_TTS_BRIDGE_URL", "").strip()
from aria_core.ai_policy import paid_ai_allowed
ARIA_ALLOW_PAID_AI = paid_ai_allowed()
TTS_ENABLED = _env_flag("TTS_ENABLED", True)
USE_LOCAL_TTS = _env_flag("USE_LOCAL_TTS", False)


def build_morning_wakeup_script(user_id: str = "default") -> str:
    try:
        from morning_script import build_morning_wakeup_script as desktop_builder

        return desktop_builder(user_id=user_id)
    except Exception:
        return "좋은 아침이에요. 일어날 시간입니다. 좋은 하루 되세요."


def get_wakeup_followup_scripts() -> list[str]:
    try:
        from morning_script import get_wakeup_followup_scripts as desktop_scripts

        return desktop_scripts()
    except Exception:
        return ["아직 일어나지 않았다면 이제 천천히 몸을 일으켜 주세요."]


def speak_tts(client: OpenAI | None, text: str) -> None:
    from tts_client import speak_tts as desktop_speak_tts

    desktop_speak_tts(client, text)

try:
    from aria_core.notifications.fcm import FCMSender as _FCMSender

    _fcm = _FCMSender()
    _HAS_FCM = True
except Exception:
    _fcm = None
    _HAS_FCM = False


logger = logging.getLogger("alarm_worker")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    log_dir = Path(os.getenv("ARIA_LOG_DIR", "").strip()) if os.getenv("ARIA_LOG_DIR", "").strip() else data_dir().parent / "logs"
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
    match = re.search(r"(\d+\s*(?:분|시간))\s*(?:뒤|후).*(?:알람|깨워)", title)
    if match:
        return f"{match.group(1)} 지났어요. 알람이에요."
    trigger_at = alarm.get("trigger_at") or ""
    try:
        when = _format_alarm_datetime(datetime.fromisoformat(trigger_at))
        return f"{when} 알람이에요."
    except Exception:
        return "설정한 시간이 되었어요. 알람이에요."


def _build_departure_reminder_message(alarm: dict) -> str:
    event = get_event(str(alarm.get("event_id") or "")) if alarm.get("event_id") else None
    if not event:
        title = alarm.get("title") or "외출 일정"
        return f"{title} 준비를 시작할 시간이에요. 지갑, 열쇠, 휴대폰을 한 번 더 확인해 주세요."

    title = event.get("title") or "일정"
    location = str(event.get("location") or "").strip()
    start_dt = None
    try:
        start_dt = datetime.fromisoformat(str(event.get("start_at") or ""))
    except Exception:
        start_dt = None

    parts = [f"이제 '{title}' 일정 준비를 시작할 시간이예요."]
    if start_dt:
        parts.append(f"일정 시작은 {_format_korean_time(start_dt)}예요.")
    if location:
        parts.append(f"장소는 {location}이니까 필요한 물건을 지금 챙겨 두면 좋아요.")
    parts.append("지갑, 열쇠, 휴대폰, 충전 상태를 마지막으로 확인해 주세요.")
    return " ".join(parts)


def _build_sleep_briefing_message(alarm: dict) -> str:
    event = get_event(str(alarm.get("event_id") or "")) if alarm.get("event_id") else None
    if not event:
        return "내일을 위해 이제는 천천히 쉬는 흐름으로 들어가면 좋겠어요. 충전 상태와 알람만 한 번 더 확인해 주세요."

    title = event.get("title") or "일정"
    location = str(event.get("location") or "").strip()
    start_dt = None
    try:
        start_dt = datetime.fromisoformat(str(event.get("start_at") or ""))
    except Exception:
        start_dt = None

    parts = []
    if start_dt:
        parts.append(f"내일 첫 일정은 {_format_alarm_datetime(start_dt)} '{title}'이에요.")
    else:
        parts.append(f"내일 '{title}' 일정이 있어요. 이제는 쉬는 흐름으로 들어가면 좋겠어요.")
    if location:
        parts.append(f"장소는 {location}예요.")
    parts.append("자기 전에 기기 충전, 기상 알람, 내일 챙길 물건만 가볍게 확인해 주세요.")
    return " ".join(parts)


def _build_alarm_message(alarm: dict) -> str:
    atype = (alarm.get("alarm_type") or "").strip()
    if atype == "medication_reminder":
        try:
            payload = json.loads(alarm.get("payload_json") or "{}")
            medicine = str(payload.get("medicine") or "약").strip()
            delay_label = str(payload.get("delay_label") or "설정한 시간").strip()
            return f"{medicine} 복용을 기록한 뒤 {delay_label}이 지났어요."
        except (TypeError, ValueError, AttributeError):
            return f"{alarm.get('title') or '복용 기록'} 알림 시간이 되었어요."
    if atype == "wake_up":
        return build_morning_wakeup_script(user_id=str(alarm.get("user_id") or "default"))
    if atype == "wake_up_follow":
        return random.choice(get_wakeup_followup_scripts())
    if atype == "relative":
        return _build_relative_alarm_message(alarm)
    if atype == "departure_reminder":
        return _build_departure_reminder_message(alarm)
    if atype == "sleep_briefing":
        return _build_sleep_briefing_message(alarm)
    if atype == "goal_nudge":
        from aria_core.goals.service import goal_id_from_alarm, goal_nudge_message
        from aria_core.db.goals import get_goal
        goal = get_goal(goal_id_from_alarm(alarm) or "", user_id=str(alarm.get("user_id") or "default"))
        return goal_nudge_message(goal or {"title": str(alarm.get("title") or "나를 위한 일").removeprefix("목표 확인:").removeprefix("꾸준히:").strip()})
    title = alarm.get("title") or "알람 시간입니다."
    trigger_at = alarm.get("trigger_at") or ""
    try:
        when = _format_alarm_datetime(datetime.fromisoformat(trigger_at))
        return f"{when} 알람이에요. {title}"
    except Exception:
        return f"알람이에요. {title}"


def _should_deliver_alarm_audio(alarm: dict) -> bool:
    from aria_core.notifications.routing import alarm_channels
    from aria_core.home_audio import home_audio_allowed
    if not home_audio_allowed(str(alarm.get("user_id") or "default")):return False
    return alarm_channels(alarm, "home")[0]


def _send_alarm_push(alarm: dict) -> bool:
    if not _HAS_FCM:
        return False
    try:
        return (_fcm.alarm_event(alarm) or 0) > 0
    except Exception as exc:
        logger.warning("Alarm push unavailable: %s", exc)
        return False


def deliver_alarm(alarm: dict, client=None) -> bool:
    """Use one channel; failed home audio can fall back to the phone."""
    from aria_core.home_audio import home_audio_allowed
    if _should_deliver_alarm_audio(alarm):
        if (_deliver_alarm_audio(client, _build_alarm_message(alarm))
                and home_audio_allowed(str(alarm.get("user_id") or "default"))):
            return True
    return _send_alarm_push(alarm)


def _deliver_via_tts_bridge(text: str) -> bool:
    if not ARIA_TTS_BRIDGE_URL:
        return False

    payload = json.dumps({"text": text}, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if ARIA_TTS_BRIDGE_TOKEN:
        headers["X-Aria-Bridge-Token"] = ARIA_TTS_BRIDGE_TOKEN

    req = urllib.request.Request(
        ARIA_TTS_BRIDGE_URL,
        data=payload,
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=ARIA_TTS_BRIDGE_TIMEOUT_SEC) as response:
            response.read()
            status = getattr(response, "status", 200)
        logger.info("Delivered alarm speech to TTS bridge. status=%s", status)
        return True
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        logger.error("TTS bridge HTTP error: status=%s body=%s", exc.code, body)
    except Exception as exc:
        logger.error("TTS bridge request failed: %s", exc)
    return False


def _deliver_alarm_audio(client: OpenAI | None, text: str) -> bool:
    from aria_core.home_audio import home_audio_allowed
    if not home_audio_allowed():return False
    if not TTS_ENABLED:
        return False

    if ARIA_TTS_BRIDGE_URL:
        if _deliver_via_tts_bridge(text):
            return True
        if not ARIA_TTS_BRIDGE_FALLBACK:
            logger.warning("TTS bridge delivery failed and local fallback is disabled.")
            return False
        logger.warning("TTS bridge delivery failed; falling back to direct TTS.")

    try:
        speak_tts(client, text)
        return True
    except Exception as exc:
        logger.error("Direct TTS playback failed: %s", exc)
        return False


def deliver_goal_checkin(alarm: dict, client=None) -> bool:
    from aria_core.db.goals import goal_delivery_slot
    from aria_core.goals.service import goal_id_from_alarm
    identity = goal_id_from_alarm(alarm)
    if not identity:
        return _deliver_goal_checkin(alarm, client)
    with goal_delivery_slot(identity) as claimed:
        return _deliver_goal_checkin(alarm, client) if claimed else False


def _deliver_goal_checkin(alarm: dict, client=None) -> bool:
    """One due check, deferred while away/quiet; never report progress for users."""
    from aria_core.db.calendar import get_alarm
    from aria_core.db.goals import get_goal, request_checkin, mark_reminder_delivered
    from aria_core.goals.service import goal_id_from_alarm, defer_goal_reminder
    from aria_core.db.home_mode import claim_goal_voice, get_home_mode
    from aria_core.notifications.routing import goal_channels
    from aria_core.db.connection import atomic
    from aria_core.goals import wake
    if wake.is_followup(alarm):
        return deliver_wake_check(alarm, client)
    owner = str(alarm.get("user_id") or "default")
    identity = goal_id_from_alarm(alarm)
    current = get_alarm(alarm["id"])
    goal = get_goal(identity, user_id=owner) if identity else None
    if (not current or current.get("is_triggered")
            or current.get("trigger_at") != alarm.get("trigger_at")
            or current["trigger_at"] > now_iso()):
        return False
    if not goal or goal.get("status") != "active" or not goal.get("reminder_enabled"):
        mark_alarm_triggered(alarm["id"])
        return False
    today = now_local().date()
    scheduled = goal.get("reminder_kind") == "scheduled"
    if goal.get("source_ref") == "daily-check:wake":
        from aria_core.db.daily_plan import has_wake_override
        if has_wake_override(owner, today.isoformat()):
            defer_goal_reminder(goal)
            return False
    if ((goal.get("starts_on") and today.isoformat() < goal["starts_on"])
            or (goal.get("ends_on") and today.isoformat() > goal["ends_on"])
            or (scheduled and datetime.fromisoformat(current["trigger_at"]) < now_local() - timedelta(minutes=5))):
        defer_goal_reminder(goal)
        return False
    weekdays = goal.get("reminder_weekdays") or []
    if (goal["practice_summary"]["today_status"]
            or str(goal.get("last_reminded_at") or "")[:10] == today.isoformat()
            or (weekdays and today.weekday() not in weekdays)):
        defer_goal_reminder(goal)
        return False
    request_checkin(identity, user_id=owner, requested_at=str(current["trigger_at"]))
    mode = goal.get("reminder_delivery_mode") or "notification"
    presence = get_home_mode(owner)
    if mode == "auto" and (
        current["trigger_at"][:10] != today.isoformat()
        or (presence["mode"] == "home" and str(presence.get("updated_at") or "") > current["trigger_at"])
    ):
        defer_goal_reminder(goal)
        return False
    wants_voice, wants_push = goal_channels(goal, presence["mode"])
    if scheduled and wants_voice:
        from aria_core.home_audio import home_audio_allowed
        voice_ready = home_audio_allowed(owner)
    else:
        voice_ready = claim_goal_voice(owner) if wants_voice else False
    if (mode == "home_voice" or (mode == "auto" and wants_voice)) and not voice_ready:
        return False
    spoken = False
    if voice_ready:
        from aria_core.home_audio import home_audio_allowed
        spoken = _deliver_alarm_audio(client, _build_alarm_message(current))
        if mode == "home_voice" and (not spoken or not home_audio_allowed(owner)):
            return False
        if mode == "auto" and not home_audio_allowed(owner):
            spoken = False
            wants_push = True
    pushed = False
    if wants_push:
        payload = json.loads(current.get("payload_json") or "{}")
        payload["message"] = _build_alarm_message(current)
        payload["recorded_on"] = today.isoformat()
        current["payload_json"] = json.dumps(payload, ensure_ascii=False)
        pushed = _send_alarm_push(current)
    if not (spoken or pushed):
        return False
    with atomic():
        mark_alarm_triggered(current["id"])
        mark_reminder_delivered(identity, delivered_at=now_iso())
        if spoken and goal.get("source_ref") == "daily-check:wake":
            wake.start(goal, current)
    return True


def _play_wake_check_chime() -> bool:
    try:
        from config import OUTPUT_DEVICE
        from desktop_platform import play_wake_ack
        return bool(play_wake_ack("chime", "", output_device=OUTPUT_DEVICE))
    except Exception:
        logger.warning("Wake check chime unavailable", exc_info=True)
        return False


def deliver_wake_check(alarm: dict, client=None) -> bool:
    """One gentle sentence; app check, voice check or snooze cancels playback."""
    from aria_core.goals import wake
    from aria_core.home_audio import playback_condition
    if not wake.current(alarm):
        wake.discard(alarm)
        return False
    if alarm["trigger_at"] > now_iso():
        return False
    if datetime.fromisoformat(alarm["trigger_at"]) < now_local() - timedelta(minutes=5):
        wake.advance(alarm)
        return False
    if not TTS_ENABLED:
        return False
    with playback_condition(lambda: wake.current(alarm) is not None):
        chimed = _play_wake_check_chime()
        if not wake.current(alarm):
            return False
        message = "일어날 시간이에요. 천천히 몸을 일으켜 주세요."
        spoken = _deliver_alarm_audio(client, message)
        if not (chimed or spoken):
            return False
    wake.advance(alarm)
    return True


def deliver_day_plan_wake(alarm: dict, client=None) -> bool:
    """Dated wake overrides share the checkbox cycle, without legacy escalation."""
    from aria_core.goals import wake
    from aria_core.db.goals import goal_delivery_slot
    from aria_core.db.calendar import get_alarm
    from aria_core.db.connection import atomic
    from aria_core.db.home_mode import get_home_mode
    from aria_core.home_audio import home_audio_allowed, playback_condition

    owner = str(alarm.get("user_id") or "default")
    goal = wake.wake_goal(owner)
    # This key also serializes simultaneous worker ticks when no practice exists.
    with goal_delivery_slot(str(goal["id"]) if goal else "day-plan-wake:" + owner) as claimed:
        if not claimed:
            return False

        def valid():
            row = get_alarm(alarm["id"])
            return (row and not row.get("is_triggered") and row.get("trigger_at") == alarm["trigger_at"]
                    and (not goal or not (wake.wake_goal(owner) or {}).get("practice_summary", {}).get("today_status")))

        if not valid():
            row = get_alarm(alarm["id"])
            if row and row.get("trigger_at") == alarm["trigger_at"]:
                mark_alarm_triggered(alarm["id"])
            return False
        if alarm["trigger_at"] > now_iso():
            return False
        presence = get_home_mode(owner)
        if (alarm["trigger_at"][:10] != now_local().date().isoformat()
                or datetime.fromisoformat(alarm["trigger_at"]) < now_local() - timedelta(minutes=5)
                or (presence["mode"] == "home" and str(presence.get("updated_at") or "") > alarm["trigger_at"])):
            mark_alarm_triggered(alarm["id"])
            return False
        spoken = False
        with playback_condition(valid):
            if _should_deliver_alarm_audio(alarm):
                spoken = _deliver_alarm_audio(client, _build_alarm_message(alarm)) and home_audio_allowed(owner)
        if not spoken and not _send_alarm_push(alarm):
            return False
        with atomic():
            if not valid():
                return False
            mark_alarm_triggered(alarm["id"])
            if spoken and goal:
                wake.start(goal, alarm, dated=True)
        return True


def run_loop(poll_interval: int = 10):
    api_key = os.getenv("OPENAI_API_KEY")
    client = OpenAI(api_key=api_key) if api_key and ARIA_ALLOW_PAID_AI else None
    bridge_enabled = bool(ARIA_TTS_BRIDGE_URL)

    if TTS_ENABLED and not bridge_enabled and not USE_LOCAL_TTS and client is None:
        logger.warning("Home TTS is unavailable; keeping the alarm worker running for mobile delivery.")

    init_db()

    logger.info(
        "Alarm worker started. interval=%s sec local_tts=%s bridge_tts=%s fallback=%s",
        poll_interval,
        USE_LOCAL_TTS,
        bridge_enabled,
        ARIA_TTS_BRIDGE_FALLBACK,
    )

    while True:
        try:
            current_iso = now_iso()
            pending = list_pending_alarms(current_iso)
            if pending:
                logger.info("Found %d pending alarms (<= %s)", len(pending), current_iso)
            for alarm in pending:
                if alarm.get("alarm_type")=="goal_nudge":
                    deliver_goal_checkin(alarm,client)
                    continue
                if alarm.get("alarm_type") == "wake_up" and str(alarm.get("dedupe_key") or "").startswith("day-plan:wake:"):
                    deliver_day_plan_wake(alarm, client)
                    continue
                atype = (alarm.get("alarm_type") or "").strip()
                logger.info("Trigger alarm id=%s type=%r title=%r", alarm["id"], atype, alarm.get("title"))
                try:
                    trigger_time = datetime.fromisoformat(alarm["trigger_at"])
                    if trigger_time.tzinfo is not None:
                        trigger_time = trigger_time.astimezone(APP_TIMEZONE).replace(tzinfo=None)
                except (ValueError, TypeError):
                    logger.warning("Skipping alarm with invalid trigger time: %s", alarm["id"])
                    mark_alarm_triggered(alarm["id"])
                    continue
                if (atype not in {"wake_up", "wake_up_follow"}
                        and trigger_time < now_local() - timedelta(minutes=5)):
                    mark_alarm_triggered(alarm["id"])
                    continue
                # A home switch must not replay reminders that became due outside.
                from aria_core.db.home_mode import get_home_mode
                presence = get_home_mode(str(alarm.get("user_id") or "default"))
                if (alarm.get("delivery_mode") in {"auto", "alarm"}
                        and presence["mode"] == "home"
                        and str(presence.get("updated_at") or "") > alarm["trigger_at"]):
                    mark_alarm_triggered(alarm["id"])
                    continue
                delivered = deliver_alarm(alarm, client)
                if not delivered:
                    # Keep transient failures retryable, but never dump stale alarms.
                    if trigger_time < now_local() - timedelta(minutes=5):
                        mark_alarm_triggered(alarm["id"])
                    continue

                if atype == "wake_up":
                    from aria_core.home_audio import home_audio_allowed
                    if not home_audio_allowed(str(alarm.get("user_id") or "default")):
                        mark_alarm_triggered(alarm["id"])
                        continue
                    # 카메라 감지 + 모닝 브리핑 연결
                    try:
                        from smart_alarm import handle_wake_up_alarm
                        wake_result = handle_wake_up_alarm(alarm, client=client)
                        logger.info("smart_alarm result: %s", wake_result)
                        # 일어난 게 확인되면 에스컬레이션 불필요
                        if wake_result == "briefing_started":
                            mark_alarm_triggered(alarm["id"])
                            continue
                    except Exception as exc:
                        logger.warning("smart_alarm unavailable, using default flow: %s", exc)

                    escalation_count = int(alarm.get("escalation_count") or 0)
                    done = mark_alarm_escalation(alarm["id"], current_iso, max_escalations=3)
                    if not done:
                        logger.info("wake_up alarm %s: scheduled 10-minute retry", alarm["id"])
                    if escalation_count == 0:
                        follow_at = (now_local() + timedelta(minutes=5)).isoformat(timespec="seconds")
                        add_alarm(
                            user_id=str(alarm.get("user_id") or "default"),
                            trigger_at=follow_at,
                            title="기상 재촉",
                            alarm_type="wake_up_follow",
                            delivery_mode="alarm",
                            priority=5,
                            reason=str(alarm.get("reason") or alarm.get("title") or "기상 알람 후속 재촉"),
                            source_text=str(alarm.get("source_text") or "wake_up_follow"),
                        )
                elif atype == "wake_up_follow":
                    mark_alarm_triggered(alarm["id"])
                else:
                    mark_alarm_triggered(alarm["id"])
            time.sleep(poll_interval)
        except KeyboardInterrupt:
            logger.info("Alarm worker stopped by KeyboardInterrupt")
            break
        except Exception as exc:
            logger.exception("Alarm worker loop error: %s", exc)
            time.sleep(poll_interval)


if __name__ == "__main__":
    run_loop()
