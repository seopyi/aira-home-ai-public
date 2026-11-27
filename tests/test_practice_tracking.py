from __future__ import annotations

import unittest
from datetime import datetime, timedelta
from unittest.mock import patch, Mock

from tests.test_support import ensure_test_import_paths, temporary_sqlite_database

ensure_test_import_paths()

from fastapi.testclient import TestClient
from apps.server.main import app
from apps.server import assistant_service
from aria_core.db import goals
from aria_core.db.bootstrap import init_db
from aria_core.db.connection import get_conn
from aria_core.db.calendar import list_alarms
from aria_core.alarms import worker
from aria_core.goals.service import goal_nudge_message
from aria_core.notifications.fcm import FCMSender

NOW = datetime(2026, 10, 21, 18, 0)


class PracticeTrackingTests(unittest.TestCase):
    def setUp(self):
        database = temporary_sqlite_database()
        database.__enter__()
        self.addCleanup(database.__exit__, None, None, None)
        for module in (goals, worker):
            for name, value in (("now_local", NOW), ("now_iso", NOW.isoformat())):
                mock = patch.object(module, name, return_value=value)
                mock.start()
                self.addCleanup(mock.stop)
        self.client = TestClient(app)

    def create(self, **values):
        body = {"title": "도서관 가기", "user_id": "practice-user", **values}
        response = self.client.post("/api/goals", json=body)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def record(self, identity, event_type="practice", note=None, **values):
        return self.client.post(f"/api/goals/{identity}/checkins", json={
            "user_id": "practice-user", "event_type": event_type, "note": note, **values,
        })

    def test_name_only_creation_does_not_enable_reminders(self):
        item = self.create()
        self.assertEqual(item["practice_summary"]["month_days"], 0)
        self.assertIsNone(item["practice_summary"]["today_status"])
        self.assertEqual(item["reminder_enabled"], 0)
        self.assertEqual(list_alarms("practice-user", alarm_type="goal_nudge"), [])

    def test_supplements_persist_independently_of_notes_checkins_and_reminders(self):
        item = self.create(title="영양제 챙기기", description="기존 세부 계획")
        self.assertEqual(item["supplement_names"], [])
        self.record(item["id"], note="오늘의 기록")
        before = goals.get_goal(item["id"], user_id="practice-user")
        path = f"/api/goals/{item['id']}?user_id=practice-user"
        response = self.client.patch(path, json={"supplement_names": [" 오메가3 ", "종합비타민", "유산균", "오메가3"]})
        self.assertEqual(response.status_code, 200, response.text)
        updated = response.json()
        self.assertEqual(updated["supplement_names"], ["오메가3", "종합비타민", "유산균"])
        self.assertEqual(updated["description"], "기존 세부 계획")
        self.assertEqual(updated["practice_summary"], before["practice_summary"])
        self.assertEqual(updated["reminder_enabled"], 0)
        init_db()
        self.assertEqual(goals.get_goal(item["id"])["supplement_names"], updated["supplement_names"])
        self.client.patch(path, json={"title": "내 영양제"})
        self.assertEqual(goals.get_goal(item["id"])["supplement_names"], updated["supplement_names"])
        self.assertEqual(self.client.patch(path, json={"supplement_names": []}).json()["supplement_names"], [])

    def test_supplement_list_validation_and_owner_isolation(self):
        item = self.create(supplement_names=["오메가3"])
        path = f"/api/goals/{item['id']}?user_id=practice-user"
        for value in ([""], ["a" * 81], ["두\n줄"], ["영양제"] * 31):
            self.assertIn(self.client.patch(path, json={"supplement_names": value}).status_code, (400, 422))
            self.assertEqual(goals.get_goal(item["id"])["supplement_names"], ["오메가3"])
        other = self.client.patch(f"/api/goals/{item['id']}?user_id=other", json={"supplement_names": ["유산균"]})
        self.assertEqual(other.status_code, 404)

    def test_supplement_migration_preserves_legacy_goal_and_checkin(self):
        item = self.create(description="기존 계획")
        self.record(item["id"])
        before = goals.get_goal(item["id"])
        conn = get_conn()
        conn.execute("ALTER TABLE tracked_goals DROP COLUMN supplement_names")
        conn.commit(); conn.close()
        init_db()
        after = goals.get_goal(item["id"])
        self.assertEqual(after["supplement_names"], [])
        self.assertEqual(after["description"], before["description"])
        self.assertEqual(after["practice_summary"], before["practice_summary"])

    def test_one_tap_without_a_note_counts_a_day_and_retries_are_idempotent(self):
        item = self.create()
        for _ in range(3):
            response = self.record(item["id"])
            self.assertEqual(response.status_code, 201, response.text)
            self.assertEqual(response.json()["practice_summary"]["month_days"], 1)
        history = goals.list_checkins(item["id"], user_id="practice-user")
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["recorded_on"], "2026-10-21")

    def test_note_edits_do_not_add_a_day_and_one_tap_retries_keep_the_note(self):
        identity = self.create()["id"]
        self.record(identity)
        self.record(identity, note="가기 귀찮았는데 다녀오니 좋았다")
        result = self.record(identity).json()["practice_summary"]
        self.assertEqual(result["total_days"], 1)
        self.assertEqual(result["today_note"], "가기 귀찮았는데 다녀오니 좋았다")

    def test_an_explicit_empty_note_can_clear_a_note_without_removing_the_practice(self):
        identity = self.create()["id"]
        self.record(identity, note="지우고 싶은 메모")
        summary = self.record(identity, note="").json()["practice_summary"]
        self.assertEqual(summary["today_note"], "")
        self.assertEqual(summary["total_days"], 1)

    def test_next_korean_day_has_no_automatic_record_and_preserves_yesterdays_practice(self):
        identity = self.create()["id"]
        self.record(identity)
        tomorrow = NOW + timedelta(days=1)
        with patch.object(goals, "now_local", return_value=tomorrow):
            summary = goals.get_goal(identity)["practice_summary"]
        self.assertEqual(summary["month_days"], 1)
        self.assertIsNone(summary["today_status"])
        self.assertEqual(summary["today"], "2026-10-22")

    def test_spoken_study_report_uses_registered_name_despite_spacing(self):
        self.create(title="영어공부 꾸준하게 하기")
        result = assistant_service._practice_report("오늘 영어 공부 했어", "practice-user")
        self.assertTrue(result[1])
        self.assertEqual(goals.list_goals(user_id="practice-user")[0]["practice_summary"]["month_days"], 1)

    def test_rest_does_not_inflate_practice_and_can_become_practice_later(self):
        identity = self.create()["id"]
        rest = self.record(identity, "rest", note="오늘은 쉬려고요").json()["practice_summary"]
        self.assertEqual(rest["month_days"], 0)
        self.assertEqual(rest["today_status"], "rest")
        self.assertIn("쉬어요", rest["encouragement"])
        practice = self.record(identity).json()["practice_summary"]
        self.assertEqual(practice["today_status"], "practice")
        self.assertIsNone(practice["today_note"])
        result = self.record(identity, "rest").json()["practice_summary"]
        self.assertEqual(result["today_status"], "practice")
        self.assertEqual(result["month_days"], 1)

    def test_history_survives_gaps_and_month_boundaries(self):
        identity = self.create()["id"]
        for stamp, event_type in ((datetime(2026, 9, 30, 20), "practice"),
                                  (datetime(2026, 10, 1, 20), "practice"),
                                  (datetime(2026, 10, 18, 20), "rest")):
            with patch.object(goals, "now_local", return_value=stamp), patch.object(goals, "now_iso", return_value=stamp.isoformat()):
                goals.add_checkin(identity, user_id="practice-user", event_type=event_type)
        result = self.record(identity).json()["practice_summary"]
        self.assertEqual(result["total_days"], 3)
        self.assertEqual(result["month_days"], 2)
        self.assertEqual(len(result["days"]), 3)
        self.assertIn("다시 다녀왔네요", result["encouragement"])
        self.assertFalse(any("streak" in key for key in result))

    def test_same_day_requests_from_two_clients_count_once(self):
        from concurrent.futures import ThreadPoolExecutor
        identity = self.create()["id"]
        def write(_):
            return goals.add_checkin(identity, user_id="practice-user", event_type="practice")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(write, range(2)))
        self.assertTrue(all(row["practice_summary"]["total_days"] == 1 for row in results))
        self.assertEqual(len(goals.list_checkins(identity, user_id="practice-user")), 1)

    def test_daily_reminder_uses_today_when_it_is_still_ahead(self):
        item = self.create(reminder_enabled=True, reminder_weekdays=list(range(7)), preferred_time="19:00")
        self.assertEqual(item["next_reminder_at"], "2026-10-21T19:00:00")
        for event_type in ("rest", "practice"):
            result = self.record(item["id"], event_type).json()
            self.assertEqual(result["next_reminder_at"], "2026-10-22T19:00:00")
            self.assertIsNone(result["pending_checkin_at"])

    def test_custom_weekdays_skip_the_weekend_and_reschedule_when_edited(self):
        friday = datetime(2026, 10, 23, 20)
        with patch.object(goals, "now_local", return_value=friday):
            item = self.create(reminder_enabled=True, reminder_weekdays=[0, 2, 4], preferred_time="19:00")
        self.assertEqual(item["next_reminder_at"], "2026-10-26T19:00:00")
        response = self.client.patch(f"/api/goals/{item['id']}?user_id=practice-user", json={"reminder_weekdays": [3]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["next_reminder_at"], "2026-10-22T19:00:00")

    def test_inactivity_mode_waits_again_from_the_last_record(self):
        item = self.create(reminder_enabled=True, reminder_interval_days=3)
        result = self.record(item["id"]).json()
        self.assertEqual(result["reminder_weekdays"], [])
        self.assertEqual(result["next_reminder_at"], "2026-10-24T19:00:00")

    def test_changing_settings_after_rest_does_not_reenable_todays_nudge(self):
        item = self.create(reminder_enabled=True, reminder_weekdays=list(range(7)))
        self.record(item["id"], "rest")
        response = self.client.patch(f"/api/goals/{item['id']}?user_id=practice-user", json={"preferred_time": "20:00"})
        self.assertEqual(response.json()["next_reminder_at"], "2026-10-22T20:00:00")

    def due(self, **values):
        item = self.create(reminder_enabled=True, reminder_delivery_mode="notification",
                           next_reminder_at="2026-10-21T17:00:00", **values)
        alarm = list_alarms("practice-user", alarm_type="goal_nudge")[0]
        return item, alarm

    def test_worker_skips_a_recorded_day_even_with_a_stale_due_alarm(self):
        item, _ = self.due()
        self.record(item["id"])
        goals.update_goal(item["id"], user_id="practice-user", next_reminder_at="2026-10-21T17:00:00")
        alarm = list_alarms("practice-user", alarm_type="goal_nudge")[0]
        with patch.object(worker, "_HAS_FCM", True), patch.object(worker, "_fcm") as sender:
            self.assertFalse(worker.deliver_goal_checkin(alarm))
            sender.alarm_event.assert_not_called()
        self.assertIsNone(goals.get_goal(item["id"])["pending_checkin_at"])

    def test_worker_never_nudges_the_same_goal_twice_in_a_day(self):
        item, alarm = self.due()
        with patch.object(worker, "_send_alarm_push", return_value=True):
            self.assertTrue(worker.deliver_goal_checkin(alarm))
        goals.update_goal(item["id"], user_id="practice-user", next_reminder_at="2026-10-21T17:00:00")
        alarm = list_alarms("practice-user", alarm_type="goal_nudge")[0]
        with patch.object(worker, "_HAS_FCM", True), patch.object(worker, "_fcm") as sender:
            self.assertFalse(worker.deliver_goal_checkin(alarm))
            sender.alarm_event.assert_not_called()

    def test_two_workers_deliver_only_one_mobile_nudge(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        _, alarm = self.due()
        sending = Event()
        release = Event()
        sender = Mock()
        def send(_):
            sending.set()
            self.assertTrue(release.wait(3))
            return 1
        sender.alarm_event.side_effect = send
        with patch.object(worker, "_HAS_FCM", True), patch.object(worker, "_fcm", sender):
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(worker.deliver_goal_checkin, alarm)
                self.assertTrue(sending.wait(3))
                try:
                    second = pool.submit(worker.deliver_goal_checkin, alarm)
                    self.assertFalse(second.result(timeout=2))
                finally:
                    release.set()
                self.assertTrue(first.result(timeout=3))
        sender.alarm_event.assert_called_once()

    def test_delivery_lease_recovers_after_a_worker_stops(self):
        identity = self.create()["id"]
        conn = get_conn()
        conn.execute("INSERT INTO goal_delivery_claims VALUES (?, ?, ?)",
                     (identity, "stopped-worker", (NOW - timedelta(minutes=6)).isoformat()))
        conn.commit(); conn.close()
        with goals.goal_delivery_slot(identity) as claimed:
            self.assertTrue(claimed)
            with goals.goal_delivery_slot(identity) as second:
                self.assertFalse(second)
        with goals.goal_delivery_slot(identity) as claimed:
            self.assertTrue(claimed)

    def test_old_weekday_alarm_is_not_spoken_on_a_different_weekday(self):
        _, alarm = self.due(reminder_weekdays=[4])
        with patch.object(worker, "_HAS_FCM", False):
            self.assertFalse(worker.deliver_goal_checkin(alarm))

    def test_unreported_day_remains_neutral_and_message_never_claims_failure(self):
        item, alarm = self.due()
        with patch.object(worker, "_send_alarm_push", return_value=True):
            self.assertTrue(worker.deliver_goal_checkin(alarm))
        result = goals.get_goal(item["id"])["practice_summary"]
        self.assertIsNone(result["today_status"])
        self.assertEqual(result["days"], [])
        message = goal_nudge_message(item)
        self.assertIn("해보셨나요", message)
        self.assertNotIn("얼마나", message)

    def test_foreign_owner_cannot_record_or_read_practice_history(self):
        item = self.create()
        self.assertEqual(self.client.post(f"/api/goals/{item['id']}/checkins", json={"user_id": "stranger", "event_type": "practice"}).status_code, 404)
        self.assertEqual(self.client.get(f"/api/goals/{item['id']}/checkins?user_id=stranger").status_code, 404)

    def test_stale_notification_cannot_mark_a_different_day(self):
        item = self.create()
        self.assertEqual(self.record(item["id"], recorded_on="2026-10-20").status_code, 400)
        self.assertEqual(goals.get_goal(item["id"])["practice_summary"]["total_days"], 0)

    def test_invalid_settings_and_long_notes_do_not_write(self):
        item = self.create()
        for value in ([9], [-1], ["Tuesday"]):
            response = self.client.patch(f"/api/goals/{item['id']}?user_id=practice-user", json={"reminder_weekdays": value})
            self.assertIn(response.status_code, (400, 422))
        self.assertEqual(self.record(item["id"], note="x" * 1001).status_code, 422)
        self.assertEqual(self.record(item["id"], event_type="guess").status_code, 422)
        self.assertEqual(goals.list_checkins(item["id"], user_id="practice-user"), [])

    def test_archive_keeps_records_and_rejects_stale_notification_actions(self):
        item = self.create()
        self.record(item["id"])
        self.client.delete(f"/api/goals/{item['id']}?user_id=practice-user")
        self.assertEqual(goals.get_goal(item["id"])["practice_summary"]["total_days"], 1)
        self.assertEqual(self.record(item["id"]).status_code, 400)

    def test_legacy_goal_and_notes_survive_schema_migration_without_invented_practice(self):
        identity = self.create()["id"]
        goals.add_checkin(identity, user_id="practice-user", note="예전 진행 기록", progress_percent=50)
        conn = get_conn()
        conn.execute("DROP INDEX idx_goal_daily_record")
        conn.execute("ALTER TABLE goal_checkins DROP COLUMN recorded_on")
        conn.execute("ALTER TABLE tracked_goals DROP COLUMN reminder_weekdays")
        conn.commit(); conn.close()
        init_db(); init_db()
        item = goals.get_goal(identity)
        self.assertEqual(item["progress_percent"], 50)
        self.assertEqual(item["practice_summary"]["total_days"], 0)
        self.assertEqual(goals.list_checkins(identity, user_id="practice-user")[0]["note"], "예전 진행 기록")

    def test_voice_records_explicit_practice_and_does_not_guess_from_a_question(self):
        self.create()
        with patch.object(assistant_service, "_handle_general_chat", side_effect=AssertionError("no model needed")):
            intent, result = assistant_service._match_rule("오늘 도서관 다녀왔어", "practice-user")
        self.assertEqual(intent, "goal_practice")
        self.assertTrue(result[1])
        self.assertIsNone(assistant_service._practice_report("오늘 도서관 다녀왔어?", "practice-user"))
        self.assertIsNone(assistant_service._practice_report("어제 도서관 다녀왔어", "practice-user"))
        self.assertIsNone(assistant_service._practice_report("오늘 도서관 안 다녀왔어", "practice-user"))
        self.assertEqual(goals.list_goals(user_id="practice-user")[0]["practice_summary"]["month_days"], 1)

    def test_push_payload_has_gentle_copy_and_routes_to_practice(self):
        _, alarm = self.due()
        sender = FCMSender()
        with patch.object(sender, "_send_alarm_to_user", return_value=1) as send:
            self.assertEqual(sender.alarm_event(alarm), 1)
        self.assertEqual(send.call_args.kwargs["data"]["action"], "open_goals")
        self.assertEqual(send.call_args.kwargs["data"]["user_id"], "practice-user")
        self.assertIn("해보셨나요", send.call_args.kwargs["body"])
        self.assertNotIn("%", send.call_args.kwargs["body"])


if __name__ == "__main__":
    unittest.main()
