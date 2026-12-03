from __future__ import annotations

from datetime import datetime
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from tests.test_support import ensure_test_import_paths, temporary_sqlite_database


ensure_test_import_paths()

from apps.server import api_router  # noqa: E402
from aria_core.db import lifelog  # noqa: E402
from aria_core.db.lifelog import get_journal  # noqa: E402


class MobileHealthContractTests(unittest.TestCase):
    def test_weight_and_condition_round_trip_into_today_status(self) -> None:
        user_id = "mobile-health-user"
        with temporary_sqlite_database():
            api_router.api_add_weight(
                api_router.WeightIn(user_id=user_id, weight_kg=68.2)
            )
            api_router.api_add_condition(
                api_router.ConditionIn(user_id=user_id, score=7, note="조금 피곤함")
            )

            weights = api_router.api_today_weight(user_id=user_id)
            today = api_router.api_today(user_id=user_id)
            journal = get_journal(user_id=user_id)

        self.assertEqual(float(weights["latest"]["weight_kg"]), 68.2)
        self.assertEqual(float(today["latest_weight"]["weight_kg"]), 68.2)
        self.assertEqual(today["self_reported_condition"]["score"], 7)
        self.assertEqual(journal["mood_score"], 7)
        self.assertIn("조금 피곤함", journal["content"])

    def test_condition_is_filed_under_the_app_day_not_the_host_clock_day(self) -> None:
        # 02:00 in Seoul is still the previous day on a UTC host such as CI.
        app_time = datetime(2030, 1, 2, 2, 0)
        user_id = "mobile-health-night-user"
        with temporary_sqlite_database(), patch.object(api_router, "now_local", return_value=app_time), \
                patch.object(lifelog, "now_local", return_value=app_time):
            api_router.api_add_condition(api_router.ConditionIn(user_id=user_id, score=4))
            today = api_router.api_today(user_id=user_id)
            journal = get_journal(user_id=user_id)

        self.assertEqual(today["self_reported_condition"]["score"], 4)
        self.assertEqual(journal["entry_date"], "2030-01-02")

    def test_sleep_start_is_idempotent_and_end_closes_active_session(self) -> None:
        body = api_router.SleepIn(user_id="mobile-sleep-user")
        with temporary_sqlite_database():
            first = api_router.api_start_sleep(body)
            second = api_router.api_start_sleep(body)
            active = api_router.api_active_sleep(user_id=body.user_id)
            ended = api_router.api_end_sleep(body)
            inactive = api_router.api_active_sleep(user_id=body.user_id)

        self.assertFalse(first["already_active"])
        self.assertTrue(second["already_active"])
        self.assertTrue(active["active"])
        self.assertGreaterEqual(ended["duration_minutes"], 0)
        self.assertFalse(inactive["active"])

    def test_health_inputs_reject_out_of_range_values(self) -> None:
        with temporary_sqlite_database():
            with self.assertRaises(HTTPException) as weight_error:
                api_router.api_add_weight(api_router.WeightIn(weight_kg=500))
            with self.assertRaises(HTTPException) as condition_error:
                api_router.api_add_condition(api_router.ConditionIn(score=0))

        self.assertEqual(weight_error.exception.status_code, 422)
        self.assertEqual(condition_error.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
