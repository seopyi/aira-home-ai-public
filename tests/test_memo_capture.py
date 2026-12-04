import unittest
from datetime import datetime
from unittest.mock import patch

from fastapi.testclient import TestClient

from tests.test_support import temporary_sqlite_database
from apps.server.main import app
from apps.server.memo_capture import shopping_items


class MemoShoppingRuleTests(unittest.TestCase):
    def test_buying_lines_become_items(self):
        self.assertEqual(shopping_items("닭가슴살 주문"), ["닭가슴살"])
        self.assertEqual(shopping_items("우유랑 계란 사기"), ["우유", "계란"])
        self.assertEqual(shopping_items("우유, 계란, 두부 사야 함"), ["우유", "계란", "두부"])
        self.assertEqual(shopping_items("고무장갑을 사기"), ["고무장갑"])

    def test_uncertain_lines_are_not_guessed(self):
        for text in ("아아아앙", "치과 예약", "내일 우유 사기", "우유 살까?", "보이스피싱 사기", "사기"):
            self.assertEqual(shopping_items(text), [], text)


class MemoCaptureTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_memo_never_returns_a_conversation_answer(self):
        calls = []

        def no_model(*args, **_kwargs):
            calls.append(args)
            raise RuntimeError("memo must not reach a local model")

        with temporary_sqlite_database(), \
                patch.dict("os.environ", {"LOCAL_LLM_CHAT_MODEL": "qwen3.5:4b",
                                          "LOCAL_LLM_CONVERSATION_MODEL": "gemma3:4b"}), \
                patch("aria_core.local_ai.request", side_effect=no_model), \
                patch("apps.server.assistant_service._handle_general_chat", side_effect=no_model), \
                patch("apps.server.assistant_service._conversation_answer", side_effect=no_model):
            result = self.client.post("/server/capture", json={
                "text": "아아아앙", "user_id": "memo-owner", "ask_destination": True}).json()
            self.assertFalse(result["saved"])
            self.assertEqual(result["intent"], "capture_choose")
            self.assertEqual(result["answer"], "어디에 담을지 골라 주세요.")
            self.assertEqual(calls, [])
            # Nothing is stored where the memo tab cannot show it.
            titles = [row["title"] for row in self.client.get("/api/tasks?user_id=memo-owner").json()]
            self.assertFalse(any("아아아앙" in title for title in titles))

    def test_buying_line_lands_in_shopping_list(self):
        with temporary_sqlite_database():
            result = self.client.post("/server/capture", json={
                "text": "닭가슴살 주문", "user_id": "memo-shop", "ask_destination": True}).json()
            self.assertTrue(result["saved"])
            self.assertEqual(result["intent"], "shopping_add")
            again = self.client.post("/server/capture", json={
                "text": "닭가슴살 주문", "user_id": "memo-shop", "ask_destination": True}).json()
            self.assertEqual(again["answer"], "이미 장보기에 있어요.")
            from aria_core.db.shopping import list_items
            self.assertEqual([row["item"] for row in list_items("memo-shop")], ["닭가슴살"])

    def test_legacy_capture_drops_the_model_answer(self):
        from aria_core.ai_policy import rules_only
        seen = []

        def respond(*_args, **_kwargs):
            seen.append(rules_only())
            return {"mutated": False, "answer": "서울시 기준 온라인 주문이 가능합니다."}

        with temporary_sqlite_database(), patch("apps.server.main.respond_to_user_text", side_effect=respond):
            result = self.client.post("/server/capture", json={"text": "보관할 원문", "user_id": "legacy"}).json()
            self.assertEqual(seen, [True])
            self.assertEqual(result["intent"], "capture_memo")
            self.assertNotIn("서울시", result["answer"])


class DatedConditionTests(unittest.TestCase):
    def test_dawn_review_rates_yesterday(self):
        client = TestClient(app)
        now = datetime(2026, 12, 4, 3, 55)
        with temporary_sqlite_database(), patch("apps.server.api_router.now_local", return_value=now):
            saved = client.post("/api/health/condition", json={"score": 8, "user_id": "dawn", "date": "2026-12-03"})
            self.assertEqual(saved.status_code, 201)
            self.assertEqual(client.get("/api/health/condition?date=2026-12-03&user_id=dawn").json()["score"], 8)
            self.assertIsNone(client.get("/api/health/condition?date=2026-12-04&user_id=dawn").json()["score"])
            old = client.post("/api/health/condition", json={"score": 5, "user_id": "dawn", "date": "2026-12-01"})
            self.assertEqual(old.status_code, 422)


class DawnSleepPlanTests(unittest.TestCase):
    def test_still_up_at_dawn_plans_for_the_calendar_day(self):
        from apps.server import planning_service
        from aria_core.db.calendar import add_event
        from aria_core.db.sleep_log import record_wake

        with temporary_sqlite_database():
            add_event("dawn-plan", "새벽 2시 일정", "2026-12-04T02:00:00", "2026-12-04T03:00:00")
            add_event("dawn-plan", "오늘 낮 일정", "2026-12-04T14:00:00", "2026-12-04T15:00:00")
            add_event("dawn-plan", "5일 아침 일정", "2026-12-05T09:00:00", "2026-12-05T10:00:00")
            with patch.object(planning_service, "now_local", return_value=datetime(2026, 12, 4, 3, 55)):
                self.assertEqual(planning_service._get_tomorrow_first_event("dawn-plan")["title"], "오늘 낮 일정")
            record_wake("dawn-plan", wake_at="2026-12-04T03:30:00")
            with patch.object(planning_service, "now_local", return_value=datetime(2026, 12, 4, 3, 55)):
                self.assertEqual(planning_service._get_tomorrow_first_event("dawn-plan")["title"], "5일 아침 일정")
            with patch.object(planning_service, "now_local", return_value=datetime(2026, 12, 4, 22, 0)):
                self.assertEqual(planning_service._get_tomorrow_first_event("dawn-plan")["title"], "5일 아침 일정")


if __name__ == "__main__":
    unittest.main()
