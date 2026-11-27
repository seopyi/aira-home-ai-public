"""Chat, practice buttons and health APIs must agree on the persisted facts."""
from datetime import datetime, timedelta
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from tests.test_support import temporary_sqlite_database
from apps.server import assistant_service, api_router, daily_plan_conversation
from apps.server.main import app
from aria_core.db import goals, sleep_log, daily_plan
from aria_core.db.calendar import list_alarms
from aria_core.goals import wake
from aria_core.insights import condition


class ConnectedLifelogTests(unittest.TestCase):
    def setUp(self):
        database = temporary_sqlite_database()
        database.__enter__(); self.addCleanup(database.__exit__, None, None, None)
        self.now = datetime(2026, 11, 6, 12)
        for module in (assistant_service, api_router, goals, sleep_log, wake, condition, daily_plan, daily_plan_conversation):
            clock = patch.object(module, "now_local", side_effect=lambda: self.now)
            clock.start(); self.addCleanup(clock.stop)
        for mock in (patch.object(sleep_log, "_now_iso", side_effect=lambda: self.now.isoformat()),
                     patch.object(assistant_service, "ensure_proactive_alarms", return_value={}),
                     patch.object(assistant_service, "_handle_general_chat", return_value=("대화로 이해했어요.", False))):
            mock.start(); self.addCleanup(mock.stop)
        self.client = TestClient(app)
        self.wake = goals.add_goal(user_id="owner", title="기상", source_ref="daily-check:wake")
        self.supplements = goals.add_goal(user_id="owner", title="영양제 챙기기", source_ref="daily-check:supplements")

    def ask(self, text, **kwargs):
        return assistant_service.respond_to_user_text(text, user_id="owner", _skip_general_chat=True, **kwargs)

    def summary(self):
        return goals.get_goal(self.wake, user_id="owner")["practice_summary"]

    def assert_connected(self, clock, minutes=None):
        stamp = "2026-11-06T" + clock
        summary = self.summary()
        self.assertEqual(summary["today_status"], "practice")
        self.assertEqual(summary["today_performed_at"], stamp)
        self.assertEqual(summary["total_days"], 1)
        timeline = self.client.get("/api/lifelog/timeline?user_id=owner&date=2026-11-06").json()["entries"]
        self.assertEqual([row["recorded_at"] for row in timeline if row["kind"] == "wake"], [stamp])
        today = self.client.get("/api/today?user_id=owner").json()
        estimate = self.client.get("/api/condition/today?user_id=owner").json()
        self.assertEqual(today["wake_at"], stamp)
        self.assertEqual(today["condition"]["sleep_minutes"], minutes)
        self.assertEqual(estimate["sleep_minutes"], minutes)
        self.assertEqual(today["condition"]["total"], estimate["total"])
        self.assertFalse(sleep_log.get_open_session("owner"))

    def test_compact_nine_am_chat_updates_practice_timeline_and_condition(self):
        self.assertTrue(self.ask("새벽 3시 취침")["mutated"])
        reply = self.ask("9시 기상", request_id="wake-once")
        self.assertEqual(reply["intent"], "sleep_record", reply)
        self.assertTrue(reply["mutated"], reply)
        self.assertIn("꾸준히", reply["answer"])
        self.assertIn("컨디션", reply["answer"])
        self.assert_connected("09:00:00", 360)
        self.assertEqual(self.summary()["today_checked_at"], "2026-11-06T12:00:00")
        retry = self.ask("9시 기상", request_id="wake-once")
        self.assertTrue(retry["replayed"])
        self.assertFalse(self.ask("9시 기상")["mutated"])
        self.assert_connected("09:00:00", 360)

    def test_wake_button_and_health_button_use_the_same_sleep_and_preserve_first_clock(self):
        sleep_log.start_sleep("owner", "2026-11-06T03:00:00")
        self.now = self.now.replace(hour=9)
        path = f"/api/goals/{self.wake}/checkins"
        response = self.client.post(path, json={"user_id": "owner", "event_type": "practice", "note": "상쾌해요"})
        self.assertEqual(response.status_code, 201, response.text)
        self.assert_connected("09:00:00", 360)
        self.now += timedelta(hours=1)
        self.client.post(path, json={"user_id": "owner", "event_type": "practice", "note": "수정한 메모"})
        self.client.post("/api/sleep/end", json={"user_id": "owner"})
        self.assertFalse(self.ask("일어났어")["mutated"])
        self.assert_connected("09:00:00", 360)
        self.assertEqual(self.summary()["today_checked_at"], "2026-11-06T09:00:00")
        self.assertEqual(self.summary()["today_note"], "수정한 메모")

    def test_health_api_first_updates_the_practice_and_retry_does_not_add_wake(self):
        sleep_log.start_sleep("owner", "2026-11-06T02:00:00")
        for _ in range(2):
            response = self.client.post("/api/sleep/end", json={"user_id": "owner", "recorded_at": "2026-11-06T00:00:00Z"})
            self.assertEqual(response.status_code, 200, response.text)
        self.assert_connected("09:00:00", 420)

    def test_correction_recalculates_condition_without_moving_check_timestamp_or_note(self):
        self.ask("새벽 3시에 자서 9시에 일어났어")
        before = self.summary()
        reply = self.ask("오늘 기상 시간을 8시 30분으로 수정해줘")
        self.assertTrue(reply["mutated"], reply)
        self.assert_connected("08:30:00", 330)
        self.assertEqual(self.summary()["today_checked_at"], before["today_checked_at"])
        self.assertEqual(len(goals.list_checkins(self.wake, user_id="owner")), 1)

    def test_wake_without_bedtime_then_later_bedtime_completes_same_record(self):
        reply = self.ask("9시 기상")
        self.assertTrue(reply["mutated"])
        self.assertIn("취침 시각이 없어", reply["answer"])
        self.assert_connected("09:00:00")
        self.assertTrue(self.ask("오늘 새벽 3시에 잠들었어")["mutated"])
        self.assert_connected("09:00:00", 360)

    def test_wake_only_correction_does_not_leave_an_old_wake_row(self):
        self.ask("9시 기상")
        self.assertTrue(self.ask("오늘 기상 시간을 8시로 수정해줘")["mutated"])
        self.assert_connected("08:00:00")

    def test_evening_report_still_uses_nine_in_the_morning(self):
        self.now = self.now.replace(hour=22)
        self.assertTrue(self.ask("9시 기상")["mutated"])
        self.assert_connected("09:00:00")

    def test_future_wake_plan_does_not_count_as_having_woken_up(self):
        self.ask("내일 9시 기상")
        self.assertIsNone(self.summary()["today_status"])
        self.assertEqual(self.summary()["total_days"], 0)
        self.assertEqual(sleep_log.list_sleep_timeline("owner", self.now.date()), [])
        self.assertEqual(sleep_log.list_sleep_timeline("owner", (self.now + timedelta(days=1)).date()), [])

    def test_immediate_clock_correction_updates_all_views(self):
        self.ask("새벽 3시 취침")
        self.ask("9시 기상")
        result = self.ask("아니 8시 30분으로 수정해줘")
        self.assertTrue(result["mutated"], result)
        self.assert_connected("08:30:00", 330)

    def test_historical_report_does_not_check_today_or_change_today_reminders(self):
        reply = self.ask("어제 9시 기상")
        self.assertTrue(reply["mutated"], reply)
        self.assertIsNone(self.summary()["today_status"])
        self.assertEqual(self.summary()["total_days"], 1)
        self.assertEqual(goals.list_checkins(self.wake, user_id="owner")[0]["recorded_on"], "2026-11-05")

    def test_nap_does_not_replace_morning_wake_or_main_sleep(self):
        self.ask("새벽 3시에 자서 9시에 일어났어")
        self.now = self.now.replace(hour=15)
        sleep_log.start_sleep("owner", "2026-11-06T14:00:00")
        self.client.post("/api/sleep/end", json={"user_id": "owner", "recorded_at": "2026-11-06T14:30:00"})
        self.assertEqual(self.summary()["today_performed_at"], "2026-11-06T09:00:00")
        self.assertEqual(condition.get_today_score("owner").sleep_minutes, 360)
        self.assertEqual(len(goals.list_checkins(self.wake, user_id="owner")), 1)

    def test_no_future_questions_quotes_negation_or_other_person_is_recorded(self):
        for text in ("9시 기상?", "9시 기상 예정", "9시 기상이라고 하면 돼?", "동생이 9시 기상", "오늘 9시 기상한 거 아니야", "영양제 안 먹었어", "영양제 먹었어?", "동생이 영양제 먹었어", "동생이 9시 기상 기록해줘"):
            with self.subTest(text=text):
                self.assertFalse(self.ask(text)["mutated"])
                self.assertIsNone(self.summary()["today_status"])
                self.assertIsNone(goals.get_goal(self.supplements)["practice_summary"]["today_status"])
        self.assertEqual(sleep_log.list_sleep_timeline("owner", self.now.date()), [])
        self.assertEqual(list_alarms("owner"), [])

    def test_atomic_failure_cannot_save_sleep_without_the_linked_practice(self):
        sleep_log.start_sleep("owner", "2026-11-06T03:00:00")
        with patch.object(wake, "sync_report", side_effect=RuntimeError("injected projection failure")):
            reply = self.ask("9시 기상")
        self.assertIn(reply["intent"], ("local_tool_error", "life_error"))
        self.assertFalse(reply["mutated"])
        self.assertIsNotNone(sleep_log.get_open_session("owner"))
        self.assertIsNone(self.summary()["today_status"])

    def test_other_owner_and_future_records_cannot_check_my_practice(self):
        sleep_log.record_wake("other", "2026-11-06T09:00:00")
        self.assertIsNone(self.summary()["today_status"])
        session = sleep_log.start_sleep("owner", "2026-11-06T11:00:00")
        sleep_log.end_sleep(session, "2026-11-06T13:00:00")
        self.assertIsNone(self.summary()["today_status"])

    def test_chat_supplement_list_and_completion_share_the_app_data(self):
        reply = self.ask("영양제에 오메가3, 종합비타민, 유산균 추가해줘")
        self.assertTrue(reply["mutated"], reply)
        self.assertEqual(goals.get_goal(self.supplements)["supplement_names"], ["오메가3", "종합비타민", "유산균"])
        self.assertIsNone(goals.get_goal(self.supplements)["practice_summary"]["today_status"])
        self.assertTrue(self.ask("영양제 다 먹었어")["mutated"])
        self.assertEqual(goals.get_goal(self.supplements)["practice_summary"]["today_status"], "practice")
        self.assertEqual(len(goals.list_checkins(self.supplements, user_id="owner")), 1)

    def test_partial_supplement_report_does_not_complete_the_whole_bundle(self):
        goals.update_goal(self.supplements, supplement_names=["오메가3", "종합비타민", "유산균"])
        self.ask("영양제 오메가3만 먹었어")
        self.assertIsNone(goals.get_goal(self.supplements)["practice_summary"]["today_status"])
        self.ask("영양제 다 먹었어")
        self.assertEqual(goals.get_goal(self.supplements)["practice_summary"]["today_status"], "practice")

    def test_chat_completes_existing_dated_item_without_creating_calendar_task(self):
        item = daily_plan.add_item("owner", "2026-11-06", "책 반납하기")
        tomorrow = daily_plan.add_item("owner", "2026-11-07", "책 반납하기")
        result = self.ask("오늘 책 반납 완료")
        self.assertTrue(result["mutated"], result)
        self.assertIsNotNone(daily_plan.list_items("owner", "2026-11-06")[0]["completed_at"])
        self.assertIsNone(daily_plan.list_items("owner", "2026-11-07")[0]["completed_at"])
        self.assertFalse(self.ask("오늘 책 반납 완료")["mutated"])


if __name__ == "__main__":
    unittest.main()
