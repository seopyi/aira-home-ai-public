from __future__ import annotations

import os

import uvicorn

from .bootstrap import ensure_pc_assistant_on_path

ensure_pc_assistant_on_path()

from db.connection import is_postgres  # noqa: E402
from init_db import init_db  # noqa: E402


def main() -> None:
    os.environ.setdefault("ARIA_SERVER_RUN_ALARM_WORKER", "false")
    os.environ.setdefault("ARIA_SERVER_RUN_PROACTIVE_SCHEDULER", "true")
    os.environ.setdefault("ARIA_SERVER_ENABLE_WATCHDOG", "true")
    os.environ.setdefault("ARIA_SERVER_ALARM_POLL_SEC", "10")
    os.environ.setdefault("ARIA_SERVER_PROACTIVE_INTERVAL_SEC", "300")
    os.environ.setdefault("ARIA_SERVER_WATCHDOG_INTERVAL_SEC", "20")
    os.environ.setdefault("SQLITE_BACKUP_DIR", "/app/backups")
    os.environ.setdefault("SQLITE_BACKUP_INTERVAL_SEC", "1800")
    os.environ.setdefault("SQLITE_BACKUP_KEEP_DAYS", "14")
    os.environ.setdefault("SQLITE_BACKUP_COMPRESS", "false")

    init_db()

    db_label = "postgresql" if is_postgres() else "sqlite"
    host = os.getenv("ARIA_SERVER_HOST", "0.0.0.0")
    port = int(os.getenv("ARIA_SERVER_PORT", "8000"))
    print(f"[ARIA docker] booting server on {host}:{port} using {db_label}")

    uvicorn.run("apps.server.main:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
