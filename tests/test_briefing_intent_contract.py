from __future__ import annotations

import unittest
from datetime import datetime
from unittest.mock import patch

from tests.test_support import ensure_test_import_paths


ensure_test_import_paths()

from apps.server import agenda_service, assistant_service  # noqa: E402


class BriefingIntentContractTests(unittest.TestCase):
    def test_natural_briefing_phrases_use_today_briefing_handler(self) -> None:
        phrases = [
            "오늘 일정 브리핑 좀 해줘",
            "오늘 하루 요약해줘",
            "오늘 뭐 해야 해",
            "오늘 하루 어때",
            "일정 브리핑 부탁해",
        ]

        for phrase in phrases:
            with self.subTest(phrase=phrase), patch.object(
                assistant_service,
                "_handle_today_briefing",
                return_value=("briefing", False),
            ):
                intent, result = assistant_service._match_rule(phrase, "owner")
                self.assertEqual(intent, "today_briefing")
                self.assertEqual(result, ("briefing", False))

    def test_schedule_snapshot_uses_future_alarms_not_due_worker_alarms(self) -> None:
        fixed_now = datetime(2026, 9, 28, 9, 0, 0)
        future_alarm = {
            "id": "alarm-1",
            "title": "물 마시기",
            "trigger_at": "2026-09-28T10:00:00",
        }

        with (
            patch.object(agenda_service, "now_local", return_value=fixed_now),
            patch.object(agenda_service, "now_iso", return_value="2026-09-28T09:00:00"),
            patch.object(agenda_service, "list_events", return_value=[]),
            patch.object(agenda_service, "list_tasks", return_value=[]),
            patch.object(agenda_service, "daily_plan_briefing", return_value=""),
            patch.object(agenda_service, "list_alarms", return_value=[future_alarm]) as list_alarms,
            patch.object(agenda_service, "get_sleep_stats", return_value={}),
            patch.object(agenda_service, "get_weather_report", return_value=None),
            patch.object(agenda_service, "describe_current_home_location", return_value="집"),
        ):
            snapshot = agenda_service.build_today_schedule_snapshot(user_id="owner")

        self.assertEqual(snapshot["next_alarm"], future_alarm)
        list_alarms.assert_called_once_with(
            user_id="owner",
            start_date="2026-09-28T09:00:00",
            end_date="2026-09-28T23:59:59",
            include_triggered=False,
        )

    def test_briefing_prioritizes_remaining_schedule_tasks_and_alarm(self) -> None:
        snapshot = {
            "weather_now": None,
            "today_events": [
                {"title": "팀 회의", "start_at": "2026-09-28T10:00:00"},
                {"title": "병원", "start_at": "2026-09-28T14:30:00"},
            ],
            "next_event": {"title": "팀 회의", "start_at": "2026-09-28T10:00:00"},
            "next_event_weather": None,
            "conflict_count": 0,
            "overdue_task_count": 0,
            "due_today_count": 2,
            "task_count": 4,
            "next_alarm": {"title": "약 먹기", "trigger_at": "2026-09-28T11:00:00"},
        }

        with patch.object(
            agenda_service,
            "now_local",
            return_value=datetime(2026, 9, 28, 9, 0, 0),
        ):
            briefing = agenda_service.format_today_briefing(snapshot)

        self.assertIn("오늘 남은 일정은 2개", briefing)
        self.assertIn("오전 10시에 '팀 회의'", briefing)
        self.assertIn("오후 2시 30분에 '병원'", briefing)
        self.assertIn("오늘 안에 볼 할 일은 2개", briefing)
        self.assertIn("가장 가까운 알람은 오전 11시", briefing)


if __name__ == "__main__":
    unittest.main()
