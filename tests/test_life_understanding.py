"""Real service/DB checks for life reports, plans, context and exact evidence."""
from contextlib import ExitStack
from datetime import datetime, timedelta
import json
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from tests.test_support import temporary_sqlite_database
from apps.server import assistant_service as service, daily_plan_conversation, dialogue_state, life_conversation, local_conversation
from apps.server.main import app
from apps.server.life_understanding import interpret
from aria_core.db import calendar, daily_plan, goals, life_observations, sleep_log
from aria_core.db.connection import get_conn
from aria_core.goals import wake


class LifeUnderstandingTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack(); self.addCleanup(self.stack.close)
        self.stack.enter_context(temporary_sqlite_database())
        self.now = datetime(2026, 11, 6, 9, 27, 3)
        for module in (service, daily_plan_conversation, daily_plan, goals, wake, calendar, local_conversation):
            self.stack.enter_context(patch.object(module, 'now_local', side_effect=lambda: self.now))
        self.stack.enter_context(patch.dict('os.environ', {'LOCAL_LLM_CHAT_MODEL': '', 'LOCAL_LLM_CONVERSATION_MODEL': ''}))
        self.stack.enter_context(patch.object(service, 'ensure_proactive_alarms', return_value={}))
        self.stack.enter_context(patch.object(service, '_handle_general_chat', return_value=('말씀을 확인했어요.', False)))

    def ask(self, text, user='default', **kwargs):
        return service.respond_to_user_text(text, user_id=user, **kwargs)

    def rows(self, table, user='default'):
        conn = get_conn()
        try:
            conn.row_factory = __import__('sqlite3').Row
            return [dict(row) for row in conn.execute(f'SELECT * FROM {table} WHERE user_id = ?', (user,))]
        finally: conn.close()

    def business(self):
        return {table: self.rows(table) for table in ('sleep_logs', 'wake_logs', 'water_logs', 'exercise_logs', 'meal_logs',
                'journal_entries', 'events', 'tasks', 'alarms', 'goal_checkins', 'life_observations', 'life_expression_aliases')}

    def test_real_failed_phrase_records_stated_clock_and_submission_separately(self):
        for index, phrase in enumerate(('9시기상', '9시 기상', '오늘 9시 기상', '오늘 아홉 시 기상', '09:00 기상')):
            user = f'phrase-{index}'
            result = self.ask(phrase, user)
            self.assertTrue(result['mutated'], result)
            self.assertEqual(result['intent'], 'sleep_record')
            self.assertEqual(self.rows('wake_logs', user)[0]['wake_at'], '2026-11-06T09:00:00')
            receipt = life_observations.list_day(user, '2026-11-06')[0]
            self.assertEqual(receipt['source_text'], phrase)
            self.assertEqual(receipt['reported_at'], '2026-11-06T09:27:03')
            self.assertEqual(receipt['status'], 'actual')
            self.assertEqual(calendar.list_alarms(user_id=user), [])

    def test_report_closes_sleep_syncs_check_and_stops_repeat_without_inventing_sleep(self):
        identity = goals.add_goal(title='기상', user_id='default', source_ref='daily-check:wake')
        sleep_log.start_sleep('default', '2026-11-05T23:00:00')
        calendar.add_alarm('default', '기상 확인', '2026-11-06T09:30:00', dedupe_key='wake-check:2026-11-06')
        result = self.ask('9시기상')
        self.assertTrue(result['mutated'], result)
        sleep = self.rows('sleep_logs')[0]
        self.assertEqual(sleep['duration_minutes'], 600)
        summary = goals.get_goal(identity)['practice_summary']
        self.assertEqual(summary['today_performed_at'], '2026-11-06T09:00:00')
        self.assertEqual(summary['today_checked_at'], '2026-11-06T09:27:03')
        self.assertFalse(calendar.list_alarms())
        self.assertIsNone(sleep_log.get_open_session())

    def test_duplicate_report_and_request_retry_do_not_create_more_records(self):
        self.ask('9시기상', request_id='wake-request')
        self.assertTrue(self.ask('9시기상', request_id='wake-request')['replayed'])
        self.assertFalse(self.ask('9시기상')['mutated'])
        self.assertEqual(len(self.rows('wake_logs')), 1)
        self.assertEqual(len(self.rows('life_observations')), 1)

    def test_clock_correction_survives_restart_and_preserves_id_and_submission(self):
        self.ask('9시 기상')
        original = self.rows('wake_logs')[0]
        dialogue_state.clear_memory()
        result = self.ask('아니야, 8시 반이야')
        self.assertTrue(result['mutated'], result)
        updated = self.rows('wake_logs')[0]
        self.assertEqual(updated['id'], original['id'])
        self.assertEqual(updated['wake_at'], '2026-11-06T08:30:00')
        receipt = life_observations.list_day('default', '2026-11-06')[0]
        self.assertEqual(receipt['revision'], 2)
        self.assertEqual(receipt['reported_at'], '2026-11-06T09:27:03')
        self.assertEqual(receipt['details']['previous'][0]['source'], '9시 기상')

    def test_clock_correction_updates_sleep_duration_and_performed_time(self):
        identity = goals.add_goal(title='기상', user_id='default', source_ref='daily-check:wake')
        sleep_log.start_sleep('default', '2026-11-05T23:00:00')
        self.ask('9시기상')
        self.assertTrue(self.ask('아니 8시 반')['mutated'])
        self.assertEqual(self.rows('sleep_logs')[0]['duration_minutes'], 570)
        self.assertEqual(goals.get_goal(identity)['practice_summary']['today_performed_at'], '2026-11-06T08:30:00')
        self.assertEqual(goals.get_goal(identity)['practice_summary']['today_checked_at'], '2026-11-06T09:27:03')

    def test_correction_rejects_external_changes_and_cross_user_focus(self):
        self.ask('9시기상')
        self.assertFalse(self.ask('아니 8시 반', 'other')['mutated'])
        conn = get_conn(); conn.execute("UPDATE wake_logs SET note = 'edited elsewhere'"); conn.commit(); conn.close()
        before = self.business()
        result = self.ask('아니 8시 반')
        self.assertFalse(result['mutated']); self.assertIn('바뀌', result['answer'])
        self.assertEqual(self.business(), before)

    def test_followup_never_silently_ignores_a_different_stated_date(self):
        self.ask('9시기상')
        before = self.business()
        result = self.ask('아니 어제 8시')
        self.assertFalse(result['mutated'])
        self.assertIn('날짜', result['answer'])
        self.assertEqual(self.business(), before)

    def test_teaching_cannot_relabel_an_existing_life_domain(self):
        result = self.ask('"운동"은 기상이라는 뜻으로 기억해')
        self.assertFalse(result['mutated'])
        self.assertFalse(self.rows('life_expression_aliases'))

    def test_topic_change_and_cancel_discard_correction_focus(self):
        for user in ('topic', 'cancel'):
            self.ask('9시기상', user)
            self.ask('안녕' if user == 'topic' else '취소', user)
            self.ask('아니 8시 반', user)
            self.assertEqual(self.rows('wake_logs', user)[0]['wake_at'], '2026-11-06T09:00:00')

    def test_water_cups_and_ml_are_separate_and_no_cup_size_is_invented(self):
        self.assertTrue(self.ask('물 두 잔 마셨어')['mutated'])
        self.assertTrue(self.ask('물 0.5리터 마셨어')['mutated'])
        self.assertEqual([row['amount_ml'] for row in self.rows('water_logs')], [None, None, 500])
        result = self.ask('물 마셨어?')
        self.assertIn('2잔', result['answer']); self.assertIn('500mL', result['answer'])
        before = self.business()
        self.assertFalse(self.ask('물 99999mL 마셨어')['mutated'])
        self.assertEqual(self.business(), before)

    def test_partial_negative_does_not_block_an_independent_positive_report(self):
        result = self.ask('운동은 안 했고 물 두 잔 마셨어')
        self.assertTrue(result['mutated'], result)
        self.assertEqual(len(self.rows('water_logs')), 2)
        self.assertFalse(self.rows('exercise_logs'))
        self.assertEqual(len(self.rows('life_observations')), 1)

    def test_quantity_correction_changes_only_the_exact_previous_drink(self):
        self.ask('물 500ml 마셨어')
        self.ask('물 두 잔 마셨어')
        dialogue_state.clear_memory()
        self.assertTrue(self.ask('아니 세 잔')['mutated'])
        amounts = [row['amount_ml'] for row in self.rows('water_logs')]
        self.assertEqual(amounts.count(500), 1)
        self.assertEqual(amounts.count(None), 3)
        self.assertEqual(len(self.rows('life_observations')), 2)
        self.assertEqual(self.rows('life_observations')[-1]['revision'], 2)

    def test_duration_correction_preserves_original_record_and_checks_units(self):
        self.ask('운동 30분 했어')
        identity = self.rows('exercise_logs')[0]['id']
        self.assertTrue(self.ask('아니 20분')['mutated'])
        self.assertEqual(self.rows('exercise_logs')[0]['id'], identity)
        self.assertEqual(self.rows('exercise_logs')[0]['duration_minutes'], 20)
        self.assertFalse(self.ask('아니 세 잔')['mutated'])
        self.assertEqual(self.rows('exercise_logs')[0]['duration_minutes'], 20)

    def test_compound_validation_and_storage_failure_roll_back_all_parts(self):
        before = self.business()
        self.assertFalse(self.ask('물 한 잔 마셨어, 오늘 25시 기상')['mutated'])
        self.assertEqual(self.business(), before)
        with patch.object(life_observations, 'save', side_effect=RuntimeError('injected failure')):
            self.assertFalse(self.ask('물 두 잔 마셨어')['mutated'])
        self.assertEqual(self.business(), before)

    def test_supported_life_domains_record_without_made_up_duration(self):
        for text in ('운동 했어', '점심 먹었어', '영양제 먹었어', '청소 했어', '독서 20분 했어', '집에 왔어', '외출 했어'):
            self.assertTrue(self.ask(text)['mutated'], text)
        self.assertIsNone(self.rows('exercise_logs')[0]['duration_minutes'])
        self.assertEqual(len(self.rows('meal_logs')), 1)
        kinds = {row['kind'] for row in life_observations.list_day('default', '2026-11-06')}
        self.assertEqual(kinds, {'exercise', 'meal', 'supplements', 'chore', 'study', 'return_home', 'outing'})
        self.assertFalse(self.rows('alarms'))

    def test_food_list_keeps_quantities_and_belongs_to_one_meal(self):
        source = '계란 3개 , 함박스테이크 하나 아침으로먹음'
        result = self.ask(source, request_id='breakfast-report')
        self.assertTrue(result['mutated'], result)
        self.assertTrue(self.ask(source, request_id='breakfast-report')['replayed'])
        self.assertEqual(len(self.rows('meal_logs')), 1)
        meal = self.rows('meal_logs')[0]
        self.assertEqual(meal['meal_type'], 'breakfast')
        self.assertEqual(meal['description'], '계란 3개 · 함박스테이크 1개')
        observation = life_observations.list_day('default', '2026-11-06')[0]
        self.assertEqual(observation['source_text'], source)
        self.assertEqual(observation['details']['foods'], [
            {'name': '계란', 'quantity': 3, 'unit': '개'},
            {'name': '함박스테이크', 'quantity': 1, 'unit': '개'},
        ])
        self.assertFalse(observation['details']['clock'])

    def test_sleep_clock_order_and_approximation_survive_storage(self):
        self.now = datetime(2026, 11, 6, 14, 2, 14)
        result = self.ask('13시 30분에 일어났고 1030분쯤 잠들었어')
        self.assertTrue(result['mutated'], result)
        self.assertIn('수면 약 3시간', result['answer'])
        sleep = self.rows('sleep_logs')[0]
        self.assertEqual(sleep['sleep_at'], '2026-11-06T10:30:00')
        self.assertEqual(sleep['wake_at'], '2026-11-06T13:30:00')
        self.assertEqual(life_observations.list_day('default', '2026-11-06')[0]['details']['approximate'],
                         {'sleep_at': True, 'wake_at': False})
        self.assertFalse(self.rows('alarms'))

    def test_legacy_life_recovery_is_scoped_to_the_original_chat_and_deduplicates(self):
        from aria_core.db import chat_history

        source = '계란 3개 , 함박스테이크 하나 아침으로먹음'
        with patch.object(chat_history, '_now_iso', return_value='2026-10-27T07:10:06'):
            chat_history.save_message('user', source, session_date='2026-10-27')
        client = TestClient(app)
        body = {'user_id': 'default', 'recorded_on': '2026-10-27',
                'text': '계란 3개, 함박스테이크 하나 아침으로 먹음'}
        path = '/server/capture/recover-life'
        self.assertFalse(client.post(path, json=body | {'user_id': 'other'}).json()['saved'])
        self.assertEqual(client.post(path, json=body).json()['status'], 'saved')
        self.assertEqual(client.post(path, json=body).json()['status'], 'duplicate')
        self.assertEqual([row['recorded_at'] for row in self.rows('meal_logs')], ['2026-10-27T07:10:06'])

    def test_activity_links_registered_practice_and_exact_daily_item(self):
        identity = goals.add_goal(title='운동', user_id='default')
        item = daily_plan.add_item('default', '2026-11-06', '운동하기')
        result = self.ask('운동 30분 했어')
        self.assertTrue(result['mutated'], result)
        self.assertEqual(goals.get_goal(identity)['practice_summary']['today_status'], 'practice')
        self.assertIsNotNone(daily_plan.list_items('default', '2026-11-06')[0]['completed_at'])
        self.assertEqual(self.rows('exercise_logs')[0]['duration_minutes'], 30)

    def test_named_supplement_does_not_check_whole_bundle(self):
        identity = goals.add_goal(title='영양제 챙기기', user_id='default', source_ref='daily-check:supplements', supplement_names=['오메가3', '유산균'])
        self.ask('오메가3 먹었어')
        self.assertIsNone(goals.get_goal(identity)['practice_summary']['today_status'])
        self.ask('영양제 중 오메가3 먹었어')
        self.assertIsNone(goals.get_goal(identity)['practice_summary']['today_status'])
        self.ask('영양제 먹었어')
        self.assertEqual(goals.get_goal(identity)['practice_summary']['today_status'], 'practice')

    def test_tomorrow_wake_plan_does_not_claim_actual_wake(self):
        result = self.ask('내일 9시 기상')
        self.assertTrue(result['mutated'], result)
        self.assertFalse(self.rows('wake_logs'))
        self.assertEqual(self.rows('alarms')[0]['dedupe_key'], 'day-plan:wake:2026-11-07')
        self.assertEqual(self.rows('alarms')[0]['trigger_at'], '2026-11-07T09:00:00')
        self.assertEqual(self.rows('life_observations')[0]['status'], 'planned')
        self.assertIn('09:00', self.ask('내일 기상 몇 시야?')['answer'])

    def test_non_wake_plan_keeps_duration_and_never_records_done(self):
        result = self.ask('내일 운동 30분')
        self.assertTrue(result['mutated'], result)
        self.assertFalse(self.rows('exercise_logs'))
        self.assertEqual(daily_plan.list_items('default', '2026-11-07')[0]['title'], '운동 30분')
        self.assertNotIn('00:00', result['answer'])
        self.assertFalse(self.rows('alarms'))

    def test_future_clock_can_be_confirmed_as_todays_plan(self):
        self.assertFalse(self.ask('오늘 23시 취침')['mutated'])
        self.assertTrue(self.ask('계획')['mutated'])
        self.assertFalse(self.rows('sleep_logs'))
        self.assertEqual(daily_plan.list_items('default', '2026-11-06')[0]['title'], '23:00 취침')

    def test_confirmed_alias_can_keep_a_stated_clock(self):
        self.ask('"눈뜸"은 기상이라는 뜻으로 기억해')
        self.assertTrue(self.ask('오늘 9시 눈뜸')['mutated'])
        self.assertEqual(self.rows('wake_logs')[0]['wake_at'], '2026-11-06T09:00:00')

    def test_recurring_wake_and_tomorrow_only_override_keep_existing_records(self):
        identity = goals.add_goal(title='기상', user_id='default', source_ref='daily-check:wake', preferred_time='07:00')
        result = self.ask('앞으로 매일 9시 기상')
        self.assertTrue(result['mutated'], result)
        self.assertEqual(goals.get_goal(identity)['preferred_time'], '09:00')
        self.assertTrue(self.ask('내일만 10시')['mutated'])
        self.assertEqual(goals.get_goal(identity)['preferred_time'], '09:00')
        self.assertEqual(calendar.get_alarm_by_dedupe_key('default', 'day-plan:wake:2026-11-07')['trigger_at'], '2026-11-07T10:00:00')

    def test_dated_checklist_wake_uses_same_setting_and_keeps_other_titles(self):
        self.assertTrue(self.ask('내일 할 일: 9시 기상, 책 반납')['mutated'])
        self.assertEqual([row['title'] for row in daily_plan.list_items('default', '2026-11-07')], ['9시 기상', '책 반납'])
        self.assertEqual(calendar.get_alarm_by_dedupe_key('default', 'day-plan:wake:2026-11-07')['trigger_at'], '2026-11-07T09:00:00')
        before = self.business()
        self.assertFalse(self.ask('내일 할 일: 8시 기상, 9시 기상, 공부')['mutated'])
        self.assertEqual(self.business(), before)

    def test_uncertain_clock_waits_for_am_pm_and_survives_restart(self):
        self.now = self.now.replace(hour=22)
        first = self.ask('9시 운동했어')
        self.assertFalse(first['mutated']); self.assertIn('오전', first['answer'])
        self.assertFalse(self.rows('exercise_logs')); self.assertFalse(self.rows('alarms'))
        dialogue_state.clear_memory()
        result = self.ask('오전')
        self.assertTrue(result['mutated'], result)
        self.assertEqual(self.rows('exercise_logs')[0]['recorded_at'], '2026-11-06T09:00:00')

    def test_confirmed_alias_is_user_scoped_durable_and_keeps_source(self):
        result = self.ask('앞으로 "눈뜸"은 기상이라는 뜻으로 기억해')
        self.assertTrue(result['mutated'], result)
        dialogue_state.clear_memory()
        self.assertTrue(self.ask('눈뜸')['mutated'])
        self.assertFalse(self.ask('눈뜸', 'other')['mutated'])
        self.assertEqual(self.rows('wake_logs')[0]['note'], '눈뜸')

    def test_unfamiliar_model_suggestion_waits_for_explicit_confirmation(self):
        with patch('apps.server.local_life_language.suggest', return_value={'kind': 'water', 'act': 'report', 'evidence': '들이켰다'}):
            first = self.ask('물 두 잔 들이켰다')
        self.assertFalse(first['mutated']); self.assertIn('실제로', first['answer'])
        self.assertFalse(self.rows('water_logs'))
        dialogue_state.clear_memory()
        result = self.ask('네')
        self.assertTrue(result['mutated'], result)
        self.assertEqual(len(self.rows('water_logs')), 2)
        receipt = life_observations.list_day('default', '2026-11-06')[0]
        self.assertEqual(receipt['source_text'], '물 두 잔 들이켰다')
        self.assertEqual(receipt['details']['confirmed_by'], '네')
        self.assertFalse(self.rows('life_expression_aliases'))

    def test_timeline_and_conversation_context_include_only_actual_records(self):
        self.ask('물 두 잔 마셨어'); self.ask('운동 30분 했어'); self.ask('내일 9시 기상')
        entries = TestClient(app).get('/api/lifelog/timeline?date=2026-11-06').json()['entries']
        self.assertEqual({row['title'] for row in entries}, {'물 2잔', '운동 30분'})
        self.assertTrue(all(row['duration_minutes'] is None for row in entries))
        context = local_conversation._context('오늘 뭐 했지', 'default')
        self.assertEqual({row['kind'] for row in context['today_life_actual']}, {'water', 'exercise'})
        self.assertFalse(TestClient(app).get('/api/lifelog/timeline?date=2026-11-06&user_id=other').json()['entries'])

    def test_questions_other_people_quotes_negatives_and_plans_never_record(self):
        phrases = ['9시 기상?', '동생이 9시 기상', '오늘 9시 기상 예정', '9시기상이라고 하면 무슨 뜻이야?',
                   '"9시기상"', '운동 안 했어', '영양제 안 먹었어', '물 두 잔 마셨어?',
                   '친구가 물 두 잔 마셨어', '내일 운동하려고 해', '9시 기상하면 좋을까?', '운동 했다고 말했어',
                   '동생이 물 마셨어 기록해줘', '친구가 9시 기상 기록해줘', '물 마셨다고 말했어']
        for text in phrases:
            with self.subTest(text=text):
                before = self.business()
                self.assertFalse(self.ask(text)['mutated'], text)
                self.assertEqual(self.business(), before)


if __name__ == '__main__':
    unittest.main()
