from __future__ import annotations

import unittest

from tests.test_support import temporary_sqlite_database


class InsightsContractTests(unittest.TestCase):
    def test_condition_score_is_bounded_with_empty_data(self) -> None:
        with temporary_sqlite_database():
            from aria_core.insights.condition import get_today_score

            score = get_today_score("default")

            self.assertGreaterEqual(score.total, 0)
            self.assertLessEqual(score.total, 100)
            self.assertEqual(score.sleep_hours, 0.0)
            self.assertEqual(score.water_cups, 0)

    def test_desktop_condition_import_is_a_compatibility_adapter(self) -> None:
        from aria_core.insights.condition import get_today_score as canonical
        from condition_score import get_today_score as desktop

        self.assertIs(desktop, canonical)


if __name__ == "__main__":
    unittest.main()
