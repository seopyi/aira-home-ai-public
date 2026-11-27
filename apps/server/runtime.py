from __future__ import annotations

import os
import logging
import threading
import time
from typing import Any

from aria_core.time_utils import now_iso

_alarm_thread: threading.Thread | None = None
_watchdog_thread: threading.Thread | None = None
_proactive_thread: threading.Thread | None = None
_backup_thread: threading.Thread | None = None
_alarm_lock = threading.Lock()
_watchdog_lock = threading.Lock()
_proactive_lock = threading.Lock()
_backup_lock = threading.Lock()
_backup_stop = threading.Event()
logger = logging.getLogger(__name__)

_runtime_state: dict[str, Any] = {
    "alarm_restarts": 0,
    "alarm_last_started_at": None,
    "alarm_last_failure_at": None,
    "alarm_last_error": None,
    "watchdog_started": False,
    "watchdog_last_check_at": None,
    "proactive_scheduler_enabled": False,
    "proactive_scheduler_started": False,
    "proactive_last_run_at": None,
    "proactive_last_created_count": 0,
    "goal_reminder_last_synced_count": 0,
    "proactive_runs": 0,
    "proactive_last_error": None,
    "backup_last_attempt_at": None,
    "backup_last_success_at": None,
    "backup_last_error": None,
}


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _now_stamp() -> str:
    return now_iso()


def _backup_enabled() -> bool:
    from aria_core.db.connection import is_postgres

    return not is_postgres() and _env_flag("ARIA_SERVER_RUN_SQLITE_BACKUP", default=True)


def _backup_runner(interval_sec: int) -> None:
    from .sqlite_backup import create_backup

    while not _backup_stop.is_set():
        _runtime_state["backup_last_attempt_at"] = _now_stamp()
        try:
            result = create_backup()
            if not result.get("ok"):
                raise RuntimeError(str(result.get("reason") or "backup failed"))
            _runtime_state["backup_last_success_at"] = _now_stamp()
            _runtime_state["backup_last_error"] = None
        except Exception as exc:
            _runtime_state["backup_last_error"] = repr(exc)
            logger.exception("Scheduled SQLite backup failed")
        _backup_stop.wait(interval_sec)


def _ensure_backup_thread() -> None:
    global _backup_thread
    if _backup_stop.is_set():
        return
    if _backup_thread and _backup_thread.is_alive():
        return
    _backup_thread = threading.Thread(
        target=_backup_runner,
        kwargs={"interval_sec": max(60, int(os.getenv("SQLITE_BACKUP_INTERVAL_SEC", "1800")))},
        daemon=True,
        name="aria-sqlite-backup",
    )
    _backup_thread.start()


def stop_backup_worker() -> None:
    """Wake the backup worker on app shutdown; watchdog must not restart it."""
    _backup_stop.set()
    with _backup_lock:
        if _backup_thread:
            _backup_thread.join(timeout=5)


def _alarm_worker_runner(poll_interval: int) -> None:
    from aria_core.alarms.worker import run_loop

    try:
        run_loop(poll_interval=poll_interval)
    except Exception as exc:
        _runtime_state["alarm_last_failure_at"] = _now_stamp()
        _runtime_state["alarm_last_error"] = repr(exc)
        raise


def _proactive_scheduler_runner(interval_sec: int) -> None:
    while True:
        try:
            from .planning_service import ensure_proactive_alarms

            result = ensure_proactive_alarms(user_id="default")
            from aria_core.goals.service import ensure_goal_reminders

            goal_result = ensure_goal_reminders(user_id="default")
            _runtime_state["proactive_last_run_at"] = _now_stamp()
            _runtime_state["proactive_last_created_count"] = int(result.get("created_count") or 0)
            _runtime_state["goal_reminder_last_synced_count"] = int(goal_result.get("synced_count") or 0)
            _runtime_state["proactive_runs"] = int(_runtime_state.get("proactive_runs") or 0) + 1
            _runtime_state["proactive_last_error"] = None
        except Exception as exc:
            _runtime_state["proactive_last_run_at"] = _now_stamp()
            _runtime_state["proactive_last_error"] = repr(exc)
        time.sleep(interval_sec)


def _ensure_alarm_thread(*, increment_restart: bool) -> None:
    global _alarm_thread
    poll_interval = int(os.getenv("ARIA_SERVER_ALARM_POLL_SEC", "10"))
    if _alarm_thread and _alarm_thread.is_alive():
        return
    if increment_restart:
        _runtime_state["alarm_restarts"] = int(_runtime_state.get("alarm_restarts") or 0) + 1
    _alarm_thread = threading.Thread(
        target=_alarm_worker_runner,
        kwargs={"poll_interval": poll_interval},
        daemon=True,
        name="aria-alarm-worker",
    )
    _alarm_thread.start()
    _runtime_state["alarm_last_started_at"] = _now_stamp()


def start_alarm_worker_if_enabled() -> dict[str, Any]:
    if not _env_flag("ARIA_SERVER_RUN_ALARM_WORKER", default=False):
        return runtime_snapshot()

    with _alarm_lock:
        _ensure_alarm_thread(increment_restart=False)
    return runtime_snapshot()


def _ensure_proactive_scheduler() -> None:
    global _proactive_thread
    interval_sec = int(os.getenv("ARIA_SERVER_PROACTIVE_INTERVAL_SEC", "300"))
    if _proactive_thread and _proactive_thread.is_alive():
        return
    _proactive_thread = threading.Thread(
        target=_proactive_scheduler_runner,
        kwargs={"interval_sec": max(60, interval_sec)},
        daemon=True,
        name="aria-proactive-scheduler",
    )
    _proactive_thread.start()
    _runtime_state["proactive_scheduler_started"] = True


def _watchdog_loop() -> None:
    while True:
        _runtime_state["watchdog_last_check_at"] = _now_stamp()

        if _env_flag("ARIA_SERVER_RUN_ALARM_WORKER", default=False):
            with _alarm_lock:
                if not (_alarm_thread and _alarm_thread.is_alive()):
                    _ensure_alarm_thread(increment_restart=bool(_runtime_state.get("alarm_last_started_at")))

        if _env_flag("ARIA_SERVER_RUN_PROACTIVE_SCHEDULER", default=True):
            with _proactive_lock:
                if not (_proactive_thread and _proactive_thread.is_alive()):
                    _ensure_proactive_scheduler()

        if _backup_enabled():
            with _backup_lock:
                _ensure_backup_thread()

        interval_sec = int(os.getenv("ARIA_SERVER_WATCHDOG_INTERVAL_SEC", "20"))
        time.sleep(max(5, interval_sec))


def _ensure_watchdog() -> None:
    global _watchdog_thread
    if _watchdog_thread and _watchdog_thread.is_alive():
        return
    _watchdog_thread = threading.Thread(
        target=_watchdog_loop,
        daemon=True,
        name="aria-runtime-watchdog",
    )
    _watchdog_thread.start()
    _runtime_state["watchdog_started"] = True


def start_runtime_services() -> dict[str, Any]:
    start_alarm_worker_if_enabled()

    _backup_stop.clear()
    if _backup_enabled():
        with _backup_lock:
            _ensure_backup_thread()

    try:
        import threading as _t
        from aria_core.db.qa_cache import backfill_embeddings
        _t.Thread(target=backfill_embeddings, daemon=True, name="qa-embed-backfill").start()
    except Exception:
        pass

    try:
        import threading as _t
        from apps.server.nlp.semantic_router import get_router
        _t.Thread(target=get_router, daemon=True, name="semantic-router-warmup").start()
    except Exception:
        pass

    if _env_flag("ARIA_SERVER_RUN_PROACTIVE_SCHEDULER", default=True):
        _runtime_state["proactive_scheduler_enabled"] = True
        with _proactive_lock:
            _ensure_proactive_scheduler()
    else:
        _runtime_state["proactive_scheduler_enabled"] = False

    if _env_flag("ARIA_SERVER_ENABLE_WATCHDOG", default=True):
        with _watchdog_lock:
            _ensure_watchdog()

    return runtime_snapshot()


def runtime_snapshot() -> dict[str, Any]:
    enabled = _env_flag("ARIA_SERVER_RUN_ALARM_WORKER", default=False)
    poll_interval = int(os.getenv("ARIA_SERVER_ALARM_POLL_SEC", "10"))
    proactive_enabled = _env_flag("ARIA_SERVER_RUN_PROACTIVE_SCHEDULER", default=True)
    proactive_interval = int(os.getenv("ARIA_SERVER_PROACTIVE_INTERVAL_SEC", "300"))
    watchdog_enabled = _env_flag("ARIA_SERVER_ENABLE_WATCHDOG", default=True)
    watchdog_interval = int(os.getenv("ARIA_SERVER_WATCHDOG_INTERVAL_SEC", "20"))

    return {
        "alarm_worker_enabled": enabled,
        "alarm_worker_started": bool(_alarm_thread),
        "alarm_worker_alive": bool(_alarm_thread and _alarm_thread.is_alive()),
        "alarm_poll_interval_sec": poll_interval,
        "alarm_restarts": int(_runtime_state.get("alarm_restarts") or 0),
        "alarm_last_started_at": _runtime_state.get("alarm_last_started_at"),
        "alarm_last_failure_at": _runtime_state.get("alarm_last_failure_at"),
        "alarm_last_error": _runtime_state.get("alarm_last_error"),
        "proactive_scheduler_enabled": proactive_enabled,
        "proactive_scheduler_started": bool(_proactive_thread),
        "proactive_scheduler_alive": bool(_proactive_thread and _proactive_thread.is_alive()),
        "proactive_interval_sec": proactive_interval,
        "proactive_last_run_at": _runtime_state.get("proactive_last_run_at"),
        "proactive_last_created_count": int(_runtime_state.get("proactive_last_created_count") or 0),
        "goal_reminder_last_synced_count": int(_runtime_state.get("goal_reminder_last_synced_count") or 0),
        "proactive_runs": int(_runtime_state.get("proactive_runs") or 0),
        "proactive_last_error": _runtime_state.get("proactive_last_error"),
        "watchdog_enabled": watchdog_enabled,
        "watchdog_started": bool(_watchdog_thread),
        "watchdog_alive": bool(_watchdog_thread and _watchdog_thread.is_alive()),
        "watchdog_interval_sec": watchdog_interval,
        "watchdog_last_check_at": _runtime_state.get("watchdog_last_check_at"),
        "backup_enabled": _backup_enabled(),
        "backup_started": bool(_backup_thread),
        "backup_alive": bool(_backup_thread and _backup_thread.is_alive()),
        "backup_last_attempt_at": _runtime_state.get("backup_last_attempt_at"),
        "backup_last_success_at": _runtime_state.get("backup_last_success_at"),
        "backup_last_error": _runtime_state.get("backup_last_error"),
        "tts_bridge_configured": bool(os.getenv("ARIA_TTS_BRIDGE_URL", "").strip()),
        "tts_bridge_url": os.getenv("ARIA_TTS_BRIDGE_URL", "").strip() or None,
    }
