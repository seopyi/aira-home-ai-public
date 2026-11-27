from datetime import datetime, timedelta
import os
import subprocess
import sys
import threading
import unittest
from unittest.mock import call, patch

from tests.test_support import temporary_sqlite_database
from fastapi.testclient import TestClient
from apps.server.main import app
from apps.server import assistant_service, daily_plan_api, mobile_reminders_api, morning_tabs
from aria_core.alarms import worker
from aria_core.db import goals, home_mode, daily_plan
from aria_core.db.calendar import add_event, get_alarm, get_alarm_by_dedupe_key, list_alarms, list_pending_alarms
from aria_core.db.sleep_log import get_open_session, list_sleep_timeline, start_sleep
from aria_core.goals import wake
from aria_core.goals.service import ensure_goal_reminders
from aria_core import home_audio, weather
import morning_script


class WakeCheckTests(unittest.TestCase):
    def setUp(self):
        context = temporary_sqlite_database()
        db_path = context.__enter__(); self.addCleanup(context.__exit__, None, None, None)
        self.now = datetime(2026, 11, 7, 7)
        for module in (worker, goals, home_mode, wake, daily_plan, daily_plan_api, mobile_reminders_api,
                       assistant_service, morning_script, morning_tabs, weather):
            clock = patch.object(module, "now_local", side_effect=lambda: self.now)
            clock.start(); self.addCleanup(clock.stop)
        for module in (worker, goals, home_mode):
            clock = patch.object(module, "now_iso", side_effect=lambda: self.now.isoformat(timespec="seconds"))
            clock.start(); self.addCleanup(clock.stop)
        for mock in (patch.dict(os.environ, {"ARIA_PRIMARY_USER_ID": "default", "USE_REMOTE_SERVER": "false", "ARIA_HOME_WAKE_TABS": "false"}),
                     patch.object(morning_tabs, "data_dir", return_value=db_path.parent),
                     patch.object(weather, "_request_items", return_value=[]),
                     patch.object(worker, "TTS_ENABLED", True),
                     patch.object(worker, "_deliver_alarm_audio", return_value=True),
                     patch.object(worker, "_play_wake_check_chime", return_value=False),
                     patch.object(worker, "_send_alarm_push", return_value=False),
                     patch.object(assistant_service, "ensure_proactive_alarms", return_value={})):
            value = mock.start(); self.addCleanup(mock.stop)
            if hasattr(value, "_mock_name"):
                setattr(self, value._mock_name.removeprefix("_"), value)
        self.client = TestClient(app)
        self.identity = goals.add_goal(user_id="default", title="기상", source_ref="daily-check:wake",
            reminder_enabled=True, reminder_kind="scheduled", reminder_delivery_mode="auto",
            reminder_interval_days=1, preferred_time="07:00", reminder_weekdays=list(range(7)),
            next_reminder_at=self.now.isoformat())
        self.initial = get_alarm_by_dedupe_key("default", f"goal_nudge:{self.identity}")

    def repeat(self):
        return get_alarm_by_dedupe_key("default", wake.key(self.now.date().isoformat()))

    def start(self):
        self.assertTrue(worker.deliver_goal_checkin(self.initial))
        self.assertIsNotNone(self.repeat())

    def tick(self, clock):
        self.now = datetime.fromisoformat("2026-11-07T" + clock)
        return worker.deliver_goal_checkin(self.repeat())

    def test_speaker_reads_wonmi_weather_and_only_the_first_upcoming_event(self):
        daily_plan.add_item("default", "2026-11-07", "할 일 예시")
        add_event("default", "이미 지난 일정", "2026-11-07T06:00:00", "2026-11-07T06:30:00")
        add_event("default", "회의", "2026-11-07T09:00:00", "2026-11-07T10:00:00", location="사무실")
        add_event("default", "두 번째 일정", "2026-11-07T11:00:00", "2026-11-07T12:00:00")
        self.request_items.return_value = [{"category": "T1H", "obsrValue": "7.3"}]
        with patch.object(morning_script, "get_last_night_sleep_hours", return_value=7):
            self.start()
        self.assertEqual(self.deliver_alarm_audio.call_args.args[1],
                         "좋은 아침이에요. 지금 오전 7시예요. 잘 주무셨어요. 부천시 원미구 날씨예요. "
                         "기온은 7.3도 정도예요, 비는 오지 않고 있어요. 오늘 첫 일정은 오전 9시 회의입니다. 좋은 하루 되세요.")
        self.request_items.assert_called_once_with(weather.CURRENT_BASE_URL, base_date="20261107", base_time="0600", nx=57, ny=125)

    @unittest.skipUnless(sys.platform == "darwin", "native macOS browser dispatch")
    def test_wake_button_and_voice_open_the_same_tabs_once_in_home_mode(self):
        path = f"/api/goals/{self.identity}/checkins"
        music = ["/usr/bin/open", "-g", "https://music.youtube.com/"]
        site = ["/usr/bin/open", "http://127.0.0.1:3000"]
        with patch.dict(os.environ, {"ARIA_HOME_WAKE_TABS": "true", "MY_WEBSITE_ENABLED": "true",
                                     "MY_WEBSITE_URL": "http://127.0.0.1:3000"}), patch.object(morning_tabs.subprocess, "run") as launch:
            home_mode.set_home_mode("default", "away")
            self.assertEqual(self.client.post(path, json={"event_type": "practice"}).status_code, 201)
            launch.assert_not_called()
            home_mode.set_home_mode("default", "home")
            self.assertEqual(self.client.post(path, json={"event_type": "practice"}).status_code, 201)
            assistant_service.respond_to_user_text("일어났어", _skip_general_chat=True)
            self.assertEqual(launch.call_args_list, [call(command, check=True, capture_output=True, timeout=3)
                                                     for command in (music, site)])
            self.now += timedelta(days=1)
            assistant_service.respond_to_user_text("기상완", _skip_general_chat=True)
            self.assertEqual(launch.call_count, 4)

    @unittest.skipUnless(sys.platform == "darwin", "native macOS browser dispatch")
    def test_failed_tab_can_retry_without_reopening_the_successful_tab(self):
        with patch.dict(os.environ, {"ARIA_HOME_WAKE_TABS": "true", "MY_WEBSITE_ENABLED": "true",
                                     "MY_WEBSITE_URL": "http://127.0.0.1:3000"}), patch.object(morning_tabs.subprocess, "run") as launch:
            launch.side_effect = [subprocess.CalledProcessError(1, "/usr/bin/open"), None, None]
            with self.assertLogs(morning_tabs.logger, "WARNING"):
                morning_tabs.open_after_wake("default")
            morning_tabs.open_after_wake("default")
            self.assertEqual([entry.args[0][-1] for entry in launch.call_args_list],
                             ["https://music.youtube.com/", "http://127.0.0.1:3000", "https://music.youtube.com/"])

    def test_briefing_once_then_five_minutes_and_ten_minutes_without_a_count_limit(self):
        self.start()
        self.assertEqual(self.repeat()["trigger_at"], "2026-11-07T07:05:00")
        self.assertEqual(goals.get_goal(self.identity)["next_reminder_at"], "2026-11-08T07:00:00")
        self.assertFalse(worker.deliver_goal_checkin(self.initial))
        for clock, due in (("07:05:00", "07:10:00"), ("07:10:00", "07:15:00"),
                           ("07:15:00", "07:20:00"), ("07:20:00", "07:25:00"),
                           ("07:25:00", "07:30:00"), ("07:30:00", "07:40:00"),
                           ("07:40:00", "07:50:00"), ("08:40:00", "08:50:00")):
            result = self.tick(clock)
            self.assertEqual(self.repeat()["trigger_at"][11:], due)
            if clock != "08:40:00":
                self.assertTrue(result)
        self.assertEqual(self.deliver_alarm_audio.call_count, 8)
        self.assertNotIn("오늘 할 일", self.deliver_alarm_audio.call_args.args[1])
        self.assertLess(len(self.deliver_alarm_audio.call_args.args[1]), 40)
        self.assertEqual(self.play_wake_check_chime.call_count, 7)

    def test_api_check_cancels_repeat_and_keeps_first_check_time(self):
        self.start(); stale = self.repeat()
        self.now += timedelta(minutes=7)
        path = f"/api/goals/{self.identity}/checkins"
        first = self.client.post(path, json={"event_type": "practice"})
        self.assertEqual(first.status_code, 201, first.text)
        self.assertEqual(first.json()["practice_summary"]["today_checked_at"], "2026-11-07T07:07:00")
        self.assertIsNone(self.repeat())
        self.now += timedelta(minutes=5)
        self.assertFalse(worker.deliver_goal_checkin(stale))
        second = self.client.post(path, json={"event_type": "practice"}).json()
        self.assertEqual(second["practice_summary"]["today_checked_at"], "2026-11-07T07:07:00")
        self.assertEqual(self.deliver_alarm_audio.call_count, 1)

    def test_voice_checks_same_practice_once_and_records_wake(self):
        self.start(); self.now += timedelta(minutes=6)
        reply = assistant_service.respond_to_user_text("일어났어", _skip_general_chat=True)
        self.assertTrue(reply["mutated"], reply)
        self.assertEqual(goals.get_goal(self.identity)["practice_summary"]["today_checked_at"], "2026-11-07T07:06:00")
        self.assertIsNone(self.repeat())
        self.now += timedelta(minutes=2)
        retry = assistant_service.respond_to_user_text("기상완", _skip_general_chat=True)
        self.assertFalse(retry["mutated"], retry)
        self.assertIn("07:06", retry["answer"])
        self.assertEqual(len(list_sleep_timeline("default", self.now.date())), 1)

    def test_app_check_then_voice_does_not_move_timestamp_or_duplicate_wake(self):
        self.start()
        goals.add_checkin(self.identity, event_type="practice")
        self.now += timedelta(minutes=10)
        reply = assistant_service.respond_to_user_text("일어났어", _skip_general_chat=True)
        self.assertFalse(reply["mutated"])
        self.assertEqual(goals.get_goal(self.identity)["practice_summary"]["today_checked_at"], "2026-11-07T07:00:00")

    def test_a_later_nap_can_still_end_after_morning_practice_was_checked(self):
        goals.add_checkin(self.identity, event_type="practice")
        self.now = self.now.replace(hour=14)
        start_sleep("default", sleep_at=self.now.isoformat())
        self.now += timedelta(minutes=30)
        reply = assistant_service.respond_to_user_text("일어났어", _skip_general_chat=True)
        self.assertTrue(reply["mutated"], reply)
        self.assertIsNone(get_open_session("default"))
        self.assertIn("30분", reply["answer"])
        self.assertEqual(goals.get_goal(self.identity)["practice_summary"]["today_checked_at"], "2026-11-07T07:00:00")

    def test_snooze_during_speech_is_not_overwritten_by_completion(self):
        self.start()
        def during_speech(*args):
            self.assertEqual(wake.snooze("default"), "07:15")
            return True
        self.deliver_alarm_audio.side_effect = during_speech
        self.assertTrue(self.tick("07:05:00"))
        self.assertEqual(self.repeat()["trigger_at"], "2026-11-07T07:15:00")

    def test_snooze_persists_and_stale_worker_snapshot_cannot_delete_it(self):
        self.start(); old = self.repeat(); self.now += timedelta(minutes=6)
        reply = assistant_service.respond_to_user_text("10분만 더", _skip_general_chat=True)
        self.assertEqual(reply["intent"], "wake_snooze", reply)
        self.assertTrue(reply["mutated"])
        self.assertEqual(self.repeat()["trigger_at"], "2026-11-07T07:16:00")
        self.assertFalse(worker.deliver_goal_checkin(old))
        self.assertIsNotNone(self.repeat())
        ensure_goal_reminders()
        self.assertEqual(self.repeat()["trigger_at"], "2026-11-07T07:16:00")
        self.assertFalse(self.tick("07:15:59"))
        self.assertTrue(self.tick("07:16:00"))
        self.assertEqual(self.repeat()["trigger_at"], "2026-11-07T07:21:00")

    def test_snooze_outside_active_wake_does_not_create_an_alarm(self):
        reply = assistant_service.respond_to_user_text("10분만 더", _skip_general_chat=True)
        self.assertFalse(reply["mutated"])
        self.assertIsNone(self.repeat())
        self.assertEqual(len(list_alarms()), 1)

    def test_questions_negation_and_other_people_never_check_or_snooze(self):
        self.start(); initial = self.repeat()
        for text in ("일어났어?", "아직 안 일어났어", "동생이 일어났어", "10분만 더?", '"10분만 더"라고 말하면 돼?', "10분만 더 미루지 마"):
            with self.subTest(text=text), patch.object(assistant_service, "_handle_general_chat", return_value=("확인했어요.", False)):
                assistant_service.respond_to_user_text(text, _skip_general_chat=True)
                self.assertEqual(self.repeat()["trigger_at"], initial["trigger_at"])
                self.assertIsNone(goals.get_goal(self.identity)["practice_summary"]["today_status"])

    def test_check_between_chime_and_speech_prevents_speech_and_rescheduling(self):
        self.start()
        self.play_wake_check_chime.side_effect = lambda: goals.add_checkin(self.identity, event_type="practice")
        self.assertFalse(self.tick("07:05:00"))
        self.assertIsNone(self.repeat())
        self.assertEqual(self.deliver_alarm_audio.call_count, 1)

    def test_failed_initial_delivery_never_starts_a_cycle(self):
        self.deliver_alarm_audio.return_value = False
        self.assertFalse(worker.deliver_goal_checkin(self.initial))
        self.assertIsNone(self.repeat())
        self.assertEqual(get_alarm(self.initial["id"])["is_triggered"], 0)

    def test_failed_repeat_retries_same_slot_and_does_not_advance(self):
        self.start(); self.deliver_alarm_audio.return_value = False
        self.assertFalse(self.tick("07:05:00"))
        self.assertEqual(self.repeat()["trigger_at"], "2026-11-07T07:05:00")
        self.deliver_alarm_audio.return_value = True
        self.assertTrue(self.tick("07:05:10"))
        self.assertEqual(self.repeat()["trigger_at"], "2026-11-07T07:10:00")

    def test_away_switch_cancels_and_home_return_does_not_replay(self):
        self.start(); old = self.repeat()
        self.now += timedelta(minutes=2); home_mode.set_home_mode("default", "away")
        self.now += timedelta(minutes=3)
        self.assertFalse(worker.deliver_goal_checkin(old)); self.assertIsNone(self.repeat())
        home_mode.set_home_mode("default", "home")
        self.assertFalse(worker.deliver_goal_checkin(old)); self.assertIsNone(self.repeat())

    def test_time_change_cancels_repeats(self):
        self.start()
        goals.update_goal(self.identity, preferred_time="08:00")
        self.assertIsNone(self.repeat())
        self.assertEqual(self.deliver_alarm_audio.call_count, 1)

    def test_disable_cancels_repeats(self):
        self.start()
        goals.update_goal(self.identity, reminder_enabled=False)
        self.assertIsNone(self.repeat())

    def test_archive_cancels_repeats(self):
        self.start()
        goals.update_goal(self.identity, status="archived")
        self.assertIsNone(self.repeat())

    def test_rest_cancels_repeats_without_marking_practice(self):
        self.start()
        goals.add_checkin(self.identity, event_type="rest")
        self.assertIsNone(self.repeat())
        self.assertEqual(goals.get_goal(self.identity)["practice_summary"]["today_status"], "rest")

    def test_mobile_only_briefing_does_not_start_home_repeats(self):
        self.now -= timedelta(seconds=1)
        goals.update_goal(self.identity, reminder_delivery_mode="notification")
        self.initial = get_alarm(self.initial["id"])
        self.now += timedelta(seconds=1)
        self.send_alarm_push.return_value = True
        self.assertTrue(worker.deliver_goal_checkin(self.initial))
        self.assertIsNone(self.repeat())
        self.deliver_alarm_audio.assert_not_called()

    def test_successful_chime_does_not_replay_every_poll_if_speech_fails(self):
        self.start()
        self.play_wake_check_chime.return_value = True
        self.deliver_alarm_audio.return_value = False
        self.assertTrue(self.tick("07:05:00"))
        self.assertEqual(self.repeat()["trigger_at"], "2026-11-07T07:10:00")

    def test_final_day_repeats_even_when_no_next_morning_alarm_exists(self):
        self.now -= timedelta(seconds=1)
        goals.update_goal(self.identity, ends_on="2026-11-07")
        self.initial = get_alarm(self.initial["id"])
        self.now += timedelta(seconds=1)
        self.start()
        self.assertIsNone(goals.get_goal(self.identity)["next_reminder_at"])
        self.assertTrue(self.tick("07:05:00"))

    def test_worker_dispatches_dated_wake_without_legacy_camera_or_escalation(self):
        self.client.put("/api/day-plan/wake", json={"date": "2026-11-07", "time": "08:00", "enabled": True})
        self.now = self.now.replace(hour=8)
        with patch.object(worker, "init_db"), patch.object(worker.time, "sleep", side_effect=KeyboardInterrupt), patch.object(worker, "mark_alarm_escalation") as escalation:
            worker.run_loop()
        escalation.assert_not_called()
        self.assertIsNotNone(self.repeat())
        self.assertEqual(self.repeat()["trigger_at"], "2026-11-07T08:05:00")

    def test_dated_wake_before_or_after_check_does_not_restart_repeats(self):
        goals.add_checkin(self.identity, event_type="practice")
        self.client.put("/api/day-plan/wake", json={"date": "2026-11-07", "time": "08:00", "enabled": True})
        self.now = self.now.replace(hour=8)
        alarm = get_alarm_by_dedupe_key("default", "day-plan:wake:2026-11-07")
        self.assertFalse(worker.deliver_day_plan_wake(alarm))
        self.assertTrue(get_alarm(alarm["id"])["is_triggered"])
        self.assertIsNone(self.repeat())
        self.deliver_alarm_audio.assert_not_called()

    def test_new_day_discards_yesterdays_repeat_and_does_not_check_today(self):
        self.start(); old = self.repeat()
        self.now += timedelta(days=1)
        self.assertFalse(worker.deliver_goal_checkin(old))
        self.assertIsNone(get_alarm(old["id"]))
        self.assertIsNone(goals.get_goal(self.identity)["practice_summary"]["today_status"])
        self.assertEqual(len(list_pending_alarms(self.now.isoformat())), 1)

    def test_sync_and_restart_do_not_backfill_a_past_morning_cycle(self):
        goals.mark_reminder_delivered(self.identity, delivered_at=self.now.isoformat())
        self.now += timedelta(hours=7)
        ensure_goal_reminders(); ensure_goal_reminders()
        self.assertIsNone(self.repeat())
        self.assertEqual(self.deliver_alarm_audio.call_count, 0)

    def test_repeat_is_hidden_from_mobile_calendar_and_reminder_reservations(self):
        self.start()
        rows = self.client.get("/api/mobile/reminders?days=2").json()["reminders"]
        self.assertFalse(any(row["id"] == self.repeat()["id"] for row in rows))

    def test_foreign_user_cannot_stop_or_snooze_owners_cycle(self):
        self.start(); old = self.repeat()
        self.assertIsNone(wake.snooze("guest"))
        response = self.client.post(f"/api/goals/{self.identity}/checkins", json={"user_id": "guest", "event_type": "practice"})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.repeat()["trigger_at"], old["trigger_at"])

    def test_dated_wake_override_uses_same_gentle_cycle_and_check(self):
        reply = self.client.put("/api/day-plan/wake", json={"date": "2026-11-07", "time": "08:00", "enabled": True})
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertFalse(worker.deliver_goal_checkin(self.initial))
        alarm = get_alarm_by_dedupe_key("default", "day-plan:wake:2026-11-07")
        self.now = self.now.replace(hour=8)
        self.assertTrue(worker.deliver_day_plan_wake(alarm))
        self.assertTrue(get_alarm(alarm["id"])["is_triggered"])
        self.assertEqual(self.repeat()["trigger_at"], "2026-11-07T08:05:00")
        self.assertFalse(worker.deliver_day_plan_wake(alarm))
        goals.add_checkin(self.identity, event_type="practice")
        self.assertIsNone(self.repeat())

    def test_dated_wake_edit_cancels_old_repeat_and_starts_at_new_clock(self):
        self.start()
        response = self.client.put("/api/day-plan/wake", json={"date": "2026-11-07", "time": "09:00", "enabled": True})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self.repeat())
        alarm = get_alarm_by_dedupe_key("default", "day-plan:wake:2026-11-07")
        self.now = self.now.replace(hour=9)
        self.assertTrue(worker.deliver_day_plan_wake(alarm))
        self.assertEqual(self.repeat()["trigger_at"], "2026-11-07T09:05:00")

    def test_disabling_practice_reminders_also_stops_a_dated_wake_cycle(self):
        self.client.put("/api/day-plan/wake", json={"date": "2026-11-07", "time": "08:00", "enabled": True})
        alarm = get_alarm_by_dedupe_key("default", "day-plan:wake:2026-11-07")
        self.now = self.now.replace(hour=8)
        self.assertTrue(worker.deliver_day_plan_wake(alarm))
        goals.update_goal(self.identity, reminder_enabled=False)
        self.assertIsNone(self.repeat())

    def test_audio_guard_stops_playback_on_confirmation_and_restores_normal_audio(self):
        self.start(); row = self.repeat(); cancelled = threading.Event()
        with home_audio.playback_condition(lambda: wake.current(row) is not None):
            with home_audio.guard_playback(cancelled.set) as allowed:
                self.assertTrue(allowed)
                goals.add_checkin(self.identity, event_type="practice")
                self.assertTrue(cancelled.wait(2))
            self.assertFalse(home_audio.home_audio_allowed())
        self.assertTrue(home_audio.home_audio_allowed())
