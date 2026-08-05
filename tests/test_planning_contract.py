from __future__ import annotations

import unittest
from datetime import datetime

from tests.test_support import temporary_sqlite_database


class PlanningContractTests(unittest.TestCase):
    def test_route_defaults_and_departure_time_are_deterministic(self) -> None:
        from aria_core.planning.route import calculate_departure_time, get_route_times

        route = get_route_times("home", "office")
        self.assertEqual(route["driving"], 30)
        self.assertEqual(route["walking"], 60)
        self.assertEqual(route["transit"], 36)
        self.assertIsNone(route["selected"])

        departure_iso, _ = calculate_departure_time(
            "2026-08-07T09:00:00",
            commute_minutes=30,
            prep_minutes=10,
        )
        self.assertEqual(departure_iso, "2026-08-07T08:20:00")

    def test_wake_time_uses_the_first_event_of_the_day(self) -> None:
        with temporary_sqlite_database():
            from aria_core.db.calendar import add_event
            from aria_core.planning.wake import recommend_wake_time

            add_event(
                user_id="default",
                title="second",
                start_at="2026-08-07T11:00:00",
                end_at="2026-08-07T12:00:00",
            )
            first_id = add_event(
                user_id="default",
                title="first",
                start_at="2026-08-07T09:00:00",
                end_at="2026-08-07T10:00:00",
            )

            wake_time, first_event = recommend_wake_time(
                datetime(2026, 8, 7),
                commute_minutes=30,
                prep_minutes=40,
                buffer_minutes=10,
            )

            self.assertEqual(first_event["id"], first_id)
            self.assertEqual(wake_time, datetime(2026, 8, 7, 7, 40))

    def test_day_blocks_move_after_an_existing_event(self) -> None:
        with temporary_sqlite_database():
            from aria_core.db.calendar import add_event
            from aria_core.planning.day import PlanBlock, _schedule_blocks

            add_event(
                user_id="default",
                title="existing",
                start_at="2026-08-07T09:00:00",
                end_at="2026-08-07T10:00:00",
            )

            scheduled = _schedule_blocks(
                [PlanBlock("focus", "09:30", 60)],
                datetime(2026, 8, 7, 8, 0),
            )

            self.assertEqual(scheduled[0]["start_at"], "2026-08-07T10:00:00")
            self.assertEqual(scheduled[0]["end_at"], "2026-08-07T11:00:00")

    def test_desktop_compatibility_modules_expose_canonical_functions(self) -> None:
        from aria_core.planning.route import get_route_times as canonical_route
        from aria_core.planning.wake import recommend_wake_time as canonical_wake
        from aria_core.planning.day import plan_from_text as canonical_day
        from day_planner import plan_from_text as desktop_day
        from route_calculator import get_route_times as desktop_route
        from wake_planner import recommend_wake_time as desktop_wake

        self.assertIs(desktop_day, canonical_day)
        self.assertIs(desktop_route, canonical_route)
        self.assertIs(desktop_wake, canonical_wake)

    def test_flexible_event_conflict_recommends_an_available_slot(self) -> None:
        with temporary_sqlite_database():
            from aria_core.db.calendar import add_event
            from apps.server.schedule_planner import evaluate_event_request

            add_event(
                user_id="default",
                title="고정 회의",
                start_at="2026-08-07T10:00:00",
                end_at="2026-08-07T11:00:00",
            )

            result = evaluate_event_request(
                user_id="default",
                title="운동",
                start_dt=datetime(2026, 8, 7, 10, 30),
                duration_minutes=60,
                raw_text="오전 10시 30분에 운동할래",
            )

            self.assertEqual(result["action"], "recommend_slot")
            self.assertEqual(len(result["conflicts"]), 1)
            self.assertGreaterEqual(result["recommended_slot"]["start_at"], "2026-08-07T11:00:00")


if __name__ == "__main__":
    unittest.main()
