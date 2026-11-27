from datetime import datetime, timedelta
import os
import threading
import unittest
import sys
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tests.test_support import temporary_sqlite_database
from fastapi.testclient import TestClient
from apps.server.main import app
from aria_core.db import home_mode, goals
from aria_core.db.calendar import get_alarm, list_alarms
from aria_core.alarms import worker, service as alarms
from aria_core import home_audio

NOW=datetime(2026,10,4,19)


class HomeModeGoalCheckinTests(unittest.TestCase):
    def setUp(self):
        context=temporary_sqlite_database();context.__enter__();self.addCleanup(context.__exit__,None,None,None)
        for module in (home_mode,goals,worker,alarms):
            mocked=patch.object(module,"now_local",return_value=NOW);mocked.start();self.addCleanup(mocked.stop)
        for module in (home_mode,goals,worker):
            mocked=patch.object(module,"now_iso",return_value=NOW.isoformat());mocked.start();self.addCleanup(mocked.stop)
        mocked=patch.dict(os.environ,{"ARIA_PRIMARY_USER_ID":"default","USE_REMOTE_SERVER":"false"});mocked.start();self.addCleanup(mocked.stop)
        self.client=TestClient(app)

    def goal(self,mode="home_voice",owner="default",title="백엔드 8주 집중"):
        identity=goals.add_goal(user_id=owner,title=title,reminder_enabled=True,reminder_interval_days=3,preferred_time="19:00",reminder_delivery_mode=mode,next_reminder_at=(NOW-timedelta(minutes=1)).isoformat())
        return identity,next(row for row in list_alarms(owner,alarm_type="goal_nudge") if row["dedupe_key"]==f"goal_nudge:{identity}")

    def test_mobile_mode_is_durable_and_owner_scoped(self):
        response=self.client.patch("/api/home-mode",json={"mode":"away"})
        self.assertEqual(response.status_code,200)
        self.assertFalse(response.json()["home_audio_enabled"])
        self.assertEqual(self.client.get("/api/home-mode").json()["mode"],"away")
        self.assertEqual(self.client.get("/api/home-mode?user_id=guest").json()["mode"],"home")
        self.assertFalse(home_audio.home_audio_allowed())
        self.assertTrue(self.client.patch("/api/home-mode",json={"mode":"home"}).json()["home_audio_enabled"])

    def test_invalid_mode_does_not_change_current_state(self):
        home_mode.set_home_mode("default","away")
        self.assertEqual(self.client.patch("/api/home-mode",json={"mode":"sleep"}).status_code,422)
        self.assertEqual(home_mode.get_home_mode()["mode"],"away")

    def test_mode_save_survives_audio_stop_failure(self):
        stop = Mock(side_effect=RuntimeError("device disconnected"))
        with patch.dict(sys.modules, {"local_tts": SimpleNamespace(stop=stop)}):
            response = self.client.patch("/api/home-mode", json={"mode":"away"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["mode"], "away")
        stop.assert_called_once()

    def test_other_user_mode_does_not_interrupt_home_owner(self):
        stop = Mock()
        with patch.dict(sys.modules, {"local_tts": SimpleNamespace(stop=stop)}):
            self.client.patch("/api/home-mode?user_id=guest", json={"mode":"away"})
        stop.assert_not_called()
        self.assertTrue(home_audio.home_audio_allowed())

    def test_existing_goal_schema_migrates_without_losing_data(self):
        from aria_core.db.bootstrap import init_db
        from aria_core.db.connection import get_conn
        identity,_ = self.goal()
        conn = get_conn()
        for column in ("reminder_delivery_mode", "pending_checkin_at"):
            conn.execute(f"ALTER TABLE tracked_goals DROP COLUMN {column}")
        conn.execute("DROP TABLE home_settings")
        conn.commit(); conn.close()
        init_db(); init_db()
        migrated = goals.get_goal(identity)
        self.assertEqual(migrated["title"], "백엔드 8주 집중")
        self.assertEqual(migrated["reminder_delivery_mode"], "notification")
        self.assertIsNone(migrated["pending_checkin_at"])
        self.assertEqual(home_mode.get_home_mode()["mode"], "home")

    def test_changing_interval_and_clock_replaces_next_alarm(self):
        identity,_=self.goal()
        result=self.client.patch(f"/api/goals/{identity}",json={"reminder_interval_days":7,"preferred_time":"20:30","reminder_delivery_mode":"home_voice"})
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.json()["next_reminder_at"],"2026-10-11T20:30:00")
        rows=list_alarms(alarm_type="goal_nudge")
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]["trigger_at"],result.json()["next_reminder_at"])

    def test_settings_validation_preserves_original(self):
        identity,_=self.goal();before=goals.get_goal(identity)
        for body in ({"reminder_interval_days":0},{"preferred_time":"25:80"},{"reminder_delivery_mode":"cloud"}):
            self.assertEqual(self.client.patch(f"/api/goals/{identity}",json=body).status_code,422)
        self.assertEqual(goals.get_goal(identity),before)

    def test_foreign_goal_cannot_be_configured_or_reported(self):
        identity,_=self.goal(owner="guest")
        self.assertEqual(self.client.patch(f"/api/goals/{identity}",json={"reminder_enabled":False}).status_code,404)
        self.assertEqual(self.client.post(f"/api/goals/{identity}/checkins",json={"note":"했음"}).status_code,404)

    def test_home_voice_waits_while_away_and_survives_polling(self):
        identity,alarm=self.goal();home_mode.set_home_mode("default","away")
        with patch.object(worker,"_deliver_alarm_audio") as audio:
            self.assertFalse(worker.deliver_goal_checkin(alarm));self.assertFalse(worker.deliver_goal_checkin(alarm));audio.assert_not_called()
        self.assertEqual(get_alarm(alarm["id"])["is_triggered"],0)
        self.assertIsNotNone(goals.get_goal(identity)["pending_checkin_at"])
        home_mode.set_home_mode("default","home")
        with patch.object(worker,"_deliver_alarm_audio",return_value=True) as audio:
            self.assertTrue(worker.deliver_goal_checkin(alarm));audio.assert_called_once()
        self.assertEqual(get_alarm(alarm["id"])["trigger_at"],"2026-10-07T19:00:00")
        with patch.object(worker,"_deliver_alarm_audio") as audio:
            self.assertFalse(worker.deliver_goal_checkin(alarm));audio.assert_not_called()
        self.assertEqual(goals.get_goal(identity)["next_reminder_at"],"2026-10-07T19:00:00")

    def test_quiet_hours_delay_only_goal_voice(self):
        _,alarm=self.goal()
        with patch.object(home_mode,"now_local",return_value=NOW.replace(hour=23)),patch.object(worker,"_deliver_alarm_audio") as audio:
            self.assertFalse(worker.deliver_goal_checkin(alarm));audio.assert_not_called()
        self.assertEqual(get_alarm(alarm["id"])["is_triggered"],0)

    def test_multiple_goals_do_not_speak_in_a_burst(self):
        _,first=self.goal();_,second=self.goal(title="운동 8주 집중")
        with patch.object(worker,"_deliver_alarm_audio",return_value=True) as audio:
            self.assertTrue(worker.deliver_goal_checkin(first));self.assertFalse(worker.deliver_goal_checkin(second));audio.assert_called_once()
        self.assertEqual(get_alarm(second["id"])["is_triggered"],0)

    def test_mobile_delivery_does_not_speak_at_home_or_away(self):
        for presence in ("home","away"):
            identity,alarm=self.goal(mode="notification");home_mode.set_home_mode("default",presence)
            with patch.object(worker,"_deliver_alarm_audio") as audio,patch.object(worker,"_HAS_FCM",False):
                self.assertFalse(worker.deliver_goal_checkin(alarm));audio.assert_not_called()
            self.assertEqual(get_alarm(alarm["id"])["is_triggered"],0)
            self.assertIsNone(goals.get_goal(identity)["last_reminded_at"])
            with patch.object(worker,"_deliver_alarm_audio") as audio,patch.object(worker,"_send_alarm_push",return_value=True) as push:
                self.assertTrue(worker.deliver_goal_checkin(alarm));audio.assert_not_called()
                push.assert_called_once()

    def test_report_clears_request_preserves_progress_and_moves_next_check(self):
        identity,alarm=self.goal();home_mode.set_home_mode("default","away");worker.deliver_goal_checkin(alarm)
        result=self.client.post(f"/api/goals/{identity}/checkins",json={"note":"오늘은 쉬었어요.","event_type":"rest"})
        self.assertEqual(result.status_code,201);self.assertIsNone(result.json()["pending_checkin_at"]);self.assertEqual(result.json()["progress_percent"],0)
        self.assertEqual(result.json()["next_reminder_at"],"2026-10-07T19:00:00")
        rows=self.client.get(f"/api/goals/{identity}/checkins").json()
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]["event_type"],"rest")
        with patch.object(worker,"_deliver_alarm_audio") as audio:
            self.assertFalse(worker.deliver_goal_checkin(alarm));audio.assert_not_called()

    def test_disable_and_complete_stop_pending_checks(self):
        for change in ({"reminder_enabled":False},{"status":"completed"},{"status":"paused"},{"progress_percent":100}):
            identity,alarm=self.goal()
            home_mode.set_home_mode("default","away")
            worker.deliver_goal_checkin(alarm)
            self.client.patch(f"/api/goals/{identity}",json=change)
            self.assertIsNone(goals.get_goal(identity)["pending_checkin_at"])
            with patch.object(worker,"_deliver_alarm_audio") as audio:
                self.assertFalse(worker.deliver_goal_checkin(alarm));audio.assert_not_called()

    def test_failed_speech_is_not_marked_delivered(self):
        identity,alarm=self.goal()
        with patch.object(worker,"_deliver_alarm_audio",return_value=False):self.assertFalse(worker.deliver_goal_checkin(alarm))
        self.assertEqual(get_alarm(alarm["id"])["is_triggered"],0);self.assertIsNone(goals.get_goal(identity)["last_reminded_at"])

    def test_voice_slot_can_only_be_claimed_once_across_workers(self):
        from concurrent.futures import ThreadPoolExecutor
        start = threading.Barrier(2)
        def claim():
            start.wait(timeout=2)
            return home_mode.claim_goal_voice("default")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: claim(), range(2)))
        self.assertEqual(sorted(results), [False, True])
        home_mode.set_home_mode("default", "away")
        self.assertFalse(home_mode.claim_goal_voice("default"))
        self.assertEqual(home_mode.get_home_mode()["mode"], "away")

    def test_away_switch_during_speech_keeps_goal_check_pending(self):
        identity,alarm=self.goal()
        def interrupt(*_):
            home_mode.set_home_mode("default", "away")
            return True
        with patch.object(worker,"_deliver_alarm_audio",side_effect=interrupt):
            self.assertFalse(worker.deliver_goal_checkin(alarm))
        self.assertEqual(get_alarm(alarm["id"])["is_triggered"],0)
        self.assertIsNone(goals.get_goal(identity)["last_reminded_at"])

    def test_away_suppresses_shared_tts_and_duplex(self):
        import tts_client,full_duplex
        home_mode.set_home_mode("default","away")
        with patch("local_tts.speak") as local,patch.object(full_duplex.sd,"Stream") as stream:
            tts_client.speak_tts(None,"말하면 안 돼요")
            full_duplex.DuplexSpeaker().play_and_listen([],16000)
            local.assert_not_called();stream.assert_not_called()

    def test_playback_guard_stops_speech_after_mobile_switch(self):
        stopped=threading.Event()
        with home_audio.guard_playback(stopped.set) as allowed:
            self.assertTrue(allowed)
            home_mode.set_home_mode("default","away")
            self.assertTrue(stopped.wait(2))

    def test_output_stays_quiet_when_state_cannot_be_read(self):
        with patch.object(home_mode,"get_home_mode",side_effect=RuntimeError("offline")):
            self.assertFalse(home_audio.home_audio_allowed())


if __name__=="__main__":unittest.main()
