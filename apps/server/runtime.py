from __future__ import annotations

import os
import threading
from typing import Any

from .bootstrap import ensure_pc_assistant_on_path

_alarm_thread: threading.Thread | None = None
_alarm_started = False
_alarm_lock = threading.Lock()


def _alarm_worker_target(poll_interval: int) -> None:
    ensure_pc_assistant_on_path()
    from alarm_worker import run_loop

    run_loop(poll_interval=poll_interval)


def start_alarm_worker_if_enabled() -> dict[str, Any]:
    global _alarm_thread, _alarm_started

    enabled = os.getenv("ARIA_SERVER_RUN_ALARM_WORKER", "false").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
    poll_interval = int(os.getenv("ARIA_SERVER_ALARM_POLL_SEC", "10"))

    if not enabled:
        return runtime_snapshot()

    with _alarm_lock:
        if not _alarm_started:
            _alarm_thread = threading.Thread(
                target=_alarm_worker_target,
                kwargs={"poll_interval": poll_interval},
                daemon=True,
                name="aria-alarm-worker",
            )
            _alarm_thread.start()
            _alarm_started = True

    return runtime_snapshot()


def runtime_snapshot() -> dict[str, Any]:
    enabled = os.getenv("ARIA_SERVER_RUN_ALARM_WORKER", "false").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
    poll_interval = int(os.getenv("ARIA_SERVER_ALARM_POLL_SEC", "10"))
    return {
        "alarm_worker_enabled": enabled,
        "alarm_worker_started": _alarm_started,
        "alarm_worker_alive": bool(_alarm_thread and _alarm_thread.is_alive()),
        "alarm_poll_interval_sec": poll_interval,
    }
