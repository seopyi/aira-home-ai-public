from __future__ import annotations

from datetime import datetime, timedelta
import os
import unittest
from unittest.mock import patch

from tests.test_support import temporary_sqlite_database
from fastapi.testclient import TestClient
from apps.server.main import app
from apps.server import assistant_service as service, schedule_commands as commands
from apps.server.nlp import intent_classifier
from aria_core.alarms.service import create_or_update_alarm
from aria_core.alarms import service as alarm_service
from aria_core.db.calendar import add_event, get_event, list_alarms, list_events, update_event


class ScheduleConversationTests(unittest.TestCase):
    def setUp(self):
        for store in (commands._recent, commands._pending, commands._undo, service._session_pending, service._pending_schedule_decision, service._session_last_entity):
            store.clear()
            self.addCleanup(store.clear)
        for target, name, value in (
            (commands, "now_local", datetime(2026, 10, 3, 14)),
            (service, "now_local", datetime(2026, 10, 3, 14)),
            (alarm_service, "now_local", datetime(2026, 10, 3, 14)),
            (intent_classifier, "_ml_load_attempted", True),
            (intent_classifier, "_ml_model", None),
        ):
            mock = patch.object(target, name, return_value=value) if name == "now_local" else patch.object(target, name, value)
            mock.start()
            self.addCleanup(mock.stop)
        for mock in (
            patch.dict(os.environ, {"ARIA_ALLOW_PAID_AI": "false", "OPENAI_API_KEY": "", "LOCAL_LLM_CHAT_MODEL": ""}),
            patch.object(service, "ensure_proactive_alarms", return_value={}),
            patch.object(service, "_handle_general_chat", side_effect=AssertionError("calendar commands must stay local")),
        ):
            mock.start()
            self.addCleanup(mock.stop)
        self.client = TestClient(app)

    def event(self, title="도서관", day=4, hour=9, duration=90, user="default", **fields):
        start = datetime(2026, 10, day, hour)
        return add_event(user, title, start.isoformat(), (start + timedelta(minutes=duration)).isoformat(), **fields)

    def ask(self, text, session="one", user="default"):
        response = self.client.post("/server/assistant/respond", json={"user_text": text, "user_id": user, "session_id": session})
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertTrue(result["handled"], result)
        return result

    def start_alarm(self, event_id):
        event = get_event(event_id)
        return create_or_update_alarm(user_id=event["user_id"], event_id=event_id, title=event["title"], trigger_at=event["start_at"], alarm_type="reminder", delivery_mode="alarm", dedupe_key=f"event_start_alarm:{event_id}", payload={"event_id": event_id, "kind": "event_start_alarm"})

    def test_natural_delete_phrases_remove_only_named_event_and_linked_alarms(self):
        for phrase in ("도서관 일정 지워줘", "도서관 일정 빼줘", "도서관 없애줘", "도서관은 안 갈래", "도서관 취소", "나 도서관 가는 거 취소해줘"):
            with self.subTest(phrase=phrase), temporary_sqlite_database():
                event_id = self.event()
                self.start_alarm(event_id)
                other = self.event("병원", hour=15)
                guest = self.event(user="guest")
                result = self.ask(phrase)
                self.assertTrue(result["mutated"], result)
                self.assertIsNone(get_event(event_id))
                self.assertEqual(list_alarms(event_id=event_id), [])
                self.assertIsNotNone(get_event(other))
                self.assertIsNotNone(get_event(guest))

    def test_ambiguous_delete_can_select_by_number_across_voice_sessions(self):
        with temporary_sqlite_database():
            first = self.event()
            second = self.event(day=5)
            result = self.ask("도서관 일정 지워줘", session="one")
            self.assertFalse(result["mutated"])
            self.assertIn("1.", result["answer"])
            self.assertIn("2.", result["answer"])
            self.assertTrue(self.ask("첫 번째 거", session="two")["mutated"])
            self.assertIsNone(get_event(first))
            self.assertIsNotNone(get_event(second))

    def test_ambiguous_delete_can_select_by_date_or_clock(self):
        for selection, target in (("모레 거", 1), ("오후 3시 거", 1)):
            with self.subTest(selection=selection), temporary_sqlite_database():
                commands._pending.clear()
                ids = [self.event(), self.event(day=5, hour=15)]
                self.assertFalse(self.ask("도서관 일정 취소해줘")["mutated"])
                self.assertTrue(self.ask(selection, session="two")["mutated"])
                self.assertIsNone(get_event(ids[target]))
                self.assertIsNotNone(get_event(ids[1 - target]))

    def test_bulk_delete_confirms_and_keeps_date_and_user_scope(self):
        with temporary_sqlite_database():
            ids = [self.event(), self.event("병원", hour=15)]
            next_day = self.event(day=5)
            guest = self.event(user="guest")
            result = self.ask("내일 일정 전부 취소해줘")
            self.assertFalse(result["mutated"])
            self.assertIn("2개", result["answer"])
            self.assertTrue(self.ask("응", session="new-voice-session")["mutated"])
            self.assertTrue(all(get_event(i) is None for i in ids))
            self.assertIsNotNone(get_event(next_day))
            self.assertIsNotNone(get_event(guest))

    def test_bulk_delete_can_cancel_and_unrelated_query_clears_confirmation(self):
        with temporary_sqlite_database():
            self.event()
            self.event("병원", hour=15)
            self.ask("내일 일정 모두 삭제해줘")
            self.assertFalse(self.ask("아니야")["mutated"])
            self.assertEqual(len(list_events()), 2)
            self.ask("내일 일정 모두 삭제해줘")
            self.ask("오늘 일정 알려줘")
            self.assertIsNone(commands.handle_schedule_command("응", "default"))
            self.assertEqual(len(list_events()), 2)

    def test_undo_restores_event_metadata_and_alarm_once(self):
        with temporary_sqlite_database():
            event_id = self.event(description="책 빌리기", location="시립 도서관", category="study", priority=3, recurrence_rule="FREQ=WEEKLY")
            self.start_alarm(event_id)
            original = get_event(event_id)
            self.ask("도서관 일정 삭제해줘")
            self.assertTrue(self.ask("방금 삭제한 거 되돌려줘", session="two")["mutated"])
            events = list_events()
            self.assertEqual(len(events), 1)
            for field in ("title", "start_at", "end_at", "description", "location", "category", "priority", "is_all_day", "recurrence_rule"):
                self.assertEqual(events[0][field], original[field])
            alarms = list_alarms(event_id=events[0]["id"])
            self.assertEqual(len(alarms), 3)
            self.assertTrue(any(a["trigger_at"] == original["start_at"] and a["delivery_mode"] == "alarm" for a in alarms))
            self.assertFalse(self.ask("방금 삭제한 거 되돌려줘")["mutated"])
            self.assertEqual(len(list_events()), 1)

    def test_context_is_user_scoped_and_expires(self):
        with temporary_sqlite_database():
            owner = self.event()
            guest = self.event(user="guest")
            self.ask("내일 일정 알려줘")
            self.assertFalse(self.ask("그거 지워줘", user="guest")["mutated"])
            self.assertIsNotNone(get_event(guest))
            expires = commands._recent["default"]["expires"]
            with patch.object(commands.time, "monotonic", return_value=expires + 1):
                self.assertFalse(self.ask("그거 지워줘")["mutated"])
            self.assertIsNotNone(get_event(owner))

    def test_delete_after_query_or_registration_uses_event_id(self):
        with temporary_sqlite_database():
            event_id = self.event()
            self.ask("내일 일정 알려줘")
            self.assertTrue(self.ask("그거 지워줘", session="two")["mutated"])
            self.assertIsNone(get_event(event_id))
            self.assertTrue(self.ask("모레 오전 9시에 병원 일정 등록해줘")["mutated"])
            self.assertTrue(self.ask("방금 추가한 일정 빼줘", session="three")["mutated"])
            self.assertEqual(list_events(), [])

    def test_multiple_queried_events_require_selection_and_support_ordinal(self):
        for request in ("그거 지워줘", "첫 번째 거 지워줘"):
            with self.subTest(request=request), temporary_sqlite_database():
                first = self.event()
                second = self.event("병원", hour=15)
                self.ask("내일 일정 알려줘")
                result = self.ask(request)
                if request.startswith("그거"):
                    self.assertFalse(result["mutated"])
                    result = self.ask("첫 번째 거")
                self.assertTrue(result["mutated"])
                self.assertIsNone(get_event(first))
                self.assertIsNotNone(get_event(second))

    def test_move_keeps_original_date_duration_and_start_alarm(self):
        with temporary_sqlite_database():
            event_id = self.event()
            self.start_alarm(event_id)
            self.ask("내일 일정 알려줘")
            result = self.ask("그거 오전 10시로 옮겨줘", session="two")
            self.assertTrue(result["mutated"], result)
            event = get_event(event_id)
            self.assertEqual(event["start_at"], "2026-10-04T10:00:00")
            self.assertEqual(event["end_at"], "2026-10-04T11:30:00")
            self.assertTrue(any(a["trigger_at"] == event["start_at"] and a["delivery_mode"] == "alarm" for a in list_alarms(event_id=event_id)))

    def test_relative_and_date_only_moves_preserve_duration_or_clock(self):
        with temporary_sqlite_database():
            event_id = self.event()
            self.assertTrue(self.ask("도서관 일정 한 시간 미뤄줘")["mutated"])
            self.assertEqual(get_event(event_id)["start_at"], "2026-10-04T10:00:00")
            self.assertTrue(self.ask("도서관 일정 모레로 옮겨줘")["mutated"])
            self.assertEqual(get_event(event_id)["start_at"], "2026-10-05T10:00:00")

    def test_move_missing_time_and_conflict_ask_before_mutation(self):
        with temporary_sqlite_database():
            event_id = self.event()
            self.event("회의", hour=11)
            self.assertFalse(self.ask("도서관 일정 옮겨줘")["mutated"])
            self.assertFalse(self.ask("오전 11시", session="two")["mutated"])
            self.assertEqual(get_event(event_id)["start_at"], "2026-10-04T09:00:00")
            self.assertTrue(self.ask("응", session="three")["mutated"])
            self.assertEqual(get_event(event_id)["start_at"], "2026-10-04T11:00:00")

    def test_unrelated_date_question_does_not_answer_move_time(self):
        with temporary_sqlite_database():
            event_id = self.event()
            self.ask("도서관 일정 옮겨줘")
            self.ask("내일 일정 알려줘")
            self.assertEqual(get_event(event_id)["start_at"], "2026-10-04T09:00:00")
            self.assertIsNone(commands.handle_schedule_command("응", "default"))

    def test_schedule_more_than_two_weeks_away_and_today_past_clock_can_be_deleted(self):
        with temporary_sqlite_database():
            distant = self.event(day=30)
            today = self.event("회의", day=3, hour=9)
            self.assertTrue(self.ask("10월 30일 도서관 일정 삭제해줘")["mutated"])
            self.assertTrue(self.ask("오늘 오전 9시 회의 일정 삭제해줘")["mutated"])
            self.assertIsNone(get_event(distant))
            self.assertIsNone(get_event(today))

    def test_new_move_during_delete_selection_does_not_delete_the_event(self):
        with temporary_sqlite_database():
            first = self.event()
            second = self.event(day=5)
            self.assertFalse(self.ask("도서관 일정 지워줘")["mutated"])
            self.assertFalse(self.ask("그거 한 시간 미뤄줘")["mutated"])
            self.assertTrue(self.ask("첫 번째 거")["mutated"])
            self.assertEqual(get_event(first)["start_at"], "2026-10-04T10:00:00")
            self.assertIsNotNone(get_event(second))

    def test_bulk_request_can_be_narrowed_to_one_event(self):
        with temporary_sqlite_database():
            first = self.event()
            second = self.event("병원", hour=15)
            self.ask("내일 일정 다 지워줘")
            self.assertTrue(self.ask("첫 번째 거만")["mutated"])
            self.assertIsNone(get_event(first))
            self.assertIsNotNone(get_event(second))

    def test_other_topic_clears_calendar_pointer(self):
        with temporary_sqlite_database():
            event_id = self.event()
            self.ask("내일 일정 알려줘")
            self.ask("할일 알려줘")
            self.assertFalse(self.ask("그거 지워줘")["mutated"])
            self.assertIsNotNone(get_event(event_id))

    def test_compound_delete_and_register_runs_both_actions(self):
        with temporary_sqlite_database():
            event_id = self.event()
            self.ask("내일 일정 알려줘")
            result = self.ask("그거 지워줘 그리고 모레 오전 10시에 병원 일정 등록해줘")
            self.assertTrue(result["mutated"], result)
            self.assertIsNone(get_event(event_id))
            self.assertEqual([e["title"] for e in list_events()], ["병원"])

    def test_expired_undo_and_out_of_range_choice_do_not_mutate(self):
        with temporary_sqlite_database():
            self.event()
            self.event(day=5)
            self.ask("도서관 일정 삭제해줘")
            self.assertFalse(self.ask("세 번째 거")["mutated"])
            self.assertEqual(len(list_events()), 2)
            self.ask("첫 번째 거")
            expires = commands._undo["default"]["expires"]
            with patch.object(commands.time, "monotonic", return_value=expires + 1):
                self.assertFalse(self.ask("방금 삭제한 거 되돌려줘")["mutated"])
            self.assertEqual(len(list_events()), 1)

    def test_mobile_edit_between_confirmation_and_yes_requires_fresh_request(self):
        with temporary_sqlite_database():
            event_id = self.event()
            self.event("병원", hour=15)
            self.ask("내일 일정 전부 취소해줘")
            update_event(event_id, start_at="2026-10-05T09:00:00", end_at="2026-10-05T10:30:00")
            result = self.ask("응")
            self.assertFalse(result["mutated"])
            self.assertIn("변경", result["answer"])
            self.assertEqual(len(list_events()), 2)


if __name__ == "__main__":
    unittest.main()
