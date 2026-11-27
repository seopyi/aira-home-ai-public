from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tests.test_support import temporary_sqlite_database
from apps.server import maintenance_service, runtime, sqlite_backup


class StopLoop(BaseException):
    pass


class BackupRuntimeTests(unittest.TestCase):
    def setUp(self):
        runtime._backup_stop.clear()
        self.addCleanup(runtime._backup_stop.clear)

    def test_native_sqlite_enables_backups_but_external_owner_and_postgres_do_not(self):
        with patch.dict(os.environ, {}, clear=True), patch("aria_core.db.connection.is_postgres", return_value=False):
            self.assertTrue(runtime._backup_enabled())
            with patch.dict(os.environ, {"ARIA_SERVER_RUN_SQLITE_BACKUP": "false"}):
                self.assertFalse(runtime._backup_enabled())
            with patch("aria_core.db.connection.is_postgres", return_value=True):
                self.assertFalse(runtime._backup_enabled())

    def test_backup_starts_once_and_a_dead_worker_can_restart(self):
        with patch.object(runtime, "_backup_thread", None), patch.object(runtime.threading, "Thread") as thread:
            thread.return_value.is_alive.return_value = True
            runtime._ensure_backup_thread()
            runtime._ensure_backup_thread()
            thread.assert_called_once()
            thread.return_value.start.assert_called_once()
            thread.return_value.is_alive.return_value = False
            runtime._ensure_backup_thread()
            self.assertEqual(thread.call_count, 2)

    def test_backup_error_is_visible_and_next_success_clears_it(self):
        seen = []

        def after_attempt(_):
            seen.append(dict(runtime._runtime_state))
            if len(seen) == 2:
                raise StopLoop()

        with patch.dict(runtime._runtime_state), \
             patch.object(sqlite_backup, "create_backup", side_effect=[OSError("disk unavailable"), {"ok": True}]), \
             patch.object(runtime._backup_stop, "wait", side_effect=after_attempt), \
             self.assertLogs(runtime.logger, level="ERROR"):
            with self.assertRaises(StopLoop):
                runtime._backup_runner(60)
        self.assertIn("disk unavailable", seen[0]["backup_last_error"])
        self.assertIsNone(seen[1]["backup_last_error"])
        self.assertIsNotNone(seen[1]["backup_last_success_at"])

    def test_shutdown_wakes_backup_and_prevents_watchdog_restart(self):
        worker = Mock()
        with patch.object(runtime, "_backup_thread", worker), patch.object(runtime.threading, "Thread") as thread:
            runtime.stop_backup_worker()
            self.assertTrue(runtime._backup_stop.is_set())
            worker.join.assert_called_once_with(timeout=5)
            runtime._ensure_backup_thread()
            thread.assert_not_called()

    def test_runtime_start_and_watchdog_both_ensure_backup_worker(self):
        with patch.dict(os.environ, {"ARIA_SERVER_RUN_ALARM_WORKER": "false", "ARIA_SERVER_RUN_PROACTIVE_SCHEDULER": "false", "ARIA_SERVER_ENABLE_WATCHDOG": "false"}), \
             patch.object(runtime, "_backup_enabled", return_value=True), \
             patch.object(runtime, "_ensure_backup_thread") as ensure, \
             patch.object(runtime.threading, "Thread"):
            runtime.start_runtime_services()
            ensure.assert_called_once()
            ensure.reset_mock()
            with patch.object(runtime.time, "sleep", side_effect=StopLoop):
                with self.assertRaises(StopLoop):
                    runtime._watchdog_loop()
            ensure.assert_called_once()

    def test_backup_is_readable_and_stale_backup_fails_diagnostics(self):
        with temporary_sqlite_database(), tempfile.TemporaryDirectory() as directory, \
             patch.dict(os.environ, {"SQLITE_BACKUP_DIR": directory, "SQLITE_BACKUP_COMPRESS": "false", "SQLITE_BACKUP_INTERVAL_SEC": "1800"}):
            result = sqlite_backup.create_backup(tag="runtime-test")
            self.assertTrue(result["ok"])
            copy = Path(result["backup_path"])
            with sqlite3.connect(f"file:{copy}?mode=ro", uri=True) as connection:
                self.assertEqual(connection.execute("PRAGMA quick_check").fetchone()[0], "ok")
                self.assertIsNotNone(connection.execute("SELECT name FROM sqlite_master WHERE name='chat_history'").fetchone())
            with patch.object(maintenance_service, "runtime_snapshot", return_value={}), \
                 patch.object(maintenance_service, "get_current_home_location", return_value=None):
                self.assertTrue(maintenance_service.build_server_diagnostics()["ready"])
                old = copy.stat().st_mtime - 7200
                os.utime(copy, (old, old))
                diagnostics = maintenance_service.build_server_diagnostics()
                self.assertFalse(diagnostics["ready"])
                self.assertIn("자동 백업 주기가 지났는데 새 백업이 없어요.", diagnostics["issues"])


if __name__ == "__main__":
    unittest.main()
