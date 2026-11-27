"""
Smart wake-up alarm flow.

alarm_worker.py calls this module when a wake-up alarm fires.

With camera:
  - quickly check whether the user is actually awake
  - if they are still sleeping, keep a background watcher running
  - start the morning briefing as soon as wakefulness is confirmed

Without camera:
  - keep the existing TTS wake-up flow
  - start the morning briefing after a short delay
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta

from config import RTSP_CAMERA_URL

logger = logging.getLogger("smart_alarm")

_CAMERA_CHECK_SECONDS = 8
_ALARM_SLEEP_CONFIRM_SECONDS = 4.0
_ALARM_WAKE_CONFIRM_SECONDS = 2.0
_WAKE_WATCH_POLL_SECONDS = 45
_WAKE_WATCH_TIMEOUT_MINUTES = 45

_WAKE_WATCHERS: set[str] = set()
_WAKE_COMPLETED: set[str] = set()
_WAKE_STATE_LOCK = threading.Lock()


def _resolve_camera_src():
    camera_src = RTSP_CAMERA_URL.strip() if isinstance(RTSP_CAMERA_URL, str) else RTSP_CAMERA_URL
    if camera_src in ("", None):
        return 0
    if isinstance(camera_src, str) and camera_src.isdigit():
        return int(camera_src)
    return camera_src


def _check_camera_state() -> str | None:
    """
    Fast camera-based wake check.
    Returns 'sleeping' | 'awake' | None when no camera is available.
    """
    cap = None
    analyzer = None
    try:
        import cv2
        from behavior_analyzer import BehaviorAnalyzer, BehaviorState

        cap = cv2.VideoCapture(_resolve_camera_src())
        if not cap.isOpened():
            return None

        # This check runs right after the alarm, so it needs much shorter
        # confirmation windows than the always-on behavior watcher.
        analyzer = BehaviorAnalyzer(
            sleep_confirm_seconds=_ALARM_SLEEP_CONFIRM_SECONDS,
            wake_confirm_seconds=_ALARM_WAKE_CONFIRM_SECONDS,
        )
        states: list[str] = []
        deadline = time.time() + _CAMERA_CHECK_SECONDS

        while time.time() < deadline:
            ret, frame = cap.read()
            if not ret:
                break
            result = analyzer.process_frame(frame)
            if result.state == BehaviorState.SLEEPING:
                states.append("sleeping")
            elif result.state in (BehaviorState.SITTING, BehaviorState.STANDING):
                states.append("awake")

        if not states:
            return None

        sleeping_ratio = states.count("sleeping") / len(states)
        return "sleeping" if sleeping_ratio >= 0.6 else "awake"
    except Exception as exc:
        logger.debug("Camera check unavailable: %s", exc)
        return None
    finally:
        if cap is not None:
            cap.release()
        if analyzer is not None:
            analyzer.release()


def _run_morning_briefing_async(client=None, user_id: str = "default") -> None:
    """Run the morning briefing in a background thread."""

    def _briefing():
        try:
            from morning_briefing import run_morning_briefing

            run_morning_briefing(client=client, use_tts=True, user_id=user_id)
        except Exception as exc:
            logger.error("Morning briefing failed: %s", exc)

    threading.Thread(target=_briefing, daemon=True).start()


def _claim_wake_completion(alarm_id: str) -> bool:
    with _WAKE_STATE_LOCK:
        if alarm_id in _WAKE_COMPLETED:
            return False
        _WAKE_COMPLETED.add(alarm_id)
        return True


def _clear_related_followups(alarm: dict) -> None:
    alarm_id = str(alarm.get("id") or "")
    trigger_at = str(alarm.get("trigger_at") or "")
    if not alarm_id or not trigger_at:
        return

    try:
        from db.calendar import list_alarms, mark_alarm_triggered

        trigger_dt = datetime.fromisoformat(trigger_at)
        followups = list_alarms(
            user_id=str(alarm.get("user_id") or "default"),
            start_date=trigger_dt.isoformat(timespec="seconds"),
            end_date=(trigger_dt + timedelta(minutes=12)).isoformat(timespec="seconds"),
            include_triggered=False,
            alarm_type="wake_up_follow",
        )
        for followup in followups:
            mark_alarm_triggered(followup["id"])
    except Exception as exc:
        logger.warning("Failed to clear wake follow-up alarms for %s: %s", alarm_id, exc)


def _complete_wake_flow(alarm: dict, client=None) -> None:
    alarm_id = str(alarm.get("id") or "")
    if alarm_id and not _claim_wake_completion(alarm_id):
        logger.info("wake_up alarm %s already completed; skipping duplicate wake flow.", alarm_id)
        return

    try:
        from db.calendar import mark_alarm_triggered

        if alarm_id:
            mark_alarm_triggered(alarm_id)
    except Exception as exc:
        logger.warning("Failed to mark wake_up alarm %s as triggered: %s", alarm_id, exc)

    _clear_related_followups(alarm)
    _run_morning_briefing_async(client, user_id=str(alarm.get("user_id") or "default"))


def _ensure_wake_watch_started(alarm: dict, client=None) -> None:
    alarm_id = str(alarm.get("id") or "")
    if not alarm_id:
        return

    with _WAKE_STATE_LOCK:
        if alarm_id in _WAKE_WATCHERS or alarm_id in _WAKE_COMPLETED:
            return
        _WAKE_WATCHERS.add(alarm_id)

    def _watch():
        try:
            logger.info("wake_up alarm %s: starting background wake watch.", alarm_id)
            watch_for_wake(
                lambda: _complete_wake_flow(alarm, client),
                client=client,
                poll_interval=_WAKE_WATCH_POLL_SECONDS,
                timeout_minutes=_WAKE_WATCH_TIMEOUT_MINUTES,
            )
        finally:
            with _WAKE_STATE_LOCK:
                _WAKE_WATCHERS.discard(alarm_id)

    threading.Thread(target=_watch, daemon=True).start()


def handle_wake_up_alarm(alarm: dict, client=None) -> str:
    """
    Called from alarm_worker.py for wake_up alarms.

    Returns
    -------
    'still_sleeping'  - camera says the user is still sleeping
    'briefing_started' - wakefulness confirmed and morning briefing started
    'no_camera'       - no camera available, fallback flow should continue
    """
    escalation_count = int(alarm.get("escalation_count") or 0)
    camera_state = _check_camera_state()

    if camera_state is None:
        logger.info("wake_up alarm: no camera. playing message and scheduling briefing.")

        def _delayed_briefing():
            time.sleep(30)
            _run_morning_briefing_async(client, user_id=str(alarm.get("user_id") or "default"))

        threading.Thread(target=_delayed_briefing, daemon=True).start()
        return "no_camera"

    if camera_state == "sleeping":
        _ensure_wake_watch_started(alarm, client)
        logger.info(
            "wake_up alarm: user still sleeping (escalation=%d). "
            "letting alarm_worker handle retry.",
            escalation_count,
        )
        return "still_sleeping"

    logger.info("wake_up alarm: user is awake! starting morning briefing.")
    _complete_wake_flow(alarm, client)
    return "briefing_started"


def watch_for_wake(
    on_wake_callback,
    client=None,
    poll_interval: int = 30,
    timeout_minutes: int = 60,
) -> bool:
    """
    Keep polling until wakefulness is confirmed or the timeout is reached.
    Returns True only when awake was confirmed and the callback ran.
    """
    del client  # maintained for compatibility with existing call sites
    deadline = time.time() + timeout_minutes * 60

    while time.time() < deadline:
        state = _check_camera_state()
        if state is None:
            logger.info("watch_for_wake: no camera, stopping watcher.")
            return False
        if state == "awake":
            logger.info("watch_for_wake: awake detected! firing callback.")
            try:
                on_wake_callback()
                return True
            except Exception as exc:
                logger.error("on_wake_callback failed: %s", exc)
                return False
        logger.debug("watch_for_wake: still sleeping, retrying in %ds.", poll_interval)
        time.sleep(poll_interval)

    logger.info("watch_for_wake: timeout reached without awake confirmation.")
    return False
