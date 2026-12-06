from datetime import datetime
import sqlite3
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.test_support import temporary_sqlite_database
from apps.server.api_router import api_router
from aria_core.db.bootstrap import init_db
from aria_core.db.calendar import add_event, add_water_log, update_event
from aria_core.db.lifelog import add_exercise
from aria_core.db.sleep_log import start_sleep, end_sleep, record_wake
from aria_core.reports.insights import get_insight_summary
from aria_core.reports.weekly import get_weekly_report_text


class InsightSummaryTests(unittest.TestCase):
    def test_range_includes_completed_events_and_separates_unknown_sleep_and_water(self):
        with temporary_sqlite_database(), patch('aria_core.reports.insights.now_local', return_value=datetime(2026, 10, 21, 10)):
            for day, completed in [('15', False), ('21', True), ('14', False), ('22', False)]:
                event_id = add_event('insight', '일정', f'2026-10-{day}T09:00:00', f'2026-10-{day}T10:00:00')
                if completed:
                    update_event(event_id, is_completed=1)
            add_event('other', '다른 사용자', '2026-10-21T10:00:00', '2026-10-21T11:00:00')
            for day, amount in [('15', 500), ('21', 500), ('14', 1000), ('22', 1000)]:
                add_water_log('insight', f'2026-10-{day}T00:00:00', amount_ml=amount)
            add_water_log('insight', '2026-10-21T09:00:00')
            add_water_log('other', '2026-10-21T09:00:00', amount_ml=500)
            sleep_id = start_sleep('insight', '2026-10-14T23:00:00')
            end_sleep(sleep_id, '2026-10-15T07:00:00')
            record_wake('insight', wake_at='2026-10-21T08:00:00')
            start_sleep('insight', '2026-10-21T23:00:00')
            add_exercise('insight', duration_minutes=30, recorded_at='2026-10-21T08:00:00')
            result = get_insight_summary('insight')
        self.assertEqual((result['start_date'], result['end_date']), ('2026-10-15', '2026-10-21'))
        self.assertEqual(result['events'], {'total': 2, 'completed': 1})
        self.assertEqual(result['water'], {'records': 3, 'total_ml': 1000, 'legacy_cups': 1, 'daily_average_ml': 143})
        self.assertEqual(result['sleep']['average_minutes'], 480)
        self.assertEqual(result['sleep']['wake_only_records'], 1)
        self.assertEqual([day['minutes'] for day in result['sleep']['daily']], [480, None, None, None, None, None, None])
        self.assertEqual(result['exercise'], {'records': 1, 'minutes': 30})

    def test_no_sleep_returns_null_average_and_seven_actual_dates(self):
        with temporary_sqlite_database(), patch('aria_core.reports.insights.now_local', return_value=datetime(2026, 1, 2)):
            result = get_insight_summary('empty')
        self.assertIsNone(result['sleep']['average_minutes'])
        self.assertEqual(result['start_date'], '2025-12-27')
        self.assertEqual(result['sleep']['daily'][-1]['date'], '2026-01-02')
        self.assertEqual(result['events']['total'], 0)

    def test_water_http_contract_adds_exact_500ml_and_accepts_legacy_requests(self):
        app = FastAPI()
        app.include_router(api_router)
        with temporary_sqlite_database(), TestClient(app) as client:
            for _ in range(2):
                response = client.post('/api/health/water?user_id=water-test', json={'amount_ml': 500})
                self.assertEqual(response.status_code, 201)
            self.assertEqual(response.json()['today_ml'], 1000)
            for kwargs in ({}, {'json': {}}):
                self.assertEqual(client.post('/api/health/water?user_id=water-test', **kwargs).status_code, 201)
            today = client.get('/api/today?user_id=water-test').json()
            self.assertEqual(today['water_ml'], 1000)
            self.assertEqual(today['legacy_water_cups'], 2)
            condition = client.get('/api/condition/today?user_id=water-test').json()
            self.assertEqual(condition['water_score'], 0)
            self.assertIsNone(condition['total'])  # Water cannot create a sleep estimate.
            self.assertEqual(client.get('/api/today?user_id=other').json()['water_ml'], 0)
            for amount in (0, -500, 5001, True, 500.5):
                self.assertEqual(client.post('/api/health/water', json={'amount_ml': amount}).status_code, 422)
            self.assertEqual(client.get('/api/report/summary?days=0').status_code, 422)
            self.assertEqual(client.get('/api/report/summary?days=91').status_code, 422)
            self.assertEqual(client.get('/api/report/summary?user_id=water-test').json()['water']['total_ml'], 1000)

    def test_existing_water_table_migration_is_repeatable_and_preserves_unknown_volume(self):
        with temporary_sqlite_database() as db_path:
            with sqlite3.connect(db_path) as conn:
                conn.execute('DROP TABLE water_logs')
                conn.execute('CREATE TABLE water_logs (id TEXT PRIMARY KEY, user_id TEXT, recorded_at TEXT, created_at TEXT)')
                conn.execute("INSERT INTO water_logs VALUES ('old', 'default', '2026-10-21T08:00:00', '2026-10-21T08:00:00')")
            init_db()
            init_db()
            with sqlite3.connect(db_path) as conn:
                self.assertEqual(conn.execute("SELECT id, amount_ml FROM water_logs").fetchall(), [('old', None)])

    def test_legacy_weekly_report_includes_completed_events(self):
        from aria_core.time_utils import now_local
        now = now_local().replace(hour=8, minute=0, second=0, microsecond=0)
        with temporary_sqlite_database():
            event_id = add_event('weekly', '완료 일정', now.isoformat(), now.replace(hour=9).isoformat())
            update_event(event_id, is_completed=1)
            report = get_weekly_report_text('weekly')
        self.assertIn('일정: 1개 중 1개 완료', report)

    def test_weekly_report_week_follows_app_time_not_server_clock(self):
        # CI 서버는 UTC다. 한국 월요일 01:36은 UTC로 아직 일요일이라, 서버 시계를 쓰면 지난주가 나온다.
        monday_early = datetime(2026, 12, 7, 1, 36)
        with temporary_sqlite_database(), patch('aria_core.reports.weekly.now_local', return_value=monday_early):
            event_id = add_event('weekly-tz', '월요일 일정', '2026-12-07T08:00:00', '2026-12-07T09:00:00')
            update_event(event_id, is_completed=1)
            report = get_weekly_report_text('weekly-tz')
        self.assertIn('(12/07~12/13)', report)
        self.assertIn('일정: 1개 중 1개 완료', report)


if __name__ == '__main__':
    unittest.main()
