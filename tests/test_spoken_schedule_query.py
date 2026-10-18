from __future__ import annotations

from datetime import datetime
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from tests.test_support import ensure_test_import_paths, temporary_sqlite_database

ensure_test_import_paths()
from apps.server import assistant_service
from apps.server.main import app
from apps.server.nlp import date_parser, parse
from apps.server.nlp.intent_classifier import Intent
from aria_core.db.calendar import add_event, list_events


class SpokenScheduleQueryTests(unittest.TestCase):
    def test_natural_spoken_reads_are_schedule_queries(self):
        phrases = [
            "내일, 내일, 일정이 뭔지 알려줄 수 있어",
            "내일 내 일정에 뭔지 알려줄 수 있어?",
            "내일 일정 뭔지 말해줘",
            "스케줄을 알려주실 수 있나요",
            "오늘 회의 언제야",
            "내일 약속이 몇 시인지 알려줄래",
            "내일 어떤 일정이 있는지 알려줘",
        ]
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                result = parse(phrase, now=datetime(2026, 10, 1, 14))
                self.assertEqual(result.intent, Intent.EVENT_QUERY)
                self.assertFalse(result.needs_gpt)

    def test_explicit_mutations_are_not_changed_into_reads(self):
        phrases = {
            "내일 오후 3시 치과 예약해줘": Intent.EVENT_ADD,
            "내일 일정 취소해줘": Intent.EVENT_DELETE,
            "내일 회의 오후 5시로 옮겨줘": Intent.EVENT_UPDATE,
            "내일 일정 알려주고 알람 맞춰줘": Intent.REMINDER_SET,
        }
        for phrase, expected in phrases.items():
            with self.subTest(phrase=phrase):
                self.assertEqual(parse(phrase).intent, expected)

    def test_logged_request_reads_tomorrows_own_events_without_llm_or_mutation(self):
        fixed_now = datetime(2026, 10, 1, 14)
        user_id = "spoken-query-user"
        with (
            temporary_sqlite_database(),
            patch.object(date_parser, "now_local", return_value=fixed_now),
            patch.object(assistant_service, "now_local", return_value=fixed_now),
            patch.object(assistant_service, "_handle_general_chat", side_effect=AssertionError("schedule lookup must not use an LLM")),
        ):
            add_event(user_id, "오늘 회의", "2026-10-01T15:00:00", "2026-10-01T16:00:00")
            add_event(user_id, "내일 병원", "2026-10-02T10:30:00", "2026-10-02T11:00:00")
            add_event("another-user", "다른 사용자 일정", "2026-10-02T11:00:00", "2026-10-02T12:00:00")
            before = list_events(user_id)
            client = TestClient(app)
            response = client.post("/server/assistant/respond", json={
                "user_text": "내일, 내일, 일정이 뭔지 알려줄 수 있어",
                "user_id": user_id,
                "history": [],
            })
            self.assertEqual(response.status_code, 200)
            result = response.json()
            self.assertTrue(result["handled"], result)
            self.assertEqual(result["intent"], "nlp_event_query")
            self.assertFalse(result["mutated"])
            self.assertIn("내일 병원", result["answer"])
            self.assertIn("10시 30분", result["answer"])
            self.assertNotIn("오늘 회의", result["answer"])
            self.assertNotIn("다른 사용자 일정", result["answer"])
            self.assertEqual(list_events(user_id), before)

    def test_empty_requested_day_is_a_successful_lookup(self):
        fixed_now = datetime(2026, 10, 1, 14)
        with (
            temporary_sqlite_database(),
            patch.object(date_parser, "now_local", return_value=fixed_now),
            patch.object(assistant_service, "now_local", return_value=fixed_now),
            patch.object(assistant_service, "_handle_general_chat", side_effect=AssertionError("empty schedule lookup must not use an LLM")),
        ):
            result = assistant_service.respond_to_user_text("내일 내 일정 뭔지 알려줄 수 있어", user_id="empty-day-user")
        self.assertTrue(result["handled"], result)
        self.assertIn("10월 2일", result["answer"])
        self.assertIn("일정이 없", result["answer"])


if __name__ == "__main__":
    unittest.main()
