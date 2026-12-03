"""Sentences the owner actually said that the assistant mishandled, and their neighbours.

Each case names what must be stored and, as importantly, what must not be.
"""
from contextlib import ExitStack
from datetime import datetime
import unittest
from unittest.mock import patch

from tests.test_support import temporary_sqlite_database
from apps.server import (assistant_service as service, daily_plan_conversation, dialogue_state,
                         local_conversation, wake_conversation)
from aria_core.db import calendar, daily_plan, goals
from aria_core.db.connection import get_conn
from aria_core.goals import wake


class RealUtteranceTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack(); self.addCleanup(self.stack.close)
        self.stack.enter_context(temporary_sqlite_database())
        self.now = datetime(2026, 11, 19, 20, 15, 0)
        for module in (service, daily_plan_conversation, daily_plan, goals, wake, calendar,
                       local_conversation, wake_conversation):
            self.stack.enter_context(patch.object(module, 'now_local', side_effect=lambda: self.now))
        self.stack.enter_context(patch.dict('os.environ', {'LOCAL_LLM_CHAT_MODEL': '', 'LOCAL_LLM_CONVERSATION_MODEL': ''}))
        self.stack.enter_context(patch.object(service, 'ensure_proactive_alarms', return_value={}))
        self.chat = self.stack.enter_context(patch.object(service, '_handle_general_chat', return_value=('말씀을 확인했어요.', False)))
        dialogue_state.clear_memory(); self.addCleanup(dialogue_state.clear_memory)

    def ask(self, text, user='default'):
        return service.respond_to_user_text(text, user_id=user)

    def rows(self, table, user='default'):
        conn = get_conn()
        try:
            conn.row_factory = __import__('sqlite3').Row
            return [dict(row) for row in conn.execute(f'SELECT * FROM {table} WHERE user_id = ?', (user,))]
        finally:
            conn.close()

    def stored(self, user='default'):
        return {table: len(self.rows(table, user)) for table in (
            'meal_logs', 'journal_entries', 'events', 'tasks', 'alarms', 'tracked_goals', 'goal_checkins', 'wake_logs', 'sleep_logs')}

    # ── 시각이 붙은 식사 나열 ───────────────────────────────────────────────
    def test_timed_food_list_becomes_meal_records_not_a_calendar_event(self):
        answer = self.ask('17시20분 온센텐동 18시 호떡1개 18시30분 닭강정 5천원어치')
        meals = sorted(self.rows('meal_logs'), key=lambda row: row['recorded_at'])
        self.assertEqual([row['recorded_at'][11:16] for row in meals], ['17:20', '18:00', '18:30'], answer)
        self.assertIn('온센텐동', meals[0]['description'])
        self.assertIn('호떡', meals[1]['description'])
        self.assertIn('닭강정', meals[2]['description'])
        self.assertTrue(answer['mutated'])
        for clock in ('17:20', '18:00', '18:30'):
            self.assertIn(clock, answer['answer'])
        self.assertEqual((self.stored()['events'], self.stored()['tasks'], self.stored()['alarms']), (0, 0, 0))
        self.chat.assert_not_called()

    def test_timed_list_without_portion_evidence_is_confirmed_before_saving(self):
        asked = self.ask('13시 김밥 18시 라면')
        self.assertFalse(asked['mutated'], asked)
        self.assertEqual(self.stored()['meal_logs'], 0)
        self.assertIn('김밥', asked['answer']); self.assertIn('라면', asked['answer'])
        saved = self.ask('네')
        self.assertTrue(saved['mutated'], saved)
        self.assertEqual(sorted(row['recorded_at'][11:16] for row in self.rows('meal_logs')), ['13:00', '18:00'])

    def test_timed_list_can_be_declined(self):
        self.ask('13시 김밥 18시 라면')
        self.assertFalse(self.ask('아니')['mutated'])
        self.assertEqual(self.stored()['meal_logs'], 0)

    def test_future_or_non_food_timed_lists_are_not_recorded_as_meals(self):
        for user, phrase in (('future', '21시 치킨 1마리 22시 맥주 2잔'),        # still ahead today
                             ('sleep', '23시 취침 7시 기상'),
                             ('workout', '17시 헬스 18시 공부')):
            with self.subTest(phrase=phrase):
                self.ask(phrase, user)
                self.assertEqual(self.stored(user)['meal_logs'], 0)

    # ── 한 문장에 담긴 여러 생활 보고 ─────────────────────────────────────────
    def test_chained_report_with_typo_and_trailing_intention(self):
        self.now = datetime(2026, 11, 19, 11, 36, 0)
        goals.add_goal(user_id='default', title='영양제 챙기기', source_ref='daily-check:supplements')
        answer = self.ask('계란3개 아침으로 먹고 영양제도 다 챙겨먹엇고 지금 학교가서 잠깐 공부하고 오려고')
        meals = self.rows('meal_logs')
        self.assertEqual(len(meals), 1, answer)
        self.assertEqual(meals[0]['meal_type'], 'breakfast')
        self.assertIn('계란', meals[0]['description']); self.assertIn('3', meals[0]['description'])
        tags = [row['tags'] for row in self.rows('journal_entries')]
        self.assertEqual(tags, ['life:supplements'], answer)       # the study plan is not a record
        self.assertEqual(self.stored()['goal_checkins'], 1)
        self.assertEqual((self.stored()['events'], self.stored()['tasks']), (0, 0))
        self.assertTrue(answer['mutated'])
        self.assertIn('기록하지 않았어요', answer['answer'])
        self.chat.assert_not_called()

    def test_tenseless_clause_takes_its_tense_only_from_a_following_report(self):
        self.ask('밥 먹고 물 한 잔 마셨어', 'done')
        self.assertEqual(self.stored('done')['meal_logs'], 1)
        self.assertEqual(len(self.rows('water_logs', 'done')), 1)
        self.ask('밥 먹고 운동할게', 'plan')
        self.assertEqual(self.stored('plan')['meal_logs'], 0)
        self.assertEqual(len(self.rows('exercise_logs', 'plan')), 0)

    def test_an_intention_alone_is_never_recorded(self):
        for user, phrase in (('a', '학교가서 공부하고 오려고'), ('b', '이따 운동하려고'), ('c', '저녁 먹으려고')):
            with self.subTest(phrase=phrase):
                self.assertFalse(self.ask(phrase, user).get('mutated'))
                self.assertEqual(sum(self.stored(user).values()), 0)

    # ── 귀가 ────────────────────────────────────────────────────────────────
    def test_coming_home_is_recorded_without_inventing_a_place(self):
        for user, phrase in (('a', '나 이제 들어왔어'), ('b', '방금 집에 들어왔어'), ('c', '다녀왔습니다'), ('d', '집 왔어')):
            with self.subTest(phrase=phrase):
                answer = self.ask(phrase, user)
                self.assertEqual([row['tags'] for row in self.rows('journal_entries', user)], ['life:return_home'], answer)
                self.assertIn('귀가', answer['answer'])
                self.assertNotIn('학교', answer['answer'])
        self.chat.assert_not_called()

    def test_other_things_that_came_in_are_not_a_homecoming(self):
        for user, phrase in (('a', '월급 들어왔어'), ('b', '택배 들어왔어'), ('c', '주문 들어왔어'), ('d', '헬스 다녀왔어')):
            with self.subTest(phrase=phrase):
                self.ask(phrase, user)
                self.assertNotIn('life:return_home', [row['tags'] for row in self.rows('journal_entries', user)])

    # ── 꾸준히 등록 ─────────────────────────────────────────────────────────
    def test_adding_to_practices_creates_a_practice_not_a_task(self):
        answer = self.ask('인프런 개발자 필수개념 3개듣기 꾸준히로 설정해줘')
        self.assertEqual([row['title'] for row in self.rows('tracked_goals')], ['인프런 개발자 필수개념 3개듣기'], answer)
        self.assertEqual((self.stored()['tasks'], self.stored()['events']), (0, 0))
        self.assertTrue(answer['mutated'])
        self.assertIn('꾸준히', answer['answer'])
        again = self.ask('인프런 개발자 필수개념 3개듣기 꾸준히에 추가해줘')
        self.assertFalse(again['mutated'], again)
        self.assertEqual(self.stored()['tracked_goals'], 1)

    def test_practice_wording_variants_and_plain_adverb(self):
        self.ask('아침 스트레칭을 꾸준히에 넣어줘', 'a')
        self.assertEqual([row['title'] for row in self.rows('tracked_goals', 'a')], ['아침 스트레칭'])
        for user, phrase in (('b', '운동은 꾸준히 해야 하는데'), ('c', '꾸준히 하는 게 제일 어렵다')):
            with self.subTest(phrase=phrase):
                self.ask(phrase, user)
                self.assertEqual(self.stored(user)['tracked_goals'], 0)

    # ── 내일 알림 시각 변경 ──────────────────────────────────────────────────
    def wake_practice(self, user='default'):
        return goals.add_goal(user_id=user, title='기상', source_ref='daily-check:wake', preferred_time='07:00',
                              reminder_enabled=True, reminder_kind='scheduled', reminder_interval_days=1,
                              reminder_weekdays=list(range(7)), reminder_delivery_mode='auto')

    def day_wake(self, day, user='default'):
        return calendar.get_alarm_by_dedupe_key(user, 'day-plan:wake:' + day)

    def test_tomorrows_alarm_means_the_wake_briefing_when_it_is_the_only_one(self):
        self.now = datetime(2026, 11, 29, 22, 0, 0)
        identity = self.wake_practice()
        answer = self.ask('내일 알림 8시30분으로 바꿔줘')
        alarm = self.day_wake('2026-11-30')
        self.assertIsNotNone(alarm, answer)
        self.assertEqual(alarm['trigger_at'][:16], '2026-11-30T08:30')
        self.assertTrue(answer['mutated'])
        self.assertIn('08:30', answer['answer'])
        self.assertEqual(goals.get_goal(identity, user_id='default')['preferred_time'], '07:00')
        self.assertEqual((self.stored()['tasks'], self.stored()['events']), (0, 0))

    def test_after_midnight_tomorrow_is_confirmed_before_setting_a_wake_time(self):
        self.now = datetime(2026, 11, 30, 2, 12, 0)
        self.wake_practice()
        asked = self.ask('내일 알림 8시30분으로 바꿔줘')
        self.assertFalse(asked['mutated'], asked)
        self.assertEqual((self.day_wake('2026-11-30'), self.day_wake('2026-12-01')), (None, None))
        self.assertIn('오늘', asked['answer']); self.assertIn('내일', asked['answer'])
        answer = self.ask('오늘')
        self.assertTrue(answer['mutated'], answer)
        self.assertEqual(self.day_wake('2026-11-30')['trigger_at'][:16], '2026-11-30T08:30')
        self.assertIsNone(self.day_wake('2026-12-01'))

    def test_wake_time_is_not_assumed_when_it_could_be_another_alarm_or_nothing(self):
        self.now = datetime(2026, 11, 29, 22, 0, 0)
        self.ask('내일 알림 8시30분으로 바꿔줘', 'none')              # no wake practice at all
        self.assertIsNone(self.day_wake('2026-11-30', 'none'))
        self.wake_practice('other')
        calendar.add_alarm(user_id='other', trigger_at='2026-11-30T14:00:00', title='약 먹기')
        self.ask('내일 알림 8시30분으로 바꿔줘', 'other')
        self.assertIsNone(self.day_wake('2026-11-30', 'other'))
        self.assertEqual([row['trigger_at'][:16] for row in self.rows('alarms', 'other') if row['title'] == '약 먹기'],
                         ['2026-11-30T14:00'])

    def test_wake_change_right_after_a_life_record_is_not_taken_as_fixing_that_record(self):
        self.now = datetime(2026, 11, 29, 22, 0, 0)
        self.wake_practice()
        self.ask('17시20분 온센텐동 18시 호떡1개 18시30분 닭강정 5천원어치')
        answer = self.ask('내일 알림 8시30분으로 바꿔줘')
        self.assertEqual(self.day_wake('2026-11-30')['trigger_at'][:16], '2026-11-30T08:30', answer)
        self.assertEqual(sorted(row['recorded_at'][11:16] for row in self.rows('meal_logs')), ['17:20', '18:00', '18:30'])

    def test_chat_reply_cannot_claim_a_record_it_did_not_make(self):
        self.assertIsNone(local_conversation._reply('12월 03일 22:36 귀가 기록을 남겼습니다.'))
        self.assertIsNone(local_conversation._reply('네, 식사 기록해 뒀어요.'))
        self.assertEqual(local_conversation._reply('밖에서 놀다 오셨군요. 재미있었어요?'), '밖에서 놀다 오셨군요. 재미있었어요?')
        self.assertEqual(local_conversation._reply('오늘은 물 2잔을 기록하셨네요.'), '오늘은 물 2잔을 기록하셨네요.')

    # ── 휴대폰 캡처 경로 ─────────────────────────────────────────────────────
    def capture(self, text, user='default'):
        from apps.server.main import _capture_once
        return _capture_once(text, user, 'ios')

    def test_phone_capture_does_not_file_questions_and_duplicates_as_memo_tasks(self):
        self.now = datetime(2026, 11, 30, 2, 12, 0)
        self.wake_practice()
        asked = self.capture('내일 알림 8시30분으로 바꿔줘')
        self.assertEqual((asked['saved'], asked['intent']), (False, 'wake_day_clarify'))
        chosen = self.capture('오늘')
        self.assertTrue(chosen['saved'], chosen)
        self.assertEqual(self.day_wake('2026-11-30')['trigger_at'][:16], '2026-11-30T08:30')
        self.assertTrue(self.capture('아침 스트레칭 꾸준히에 추가해줘')['saved'])
        again = self.capture('아침 스트레칭 꾸준히에 추가해줘')
        self.assertFalse(again['saved'], again)
        self.assertIn('이미', again['answer'])
        self.assertEqual(self.stored()['tasks'], 0)

    def test_phone_capture_confirms_a_bare_timed_food_list_then_saves_it(self):
        asked = self.capture('13시 김밥 18시 라면')
        self.assertFalse(asked['saved'], asked)
        self.assertTrue(self.capture('네')['saved'])
        self.assertEqual(sorted(row['recorded_at'][11:16] for row in self.rows('meal_logs')), ['13:00', '18:00'])
        self.assertEqual(self.stored()['tasks'], 0)

    def test_phone_reminder_feed_follows_a_spoken_wake_change(self):
        from apps.server.mobile_reminders_api import mobile_reminders
        from aria_core.db.home_mode import set_home_mode
        self.now = datetime(2026, 11, 29, 22, 0, 0)
        self.wake_practice()
        set_home_mode('default', 'away')
        self.ask('내일 알림 8시30분으로 바꿔줘')
        with patch('apps.server.mobile_reminders_api.now_local', side_effect=lambda: self.now):
            tomorrow = [(row['trigger_at'][11:16], row['alarm_type']) for row in mobile_reminders('default', 7)['reminders']
                        if row['trigger_at'].startswith('2026-11-30')]
        self.assertEqual(tomorrow, [('08:30', 'wake_up')])

    # ── 기상 시각으로 시작하는 이야기 ──────────────────────────────────────────
    def test_story_that_opens_with_a_wake_time_records_that_wake(self):
        self.now = datetime(2026, 11, 9, 11, 39, 0)
        answer = self.ask('9시30분 기상 롤드컵보고 뒹굴뒹굴 씻고나오니 11시40분')
        timeline = [row for row in __import__('aria_core.db.sleep_log', fromlist=['x']).list_sleep_timeline('default', self.now.date())
                    if row['kind'] == 'wake']
        self.assertEqual([row['recorded_at'][11:16] for row in timeline], ['09:30'], answer)
        self.assertTrue(answer['mutated'])

    def test_wake_time_followed_by_a_wish_or_question_is_not_a_report(self):
        self.now = datetime(2026, 11, 9, 11, 39, 0)
        for user, phrase in (('a', '7시 기상 하고 싶다'), ('b', '7시 기상 가능할까'), ('c', '7시 기상 목표로 해볼까')):
            with self.subTest(phrase=phrase):
                self.ask(phrase, user)
                self.assertEqual(self.stored(user)['wake_logs'] + self.stored(user)['sleep_logs'], 0)


if __name__ == '__main__':
    unittest.main()
