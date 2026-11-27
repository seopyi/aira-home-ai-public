from __future__ import annotations

import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.test_support import temporary_sqlite_database
from aria_core.db.connection import get_conn
from aria_core.db.daily_quotes import CATALOG_PATH, get_daily_quote, seed_quotes


class DailyQuoteTests(unittest.TestCase):
    def test_catalog_has_one_hundred_distinct_source_backed_translations(self):
        entries = json.loads(CATALOG_PATH.read_text())
        self.assertEqual(len(entries), 100)
        self.assertEqual(len({q["id"] for q in entries}), len(entries))
        self.assertEqual(len({q["text"] for q in entries}), len(entries))
        for quote in entries:
            self.assertTrue(quote["source_url"].startswith("https://www.gutenberg.org/ebooks/"))
            for key in ("text", "author", "work", "reference", "original_text", "translation_note"):
                self.assertTrue(quote[key].strip(), (quote["id"], key))

    def test_same_day_is_durable_and_seeding_does_not_reset_history(self):
        with temporary_sqlite_database():
            first = get_daily_quote("owner")
            seed_quotes()
            self.assertEqual(first, get_daily_quote("owner"))
            conn = get_conn()
            try:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM daily_quotes").fetchone()[0], 100)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM daily_quote_deliveries").fetchone()[0], 1)
            finally:
                conn.close()

    def test_only_opened_dates_consume_quotes_and_users_have_separate_histories(self):
        with temporary_sqlite_database():
            with patch("aria_core.db.daily_quotes.now_local", return_value=datetime(2026, 10, 21, 23, 59)):
                first = get_daily_quote("owner")
            with patch("aria_core.db.daily_quotes.now_local", return_value=datetime(2026, 10, 25, 0, 0)):
                second = get_daily_quote("owner")
                get_daily_quote("other")
            self.assertEqual(second["date"], "2026-10-25")
            self.assertNotEqual(first["quote"]["id"], second["quote"]["id"])
            conn = get_conn()
            try:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM daily_quote_deliveries WHERE user_id = 'owner'").fetchone()[0], 2)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM daily_quote_deliveries WHERE user_id = 'other'").fetchone()[0], 1)
            finally:
                conn.close()

    def test_exhaustion_never_recycles_and_new_entries_can_replenish_catalog(self):
        with temporary_sqlite_database():
            start = datetime(2026, 1, 1)
            seen = set()
            for day in range(100):
                with patch("aria_core.db.daily_quotes.now_local", return_value=start + timedelta(days=day)):
                    result = get_daily_quote("owner")
                self.assertEqual(result["status"], "available")
                self.assertNotIn(result["quote"]["id"], seen)
                seen.add(result["quote"]["id"])
            with patch("aria_core.db.daily_quotes.now_local", return_value=start + timedelta(days=100)):
                exhausted = get_daily_quote("owner")
                self.assertEqual(exhausted["status"], "exhausted")
                self.assertIsNone(exhausted["quote"])
                self.assertEqual(get_daily_quote("other")["status"], "available")
                conn = get_conn()
                try:
                    conn.execute("""INSERT INTO daily_quotes
                        SELECT 'new-entry', '새로 추가한 검증용 문장', author, work, reference,
                               source_url, original_text, translation_note
                        FROM daily_quotes LIMIT 1""")
                    conn.commit()
                finally:
                    conn.close()
                self.assertEqual(get_daily_quote("owner")["quote"]["id"], "new-entry")

    def test_concurrent_first_requests_claim_only_one_quote(self):
        with temporary_sqlite_database():
            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(lambda _: get_daily_quote("owner"), range(16)))
            self.assertEqual(len({r["quote"]["id"] for r in results}), 1)
            conn = get_conn()
            try:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM daily_quote_deliveries").fetchone()[0], 1)
            finally:
                conn.close()

    def test_api_returns_sources_without_leaking_other_users_delivery_history(self):
        from apps.server.api_router import api_router
        app = FastAPI()
        app.include_router(api_router)
        with temporary_sqlite_database(), TestClient(app) as client:
            first = client.get("/api/quotes/today", params={"user_id": "사용자 A"})
            self.assertEqual(first.status_code, 200)
            data = first.json()
            self.assertIn("original_text", data["quote"])
            self.assertIn("source_url", data["quote"])
            self.assertEqual(data, client.get("/api/quotes/today", params={"user_id": "사용자 A"}).json())
            self.assertEqual(set(data), {"date", "status", "quote"})


if __name__ == "__main__":
    unittest.main()
