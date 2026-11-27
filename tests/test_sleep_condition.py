from __future__ import annotations

from datetime import datetime, timedelta
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.test_support import temporary_sqlite_database
from aria_core.db.calendar import add_event, add_water_log
from aria_core.db.sleep_log import start_sleep, end_sleep, record_wake
from aria_core.insights.condition import get_today_score, get_score_summary


NOW = datetime(2026, 10, 21, 16)


def sleep(user="owner", minutes=380, wake=None):
    wake = wake or NOW.replace(hour=8)
    log = start_sleep(user, (wake - timedelta(minutes=minutes)).isoformat())
    end_sleep(log, wake.isoformat())
    return log


class SleepConditionTests(unittest.TestCase):
    def setUp(self):
        self.db = temporary_sqlite_database()
        self.db.__enter__()
        self.addCleanup(self.db.__exit__, None, None, None)
        self.clock = patch("aria_core.insights.condition.now_local", return_value=NOW)
        self.clock.start()
        self.addCleanup(self.clock.stop)

    def test_380_minutes_has_exact_40_minute_shortfall(self):
        sleep()
        score = get_today_score("owner")
        self.assertEqual(score.total, 90)
        self.assertEqual(score.sleep_minutes, 380)
        self.assertEqual(score.deficit_minutes, 40)
        self.assertEqual(score.as_dict()["reference_minutes"], 420)
        self.assertEqual(score.advice, "7시간 기준보다 40분 부족해요.")

    def test_310_minutes_has_one_hour_fifty_minute_shortfall(self):
        sleep(minutes=310)
        score = get_today_score("owner")
        self.assertEqual(score.deficit_minutes, 110)
        self.assertIn("1시간 50분 부족", score.advice)

    def test_seven_hours_and_longer_have_no_shortfall_or_oversleep_penalty(self):
        for minutes, expected in [(1, 0), (419, 99), (420, 100), (460, 100), (570, 100)]:
            user = f"owner-{minutes}"
            sleep(user=user, minutes=minutes)
            score = get_today_score(user)
            self.assertEqual(score.total, expected)
            self.assertEqual(score.deficit_minutes, max(0, 420 - minutes))
            if minutes >= 420:
                self.assertEqual(score.advice, "7시간 기준을 채웠어요.")

    def test_missing_old_future_and_unfinished_sleep_do_not_create_a_shortfall(self):
        sleep(minutes=480, wake=NOW - timedelta(days=1))
        sleep(minutes=480, wake=NOW + timedelta(hours=1))
        start_sleep("owner", NOW.replace(hour=15).isoformat())
        record_wake("wake-only", NOW.replace(hour=8).isoformat())
        for user in ["owner", "wake-only", "empty"]:
            score = get_today_score(user)
            self.assertIsNone(score.total)
            self.assertIsNone(score.sleep_minutes)
            self.assertIsNone(score.deficit_minutes)
            self.assertNotIn("7시간", get_score_summary(user))

    def test_nap_does_not_replace_main_sleep_and_latest_unfinished_record_is_ignored(self):
        main = sleep(minutes=380)
        sleep(minutes=20, wake=NOW.replace(hour=14))
        start_sleep("owner", NOW.replace(hour=15).isoformat())
        sleep(user="other", minutes=600)
        score = get_today_score("owner")
        self.assertEqual(score.sleep_record["id"], main)
        self.assertEqual(score.sleep_minutes, 380)

    def test_day_sleep_is_not_excluded_by_automatic_nap_label(self):
        sleep(minutes=420, wake=NOW.replace(hour=15))
        self.assertEqual(get_today_score("owner").total, 100)

    def test_bad_intervals_are_not_treated_as_real_sleep(self):
        for user, minutes in [("zero", 0), ("reversed", -30), ("forgotten", 1500)]:
            sleep(user=user, minutes=minutes)
            self.assertIsNone(get_today_score(user).total)

    def test_utc_dates_are_converted_at_korean_midnight(self):
        # 14:30Z is still October 20 in Korea; 15:30Z is October 21.
        for user, wake in [("previous", "2026-10-20T14:30:00Z"), ("today", "2026-10-20T15:30:00Z")]:
            start = datetime.fromisoformat(wake.replace("Z", "+00:00")) - timedelta(hours=6)
            log = start_sleep(user, start.isoformat())
            end_sleep(log, wake)
        self.assertIsNone(get_today_score("previous").total)
        self.assertEqual(get_today_score("today").sleep_minutes, 360)
        self.assertEqual(get_today_score("today").sleep_record["wake_at"], "2026-10-21T00:30:00")

    def test_water_and_schedule_and_manual_condition_do_not_change_estimate(self):
        from apps.server.api_router import api_add_condition, ConditionIn
        sleep()
        before = get_today_score("owner").as_dict()
        add_water_log("owner", amount_ml=2000)
        add_event("owner", "업무", "2026-10-21T08:00:00", "2026-10-21T22:00:00")
        api_add_condition(ConditionIn(user_id="owner", score=1))
        after = get_today_score("owner")
        self.assertEqual(before, after.as_dict())
        self.assertEqual(after.focus_hours, 14)
        self.assertEqual(after.water_score, 0)

    def test_today_and_condition_endpoints_agree_on_the_selected_sleep_and_minutes(self):
        from apps.server.api_router import api_router
        app = FastAPI()
        app.include_router(api_router)
        sleep()
        sleep(minutes=20, wake=NOW.replace(hour=14))
        with patch("apps.server.api_router.now_local", return_value=NOW), TestClient(app) as client:
            today = client.get("/api/today?user_id=owner").json()
            condition = client.get("/api/condition/today?user_id=owner").json()
            other = client.get("/api/today?user_id=other").json()
            missing = client.get("/api/condition/today?user_id=other").json()
        self.assertEqual(today["last_sleep"]["duration_minutes"], 380)
        for key, value in today["condition"].items():
            self.assertEqual(condition[key], value)
        self.assertIsNone(other["condition"]["total"])
        self.assertIsNone(other["last_sleep"])
        self.assertIsNone(missing["sleep_hours"])

    def test_unknown_score_does_not_trigger_low_condition_plans_or_zero_point_reply(self):
        from apps.server import planning_service, assistant_service
        snapshot = {"today_events": [], "event_count": 4}
        with patch.object(planning_service, "build_today_schedule_snapshot", return_value=snapshot), \
             patch.object(planning_service, "_build_sleep_plan", return_value=None):
            intelligence = planning_service.build_today_intelligence("empty")
        self.assertIsNone(intelligence["condition"]["score"])
        self.assertNotIn("low_condition_high_load", [signal["kind"] for signal in intelligence["signals"]])
        with patch.object(assistant_service, "build_today_intelligence", return_value=intelligence):
            reply, _ = assistant_service._handle_condition_check("너무 피곤해", "empty")
        self.assertNotIn("0점", reply)
        self.assertNotIn("None", reply)
        self.assertIn("수면 기록이 없어", reply)


if __name__ == "__main__":
    unittest.main()
