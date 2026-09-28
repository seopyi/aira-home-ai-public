from __future__ import annotations

import unittest
from datetime import datetime
from unittest.mock import patch

from tests.test_support import ensure_test_import_paths, temporary_sqlite_database


ensure_test_import_paths()

from apps.server import assistant_service  # noqa: E402
from aria_core.db.calendar import list_alarms  # noqa: E402
from aria_core.db.goals import (  # noqa: E402
    add_goal,
    get_goal,
    list_checkins,
    list_goals,
    mark_reminder_delivered,
)


class GoalTrackingContractTests(unittest.TestCase):
    def test_goal_reminders_are_opt_in(self) -> None:
        with temporary_sqlite_database():
            goal_id = add_goal(user_id="goal-user", title="책 한 권 읽기")
            goal = get_goal(goal_id, user_id="goal-user")

            self.assertIsNotNone(goal)
            self.assertEqual(goal["reminder_enabled"], 0)
            self.assertIsNone(goal["next_reminder_at"])
            self.assertEqual(list_alarms(user_id="goal-user", alarm_type="goal_nudge"), [])

    def test_opted_in_goal_keeps_only_one_rotating_reminder(self) -> None:
        with temporary_sqlite_database():
            goal_id = add_goal(
                user_id="goal-user",
                title="영어 강의 끝내기",
                reminder_enabled=True,
                reminder_interval_days=2,
                preferred_time="20:30",
            )
            alarms = list_alarms(user_id="goal-user", alarm_type="goal_nudge")

            self.assertEqual(len(alarms), 1)
            self.assertEqual(alarms[0]["dedupe_key"], f"goal_nudge:{goal_id}")
            first_next = datetime.fromisoformat(get_goal(goal_id)["next_reminder_at"])

            updated = mark_reminder_delivered(goal_id, delivered_at=first_next.isoformat())
            second_next = datetime.fromisoformat(updated["next_reminder_at"])
            self.assertGreater(second_next, first_next)
            self.assertEqual((second_next - first_next).days, 2)

    def test_external_source_reference_updates_instead_of_duplicating(self) -> None:
        with temporary_sqlite_database():
            first_id = add_goal(
                user_id="goal-user",
                title="기술 세미나 정리",
                source="website",
                source_ref="seminar-42",
            )
            second_id = add_goal(
                user_id="goal-user",
                title="기술 세미나 발표 자료 정리",
                source="website",
                source_ref="seminar-42",
            )

            self.assertEqual(first_id, second_id)
            goals = list_goals(user_id="goal-user", status="active")
            self.assertEqual(len(goals), 1)
            self.assertEqual(goals[0]["title"], "기술 세미나 발표 자료 정리")

    def test_conversation_can_manage_goal_without_llm(self) -> None:
        user_id = "goal-user"
        with temporary_sqlite_database(), patch.object(
            assistant_service,
            "_handle_general_chat",
            side_effect=AssertionError("goal commands must be handled locally"),
        ):
            created = assistant_service.respond_to_user_text(
                "이번 주에 영어 강의 끝내기를 목표로 등록하고 2일마다 저녁 8시에 챙겨줘",
                user_id=user_id,
            )
            self.assertEqual(created["intent"], "goal_add")

            goal = list_goals(user_id=user_id, status="active")[0]
            self.assertEqual(goal["title"], "영어 강의 끝내기")
            self.assertEqual(goal["reminder_enabled"], 1)
            self.assertEqual(goal["reminder_interval_days"], 2)
            self.assertEqual(goal["preferred_time"], "20:00")

            generic = assistant_service.respond_to_user_text(
                "이 목표 챙겨줘",
                user_id=user_id,
            )
            self.assertEqual(generic["intent"], "goal_add")
            self.assertEqual(len(list_goals(user_id=user_id, status="active")), 1)

            progress = assistant_service.respond_to_user_text(
                "영어 강의 끝내기 목표 40% 진행했어",
                user_id=user_id,
            )
            self.assertEqual(progress["intent"], "goal_checkin")
            self.assertEqual(get_goal(goal["id"])["progress_percent"], 40)
            self.assertEqual(len(list_checkins(goal["id"], user_id=user_id)), 1)

            paused = assistant_service.respond_to_user_text(
                "영어 강의 끝내기 목표 오늘은 상기하지 마",
                user_id=user_id,
            )
            self.assertEqual(paused["intent"], "goal_pause")
            self.assertEqual(get_goal(goal["id"])["status"], "paused")
            self.assertEqual(list_alarms(user_id=user_id, alarm_type="goal_nudge"), [])

            resumed = assistant_service.respond_to_user_text(
                "영어 강의 끝내기 목표 다시 챙겨줘",
                user_id=user_id,
            )
            self.assertEqual(resumed["intent"], "goal_resume")
            self.assertEqual(get_goal(goal["id"])["status"], "active")
            self.assertEqual(len(list_alarms(user_id=user_id, alarm_type="goal_nudge")), 1)

            completed = assistant_service.respond_to_user_text(
                "영어 강의 끝내기 목표 완료했어",
                user_id=user_id,
            )
            self.assertEqual(completed["intent"], "goal_complete")
            final_goal = get_goal(goal["id"])
            self.assertEqual(final_goal["status"], "completed")
            self.assertEqual(final_goal["progress_percent"], 100)
            self.assertEqual(final_goal["reminder_enabled"], 0)
            self.assertEqual(list_alarms(user_id=user_id, alarm_type="goal_nudge"), [])


if __name__ == "__main__":
    unittest.main()
