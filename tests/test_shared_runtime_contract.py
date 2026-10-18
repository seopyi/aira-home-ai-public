from __future__ import annotations

import importlib
import sqlite3
import unittest
from datetime import timedelta
from unittest.mock import patch

from tests.test_support import temporary_sqlite_database

from aria_core import location, user_profile, weather
from aria_core.alarms import service as alarm_service
from aria_core.alarms import worker as alarm_worker
from aria_core.db import calendar
from aria_core.db.bootstrap import init_db
from aria_core.notifications import fcm
from aria_core.reports import weekly
from aria_core.time_utils import now_local


class SharedRuntimeContractTests(unittest.TestCase):
    def test_location_and_weather_desktop_adapters_reuse_canonical_functions(self) -> None:
        desktop_location = importlib.import_module("home_location")
        desktop_weather = importlib.import_module("weather_client")

        self.assertIs(desktop_location.get_current_home_location, location.get_current_home_location)
        self.assertIs(desktop_weather.get_weather_report, weather.get_weather_report)
        self.assertEqual(location._latlon_to_xy(37.5665, 126.9780), (60, 127))

    def test_report_fcm_and_bootstrap_desktop_adapters_reuse_canonical_functions(self) -> None:
        desktop_report = importlib.import_module("weekly_report")
        desktop_fcm = importlib.import_module("fcm_sender")
        desktop_init = importlib.import_module("init_db")

        self.assertIs(desktop_report.get_weekly_report_text, weekly.get_weekly_report_text)
        self.assertIs(desktop_fcm.register_token, fcm.register_token)
        self.assertIs(desktop_init.init_db, init_db)

        desktop_alarm_service = importlib.import_module("alarm_service")
        self.assertIs(desktop_alarm_service.create_or_update_alarm, alarm_service.create_or_update_alarm)
        desktop_user_profile = importlib.import_module("user_profile")
        self.assertIs(desktop_user_profile.update_preference, user_profile.update_preference)

    def test_database_bootstrap_is_repeatable_and_fcm_tokens_use_shared_db(self) -> None:
        with temporary_sqlite_database() as db_path:
            init_db()
            token_id = fcm.register_token("contract-token", platform="ios")
            self.assertTrue(token_id)
            self.assertEqual(fcm.get_user_tokens(), ["contract-token"])

            connection = sqlite3.connect(db_path)
            try:
                count = connection.execute(
                    "SELECT COUNT(*) FROM device_tokens WHERE token = ?",
                    ("contract-token",),
                ).fetchone()[0]
            finally:
                connection.close()
            self.assertEqual(count, 1)

    def test_alarm_worker_builds_messages_without_desktop_delivery_modules(self) -> None:
        alarm = {
            "id": "alarm-contract",
            "title": "Contract alarm",
            "alarm_type": "default",
            "trigger_at": "2026-08-05T08:00:00",
        }
        message = alarm_worker._build_alarm_message(alarm)
        self.assertIn("Contract alarm", message)

        with patch.object(alarm_worker, "ARIA_TTS_BRIDGE_URL", ""):
            self.assertFalse(alarm_worker._deliver_via_tts_bridge(message))

        with temporary_sqlite_database(), patch("aria_core.home_audio.home_audio_allowed",return_value=True):
            self.assertFalse(alarm_worker._should_deliver_alarm_audio({"delivery_mode": "notification"}))
            self.assertTrue(alarm_worker._should_deliver_alarm_audio({"delivery_mode": "alarm"}))

    def test_event_reminders_are_deduplicated_updated_and_deleted_with_event(self) -> None:
        with temporary_sqlite_database():
            start = now_local().replace(microsecond=0) + timedelta(days=1)
            event_id = calendar.add_event(
                user_id="default",
                title="계약 테스트 일정",
                start_at=start.isoformat(),
                end_at=(start + timedelta(hours=1)).isoformat(),
            )

            initial = calendar.list_alarms(
                event_id=event_id,
                alarm_type="schedule_reminder",
                include_triggered=True,
            )
            self.assertEqual(len(initial), 2)
            initial_ids = {alarm["id"] for alarm in initial}

            moved_start = start + timedelta(hours=2)
            calendar.update_event(
                event_id,
                start_at=moved_start.isoformat(),
                end_at=(moved_start + timedelta(hours=1)).isoformat(),
            )
            updated = calendar.list_alarms(
                event_id=event_id,
                alarm_type="schedule_reminder",
                include_triggered=True,
            )
            self.assertEqual(len(updated), 2)
            self.assertEqual({alarm["id"] for alarm in updated}, initial_ids)

            calendar.delete_event(event_id)
            remaining = calendar.list_alarms(
                event_id=event_id,
                alarm_type="schedule_reminder",
                include_triggered=True,
            )
            self.assertEqual(remaining, [])


if __name__ == "__main__":
    unittest.main()
