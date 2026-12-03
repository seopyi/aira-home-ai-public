"""Spoken times must reach storage, not only the date parser."""
from datetime import date, datetime
import os
import unittest
from unittest.mock import patch

from tests.test_support import temporary_sqlite_database
from apps.server import assistant_service as service, command_plan, dialogue_state, finance_service, local_actions, local_language, schedule_commands
from apps.server.nlp import date_parser
from apps.server.life_understanding import interpret
from aria_core.db import calendar, finance
from aria_core.db.connection import get_conn
from aria_core.text.domain import normalize_domain_text

NOW = datetime(2026, 10, 23, 14)


class SpokenTimeParserTests(unittest.TestCase):
    def test_relative_and_midnight_expressions(self):
        for text, expected in [
            ("1시간 30분 뒤", datetime(2026, 10, 23, 15, 30)),
            ("두 시간 10분 후", datetime(2026, 10, 23, 16, 10)),
            ("한 시간 반 뒤", datetime(2026, 10, 23, 15, 30)),
            ("30분 뒤", datetime(2026, 10, 23, 14, 30)),
            ("두 시간 뒤", datetime(2026, 10, 23, 16)),
            ("밤 12시", datetime(2026, 10, 24)),
            ("내일 밤 12시", datetime(2026, 10, 25)),
            ("오늘 밤 12시 30분", datetime(2026, 10, 24, 0, 30)),
            ("오늘 밤 12:30", datetime(2026, 10, 24, 0, 30)),
            ("10월 31일 밤 12시", datetime(2026, 11, 1)),
            ("밤 11시", datetime(2026, 10, 23, 23)),
            ("밤 9시", datetime(2026, 10, 23, 21)),
            ("밤 1시", datetime(2026, 10, 24, 1)),
            ("내일 밤 2시 반", datetime(2026, 10, 25, 2, 30)),
            ("오늘 밤에 1시", datetime(2026, 10, 24, 1)),
            ("밤 1:30", datetime(2026, 10, 24, 1, 30)),
            ("오늘 2시에 밤 사기", datetime(2026, 10, 23, 14)),
            ("오늘 12시에 밤 사기", datetime(2026, 10, 23, 12)),
            ("오후 12시", datetime(2026, 10, 23, 12)),
            ("오전 12시", datetime(2026, 10, 23)),
        ]:
            with self.subTest(text=text):
                self.assertEqual(date_parser.parse_datetime(text, now=NOW), expected)

    def test_ranges_around_midnight(self):
        for text, start, end in [
            ("밤 11시부터 12시까지", datetime(2026, 10, 23, 23), datetime(2026, 10, 24)),
            ("밤 10시부터 밤 12시까지", datetime(2026, 10, 23, 22), datetime(2026, 10, 24)),
            ("밤 12시부터 2시까지", datetime(2026, 10, 24), datetime(2026, 10, 24, 2)),
            ("밤 12시부터 새벽 2시까지", datetime(2026, 10, 24), datetime(2026, 10, 24, 2)),
            ("밤 12시부터 6시까지", datetime(2026, 10, 24), datetime(2026, 10, 24, 6)),
            ("밤 11시부터 밤 2시까지", datetime(2026, 10, 23, 23), datetime(2026, 10, 24, 2)),
            ("밤 11시부터 2시까지", datetime(2026, 10, 23, 23), datetime(2026, 10, 24, 2)),
        ]:
            with self.subTest(text=text):
                self.assertEqual(date_parser.parse_time_range(text, now=NOW), (start, end))

    def test_changing_to_or_from_midnight_keeps_the_spoken_day(self):
        for text, expected in [
            ("9시 대신 밤 12시로 바꿔줘", datetime(2026, 10, 24)),
            ("9시 대신 밤 1시로 바꿔줘", datetime(2026, 10, 24, 1)),
            ("내일 9시 대신 밤 12시로 바꿔줘", datetime(2026, 10, 25)),
            ("밤 12시 대신 9시로 바꿔줘", datetime(2026, 10, 23, 21)),
            ("밤 9시 대신 11시로 바꿔줘", datetime(2026, 10, 23, 23)),
        ]:
            with self.subTest(text=text):
                self.assertEqual(date_parser.parse_change_datetime(text, now=NOW), expected)

    def test_night_hour_still_ahead_is_not_pushed_to_tomorrow(self):
        half_past_midnight = datetime(2026, 10, 23, 0, 30)
        self.assertEqual(date_parser.parse_datetime("밤 1시", now=half_past_midnight), datetime(2026, 10, 23, 1))
        self.assertEqual(date_parser.parse_datetime("밤 12시", now=half_past_midnight), datetime(2026, 10, 24))

    def test_normalization_keeps_hours_after_midnight(self):
        for text, expected in [("밤 12시", "밤 12시"), ("밤 열두시", "밤 12시"), ("밤 1시", "밤 1시"), ("밤 한 시", "밤 1시"),
                               ("밤 11시", "오후 11시"), ("밤 10시", "오후 10시"), ("저녁 7시", "오후 7시")]:
            with self.subTest(text=text):
                self.assertEqual(normalize_domain_text(text), expected)

    def test_life_records_after_midnight(self):
        for text, expected in [("밤 12시에 운동했어", datetime(2026, 10, 23)), ("어제 밤 1시에 운동했어", datetime(2026, 10, 23, 1)),
                               ("어제 밤 11시에 운동했어", datetime(2026, 10, 22, 23))]:
            with self.subTest(text=text):
                self.assertEqual(interpret(text, NOW).at, expected)

    def test_goal_time_after_midnight(self):
        for text, expected in [("매일 밤 12시에 독서", "00:00"), ("매일 밤 1시에 독서", "01:00"), ("매일 밤 11시에 독서", "23:00")]:
            with self.subTest(text=text):
                self.assertEqual(service._goal_preferred_time(text), expected)

    def test_deadline_at_midnight_belongs_to_the_spoken_day(self):
        self.assertEqual(date_parser.parse_date_only("오늘 밤 12시까지 과제", now=NOW), date(2026, 10, 23))


class SpokenTimeFlowTests(unittest.TestCase):
    def setUp(self):
        database = temporary_sqlite_database()
        database.__enter__(); self.addCleanup(database.__exit__, None, None, None)
        dialogue_state.clear_memory(); self.addCleanup(dialogue_state.clear_memory)
        for module in (service, local_actions, local_language, schedule_commands, command_plan, date_parser, calendar, finance_service):
            clock = patch.object(module, "now_local", return_value=NOW)
            clock.start(); self.addCleanup(clock.stop)
        for mock in (patch.dict(os.environ, {"LOCAL_LLM_CHAT_MODEL": "", "ARIA_ALLOW_PAID_AI": "false"}),
                     patch.object(service, "ensure_proactive_alarms", return_value={}),
                     patch.object(service, "_handle_general_chat", return_value=("어떤 뜻인지 조금 더 알려주세요.", False))):
            mock.start(); self.addCleanup(mock.stop)

    def ask(self, text):
        return service.respond_to_user_text(text, user_id="default", session_id="spoken-time")

    def assert_alarm(self, text, trigger_at, title):
        result = self.ask(text)
        self.assertTrue(result["mutated"], result)
        alarms = calendar.list_alarms()
        self.assertEqual([(a["trigger_at"], a["title"]) for a in alarms], [(trigger_at, title)])
        return result["answer"]

    def test_hours_and_minutes_alarm(self):
        answer = self.assert_alarm("1시간 30분 뒤에 알람 맞춰줘", "2026-10-23T15:30:00", "1시간 30분 뒤 알림")
        self.assertIn("1시간 30분 뒤인 오후 3시 30분", answer)

    def test_korean_hours_and_minutes_alarm_keeps_its_title(self):
        answer = self.assert_alarm("두 시간 10분 후에 빨래 꺼내라고 알려줘", "2026-10-23T16:10:00", "빨래 꺼내")
        self.assertIn("2시간 10분 뒤인 오후 4시 10분", answer)

    def test_minutes_only_alarm_is_unchanged(self):
        self.assert_alarm("30분 뒤에 알람 맞춰줘", "2026-10-23T14:30:00", "30분 뒤 알림")

    def test_night_twelve_alarm(self):
        self.assert_alarm("밤 12시에 알람 맞춰줘", "2026-10-24T00:00:00", "알림")

    def test_tomorrow_night_twelve_alarm(self):
        self.assert_alarm("내일 밤 12시에 알람 맞춰줘", "2026-10-25T00:00:00", "알림")

    def test_night_one_alarm(self):
        self.assert_alarm("밤 1시에 알람 맞춰줘", "2026-10-24T01:00:00", "알림")

    def test_moving_an_event_that_is_already_past_midnight(self):
        calendar.add_event("default", "통화", "2026-10-25T00:00:00", "2026-10-25T01:00:00")
        result = self.ask("통화 일정 밤 2시로 옮겨줘")
        self.assertTrue(result["mutated"], result)
        self.assertEqual([e["start_at"] for e in calendar.list_events()], ["2026-10-25T02:00:00"])

    def test_sleep_reports_around_midnight(self):
        for text, sleep_at, wake_at in [
            ("밤 12시에 자서 오늘 오전 7시에 일어났어", "2026-10-23T00:00:00", "2026-10-23T07:00:00"),
            ("어제 밤 12시에 자서 오늘 오전 7시에 일어났어", "2026-10-23T00:00:00", "2026-10-23T07:00:00"),
            ("오늘 밤 12시에 자서 오전 7시에 일어났어", "2026-10-23T00:00:00", "2026-10-23T07:00:00"),
            ("어젯밤 1시에 잠들어서 아침 7시 반에 깼어", "2026-10-23T01:00:00", "2026-10-23T07:30:00"),
            ("10월 22일 밤 12시 반에 자서 10월 23일 오전 7시에 일어났어", "2026-10-23T00:30:00", "2026-10-23T07:00:00"),
            ("어제 밤 12시에 자서 어제 오전 7시에 일어났어", "2026-10-22T00:00:00", "2026-10-22T07:00:00"),
            ("어제 밤 11시에 자서 밤 3시에 깼어", "2026-10-22T23:00:00", "2026-10-23T03:00:00"),
        ]:
            with self.subTest(text=text):
                result = self.ask(text)
                self.assertTrue(result["mutated"], result)
                conn = get_conn()
                try:
                    cur = conn.cursor()
                    cur.execute("SELECT sleep_at, wake_at FROM sleep_logs")
                    rows = [tuple(row) for row in cur.fetchall()]
                    cur.execute("DELETE FROM sleep_logs")
                    cur.execute("DELETE FROM wake_logs")
                    conn.commit()
                finally:
                    conn.close()
                self.assertEqual(rows, [(sleep_at, wake_at)])

    def test_moving_an_event_to_night_twelve(self):
        calendar.add_event("default", "통화", "2026-10-25T19:00:00", "2026-10-25T20:00:00")
        result = self.ask("통화 일정 밤 12시로 옮겨줘")
        self.assertTrue(result["mutated"], result)
        self.assertEqual([e["start_at"] for e in calendar.list_events()], ["2026-10-26T00:00:00"])

    def test_spending_at_night_twelve_is_not_a_future_date(self):
        answer, mutated = finance_service.handle_finance_text("오늘 밤 12시에 택시비 20000원 썼어", "default")
        self.assertTrue(mutated, answer)
        self.assertIn("10월 23일 지출 20,000원", answer)

    def test_spending_is_saved_on_the_spoken_day(self):
        for text, day in [("어제 저녁에 20000원 썼어", "2026-10-22"), ("어젯밤에 20000원 썼어", "2026-10-22"),
                          ("그제 20000원 썼어", "2026-10-21"), ("그저께 점심에 20000원 썼어", "2026-10-21"),
                          ("10월 20일에 20000원 썼어", "2026-10-20"), ("오늘 저녁 20000원 썼어", "2026-10-23"),
                          ("커피 20000원 썼어", "2026-10-23")]:
            with self.subTest(text=text), patch.object(finance, "add_entry") as add_entry:
                answer, mutated = finance_service.handle_finance_text(text, "default")
                self.assertTrue(mutated, answer)
                self.assertEqual(add_entry.call_args.kwargs["occurred_on"], day)

    def test_unusable_spending_date_is_not_saved(self):
        for text in ("2월 30일에 20000원 썼어", "11월 1일에 20000원 썼어"):
            with self.subTest(text=text), patch.object(finance, "add_entry") as add_entry:
                self.assertFalse(finance_service.handle_finance_text(text, "default")[1])
                add_entry.assert_not_called()

    def test_now_time_uses_the_right_ending(self):
        for now, answer in [
            (datetime(2026, 10, 23, 14, 53), "지금은 오후 2시 53분이에요."),
            (datetime(2026, 10, 23, 14), "지금은 오후 2시예요."),
        ]:
            with self.subTest(answer=answer), patch.object(service, "now_local", return_value=now):
                self.assertEqual(service._handle_now_time("", "default")[0], answer)


if __name__ == "__main__":
    unittest.main()
