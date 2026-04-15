"""
선제적 음성 알림 (중요 일정 priority >= 4)

카메라 없으면: 30분 전, 10분 전 음성 알림만
카메라 있으면: 상태 보고 맞춤 알림
  - SITTING/STANDING → "30분 후 미팅인데, 준비됐어요?"
  - SLEEPING         → 먼저 깨우고 알림
  - AWAY             → FCM 푸시로 폰에 알림

voice_assistant.py 시작 시 스레드로 실행:
  from proactive_alert import start_alert_thread
  start_alert_thread(client=openai_client)
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta

logger = logging.getLogger("proactive_alert")

# 중요도 기준 (1~5 중 4 이상만 음성 알림)
_MIN_PRIORITY = 4

# 알림 타이밍 (분 전)
_ALERT_MINUTES = [30, 10]

# 중복 알림 방지 캐시 {event_id: set(minutes_before)}
_sent: dict[str, set[int]] = {}
_sent_lock = threading.Lock()


# ── 카메라 상태 확인 ──────────────────────────────────────────────────────────

def _get_camera_state() -> str | None:
    """
    현재 카메라 상태 반환.
    'sleeping' | 'sitting' | 'standing' | 'away' | None (카메라 없음)
    """
    try:
        import cv2
        from behavior_analyzer import BehaviorAnalyzer, BehaviorState

        cap = cv2.VideoCapture(0)
        if not cap.isOpened():
            return None

        analyzer = BehaviorAnalyzer()
        states = []
        deadline = time.time() + 5  # 5초 샘플링

        while time.time() < deadline:
            ret, frame = cap.read()
            if not ret:
                break
            result = analyzer.process_frame(frame)
            states.append(result.state)

        cap.release()
        analyzer.release()

        if not states:
            return None

        from collections import Counter
        most_common = Counter(states).most_common(1)[0][0]

        mapping = {
            BehaviorState.SLEEPING: "sleeping",
            BehaviorState.SITTING: "sitting",
            BehaviorState.STANDING: "standing",
            BehaviorState.AWAY: "away",
        }
        return mapping.get(most_common)

    except Exception as exc:
        logger.debug("Camera unavailable: %s", exc)
        return None


# ── 알림 메시지 생성 ──────────────────────────────────────────────────────────

def _build_alert_message(event: dict, minutes_before: int, camera_state: str | None) -> str:
    title = event.get("title") or "일정"
    location = (event.get("location") or "").strip()

    # 카메라 없음 또는 기본 상태
    if camera_state in (None, "sitting", "standing"):
        if minutes_before == 30:
            msg = f"30분 후에 '{title}' 일정이 있어요."
            if camera_state in ("sitting", "standing"):
                msg += " 준비됐어요?"
        else:
            msg = f"이제 {minutes_before}분 남았어요. '{title}' 잊지 마세요."
        if location:
            msg += f" 장소는 {location}이에요."
        return msg

    # 자고 있음 → 깨우는 톤
    if camera_state == "sleeping":
        return (
            f"일어나세요! {minutes_before}분 후에 '{title}' 일정이 있어요. "
            "지금 준비 안 하면 늦어요."
        )

    # 자리 비움 → 짧게
    if camera_state == "away":
        return f"{minutes_before}분 후 '{title}' 일정이에요. 어디 계세요?"

    return f"{minutes_before}분 후 '{title}' 일정이에요."


# ── 알림 발송 ─────────────────────────────────────────────────────────────────

def _deliver(text: str, client=None) -> None:
    """TTS 또는 FCM으로 알림 발송"""
    try:
        from tts_client import speak_tts
        speak_tts(client, text)
    except Exception as exc:
        logger.error("TTS alert failed: %s", exc)

    # FCM 동시 발송 (폰에도 뜨도록)
    try:
        from fcm_sender import FCMSender
        FCMSender().send_notification(title="ARIA 알림", body=text)
    except Exception:
        pass


def _send_fcm_only(text: str) -> None:
    """카메라가 자리 비움 감지 시 FCM만 발송"""
    try:
        from fcm_sender import FCMSender
        FCMSender().send_notification(title="ARIA 알림", body=text)
        logger.info("FCM only alert sent (user away): %r", text)
    except Exception as exc:
        logger.warning("FCM send failed: %s", exc)


# ── 중요 일정 조회 ────────────────────────────────────────────────────────────

def _get_important_upcoming(within_minutes: int = 35) -> list[dict]:
    """priority >= _MIN_PRIORITY 인 upcoming 일정 반환"""
    try:
        from db.calendar import list_events
        now = datetime.now()
        start = now.isoformat(timespec="seconds")
        end = (now + timedelta(minutes=within_minutes)).isoformat(timespec="seconds")
        events = list_events(start_date=start, end_date=end) or []
        return [
            e for e in events
            if int(e.get("priority") or 1) >= _MIN_PRIORITY
            and not e.get("is_completed")
        ]
    except Exception as exc:
        logger.error("Event query failed: %s", exc)
        return []


def _already_sent(event_id: str, minutes_before: int) -> bool:
    with _sent_lock:
        return minutes_before in _sent.get(event_id, set())


def _mark_sent(event_id: str, minutes_before: int) -> None:
    with _sent_lock:
        _sent.setdefault(event_id, set()).add(minutes_before)


# ── 메인 루프 ─────────────────────────────────────────────────────────────────

def run_loop(client=None, poll_interval: int = 60) -> None:
    """
    중요 일정 선제적 알림 폴링 루프.
    poll_interval초마다 upcoming 중요 일정 확인.
    """
    logger.info(
        "Proactive alert started. min_priority=%d alert_at=%s min",
        _MIN_PRIORITY,
        _ALERT_MINUTES,
    )

    while True:
        try:
            now = datetime.now()

            for minutes_before in _ALERT_MINUTES:
                events = _get_important_upcoming(within_minutes=minutes_before + 2)

                for event in events:
                    event_id = str(event.get("id") or "")
                    if not event_id or _already_sent(event_id, minutes_before):
                        continue

                    # 실제 분 계산
                    try:
                        start_dt = datetime.fromisoformat(event["start_at"])
                        diff_min = (start_dt - now).total_seconds() / 60
                    except Exception:
                        continue

                    if not (minutes_before - 2 <= diff_min <= minutes_before + 2):
                        continue

                    _mark_sent(event_id, minutes_before)

                    # 카메라 상태 확인 (없어도 동작)
                    camera_state = _get_camera_state()
                    msg = _build_alert_message(event, minutes_before, camera_state)

                    logger.info(
                        "Proactive alert: %r %dmin before. camera=%s",
                        event.get("title"),
                        minutes_before,
                        camera_state,
                    )

                    # 자리 비움이면 FCM만, 나머지는 TTS + FCM
                    if camera_state == "away":
                        _send_fcm_only(msg)
                    else:
                        _deliver(msg, client)

        except Exception as exc:
            logger.exception("Proactive alert loop error: %s", exc)

        time.sleep(poll_interval)


def start_alert_thread(client=None, poll_interval: int = 60) -> threading.Thread:
    """백그라운드 스레드로 proactive alert 루프 시작"""
    t = threading.Thread(
        target=run_loop,
        kwargs={"client": client, "poll_interval": poll_interval},
        daemon=True,
        name="proactive-alert",
    )
    t.start()
    logger.info("Proactive alert thread started.")
    return t
