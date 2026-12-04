from __future__ import annotations

import os
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
PC_ASSISTANT_DIR = ROOT / "apps" / "pc-assistant"


def ensure_test_import_paths() -> None:
    """Mirror the current production import boundary until Phase 2 removes it."""
    for path in (ROOT, PC_ASSISTANT_DIR):
        value = str(path)
        if value in sys.path:
            sys.path.remove(value)
        sys.path.insert(0, value)


ensure_test_import_paths()

# The in-process client calls the app as "testserver"; external-access tests
# use the documented public name. Neither is trusted outside the test run.
os.environ.setdefault("ARIA_ALLOWED_HOSTS", "testserver,aria.hoseop.dev")

import config  # noqa: E402
import init_db  # noqa: E402
from aria_core.db import (  # noqa: E402
    connection,
    desk_sync,
    memory_search,
    routines,
    shopping,
    usage_log,
    user_memory,
)


@contextmanager
def temporary_sqlite_database():
    """Create an initialized disposable DB and prohibit PostgreSQL access."""
    with tempfile.TemporaryDirectory() as temp_dir:
        db_path = str(Path(temp_dir) / "aria-test.db")
        previous_table_ready = user_memory._TABLE_READY
        previous_routine_logs_ready = routines._LOGS_READY
        previous_shopping_table_ready = shopping._TABLE_READY
        previous_desk_sync_tables_ready = desk_sync._TABLES_READY
        previous_memory_backend = memory_search._BACKEND
        previous_memory_table_ready = memory_search._TABLE_READY
        previous_usage_schema_ready = usage_log._SCHEMA_READY
        user_memory._TABLE_READY = False
        routines._LOGS_READY = False
        shopping._TABLE_READY = False
        desk_sync._TABLES_READY = False
        memory_search._BACKEND = None
        memory_search._TABLE_READY = False
        usage_log._SCHEMA_READY = False
        try:
            with (
                patch.dict(os.environ, {"DB_PATH": db_path, "DATABASE_URL": "", "ARIA_SERVER_RUN_SQLITE_BACKUP": "false"}),
                patch.object(config, "DB_PATH", db_path),
                patch.object(connection, "_DATABASE_URL", ""),
            ):
                init_db.init_db()
                context_module = sys.modules.get("apps.server.dialogue_state")
                if context_module:
                    context_module.clear_memory()
                yield Path(db_path)
        finally:
            user_memory._TABLE_READY = previous_table_ready
            routines._LOGS_READY = previous_routine_logs_ready
            shopping._TABLE_READY = previous_shopping_table_ready
            desk_sync._TABLES_READY = previous_desk_sync_tables_ready
            memory_search._BACKEND = previous_memory_backend
            memory_search._TABLE_READY = previous_memory_table_ready
            usage_log._SCHEMA_READY = previous_usage_schema_ready
