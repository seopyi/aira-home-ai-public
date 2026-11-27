from datetime import datetime, timedelta
import json
import os
import unittest
from unittest.mock import Mock, patch

from tests.test_support import temporary_sqlite_database
from fastapi.testclient import TestClient
from apps.server.main import app
from apps.server import mobile_reminders_api
from aria_core.alarms import worker
from aria_core.db import goals, home_mode
from aria_core.db.calendar import add_alarm, delete_alarm, get_alarm, list_alarms, update_alarm
from aria_core.notifications.routing import alarm_channels
from aria_core.goals.service import goal_id_from_alarm, goal_nudge_message

NOW = datetime(2026, 10, 26, 19, 59)


class NotificationRoutingTests(unittest.TestCase):
    def setUp(self):
        context = temporary_sqlite_database()
        context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        for module in (worker, home_mode, goals, mobile_reminders_api):
            clock = patch.object(module, "now_local", return_value=NOW)
            clock.start(); self.addCleanup(clock.stop)
        for module in (worker, home_mode, goals):
            clock = patch.object(module, "now_iso", return_value=NOW.isoformat())
            clock.start(); self.addCleanup(clock.stop)
        env = patch.dict(os.environ, {"ARIA_PRIMARY_USER_ID": "default", "USE_REMOTE_SERVER": "false"})
        env.start(); self.addCleanup(env.stop)
        self.client = TestClient(app)

    def alarm(self, mode="auto", user="default", **values):
        identity = add_alarm(user_id=user, trigger_at=(NOW + timedelta(minutes=1)).isoformat(),
                             title="헬스장 갈 시간", delivery_mode=mode, **values)
        return get_alarm(identity)

    def snapshot(self, user="default"):
        response = self.client.get("/api/mobile/reminders", params={"user_id": user})
        self.assertEqual(response.status_code, 200)
        return response.json()

    def due_goal(self, mode="auto"):
        identity = goals.add_goal(user_id="default", title="일본어", reminder_enabled=True,
                                  reminder_delivery_mode=mode, next_reminder_at=NOW.isoformat(),
                                  reminder_weekdays=list(range(7)))
        return identity, next(row for row in list_alarms(alarm_type="goal_nudge") if goal_id_from_alarm(row) == identity)

    def test_home_auto_speaks_once_without_push(self):
        alarm = self.alarm()
        with patch.object(worker, "_deliver_alarm_audio", return_value=True) as audio, patch.object(worker, "_send_alarm_push") as push:
            self.assertTrue(worker.deliver_alarm(alarm))
            audio.assert_called_once(); push.assert_not_called()

    def test_away_routes_to_phone_without_home_audio(self):
        alarm = self.alarm()
        home_mode.set_home_mode("default", "away")
        sender = Mock(); sender.alarm_event.return_value = 1
        with patch.object(worker, "_deliver_alarm_audio") as audio, patch.object(worker, "_HAS_FCM", True), patch.object(worker, "_fcm", sender):
            self.assertTrue(worker.deliver_alarm(alarm))
            audio.assert_not_called(); sender.alarm_event.assert_called_once_with(alarm)

    def test_audio_failure_falls_back_and_zero_push_is_not_delivery(self):
        alarm = self.alarm()
        with patch.object(worker, "_deliver_alarm_audio", return_value=False), patch.object(worker, "_send_alarm_push", return_value=True) as push:
            self.assertTrue(worker.deliver_alarm(alarm)); push.assert_called_once()
        sender = Mock(); sender.alarm_event.return_value = 0
        home_mode.set_home_mode("default", "away")
        with patch.object(worker, "_HAS_FCM", True), patch.object(worker, "_fcm", sender):
            self.assertFalse(worker.deliver_alarm(alarm))

    def test_explicit_mobile_mode_stays_mobile_at_home(self):
        alarm = self.alarm("notification")
        with patch.object(worker, "_deliver_alarm_audio") as audio, patch.object(worker, "_send_alarm_push", return_value=True):
            self.assertTrue(worker.deliver_alarm(alarm)); audio.assert_not_called()

    def test_other_user_is_never_spoken_on_primary_speaker(self):
        self.assertEqual(alarm_channels({"user_id": "guest", "delivery_mode": "auto"}, "home"), (False, True))

    def test_mode_switch_during_audio_hands_off_to_mobile(self):
        alarm = self.alarm()
        def switch_away(*_):
            home_mode.set_home_mode("default", "away")
            return True
        with patch.object(worker, "_deliver_alarm_audio", side_effect=switch_away), patch.object(worker, "_send_alarm_push", return_value=True) as push:
            self.assertTrue(worker.deliver_alarm(alarm)); push.assert_called_once()

    def test_worker_still_sends_mobile_without_a_tts_backend(self):
        alarm = self.alarm()
        home_mode.set_home_mode("default", "away")
        sender = Mock(); sender.alarm_event.return_value = 1
        with (patch.dict(os.environ, {"OPENAI_API_KEY": ""}),
              patch.object(worker, "TTS_ENABLED", True), patch.object(worker, "USE_LOCAL_TTS", False),
              patch.object(worker, "ARIA_TTS_BRIDGE_URL", ""), patch.object(worker, "_HAS_FCM", True),
              patch.object(worker, "_fcm", sender), patch.object(worker, "init_db"),
              patch.object(worker, "list_pending_alarms", return_value=[alarm]),
              patch.object(worker.time, "sleep", side_effect=KeyboardInterrupt)):
            worker.run_loop()
        sender.alarm_event.assert_called_once()
        self.assertTrue(get_alarm(alarm["id"])["is_triggered"])

    def test_api_accepts_auto_and_rejects_invalid_delivery(self):
        body = {"title": "공부", "trigger_at": (NOW + timedelta(hours=1)).isoformat()}
        identity = self.client.post("/api/alarms", json=body).json()["id"]
        self.assertEqual(get_alarm(identity)["delivery_mode"], "auto")
        self.assertEqual(self.client.patch(f"/api/alarms/{identity}", json={"delivery_mode": "auto"}).status_code, 200)
        self.assertEqual(self.client.post("/api/alarms", json={**body, "delivery_mode": "invalid"}).status_code, 422)
        created = self.client.post("/api/goals", json={"title": "영어", "reminder_delivery_mode": "auto"})
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json()["reminder_delivery_mode"], "auto")

    def test_alarm_api_normalizes_utc_to_korean_time_and_rejects_bad_dates(self):
        body = {"title": "헬스장", "trigger_at": "2026-10-26T11:00:00Z"}
        created = self.client.post("/api/alarms", json=body)
        self.assertEqual(created.status_code, 201)
        self.assertEqual(get_alarm(created.json()["id"])["trigger_at"], "2026-10-26T20:00:00")
        self.assertEqual(self.client.post("/api/alarms", json={**body, "trigger_at": "tomorrow"}).status_code, 422)

    def test_goal_utc_create_and_edit_reserve_the_correct_korean_time(self):
        home_mode.set_home_mode("default", "away")
        created = self.client.post("/api/goals", json={
            "title": "공부", "reminder_enabled": True,
            "reminder_weekdays": list(range(7)), "next_reminder_at": "2026-10-26T11:00:00Z",
        })
        self.assertEqual(created.status_code, 201)
        identity = created.json()["id"]
        self.assertEqual(created.json()["next_reminder_at"], "2026-10-26T20:00:00")
        self.assertEqual(self.snapshot()["reminders"][0]["trigger_at"], "2026-10-26T20:00:00")
        edited = self.client.patch(f"/api/goals/{identity}", json={"next_reminder_at": "2026-10-26T11:30:00+00:00"})
        self.assertEqual(edited.status_code, 200)
        self.assertEqual(edited.json()["next_reminder_at"], "2026-10-26T20:30:00")
        self.assertEqual(self.snapshot()["reminders"][0]["trigger_at"], "2026-10-26T20:30:00")

    def test_malformed_goal_payload_is_discarded_without_stopping_worker(self):
        for payload in ("[]", "null", "1", "not-json"):
            with self.subTest(payload=payload):
                alarm = self.alarm(alarm_type="goal_nudge", payload_json=payload)
                update_alarm(alarm["id"], trigger_at=NOW.isoformat())
                alarm = get_alarm(alarm["id"])
                self.assertIsNone(goal_id_from_alarm(alarm))
                self.assertFalse(worker.deliver_goal_checkin(alarm))
                self.assertTrue(get_alarm(alarm["id"])["is_triggered"])

    def test_snapshot_tracks_home_away_edits_deletions_and_user(self):
        alarm = self.alarm()
        self.alarm(user="other")
        mobile = self.alarm("notification")
        self.assertEqual([row["id"] for row in self.snapshot()["reminders"]], [mobile["id"]])
        home_mode.set_home_mode("default", "away")
        update_alarm(alarm["id"], title="30분 더 공부", trigger_at=(NOW + timedelta(minutes=31)).isoformat())
        rows = self.snapshot()["reminders"]
        self.assertEqual(len(rows), 2)
        self.assertIn("30분 더 공부", rows[1]["body"])
        self.assertTrue(all(row["user_id"] == "default" for row in rows))
        delete_alarm(alarm["id"])
        self.assertEqual(len(self.snapshot()["reminders"]), 1)

    def test_snapshot_ignores_past_triggered_and_malformed_payloads(self):
        home_mode.set_home_mode("default", "away")
        past = self.alarm(); update_alarm(past["id"], trigger_at=(NOW-timedelta(minutes=1)).isoformat())
        triggered = self.alarm(); update_alarm(triggered["id"], is_triggered=1)
        for payload in ("[]", "not-json"):
            self.alarm(payload_json=payload)
        self.assertEqual(len(self.snapshot()["reminders"]), 2)

    def test_auto_goal_away_pushes_with_date_and_does_not_speak_after_return(self):
        identity, alarm = self.due_goal()
        home_mode.set_home_mode("default", "away")
        sender = Mock(); sender.alarm_event.return_value = 1
        with patch.object(worker, "_HAS_FCM", True), patch.object(worker, "_fcm", sender), patch.object(worker, "_deliver_alarm_audio") as audio:
            self.assertTrue(worker.deliver_goal_checkin(alarm)); audio.assert_not_called()
        payload = json.loads(sender.alarm_event.call_args.args[0]["payload_json"])
        self.assertEqual(payload["recorded_on"], "2026-10-26")
        home_mode.set_home_mode("default", "home")
        with patch.object(worker, "_deliver_alarm_audio") as audio:
            self.assertFalse(worker.deliver_goal_checkin(alarm)); audio.assert_not_called()
        self.assertIsNotNone(goals.get_goal(identity)["last_reminded_at"])

    def test_auto_goal_failure_keeps_pending_and_does_not_claim_success(self):
        identity, alarm = self.due_goal()
        home_mode.set_home_mode("default", "away")
        with patch.object(worker, "_HAS_FCM", False):
            self.assertFalse(worker.deliver_goal_checkin(alarm))
        self.assertFalse(get_alarm(alarm["id"])["is_triggered"])
        self.assertIsNone(goals.get_goal(identity)["last_reminded_at"])
        self.assertIsNotNone(goals.get_goal(identity)["pending_checkin_at"])

    def test_explicit_mobile_goal_failure_keeps_pending_for_retry(self):
        home_mode.set_home_mode("default", "away")
        for mode in ("notification", "both"):
            with self.subTest(mode=mode):
                identity, alarm = self.due_goal(mode)
                with patch.object(worker, "_send_alarm_push", return_value=False), patch.object(worker, "_deliver_alarm_audio") as audio:
                    self.assertFalse(worker.deliver_goal_checkin(alarm))
                    audio.assert_not_called()
                self.assertFalse(get_alarm(alarm["id"])["is_triggered"])
                goal = goals.get_goal(identity)
                self.assertIsNone(goal["last_reminded_at"])
                self.assertEqual(goal["next_reminder_at"], NOW.isoformat())
                self.assertIsNotNone(goal["pending_checkin_at"])
                with patch.object(worker, "_send_alarm_push", return_value=True):
                    self.assertTrue(worker.deliver_goal_checkin(alarm))
                self.assertEqual(goals.get_goal(identity)["last_reminded_at"], NOW.isoformat())

    def test_stale_gentle_interval_keeps_one_future_phone_occurrence_without_delivery_ack(self):
        home_mode.set_home_mode("default", "away")
        identity = goals.add_goal(title="독서", reminder_enabled=True,
                                  reminder_interval_days=3, preferred_time="20:00",
                                  next_reminder_at="2026-10-21T20:00:00")
        alarm = next(row for row in list_alarms(alarm_type="goal_nudge") if goal_id_from_alarm(row) == identity)
        with patch.object(worker, "_HAS_FCM", False):
            self.assertFalse(worker.deliver_goal_checkin(alarm))
        entries = self.snapshot()["reminders"]
        self.assertEqual([row["trigger_at"] for row in entries], ["2026-10-27T20:00:00"])
        self.assertEqual(goals.get_goal(identity)["next_reminder_at"], "2026-10-21T20:00:00")
        self.assertIsNone(goals.get_goal(identity)["last_reminded_at"])
        self.assertFalse(get_alarm(alarm["id"])["is_triggered"])
        response = self.client.post(f"/api/goals/{identity}/checkins", json={"event_type": "rest"})
        self.assertEqual(response.status_code, 201)
        self.assertEqual([row["trigger_at"] for row in self.snapshot()["reminders"]], ["2026-10-29T20:00:00"])

    def test_stale_gentle_weekday_reserves_today_once_and_rest_suppresses_today(self):
        home_mode.set_home_mode("default", "away")
        identity = goals.add_goal(title="독서", reminder_enabled=True,
                                  reminder_weekdays=[0, 2, 4], preferred_time="20:00",
                                  next_reminder_at="2026-10-21T20:00:00")
        self.assertEqual([row["trigger_at"] for row in self.snapshot()["reminders"]], ["2026-10-26T20:00:00"])
        self.assertEqual(goals.get_goal(identity)["next_reminder_at"], "2026-10-21T20:00:00")
        self.assertEqual(self.client.post(f"/api/goals/{identity}/checkins", json={"event_type": "rest"}).status_code, 201)
        self.assertEqual([row["trigger_at"] for row in self.snapshot()["reminders"]], ["2026-10-28T20:00:00"])

    def test_auto_goal_home_obeys_voice_spacing(self):
        self.due_goal()
        alarm = list_alarms(alarm_type="goal_nudge")[0]
        with patch.object(worker, "_deliver_alarm_audio", return_value=True) as audio, patch.object(worker, "_send_alarm_push") as push:
            self.assertTrue(worker.deliver_goal_checkin(alarm))
            audio.assert_called_once(); push.assert_not_called()

    def test_return_home_discards_auto_goal_that_became_due_outside(self):
        identity, alarm = self.due_goal()
        with patch.object(home_mode, "now_iso", return_value=(NOW+timedelta(minutes=10)).isoformat()):
            home_mode.set_home_mode("default", "home")
        with patch.object(worker, "_deliver_alarm_audio") as audio, patch.object(worker, "_send_alarm_push") as push:
            self.assertFalse(worker.deliver_goal_checkin(alarm))
            audio.assert_not_called(); push.assert_not_called()
        self.assertIsNone(goals.get_goal(identity)["pending_checkin_at"])

    def test_goal_snapshot_has_action_date_and_removes_today_after_rest(self):
        identity, alarm = self.due_goal()
        update_alarm(alarm["id"], trigger_at=(NOW+timedelta(minutes=1)).isoformat())
        goals.update_goal(identity, next_reminder_at=(NOW+timedelta(minutes=1)).isoformat())
        payload = json.loads(get_alarm(alarm['id'])['payload_json'])
        payload['message'] = '오래된 문구'
        update_alarm(alarm['id'], payload_json=json.dumps(payload, ensure_ascii=False))
        home_mode.set_home_mode("default", "away")
        row = self.snapshot()["reminders"][0]
        self.assertEqual((row["goal_id"], row["action"], row["recorded_on"]), (identity, "open_goals", "2026-10-26"))
        self.assertEqual(row['body'], goal_nudge_message(goals.get_goal(identity)))
        response = self.client.post(f"/api/goals/{identity}/checkins", json={"event_type": "rest"})
        self.assertEqual(response.status_code, 201)
        self.assertTrue(all(row["recorded_on"] != "2026-10-26" for row in self.snapshot()["reminders"]))


if __name__ == "__main__":
    unittest.main()
