from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from tests.test_support import temporary_sqlite_database
from apps.server import assistant_service
from apps.server.main import app
from aria_core.alarms import worker
from aria_core.db.calendar import list_alarms, list_tasks


class MedicationReminderContractTests(unittest.TestCase):
    def test_short_request_records_medicine_and_speaks_six_hours_later(self):
        now = datetime(2026, 10, 1, 21, 12, 13)
        phrase = "방금 피부약 먹었어 기록해주고 6시간뒤에알려줘"
        with (
            temporary_sqlite_database(),
            patch.dict(os.environ, {"ARIA_PRIMARY_USER_ID": "medicine-user"}),
            patch.object(assistant_service, "now_local", return_value=now),
            patch.object(assistant_service, "_handle_general_chat", side_effect=AssertionError("must stay local")),
        ):
            response = TestClient(app).post("/server/assistant/respond", json={
                "user_text": phrase, "user_id": "medicine-user", "history": [],
            })
            self.assertEqual(response.status_code, 200)
            result = response.json()
            self.assertTrue(result["handled"], result)
            self.assertTrue(result["mutated"])
            self.assertEqual(result["intent"], "medication_record_reminder")
            self.assertIn("음성으로", result["answer"])
            self.assertIn("내일 오전 3시 12분", result["answer"])

            records = list_tasks("medicine-user", include_completed=True)
            alarms = list_alarms("medicine-user")
            self.assertEqual(len(records), 1)
            self.assertEqual(len(alarms), 1)
            self.assertEqual(records[0]["title"], "[메모] 피부약 복용")
            self.assertIn(now.isoformat(), records[0]["description"])
            self.assertEqual(alarms[0]["task_id"], records[0]["id"])
            self.assertEqual(alarms[0]["source_text"], phrase)
            self.assertEqual(alarms[0]["trigger_at"], (now + timedelta(hours=6)).isoformat())
            self.assertEqual(json.loads(alarms[0]["payload_json"])["recorded_at"], now.isoformat())
            self.assertTrue(worker._should_deliver_alarm_audio(alarms[0]))
            message = worker._build_alarm_message(alarms[0])
            self.assertIn("피부약", message)
            self.assertIn("6시간", message)
            self.assertNotIn("먹어", message)
            self.assertEqual(list_alarms("another-user"), [])
            self.assertEqual(list_tasks("another-user", include_completed=True), [])

    def test_spacing_typo_and_spoken_number_variants_keep_both_actions(self):
        phrases = [
            "방금 피부약 먹었어 기록ㄱ해주고 6시간뒤에알려줘",
            "방금피부약먹었어기록해주고6시간뒤에알려줘",
            "피부약을 먹었어요. 기록해주고, 여섯 시간 후에 알려주세요",
            "방금 나 피부약 먹었어 기록하고 6시간 뒤에 알려줘",
            "지금 혈압약 복용했어 메모해주고 30분 후에 알려줘",
            "방금 비타민 먹었어 기록해주고 그리고 2시간 뒤에 알려줘",
        ]
        for phrase in phrases:
            with self.subTest(phrase=phrase), temporary_sqlite_database(), patch.dict(os.environ, {"ARIA_PRIMARY_USER_ID": "variant-user"}), patch.object(
                assistant_service, "_handle_general_chat", side_effect=AssertionError("must stay local"),
            ):
                result = assistant_service.respond_to_user_text(phrase, user_id="variant-user")
                self.assertEqual(result.get("intent"), "medication_record_reminder", result)
                self.assertEqual(len(list_tasks("variant-user", include_completed=True)), 1)
                self.assertEqual(len(list_alarms("variant-user")), 1)
                self.assertTrue(worker._should_deliver_alarm_audio(list_alarms("variant-user")[0]))

    def test_explicit_silent_delivery_is_respected(self):
        for hint in ("조용히", "소리 없이", "알림만"):
            with self.subTest(hint=hint), temporary_sqlite_database():
                result = assistant_service.respond_to_user_text(
                    f"방금 피부약 먹었어 기록해주고 6시간 뒤에 {hint} 알려줘",
                    user_id="silent-user",
                )
                self.assertTrue(result["mutated"])
                alarm = list_alarms("silent-user")[0]
                self.assertFalse(worker._should_deliver_alarm_audio(alarm))
                self.assertIn("조용한 알림", result["answer"])

    def test_worker_delivers_due_reminder_once(self):
        now = datetime(2026, 10, 1, 21)
        with (
            temporary_sqlite_database(),
            patch.dict(os.environ, {"ARIA_PRIMARY_USER_ID": "worker-user"}),
            patch.object(assistant_service, "now_local", return_value=now),
            patch.object(assistant_service, "ensure_proactive_alarms", return_value={}),
        ):
            assistant_service.respond_to_user_text(
                "방금 피부약 먹었어 기록해주고 6시간뒤에알려줘", user_id="worker-user",
            )
            with (
                patch.object(worker, "now_iso", return_value=(now + timedelta(hours=6)).isoformat()),
                patch.object(worker, "now_local", return_value=now + timedelta(hours=6)),
                patch.object(worker, "USE_LOCAL_TTS", True),
                patch.object(worker, "ARIA_ALLOW_PAID_AI", False),
                patch.object(worker, "_HAS_FCM", False),
                patch.object(worker, "_deliver_alarm_audio", return_value=True) as deliver,
                patch.object(worker.time, "sleep", side_effect=KeyboardInterrupt),
            ):
                worker.run_loop()
                worker.run_loop()
                deliver.assert_called_once_with(None, "피부약 복용을 기록한 뒤 6시간이 지났어요.")
            self.assertEqual(list_alarms("worker-user"), [])
            self.assertEqual(list_alarms("worker-user", include_triggered=True)[0]["is_triggered"], 1)

    def test_invalid_delay_does_not_leave_a_partial_record(self):
        for delay in ("0분", "337시간"):
            with self.subTest(delay=delay), temporary_sqlite_database():
                result = assistant_service.respond_to_user_text(
                    f"방금 피부약 먹었어 기록해주고 {delay} 뒤에 알려줘",
                    user_id="invalid-delay-user",
                )
                self.assertTrue(result["handled"])
                self.assertFalse(result["mutated"])
                self.assertEqual(list_tasks("invalid-delay-user", include_completed=True), [])
                self.assertEqual(list_alarms("invalid-delay-user"), [])

    def test_failed_alarm_creation_does_not_claim_success_or_leave_record(self):
        with temporary_sqlite_database(), patch.object(
            assistant_service, "create_or_update_alarm", side_effect=RuntimeError("test alarm failure"),
        ), self.assertLogs(assistant_service.logger, level="ERROR"):
            result = assistant_service.respond_to_user_text(
                "방금 피부약 먹었어 기록해주고 6시간뒤에알려줘",
                user_id="failed-alarm-user",
            )
            self.assertFalse(result["handled"])
            self.assertEqual(list_tasks("failed-alarm-user", include_completed=True), [])
            self.assertEqual(list_alarms("failed-alarm-user"), [])

    def test_existing_relative_alarm_keeps_title_and_notification_default(self):
        with temporary_sqlite_database(), patch.dict(os.environ, {"ARIA_PRIMARY_USER_ID": "alarm-user"}):
            assistant_service.respond_to_user_text("6시간 뒤에 피부약 알람 맞춰줘", user_id="alarm-user")
            alarm = list_alarms("alarm-user")[0]
            self.assertEqual(alarm["title"], "피부약")
            self.assertTrue(worker._should_deliver_alarm_audio(alarm))
            assistant_service.respond_to_user_text("6시간 뒤에 알려줘", user_id="notification-user")
            quiet = list_alarms("notification-user")[0]
            self.assertEqual(quiet["title"], "6시간 뒤 알림")
            self.assertFalse(worker._should_deliver_alarm_audio(quiet))


if __name__ == "__main__":
    unittest.main()
