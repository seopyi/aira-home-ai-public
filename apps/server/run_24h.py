from __future__ import annotations

import os

import uvicorn


if __name__ == "__main__":
    os.environ.setdefault("ARIA_SERVER_RUN_ALARM_WORKER", "true")
    os.environ.setdefault("ARIA_SERVER_RUN_PROACTIVE_SCHEDULER", "true")
    os.environ.setdefault("ARIA_SERVER_ENABLE_WATCHDOG", "true")
    os.environ.setdefault("ARIA_SERVER_ALARM_POLL_SEC", "10")
    os.environ.setdefault("ARIA_SERVER_PROACTIVE_INTERVAL_SEC", "300")
    os.environ.setdefault("ARIA_SERVER_WATCHDOG_INTERVAL_SEC", "20")
    host = os.getenv("ARIA_SERVER_HOST", "0.0.0.0")
    port = int(os.getenv("ARIA_SERVER_PORT", "8000"))
    uvicorn.run("apps.server.main:app", host=host, port=port, reload=False)
