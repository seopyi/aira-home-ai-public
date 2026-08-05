from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_support import temporary_sqlite_database

from db.calendar import (  # noqa: E402
    add_event,
    add_task,
    complete_task,
    list_events,
    list_tasks,
    update_event,
)
from aria_core.db import calendar as canonical_calendar  # noqa: E402
from db.chat_history import load_history, save_turn  # noqa: E402
from db.connection import Q, get_conn, get_sqlite_db_path, is_postgres  # noqa: E402
from aria_core.db import chat_history as canonical_chat_history  # noqa: E402


class SQLiteContractTests(unittest.TestCase):
    def test_connection_uses_sqlite_and_keeps_qmark_placeholders(self) -> None:
        with temporary_sqlite_database():
            self.assertFalse(is_postgres())
            self.assertEqual(Q("SELECT ?"), "SELECT ?")
            self.assertEqual(get_conn.__module__, "aria_core.db.connection")

    def test_environment_db_path_does_not_require_desktop_config(self) -> None:
        expected = Path("C:/aria-contract/runtime.db")
        with patch.dict(os.environ, {"DB_PATH": str(expected)}):
            self.assertEqual(get_sqlite_db_path(), expected)

    def test_event_and_task_lifecycle(self) -> None:
        with temporary_sqlite_database():
            self.assertEqual(add_event.__module__, canonical_calendar.__name__)
            event_id = add_event(
                "portfolio-user",
                "리팩터링 검토",
                "2026-08-06T10:00:00+09:00",
                "2026-08-06T11:00:00+09:00",
            )
            update_event(event_id, location="작업실")
            events = list_events("portfolio-user")

            task_id = add_task(
                "portfolio-user",
                "계약 테스트 작성",
                due_at="2026-08-06T12:00:00+09:00",
            )
            self.assertEqual(len(list_tasks("portfolio-user")), 1)
            complete_task(task_id)

            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["location"], "작업실")
            self.assertEqual(list_tasks("portfolio-user"), [])
            self.assertEqual(len(list_tasks("portfolio-user", include_completed=True)), 1)

    def test_chat_turn_round_trip_preserves_order(self) -> None:
        with temporary_sqlite_database():
            self.assertEqual(save_turn.__module__, canonical_chat_history.__name__)
            save_turn("사용자 질문", "아리아 응답", user_id="ios-user")
            history = load_history(user_id="ios-user")

        self.assertEqual(
            history,
            [
                {"role": "user", "content": "사용자 질문"},
                {"role": "assistant", "content": "아리아 응답"},
            ],
        )


if __name__ == "__main__":
    unittest.main()
