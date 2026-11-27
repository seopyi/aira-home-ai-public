from datetime import datetime, timedelta
import uuid
import unittest
from unittest.mock import patch

from tests.test_support import ensure_test_import_paths, temporary_sqlite_database
ensure_test_import_paths()

from fastapi.testclient import TestClient
from apps.server.main import app
from apps.server import daily_plan_api, mobile_reminders_api, daily_plan_conversation
from aria_core.db import daily_plan, goals
from aria_core.db.calendar import list_alarms
from aria_core.db.bootstrap import init_db
from aria_core.db.connection import get_conn
from aria_core.alarms import worker
from aria_core.content.lifestyle_reset import reset_practices

NOW = datetime(2026, 11, 5, 22, 30)


class DailyPlanTests(unittest.TestCase):
    def setUp(self):
        db = temporary_sqlite_database()
        db.__enter__(); self.addCleanup(db.__exit__, None, None, None)
        for module in (daily_plan, daily_plan_api, mobile_reminders_api, daily_plan_conversation, goals, worker):
            mocked = patch.object(module, "now_local", return_value=NOW)
            mocked.start(); self.addCleanup(mocked.stop)
        mocked = patch.object(goals, "now_iso", return_value=NOW.isoformat())
        mocked.start(); self.addCleanup(mocked.stop)
        self.client = TestClient(app)

    def add(self, day="2026-11-06", **extra):
        response = self.client.post("/api/day-plan/items", json={"date": day, "title": "책 반납", "user_id": "alice", **extra})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_spoken_tomorrow_plan_does_not_require_saying_a_colon(self):
        answer, changed = daily_plan_conversation.handle("내일 할 일로 책 반납이랑 과제 제출 적어 줘", "alice")
        self.assertTrue(changed)
        self.assertIn("2개", answer)
        self.assertEqual([row["title"] for row in daily_plan.list_items("alice", "2026-11-06")], ["책 반납", "과제 제출"])
        self.assertIn("책 반납", daily_plan_conversation.handle("내일 할 일 좀 알려줘", "alice")[0])
        for text in ("내일 할 일로 책 반납 적어 줘?", '"내일 할 일로 책 반납 적어 줘"라고 말했어', "내일 할 일로 책 반납 추가하지 마"):
            with self.subTest(text=text):
                self.assertIsNone(daily_plan_conversation.handle(text, "alice"))
        self.assertEqual(len(daily_plan.list_items("alice", "2026-11-06")), 2)

    def test_unclear_spoken_list_does_not_silently_merge_or_invent_the_items(self):
        answer, changed = daily_plan_conversation.handle("내일 할 일로 책 반납이란 과제 제출 적어주오", "alice")
        self.assertFalse(changed)
        self.assertIn("아직 저장하지 않았", answer)
        self.assertEqual(daily_plan.list_items("alice", "2026-11-06"), [])
        daily_plan_conversation.handle("내일 할 일로 책 반납 그리고 과제 제출 적어줘", "alice")
        self.assertEqual([row["title"] for row in daily_plan.list_items("alice", "2026-11-06")], ["책 반납", "과제 제출"])

    def test_spoken_checklist_and_connector_are_handled_before_compound_scheduling(self):
        from apps.server import assistant_service as service
        with patch.object(service, "ensure_proactive_alarms", return_value={}), patch("apps.server.command_plan.handle", side_effect=AssertionError("checklist was split into calendar actions")):
            reply = service.respond_to_user_text("내일 할 일로 책 반납 그리고 과제 제출 적어줘", user_id="alice")
        self.assertEqual(reply["intent"], "daily_checklist")
        self.assertTrue(reply["mutated"])
        self.assertEqual([row["title"] for row in daily_plan.list_items("alice", "2026-11-06")], ["책 반납", "과제 제출"])
        self.assertEqual(list_alarms(user_id="alice"), [])

    def test_tomorrow_plan_is_dated_and_can_be_retried_without_duplication(self):
        request = str(uuid.uuid4())
        first = self.add(request_id=request)
        self.assertEqual(first, self.add(request_id=request))
        self.assertEqual(len(daily_plan.list_items("alice", "2026-11-06")), 1)
        self.assertEqual(daily_plan.list_items("alice", "2026-11-05"), [])
        self.assertEqual(self.client.get("/api/day-plan?date=2026-11-06&user_id=bob").json()["items"], [])
        self.assertEqual(self.client.post(f"/api/day-plan/items/{first['id']}/check", json={"user_id": "bob"}).status_code, 404)
        self.assertEqual(self.client.delete(f"/api/day-plan/items/{first['id']}?user_id=bob").status_code, 404)

    def test_future_check_is_rejected_and_completion_time_does_not_move_on_retry(self):
        row = self.add()
        path = f"/api/day-plan/items/{row['id']}/check"
        self.assertEqual(self.client.post(path, json={"user_id": "alice"}).status_code, 400)
        with patch.object(daily_plan, "now_local", return_value=NOW + timedelta(days=1)):
            checked = self.client.post(path, json={"user_id": "alice"}).json()
        self.assertEqual(checked["completed_at"], "2026-11-06T22:30:00")
        with patch.object(daily_plan, "now_local", return_value=NOW + timedelta(days=2)):
            retry = self.client.post(path, json={"user_id": "alice"}).json()
        self.assertEqual(retry["completed_at"], checked["completed_at"])

    def test_briefing_reads_the_requested_day_and_omits_completed_and_other_users(self):
        row = self.add("2026-11-05")
        self.add(title="미완료 공부", day="2026-11-05")
        self.add(title="내일만", day="2026-11-06")
        self.add(title="다른 사용자", day="2026-11-05", user_id="bob")
        daily_plan.complete_item("alice", row["id"])
        message = daily_plan.briefing("alice")
        self.assertIn("미완료 공부", message)
        for text in ("책 반납", "내일만", "다른 사용자"):
            self.assertNotIn(text, message)

    def test_wake_alarm_uses_selected_date_and_phone_reservation_reads_its_plan(self):
        self.add()
        response = self.client.put("/api/day-plan/wake", json={"user_id": "alice", "date": "2026-11-06", "time": "08:15", "enabled": True})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(list_alarms("alice", alarm_type="wake_up")[0]["trigger_at"], "2026-11-06T08:15:00")
        self.assertEqual(self.client.get("/api/day-plan?date=2026-11-06&user_id=alice").json()["wake_time"], "08:15")
        from aria_core.db.home_mode import set_home_mode
        set_home_mode("alice", "away")
        reminders = mobile_reminders_api.mobile_reminders("alice", days=2)["reminders"]
        self.assertIn("책 반납", reminders[0]["body"])
        self.client.put("/api/day-plan/wake", json={"user_id": "alice", "date": "2026-11-06", "time": "08:15", "enabled": False})
        self.assertEqual(list_alarms("alice", alarm_type="wake_up"), [])

    def test_wakeup_builder_keeps_the_alarm_owner(self):
        with patch.object(worker, "build_morning_wakeup_script", return_value="아침 안내") as build:
            self.assertEqual(worker._build_alarm_message({"alarm_type": "wake_up", "user_id": "alice"}), "아침 안내")
        build.assert_called_once_with(user_id="alice")

    def test_nightly_wake_choice_overrides_only_that_days_recurring_wakeup(self):
        identity = goals.add_goal(user_id="alice", title="기상", source="api", source_ref="daily-check:wake",
            reminder_enabled=True, reminder_kind="scheduled", preferred_time="07:00", reminder_weekdays=list(range(7)))
        self.client.put("/api/day-plan/wake", json={"user_id": "alice", "date": "2026-11-06", "time": "08:15", "enabled": True})
        from aria_core.db.home_mode import set_home_mode
        set_home_mode("alice", "away")
        reminders = mobile_reminders_api.mobile_reminders("alice", days=3)["reminders"]
        on_sixth = [row for row in reminders if row["recorded_on"] == "2026-11-06"]
        on_seventh = [row for row in reminders if row["recorded_on"] == "2026-11-07"]
        self.assertEqual([row["trigger_at"] for row in on_sixth], ["2026-11-06T08:15:00"])
        self.assertEqual([row["trigger_at"] for row in on_seventh], ["2026-11-07T07:00:00"])
        alarm = list_alarms("alice", alarm_type="goal_nudge")[0]
        tomorrow = datetime(2026, 11, 6, 7)
        with patch.object(worker, "now_local", return_value=tomorrow), patch.object(worker, "now_iso", return_value=tomorrow.isoformat()), patch.object(goals, "now_local", return_value=tomorrow), patch.object(worker, "_send_alarm_push") as send:
            self.assertFalse(worker.deliver_goal_checkin(alarm))
            send.assert_not_called()
        self.assertEqual(goals.get_goal(identity)["next_reminder_at"], "2026-11-07T07:00:00")

    def test_simple_wake_retains_its_clock_and_records_when_simplifying(self):
        identity = goals.add_goal(**reset_practices("alice")[0])
        goals.add_checkin(identity, user_id="alice", event_type="practice")
        daily_plan.simplify_practices("alice")
        goal = goals.get_goal(identity)
        self.assertEqual(goal["source_ref"], "daily-check:wake")
        self.assertEqual(goal["preferred_time"], "07:00")
        self.assertTrue(goal["reminder_enabled"])
        self.assertIsNone(goal["ends_on"])
        self.assertEqual(goal["practice_summary"]["total_days"], 1)

    def test_simplifying_archives_old_schedule_preserves_records_and_is_idempotent(self):
        old = goals.add_goal(**reset_practices("alice")[1])
        goals.add_checkin(old, user_id="alice", event_type="practice")
        unrelated = goals.add_goal(user_id="alice", title="개인적으로 정한 실천")
        first = daily_plan.simplify_practices("alice")
        second = daily_plan.simplify_practices("alice")
        self.assertEqual(first["archived"], 1)
        self.assertEqual(second, {"archived": 0, "created": []})
        self.assertEqual(goals.get_goal(old)["practice_summary"]["total_days"], 1)
        self.assertEqual(goals.get_goal(old)["status"], "archived")
        self.assertEqual(goals.get_goal(unrelated)["status"], "active")
        self.assertEqual(list_alarms("alice", alarm_type="goal_nudge"), [])

    def test_check_time_changes_from_rest_to_practice_but_not_note_edits(self):
        identity = goals.add_goal(user_id="alice", title="영양제")
        goals.add_checkin(identity, user_id="alice", event_type="rest")
        later = NOW + timedelta(minutes=10)
        with patch.object(goals, "now_local", return_value=later):
            practice = goals.add_checkin(identity, user_id="alice", event_type="practice")
        with patch.object(goals, "now_local", return_value=later + timedelta(minutes=10)):
            result = goals.add_checkin(identity, user_id="alice", event_type="practice", note="메모 수정")
        self.assertEqual(practice["practice_summary"]["today_checked_at"], later.isoformat())
        self.assertEqual(result["practice_summary"]["today_checked_at"], later.isoformat())
        self.assertEqual(goals.list_checkins(identity, user_id="alice")[0]["created_at"][:10], "2026-11-05")

    def test_migration_keeps_legacy_record_without_inventing_a_check_time(self):
        identity = goals.add_goal(user_id="alice", title="기상")
        goals.add_checkin(identity, user_id="alice", event_type="practice")
        conn = get_conn(); conn.execute("ALTER TABLE goal_checkins DROP COLUMN checked_at"); conn.commit(); conn.close()
        init_db(); init_db()
        summary = goals.get_goal(identity)["practice_summary"]
        self.assertEqual(summary["total_days"], 1)
        self.assertIsNone(summary["today_checked_at"])

    def test_explicit_conversation_list_is_saved_as_flexible_tasks(self):
        result = daily_plan_conversation.handle("내일 할 일: 책 반납, 과제 제출", "alice")
        self.assertTrue(result[1])
        self.assertEqual([row["title"] for row in daily_plan.list_items("alice", "2026-11-06")], ["책 반납", "과제 제출"])
        self.assertIsNone(daily_plan_conversation.handle("내일 할 일: 책 반납이라고 하면 무슨 뜻이야?", "alice"))

    def test_assistant_routes_a_bedtime_checklist_without_creating_timed_events(self):
        from apps.server.assistant_service import respond_to_user_text
        result = respond_to_user_text("내일 할 일: 책 반납, 과제 제출", user_id="alice", _skip_general_chat=True)
        self.assertTrue(result["mutated"], result)
        self.assertEqual(result["intent"], "daily_checklist", result)
        self.assertEqual(len(daily_plan.list_items("alice", "2026-11-06")), 2)

