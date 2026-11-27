from __future__ import annotations

import unittest
from datetime import datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient

from tests.test_support import temporary_sqlite_database

from db.lifelog import add_exercise, add_journal, add_meal, get_daily_summary  # noqa: E402
from db.routines import add_routine, list_routines, mark_done_by_title  # noqa: E402
from db.shopping import add_items, list_items, remove_item  # noqa: E402
from db.sleep_log import end_sleep, get_sleep_stats, start_sleep  # noqa: E402


class ExtendedSQLiteContractTests(unittest.TestCase):
    def test_lifelog_summary_contains_recorded_activity(self) -> None:
        with temporary_sqlite_database():
            now = datetime.now()
            today = now.strftime("%Y-%m-%d")
            recorded_at = now.isoformat(timespec="seconds")
            add_exercise("portfolio-user", "걷기", 30, recorded_at=recorded_at)
            add_meal(
                "portfolio-user",
                "lunch",
                "샐러드",
                recorded_at=recorded_at,
            )
            add_journal(
                "portfolio-user",
                "계약 테스트를 작성했다",
                mood="focused",
                mood_score=8,
                entry_date=today,
            )

            summary = get_daily_summary("portfolio-user", today)

        self.assertIn("걷기 30분", summary)
        self.assertIn("샐러드", summary)
        self.assertIn("계약 테스트를 작성했다", summary)

    def test_sleep_session_calculates_duration_and_stats(self) -> None:
        with temporary_sqlite_database():
            wake_at = datetime.now().replace(microsecond=0)
            sleep_at = wake_at - timedelta(hours=8)
            sleep_id = start_sleep("portfolio-user", sleep_at=sleep_at.isoformat())

            duration = end_sleep(sleep_id, wake_at=wake_at.isoformat())
            stats = get_sleep_stats("portfolio-user", days=1)

        self.assertEqual(duration, 480)
        self.assertEqual(stats["avg_duration_h"], 8.0)
        self.assertEqual(stats["total_nights"] + stats["total_naps"], 1)

    def test_routine_can_be_created_and_completed(self) -> None:
        with temporary_sqlite_database():
            add_routine("portfolio-user", "아침 운동", "09:00")
            routines = list_routines("portfolio-user")
            result = mark_done_by_title("portfolio-user", "운동")

        self.assertEqual(len(routines), 1)
        self.assertEqual(routines[0]["title"], "아침 운동")
        self.assertEqual(result, {"title": "아침 운동", "streak": 1})

    def test_shopping_list_deduplicates_and_completes_items(self) -> None:
        with temporary_sqlite_database():
            added = add_items("portfolio-user", ["우유", "계란", "우유"])
            before = list_items("portfolio-user")
            removed = remove_item("portfolio-user", "우유")
            after = list_items("portfolio-user")

        self.assertEqual(added, 2)
        self.assertEqual({row["item"] for row in before}, {"우유", "계란"})
        self.assertEqual(removed, 1)
        self.assertEqual([row["item"] for row in after], ["계란"])

    def test_mobile_shopping_uses_the_same_items_as_voice_and_retries_safely(self) -> None:
        from apps.server.main import app

        owner = "shopping-mobile"
        with temporary_sqlite_database():
            client = TestClient(app)
            add_items(owner, ["계란"])
            body = {"user_id": owner, "item": "우유 1팩", "request_id": str(uuid4())}
            added = client.post("/api/shopping/items", json=body)
            self.assertEqual(added.status_code, 201)
            self.assertEqual(client.post("/api/shopping/items", json=body).json(), added.json())
            self.assertEqual([row["item"] for row in list_items(owner)], ["계란", "우유 1팩"])
            milk = list_items(owner)[1]
            path = f"/api/shopping/items/{milk['id']}/check"
            self.assertEqual(client.put(path, json={"user_id": "other", "done": True}).status_code, 404)
            self.assertEqual(client.put(path, json={"user_id": owner, "done": True}).status_code, 200)
            self.assertEqual([row["item"] for row in list_items(owner)], ["계란"])
            self.assertEqual(client.put(path, json={"user_id": owner, "done": False}).status_code, 200)
            self.assertEqual([row["item"] for row in list_items(owner)], ["계란", "우유 1팩"])


if __name__ == "__main__":
    unittest.main()
