from __future__ import annotations

from datetime import datetime
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from tests.test_support import temporary_sqlite_database
from apps.server import assistant_service, finance_service
from apps.server.main import app
from aria_core.db import finance
from aria_core.db.chat_history import load_history


class FinanceContractTests(unittest.TestCase):
    def setUp(self):
        clock = patch.object(finance_service, "now_local", return_value=datetime(2026, 10, 1, 9))
        clock.start()
        self.addCleanup(clock.stop)

    def test_voice_expense_and_summary_are_exact_local_and_user_scoped(self):
        with temporary_sqlite_database(), patch.object(
            assistant_service, "_handle_general_chat", side_effect=AssertionError("must not use paid AI"),
        ):
            first = assistant_service.respond_to_user_text("오늘 점심에 12000원 썼어", user_id="finance-owner")
            second = assistant_service.respond_to_user_text("카드로 커피 5천원 썼어", user_id="finance-owner")
            assistant_service.respond_to_user_text("오늘 점심 30만원 썼어", user_id="another-user")
            total = assistant_service.respond_to_user_text("이번 달 지출 얼마야", user_id="finance-owner")
            natural = assistant_service.respond_to_user_text("이번 달 얼마 썼어", user_id="finance-owner")
            result = finance.summary(user_id="finance-owner", start="2026-10-01", end="2026-10-31")
            self.assertTrue(first["mutated"])
            self.assertTrue(second["mutated"])
            self.assertEqual(result["expense_krw"], 17000)
            self.assertIn("17,000원", total["answer"])
            self.assertIn("17,000원", natural["answer"])
            self.assertIn("입력하거나 가져온 내역", total["answer"])
            self.assertEqual(load_history(user_id="finance-owner"), [])

    def test_card_bills_update_without_becoming_duplicate_expenses(self):
        with temporary_sqlite_database():
            answer, saved = finance_service.handle_finance_text("신한카드 카드값 30만원, 10월 25일로 기록해줘", "bill-user")
            self.assertTrue(saved, answer)
            finance_service.handle_finance_text("신한카드 카드값 35만원, 10월 25일로 기록해줘", "bill-user")
            result = finance.summary(user_id="bill-user", start="2026-10-01", end="2026-10-31")
            self.assertEqual(len(result["card_bills"]), 1)
            self.assertEqual(result["card_bill_krw"], 350000)
            self.assertEqual(result["expense_krw"], 0)
            self.assertEqual(result["card_bills"][0]["due_on"], "2026-10-25")

    def test_missing_records_or_payment_date_are_not_guessed(self):
        with temporary_sqlite_database():
            text, saved = finance_service.handle_finance_text("카드값 30만원 기록해줘", "empty-user")
            self.assertFalse(saved)
            self.assertIn("결제일", text)
            text, _ = finance_service.handle_finance_text("이번 달 지출 얼마야", "empty-user")
            self.assertIn("기록된 지출이 아직 없어요", text)
            text, _ = finance_service.handle_finance_text("이번 달 카드값 얼마야", "empty-user")
            self.assertIn("자동 조회한 금액은 아니", text)

    def test_csv_import_is_atomic_idempotent_and_preserves_identical_transactions(self):
        csv = "date,amount_krw,description,payment_method\n2026-10-01,5000,커피,card\n2026-10-01,5000,커피,card\n"
        with temporary_sqlite_database():
            self.assertEqual(finance.import_csv(user_id="import-user", content=csv)["inserted"], 2)
            self.assertEqual(finance.import_csv(user_id="import-user", content=csv)["skipped"], 2)
            self.assertEqual(finance.summary(user_id="import-user", start="2026-10-01", end="2026-10-31")["expense_krw"], 10000)
            with self.assertRaises(ValueError):
                finance.import_csv(user_id="import-user", content="date,amount_krw,description\n2026-10-01,1000,valid\n2026-02-30,5000,bad\n")
            self.assertEqual(len(finance.summary(user_id="import-user", start="2026-10-01", end="2026-10-31")["entries"]), 2)
            self.assertEqual(finance.summary(user_id="another-user", start="2026-10-01", end="2026-10-31")["expense_krw"], 0)

    def test_finance_api_and_assistant_block_unauthenticated_remote_access(self):
        client = TestClient(app)
        with temporary_sqlite_database(), patch.dict(os.environ, {"ARIA_FINANCE_API_TOKEN": "test-only-token"}):
            for endpoint, payload in [
                ("/server/assistant/respond", {"user_text": "이번 달 카드값 얼마야"}),
                ("/server/assistant/stream", {"user_text": "이번 달 지출 얼마야"}),
                ("/server/capture", {"text": "카드값 30만원 기록해줘"}),
                ("/api/finance/import", {"content": "date,amount_krw,description\n"}),
            ]:
                self.assertEqual(client.post(endpoint, json=payload).status_code, 403)
            self.assertEqual(client.get("/api/finance/summary").status_code, 403)
            headers = {"Authorization": "Bearer test-only-token"}
            response = client.post("/api/finance/entries", headers=headers, json={"amount_krw": 8000, "description": "점심", "occurred_on": "2026-10-01"})
            self.assertEqual(response.status_code, 200)
            result = client.get("/api/finance/summary?start=2026-10-01&end=2026-10-31", headers=headers).json()
            self.assertEqual(result["expense_krw"], 8000)
            self.assertEqual(result["basis"], "recorded_only")
            self.assertEqual(client.post("/api/finance/entries", headers=headers, json={"amount_krw": 1.2, "description": "invalid"}).status_code, 422)

    def test_forwarding_proxy_is_not_treated_as_local_finance_access(self):
        local = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 54321))
        with temporary_sqlite_database(), patch.dict(os.environ, {"ARIA_FINANCE_API_TOKEN": ""}):
            self.assertEqual(local.get("/api/finance/summary").status_code, 200)
            self.assertEqual(local.get("/api/finance/summary", headers={"X-Forwarded-For": "198.51.100.20"}).status_code, 403)
            # A name the server was never given is refused before any handler runs.
            self.assertEqual(local.get("/api/finance/summary", headers={"Host": "external.example"}).status_code, 400)
            # The configured public name is accepted, yet is still not this Mac.
            self.assertEqual(local.get("/api/finance/summary", headers={"Host": "aria.hoseop.dev"}).status_code, 403)

    def test_private_briefing_combines_registered_finances_and_calendar(self):
        with temporary_sqlite_database(), patch.object(assistant_service, "_handle_today_briefing", return_value=("오늘 오후 3시에 병원 일정이 있어요.", False)):
            finance.add_entry(user_id="briefing-user", amount_krw=12000, description="점심", occurred_on="2026-10-01")
            finance.save_card_bill(user_id="briefing-user", card_name="신한카드", due_on="2026-10-05", amount_krw=300000)
            answer = assistant_service.respond_to_user_text("오늘 종합 브리핑 해줘", user_id="briefing-user")
            self.assertEqual(answer["intent"], "personal_briefing")
            self.assertIn("병원 일정", answer["answer"])
            self.assertIn("12,000원", answer["answer"])
            self.assertIn("300,000원", answer["answer"])
            self.assertIn("직접 기록한 내역", answer["answer"])
        self.assertEqual(TestClient(app).post("/server/assistant/respond", json={"user_text": "오늘 종합 브리핑 해줘"}).status_code, 403)

    def test_malformed_csv_and_negative_spoken_amount_do_not_save(self):
        with temporary_sqlite_database():
            for csv in ("date,amount_krw,description\n,5000,no date\n", "date,amount_krw,description\n2026-10-01,\n"):
                with self.subTest(csv=csv), self.assertRaises(ValueError):
                    finance.import_csv(user_id="bad-data-user", content=csv)
            _, saved = finance_service.handle_finance_text("점심에 -1.5만원 썼어", "bad-data-user")
            self.assertFalse(saved)
            self.assertEqual(finance.summary(user_id="bad-data-user", start="2026-10-01", end="2026-10-31")["entries"], [])


if __name__ == "__main__":
    unittest.main()
