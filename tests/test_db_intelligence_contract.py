from __future__ import annotations

import os
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from tests.test_support import temporary_sqlite_database

from aria_core.db import memory_search, qa_cache, usage_log  # noqa: E402
from db.calendar import add_water_log  # noqa: E402
from db.sleep_log import end_sleep, start_sleep  # noqa: E402
from db.user_memory import save_memory  # noqa: E402
from db.user_patterns import get_avg_daily_water, get_last_sleep_duration  # noqa: E402


class IntelligenceSQLiteContractTests(unittest.TestCase):
    def test_qa_cache_stores_static_answer_without_embedding_model(self) -> None:
        with temporary_sqlite_database():
            with patch.object(qa_cache, "_embed", return_value=None):
                qa_cache.save_qa("ARIA 이름의 뜻은?", "AI Resident Intelligence Assistant")
                rows = qa_cache.list_top()

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["answer"], "AI Resident Intelligence Assistant")

    def test_qa_cache_rejects_time_sensitive_question(self) -> None:
        with temporary_sqlite_database():
            with patch.object(qa_cache, "_embed", return_value=None):
                qa_cache.save_qa("오늘 날씨 어때?", "맑음")
                rows = qa_cache.list_top()

        self.assertEqual(rows, [])

    def test_memory_search_uses_local_ngram_fallback(self) -> None:
        with temporary_sqlite_database():
            save_memory("portfolio-user", "preference", "커피 취향", "라테를 좋아함")
            with patch.dict(os.environ, {"MEMORY_EMBED_BACKEND": "ngram"}):
                rows = memory_search.search_memories(
                    "portfolio-user",
                    "좋아하는 커피 라테",
                    min_sim=0.01,
                )

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["key"], "커피 취향")
        self.assertGreater(rows[0]["similarity"], 0)

    def test_usage_log_aggregates_token_counts(self) -> None:
        with temporary_sqlite_database():
            usage_log.log_gpt("session-1", 120, 30, user_text="테스트")
            stats = usage_log.get_stats("all")

        self.assertEqual(stats["session_count"], 1)
        self.assertEqual(stats["call_count"], 1)
        self.assertEqual(stats["input_tokens"], 120)
        self.assertEqual(stats["output_tokens"], 30)
        self.assertEqual(stats["total_tokens"], 150)

    def test_user_patterns_read_recent_sleep_and_water(self) -> None:
        with temporary_sqlite_database():
            wake_at = datetime.now().replace(microsecond=0)
            sleep_at = wake_at - timedelta(hours=7, minutes=30)
            sleep_id = start_sleep("portfolio-user", sleep_at=sleep_at.isoformat())
            end_sleep(sleep_id, wake_at=wake_at.isoformat())
            add_water_log("portfolio-user", recorded_at=wake_at.isoformat())
            add_water_log("portfolio-user", recorded_at=wake_at.isoformat())

            duration = get_last_sleep_duration("portfolio-user")
            average_water = get_avg_daily_water("portfolio-user", days=1)

        self.assertEqual(duration, 450)
        self.assertEqual(average_water, 2.0)


if __name__ == "__main__":
    unittest.main()
