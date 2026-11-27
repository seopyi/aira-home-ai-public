import io
import json
import os
import unittest
from datetime import datetime
from unittest.mock import patch
from urllib.parse import urlsplit

from tests.test_support import temporary_sqlite_database
from fastapi.testclient import TestClient
from apps.server.main import app
from apps.server import mobile_reminders_api
from aria_core.db import goals
from aria_core.db.calendar import list_alarms, update_alarm
from aria_core.db.home_mode import set_home_mode
from aria_core.db.bootstrap import init_db
from aria_core.db.connection import get_conn
from aria_core.alarms import worker
from aria_core.content.lifestyle_reset import PLAN_REF, reset_practices
from aria_core.goals.service import goal_nudge_message
from tools import install_lifestyle_reset

NOW = datetime(2026, 10, 23, 12)


class LifestylePlanTests(unittest.TestCase):
    def setUp(self):
        database = temporary_sqlite_database()
        database.__enter__(); self.addCleanup(database.__exit__, None, None, None)
        self.client = TestClient(app)
        for module in (goals, worker, mobile_reminders_api):
            clock = patch.object(module, "now_local", return_value=NOW)
            clock.start(); self.addCleanup(clock.stop)
        for module in (goals, worker):
            clock = patch.object(module, "now_iso", return_value=NOW.isoformat())
            clock.start(); self.addCleanup(clock.stop)
        env = patch.dict(os.environ, {"ARIA_PRIMARY_USER_ID": "default", "USE_REMOTE_SERVER": "false"})
        env.start(); self.addCleanup(env.stop)

    def create(self, index=0, **changes):
        body = {**reset_practices()[index], **changes}
        response = self.client.post('/api/goals', json=body)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def snapshot(self, days=7, user="default"):
        response = self.client.get('/api/mobile/reminders', params={"days": days, "user_id": user})
        self.assertEqual(response.status_code, 200)
        return response.json()['reminders']

    def local_urlopen(self, request, timeout=None):
        url = request if isinstance(request, str) else request.full_url
        parts = urlsplit(url)
        path = parts.path + ('?' + parts.query if parts.query else '')
        response = self.client.get(path) if isinstance(request, str) else self.client.request(request.get_method(), path, content=request.data, headers={'Content-Type': 'application/json'})
        self.assertLess(response.status_code, 300, response.text)
        return io.BytesIO(response.content)

    def test_complete_plan_has_details_dates_and_no_project_subdivision(self):
        items = reset_practices()
        self.assertEqual(len(items), 17)
        self.assertEqual(len({row['source_ref'] for row in items}), 17)
        titles = [self.create(index)['title'] for index in range(17)]
        self.assertIn('공부', titles)
        self.assertFalse(any('프로젝트' in title or '포트폴리오' in title or '백엔드' in title for title in titles))
        for row in goals.list_goals():
            self.assertTrue(row['description'])
            self.assertEqual(row['reminder_kind'], 'scheduled')
            self.assertEqual(row['reminder_delivery_mode'], 'auto')
            self.assertGreaterEqual(row['next_reminder_at'][:10], row['starts_on'])
            self.assertLessEqual(row['next_reminder_at'][:10], row['ends_on'])
        exercise = next(row for row in items if row['title'] == '운동')
        self.assertIn('체스트프레스 3×8~12', exercise['description'])
        self.assertIn('힙쓰러스트 3×8~12', exercise['description'])
        self.assertIn('달걀 3개', next(row for row in items if row['title'] == '아침 식사')['description'])

    def test_future_start_and_end_are_enforced_on_edit_and_after_delivery(self):
        row = self.create()
        self.assertEqual(row['next_reminder_at'], '2026-10-24T07:00:00')
        edited = self.client.patch('/api/goals/' + row['id'], json={'preferred_time': '07:30'})
        self.assertEqual(edited.json()['next_reminder_at'], '2026-10-24T07:30:00')
        with patch.object(goals, 'now_local', return_value=datetime(2026, 11, 23, 8)):
            goals.mark_reminder_delivered(row['id'])
        self.assertIsNone(goals.get_goal(row['id'])['next_reminder_at'])
        self.assertFalse(list_alarms(alarm_type='goal_nudge'))

    def test_invalid_period_is_rejected_without_changing_goal(self):
        row = self.create()
        for change in ({'starts_on': '2026-11-30'}, {'ends_on': '2026-02-30'}):
            response = self.client.patch('/api/goals/' + row['id'], json=change)
            self.assertEqual(response.status_code, 400)
        self.assertEqual(goals.get_goal(row['id'])['starts_on'], '2026-10-24')

    def test_premature_and_late_checkins_do_not_create_practice_days(self):
        row = self.create()
        self.assertEqual(self.client.post('/api/goals/' + row['id'] + '/checkins', json={'event_type':'practice'}).status_code, 400)
        with patch.object(goals, 'now_local', return_value=datetime(2026, 11, 24, 12)):
            self.assertEqual(self.client.post('/api/goals/' + row['id'] + '/checkins', json={'event_type':'rest'}).status_code, 400)
        self.assertEqual(goals.get_goal(row['id'])['practice_summary']['total_days'], 0)

    def test_phone_reserves_multiple_days_with_correct_dates_actions_and_no_duplicates(self):
        row = self.create()
        set_home_mode('default', 'away')
        entries = self.snapshot()
        self.assertEqual([entry['recorded_on'] for entry in entries], ['2026-10-24', '2026-10-25', '2026-10-26', '2026-10-27', '2026-10-28', '2026-10-29', '2026-10-30'])
        self.assertEqual(len({entry['id'] for entry in entries}), len(entries))
        self.assertTrue(all(entry['goal_id'] == row['id'] and entry['action'] == 'open_goals' for entry in entries))
        self.assertEqual(self.snapshot(user='guest'), [])
        set_home_mode('default', 'home')
        self.assertEqual(self.snapshot(), [])

    def test_editing_clock_replaces_times_without_reading_plan_notes_and_archive_clears_them(self):
        row = self.create()
        set_home_mode('default', 'away')
        self.client.patch('/api/goals/' + row['id'], json={'preferred_time': '07:45', 'description':'수정한 내 계획'})
        entries = self.snapshot()
        self.assertTrue(all(entry['trigger_at'].endswith('T07:45:00') for entry in entries))
        self.assertTrue(all(entry['body'] == "'기상', 시작할 시간이에요." for entry in entries))
        self.assertEqual(goals.get_goal(row['id'])['description'], '수정한 내 계획')
        self.client.patch('/api/goals/' + row['id'], json={'status':'archived'})
        self.assertEqual(self.snapshot(), [])

    def test_scheduled_interval_mode_reserves_from_next_date_and_checkin_restarts_wait(self):
        row = self.create(reminder_weekdays=[], reminder_interval_days=3,
                          next_reminder_at="2026-10-24T07:00:00")
        set_home_mode('default', 'away')
        self.assertEqual([entry['recorded_on'] for entry in self.snapshot()],
                         ['2026-10-24', '2026-10-27', '2026-10-30'])
        self.assertTrue(all(entry['goal_id'] == row['id'] for entry in self.snapshot()))
        today = datetime(2026, 10, 25, 6)
        with patch.object(goals, 'now_local', return_value=today), patch.object(mobile_reminders_api, 'now_local', return_value=today):
            response = self.client.post('/api/goals/' + row['id'] + '/checkins', json={'event_type': 'rest'})
            self.assertEqual(response.status_code, 201)
            self.assertEqual([entry['recorded_on'] for entry in self.snapshot()], ['2026-10-28', '2026-10-31'])

    def test_all_default_activities_use_short_polite_reminders_without_plan_prose(self):
        items = reset_practices()
        messages = [goal_nudge_message(row) for row in items]
        self.assertEqual(len(set(messages)), 17)
        for row, message in zip(items, messages):
            with self.subTest(activity=row['title']):
                self.assertNotIn(row['description'].split('\n', 1)[0], message)
                self.assertNotIn('하자', message)
                self.assertNotIn('목표야', message)
                self.assertNotIn('#', message)
                self.assertNotRegex(message, r'\d{1,2}(?:시|:\d{2})')
                self.assertLessEqual(len(message), 80)
                self.assertTrue(message.endswith('요.'))
        self.assertEqual(messages[0], '일어날 시간이에요. 물 한 잔 마시고 천천히 하루를 시작해요.')
        self.assertEqual(messages[9], '이제 운동 갈 준비를 해요. 하던 공부를 마무리해 주세요.')
        self.assertEqual(messages[13], '잘 시간이에요. 편안한 밤 보내세요.')

    def test_custom_activity_does_not_inherit_default_advice_or_read_markdown(self):
        row = reset_practices()[0]
        for change in ({'title': '독서'}, {'description': '## 내 계획\n' + '아주 긴 메모' * 30},
                       {'source_ref': 'another-plan:wake'}):
            with self.subTest(change=change):
                custom = {**row, **change}
                self.assertEqual(goal_nudge_message(custom), f"'{custom['title']}', 시작할 시간이에요.")
        self.assertEqual(goal_nudge_message({**row, 'preferred_time': '08:30'}), goal_nudge_message(row))

    def test_voice_push_and_future_phone_reservations_use_current_copy(self):
        row = self.create()
        alarm = list_alarms(alarm_type='goal_nudge')[0]
        payload = json.loads(alarm['payload_json'])
        payload['message'] = '기상 시간이에요. 일어나 물 한 잔을 마시고 세면하자.'
        update_alarm(alarm['id'], payload_json=json.dumps(payload, ensure_ascii=False))
        expected = goal_nudge_message(row)
        self.assertEqual(worker._build_alarm_message(alarm), expected)
        set_home_mode('default', 'away')
        self.assertTrue(all(entry['body'] == expected for entry in self.snapshot()))
        instant = datetime(2026, 10, 24, 7)
        with (patch.object(worker, 'now_local', return_value=instant),
              patch.object(worker, 'now_iso', return_value=instant.isoformat()),
              patch.object(goals, 'now_local', return_value=instant),
              patch.object(worker, '_send_alarm_push', return_value=True) as push):
            self.assertTrue(worker.deliver_goal_checkin(alarm))
        sent = json.loads(push.call_args.args[0]['payload_json'])
        self.assertEqual(sent['message'], expected)
        self.assertEqual(sent['recorded_on'], '2026-10-24')

    def test_daily_record_removes_todays_reservation_but_keeps_tomorrow(self):
        monday = datetime(2026, 10, 26, 6)
        with patch.object(goals, 'now_local', return_value=monday), patch.object(mobile_reminders_api, 'now_local', return_value=monday):
            row = self.create()
            set_home_mode('default', 'away')
            self.assertEqual(self.snapshot()[0]['recorded_on'], '2026-10-26')
            self.client.post('/api/goals/' + row['id'] + '/checkins', json={'event_type':'rest'})
            self.assertEqual(self.snapshot()[0]['recorded_on'], '2026-10-27')

    def test_scheduled_wake_and_stretch_can_speak_before_eight_without_gentle_voice_slot(self):
        wake = self.create()
        stretch = self.create(1)
        for identity, instant in ((wake['id'], datetime(2026,10,24,7)), (stretch['id'], datetime(2026,10,24,7,15))):
            alarm = next(row for row in list_alarms(alarm_type='goal_nudge') if identity in row['dedupe_key'])
            with patch.object(worker, 'now_local', return_value=instant), patch.object(worker, 'now_iso', return_value=instant.isoformat()), patch.object(goals, 'now_local', return_value=instant), patch.object(worker, '_deliver_alarm_audio', return_value=True) as audio, patch('aria_core.db.home_mode.claim_goal_voice') as slot:
                self.assertTrue(worker.deliver_goal_checkin(alarm))
                audio.assert_called_once(); slot.assert_not_called()

    def test_legacy_archived_description_and_status_survive_schema_upgrade(self):
        identity = goals.add_goal(title='8주 백엔드 집중', description='기존 세부 계획 보존')
        goals.update_goal(identity, status='archived')
        conn = get_conn()
        for column in ('starts_on', 'ends_on', 'reminder_kind'):
            conn.execute('ALTER TABLE tracked_goals DROP COLUMN ' + column)
        conn.commit(); conn.close()
        init_db(); init_db()
        row = goals.get_goal(identity)
        self.assertEqual((row['status'], row['description'], row['reminder_kind']), ('archived', '기존 세부 계획 보존', 'gentle'))

    def test_installer_is_retryable_and_preserves_mobile_edits_and_old_archive(self):
        old = goals.add_goal(title='8주 백엔드 집중', description='예전 계획')
        goals.update_goal(old, status='archived')
        with patch.object(install_lifestyle_reset, 'urlopen', side_effect=self.local_urlopen):
            self.assertEqual(len(install_lifestyle_reset.install('http://testserver', 'default', True)['created']), 17)
            item = next(row for row in goals.list_goals() if row['title'] == '공부')
            goals.update_goal(item['id'], description='폰에서 바꾼 내용')
            again = install_lifestyle_reset.install('http://testserver', 'default', True)
            self.assertEqual(again['created'], [])
            self.assertEqual(len(again['existing_preserved']), 17)
        self.assertEqual(goals.get_goal(item['id'])['description'], '폰에서 바꾼 내용')
        self.assertEqual(goals.get_goal(old)['status'], 'archived')

    def test_saturday_start_sunday_recovery_and_last_day_notifications(self):
        items = [self.create(index) for index in range(17)]
        set_home_mode('default', 'away')
        entries = self.snapshot()
        by_day = lambda day: {entry['goal_id'] for entry in entries if entry['recorded_on'] == day}
        ids = {row['source_ref'].removeprefix(PLAN_REF): row['id'] for row in items}
        self.assertTrue({ids['wake'], ids['study'], ids['exercise']}.issubset(by_day('2026-10-24')))
        self.assertNotIn(ids['shopping'], by_day('2026-10-24'))
        self.assertTrue({ids['shopping'], ids['review']}.issubset(by_day('2026-10-25')))
        self.assertTrue({ids['study'], ids['exercise']}.isdisjoint(by_day('2026-10-25')))
        last = datetime(2026, 11, 23, 6)
        with patch.object(goals, 'now_local', return_value=last), patch.object(mobile_reminders_api, 'now_local', return_value=last):
            self.assertEqual({entry['recorded_on'] for entry in self.snapshot()}, {'2026-11-23'})
        self.assertEqual((datetime(2026, 11, 23) - datetime(2026, 10, 24)).days + 1, 31)

    def test_period_revision_keeps_ids_checkins_mobile_edits_and_other_plans(self):
        items = [self.create(index, starts_on='2026-10-26', ends_on='2026-11-22') for index in range(17)]
        study = next(row for row in items if row['title'] == '공부')
        goals.update_goal(study['id'], description='폰에서 수정한 공부 내용', preferred_time='09:50', status='paused')
        shopping = next(row for row in items if row['title'] == '장보기·재료 준비')
        old_heading = '## 준비일\n10/25 · 11/1 · 11/8 · 11/15 일요일 14:00 장보기, 15:00 재료 손질.'
        goals.update_goal(shopping['id'], description='내가 추가한 메모\n' + old_heading, starts_on='2026-10-25', ends_on='2026-11-15')
        wake = next(row for row in items if row['title'] == '기상')
        with patch.object(goals, 'now_local', return_value=datetime(2026, 10, 26, 8)):
            response = self.client.post('/api/goals/' + wake['id'] + '/checkins', json={'event_type': 'practice', 'note': '기상 기록 유지'})
            self.assertEqual(response.status_code, 201)
        records = self.client.get('/api/goals/' + wake['id'] + '/checkins').json()
        old = goals.add_goal(title='예전 계획', source_ref='unrelated', description='보관 유지')
        goals.update_goal(old, status='archived')
        with patch.object(install_lifestyle_reset, 'urlopen', side_effect=self.local_urlopen):
            preview = install_lifestyle_reset.revise_period('http://testserver', 'default')
            self.assertEqual(len(preview['to_update']), 17)
            self.assertEqual(goals.get_goal(wake['id'])['starts_on'], '2026-10-26')
            self.assertEqual(len(install_lifestyle_reset.revise_period('http://testserver', 'default', True)['updated']), 17)
            self.assertEqual(install_lifestyle_reset.revise_period('http://testserver', 'default', True)['updated'], [])
            self.assertEqual(install_lifestyle_reset.install('http://testserver', 'default', True)['created'], [])
        changed = goals.get_goal(study['id'])
        self.assertEqual((changed['starts_on'], changed['ends_on']), ('2026-10-24', '2026-11-23'))
        self.assertEqual((changed['description'], changed['preferred_time'], changed['status']), ('폰에서 수정한 공부 내용', '09:50', 'paused'))
        self.assertIn('내가 추가한 메모', goals.get_goal(shopping['id'])['description'])
        self.assertIn('11/22 일요일', goals.get_goal(shopping['id'])['description'])
        self.assertEqual(self.client.get('/api/goals/' + wake['id'] + '/checkins').json(), records)
        self.assertEqual((goals.get_goal(old)['status'], goals.get_goal(old)['description']), ('archived', '보관 유지'))
        self.assertEqual({row['id'] for row in goals.list_goals(status=None, include_archived=True)}, {row['id'] for row in items} | {old})

    def test_period_revision_requires_complete_unambiguous_plan_before_writing(self):
        row = self.create(starts_on='2026-10-26')
        with patch.object(install_lifestyle_reset, 'urlopen', side_effect=self.local_urlopen), self.assertRaises(ValueError):
            install_lifestyle_reset.revise_period('http://testserver', 'default', True)
        self.assertEqual(goals.get_goal(row['id'])['starts_on'], '2026-10-26')


if __name__ == '__main__': unittest.main()
