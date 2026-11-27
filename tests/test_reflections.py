from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import sqlite3
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.test_support import temporary_sqlite_database
from apps.server.reflections_api import router
from aria_core.db import daily_plan, reflections
from aria_core.db.bootstrap import init_db
from aria_core.db.calendar import add_event, add_water_log
from aria_core.db.lifelog import add_journal, add_exercise
from aria_core.db.goals import add_goal, add_checkin
from aria_core.db.sleep_log import record_wake


class ReflectionTests(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(router)
        self.client = TestClient(app)
        self.url = '/api/reflections/2026-11-09'

    def save(self, text, revision=0, user='default'):
        return self.client.put(self.url, json={'content': text, 'revision': revision, 'user_id': user})

    def test_save_retry_edit_and_user_day_isolation(self):
        with temporary_sqlite_database() as db:
            self.assertIsNone(self.client.get(self.url).json()['entry'])
            first = self.save('오늘의 원문\n\n두 번째 문단.').json()['entry']
            retry = self.save(first['content']).json()['entry']
            self.assertEqual((retry['id'], retry['revision']), (first['id'], 1))
            changed = self.save('이어 쓴 회고', 1).json()['entry']
            self.assertEqual((changed['id'], changed['revision']), (first['id'], 2))
            self.assertIsNotNone(changed['updated_at'])
            self.assertEqual(self.client.get(self.url).json()['entry']['content'], '이어 쓴 회고')
            self.assertIsNone(self.client.get(self.url + '?user_id=other').json()['entry'])
            self.assertIsNone(self.client.get('/api/reflections/2026-11-08').json()['entry'])
            self.save('다른 사용자', user='other')
            self.assertEqual(self.client.get(self.url).json()['entry']['content'], '이어 쓴 회고')
            with sqlite3.connect(db) as conn:
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM journal_entries').fetchone()[0], 2)

    def test_stale_save_returns_server_copy_without_overwriting(self):
        with temporary_sqlite_database():
            self.save('첫 글')
            self.save('다른 창에서 쓴 글', 1)
            stale = self.save('오래된 창의 초안', 1)
            self.assertEqual(stale.status_code, 409)
            self.assertEqual(stale.json()['detail']['entry']['content'], '다른 창에서 쓴 글')
            self.assertEqual(stale.json()['detail']['entry']['revision'], 2)
            self.assertEqual(self.save('확인 후 합친 글', 2).status_code, 200)

    def test_english_only_entry_then_edits_with_both_client_versions(self):
        with temporary_sqlite_database():
            body = {'content': '', 'english_content': 'I went for a walk.\nIt was sunny.', 'revision': 0}
            first = self.client.put(self.url, json=body).json()['entry']
            self.assertEqual(first['revision'], 1)
            self.assertEqual(self.client.put(self.url, json=body).json()['entry'], first)
            self.assertEqual(self.client.get('/api/reflections/history').json()['entries'][0]['preview'], body['english_content'])

            korean_edit = self.save('산책을 다녀왔다.', 1).json()['entry']
            self.assertEqual(korean_edit['english_content'], body['english_content'])
            stale = self.client.put(self.url, json={**body, 'english_content': 'I took a walk.', 'revision': 1})
            self.assertEqual(stale.status_code, 409)
            self.assertEqual(stale.json()['detail']['entry'], korean_edit)

            body.update(content=korean_edit['content'], english_content='I took a walk.', revision=2)
            edited = self.client.put(self.url, json=body).json()['entry']
            self.assertEqual(edited['revision'], 3)
            self.assertEqual(self.client.get(self.url).json()['entry'], edited)
            self.assertEqual(self.client.put(self.url, json=body).json()['entry'], edited)
            self.assertEqual(self.client.get('/api/reflections/history').json()['entries'][0]['preview'], body['content'])

            cleared = self.client.put(self.url, json={**body, 'english_content': '', 'revision': 3}).json()['entry']
            self.assertEqual((cleared['content'], cleared['english_content'], cleared['revision']), (body['content'], '', 4))

    def test_concurrent_first_save_and_edit_have_only_one_winner(self):
        with temporary_sqlite_database():
            def write(args):
                text, revision = args
                try:
                    return reflections.save_entry('default', '2026-11-09', text, revision)['revision']
                except reflections.RevisionConflict:
                    return 'conflict'
            with ThreadPoolExecutor(max_workers=4) as pool:
                created = list(pool.map(write, [(str(i), 0) for i in range(4)]))
                edited = list(pool.map(write, [('edit ' + str(i), 1) for i in range(4)]))
            self.assertEqual(created.count(1), 1)
            self.assertEqual(edited.count(2), 1)
            self.assertEqual(created.count('conflict'), 3)
            self.assertEqual(edited.count('conflict'), 3)

    def test_history_pagination_excludes_conditions_and_empty_reflections(self):
        with temporary_sqlite_database():
            condition = add_journal(content='컨디션', tags='condition', entry_date='2026-11-09')
            legacy = add_journal(content='기존 메모', entry_date='2026-11-09')
            for day in ['2026-11-07', '2026-11-08', '2026-11-09']:
                reflections.save_entry('default', day, '일기 ' + day, 0)
            reflections.save_entry('other', '2026-11-09', '다른 사용자 글', 0)
            entries = self.client.get('/api/reflections/history?limit=2').json()['entries']
            self.assertEqual([r['entry_date'] for r in entries], ['2026-11-09', '2026-11-08'])
            older = self.client.get('/api/reflections/history?before=2026-11-08').json()['entries']
            self.assertEqual([r['entry_date'] for r in older], ['2026-11-07'])
            self.save('', 1)
            self.assertEqual(len(self.client.get('/api/reflections/history').json()['entries']), 2)
            from aria_core.db.connection import get_conn
            with get_conn() as conn:
                rows = conn.execute('SELECT id, content FROM journal_entries WHERE id IN (?,?)', (condition, legacy)).fetchall()
            self.assertEqual(dict(rows), {condition: '컨디션', legacy: '기존 메모'})

    def test_day_context_uses_recorded_activity_and_completed_checklist_only(self):
        with temporary_sqlite_database():
            record_wake('default', wake_at='2026-11-09T08:00:00')
            add_exercise('default', '걷기', 30, recorded_at='2026-11-09T19:00:00')
            add_exercise('other', '다른 사용자 운동', 60, recorded_at='2026-11-09T18:00:00')
            add_exercise('default', '전날 운동', 10, recorded_at='2026-11-08T23:59:59')
            add_water_log('default', '2026-11-09T12:00:00', amount_ml=500)
            add_event('default', '예정된 일정', '2026-11-09T15:00:00', '2026-11-09T16:00:00')
            item = daily_plan.add_item('default', '2026-11-09', '완료한 일')
            daily_plan.complete_item('default', item['id'])
            daily_plan.add_item('default', '2026-11-09', '아직 안 한 일')
            wake_goal = add_goal(title='기상', source_ref='daily-check:wake')
            with patch('aria_core.db.goals.now_local', return_value=datetime(2026, 11, 9, 8)):
                add_checkin(wake_goal, event_type='practice', recorded_on='2026-11-09')
            data = self.client.get(self.url + '/context').json()
            titles = [r['title'] for r in data['activity']]
            self.assertIn('기상', titles)
            self.assertIn('걷기 30분', titles)
            self.assertIn('물 500mL', titles)
            self.assertIn('완료한 일 · 완료', titles)
            self.assertNotIn('기상 · 실천', titles)  # Same wake is already in the sleep timeline.
            self.assertFalse(any('예정' in title or '아직' in title or '전날' in title or '다른 사용자' in title for title in titles))

    def test_validation_and_today_use_korean_date(self):
        with temporary_sqlite_database(), patch('apps.server.reflections_api.now_local', return_value=datetime(2026, 11, 9, 0, 10)):
            self.assertEqual(self.client.get('/api/reflections').json()['date'], '2026-11-09')
            for day in ['2026-02-30', 'yesterday']:
                self.assertEqual(self.client.get('/api/reflections/' + day).status_code, 422)
            for revision in [-1, True, '1']:
                self.assertEqual(self.save('글', revision).status_code, 422)
            self.assertEqual(self.save('x' * 100001).status_code, 422)
            self.assertEqual(self.client.put(self.url, json={
                'content': '', 'english_content': 'x' * 100001, 'revision': 0,
            }).status_code, 422)
            self.assertEqual(self.save('글', user='  ').status_code, 422)
            self.assertEqual(self.client.get('/api/reflections/history?limit=0').status_code, 422)
            self.assertEqual(self.client.get('/api/reflections/history?before=no').status_code, 422)

    def test_additive_migration_is_repeatable_and_preserves_legacy_rows(self):
        with temporary_sqlite_database() as db:
            reflection_id = self.save('기존 회고').json()['entry']['id']
            with sqlite3.connect(db) as conn:
                conn.execute('DROP TABLE journal_entries')
                conn.execute('CREATE TABLE journal_entries (id TEXT PRIMARY KEY, user_id TEXT NOT NULL, entry_date TEXT NOT NULL, content TEXT NOT NULL, mood TEXT, mood_score INTEGER, tags TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)')
                conn.execute("INSERT INTO journal_entries (id, user_id, entry_date, content, tags) VALUES ('old', 'default', '2026-11-09', '기존 컨디션', 'condition')")
                conn.execute("INSERT INTO journal_entries (id, user_id, entry_date, content, tags) VALUES (?, 'default', '2026-11-09', '기존 회고', 'daily-reflection')", (reflection_id,))
            init_db()
            init_db()
            entry = self.client.get(self.url).json()['entry']
            self.assertEqual((entry['id'], entry['content'], entry['english_content']), (reflection_id, '기존 회고', ''))
            self.assertEqual(self.save('새 회고', 1).status_code, 200)
            with sqlite3.connect(db) as conn:
                self.assertEqual(conn.execute("SELECT content, tags, revision FROM journal_entries WHERE id='old'").fetchone(), ('기존 컨디션', 'condition', 1))

    def test_main_web_and_static_assets_are_available_with_privacy_headers(self):
        from apps.server.main import app
        client = TestClient(app)
        for path in ['/web', '/web-assets/app.js', '/web-assets/journal.js', '/web-assets/style.css']:
            response = client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers['cache-control'], 'private, no-store')


if __name__ == '__main__':
    unittest.main()
