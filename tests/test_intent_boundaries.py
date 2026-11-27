"""User-language regressions: assert stored state, not just a plausible reply."""
from datetime import datetime
import os
import unittest
from unittest.mock import patch

from tests.test_support import temporary_sqlite_database
from apps.server import assistant_service as service, dialogue_state, local_actions, local_language, schedule_commands, command_plan
from apps.server.nlp import date_parser
from aria_core.db import calendar, goals, chat_history
from aria_core.db.connection import get_conn
from aria_core.db.sleep_log import list_sleep_timeline, start_sleep, end_sleep

NOW = datetime(2026, 10, 23, 14)
NO_WRITES = [
    "내일 오전 7시 알람 맞추면 몇 시간 잘 수 있어?",
    "내일 오전 7시에 깨워주면 좋을까?",
    "내일 오전 7시에 일어나면 좋겠다",
    "오늘 오전 7시에 일어난 건 아니야",
    "아직 안 일어났어",
    "물 안 마셨어", "아직 물 못 마셨어", "물 마셨어?", "내가 물 마셨냐고?",
    "오늘 운동 안 했어", "오늘 영어 공부 안 했어", "오늘 운동했냐고 물어본 거야",
    "내일 오후 3시에 병원 일정 추가하면 어때?",
    "도서관 일정 삭제했어?", "세탁 할일 완료했어?",
    "도서관 일정 삭제해도 될까?", "할일 다 끝내면 게임해도 돼?",
    "내일 오전 7시 알람 맞추지 마", "오전 7시에 깨우지 마",
    "도서관 일정은 취소 안 해도 돼",
    "'내일 오전 7시에 깨워줘'라는 문장을 번역해줘",
    "내가 내일 7시 깨워줘라고 하면 알람이 잡혀?",
    "어제 11시에 자고 오늘 7시에 일어났다면 몇 시간 잔 거야?",
    "오늘 밤 11시에 자서 내일 7시에 일어나려고 해",
    "친구가 오늘 7시에 일어났대", "엄마가 물 마셨어", "동생이 오늘 운동했대",
    "오늘 취침 기록을 바꾸면 컨디션 점수도 바뀌어?",
    "물 마셨는지 확인해줘", "오늘 운동했는지 기억나?",
    "세탁 할일 완료됐나", "도서관 일정이 추가되어 있어?",
    "오늘 오전 7시에 뭐 했는지 알려줘", "내일 오전 7시 알람 있어?",
    "오늘 수면 기록은 왜 없어?", "기상 알람을 언제 등록했어?",
]
SLEEP_PAIRS = [
    ("오늘 오전 4시에 잠들어서 9시10분에일어낫어 오늘 취침기상시간 바꿔줘", "2026-10-23T04:00:00", "2026-10-23T09:10:00"),
    ("1030분정도에잠들어서 13시30분에일어남", "2026-10-23T10:30:00", "2026-10-23T13:30:00"),
    ("오늘 10:30에 잠들어서 13:30에 일어났어", "2026-10-23T10:30:00", "2026-10-23T13:30:00"),
    ("어제 밤 11시에 자서 오늘 오전 7시에 일어났어", "2026-10-22T23:00:00", "2026-10-23T07:00:00"),
    ("어젯밤 11시 반에 잠들어서 아침 7시 반에 깼어", "2026-10-22T23:30:00", "2026-10-23T07:30:00"),
    ("새벽 2시에 잠들고 오전 9시에 일어났어", "2026-10-23T02:00:00", "2026-10-23T09:00:00"),
    ("오늘 04:00~09:10 수면 기록해줘", "2026-10-23T04:00:00", "2026-10-23T09:10:00"),
    ("어제 오후 10시부터 오늘 오전 6시까지 잤어", "2026-10-22T22:00:00", "2026-10-23T06:00:00"),
    ("10월 22일 밤 11시에 자서 10월 23일 오전 7시에 일어났어", "2026-10-22T23:00:00", "2026-10-23T07:00:00"),
]


class IntentBoundaryTests(unittest.TestCase):
    def setUp(self):
        database = temporary_sqlite_database()
        database.__enter__(); self.addCleanup(database.__exit__, None, None, None)
        dialogue_state.clear_memory(); self.addCleanup(dialogue_state.clear_memory)
        for module in (service, local_actions, local_language, schedule_commands, command_plan, date_parser, calendar, goals):
            clock = patch.object(module, "now_local", return_value=NOW)
            clock.start(); self.addCleanup(clock.stop)
        for mock in (patch.dict(os.environ, {"LOCAL_LLM_CHAT_MODEL": "", "ARIA_ALLOW_PAID_AI": "false"}),
                     patch.object(service, "ensure_proactive_alarms", return_value={}),
                     patch.object(service, "_handle_general_chat", return_value=("어떤 뜻인지 조금 더 알려주세요.", False))):
            mock.start(); self.addCleanup(mock.stop)
        calendar.add_event("default", "도서관", "2026-10-24T09:00:00", "2026-10-24T10:00:00")
        calendar.add_task("default", "세탁")
        goals.add_goal(title="운동", user_id="default")
        goals.add_goal(title="영어 공부", user_id="default")
        self.original_alarms = calendar.list_alarms()

    def ask(self, text, user="default", request_id=None):
        return service.respond_to_user_text(text, user_id=user, session_id="boundary", request_id=request_id)

    def state(self):
        conn = get_conn()
        try:
            return {table: conn.execute("SELECT * FROM " + table + " ORDER BY id").fetchall()
                    for table in ("events", "tasks", "alarms", "tracked_goals", "goal_checkins", "sleep_logs", "wake_logs", "water_logs")}
        finally: conn.close()

    def test_explicit_alarm_questions_remain_real_requests(self):
        for text in ("내일 오전 7시에 깨워줘", "내일 오전 8시 알람 맞춰줄래?", "내일 오전 9시 알람 부탁해"):
            self.assertTrue(self.ask(text)["mutated"], text)
        self.assertEqual([a["trigger_at"] for a in calendar.list_alarms() if a["alarm_type"] == "wake_up"], ["2026-10-24T07:00:00"])

    def test_practice_and_water_reports_still_record(self):
        for text in ("오늘 운동 했어", "영어 공부 했어", "물 마셨어"):
            self.assertTrue(self.ask(text)["mutated"], text)

    def test_water_question_reports_legacy_cups_without_inventing_volume(self):
        self.ask("물 마셨어")
        before = self.state()
        answer = self.ask("물 마셨어?")
        self.assertIn('1잔', answer['answer']); self.assertIn('용량 없이', answer['answer'])
        self.assertEqual(self.state(), before)

    def test_polite_task_and_calendar_questions_are_requests(self):
        self.assertTrue(self.ask('세탁 할일 완료해줄래?')['mutated'])
        self.assertTrue(self.ask('도서관 일정 삭제해줄래?')['mutated'])

    def test_future_sleep_report_does_not_become_an_alarm(self):
        before = self.state()
        response = self.ask("오늘 밤 11시에 잠들어서 내일 오전 7시에 일어났어")
        self.assertFalse(response["mutated"])
        self.assertEqual(self.state(), before)
        self.assertIn("미래", response["answer"])

    def test_sleep_report_is_idempotent_and_user_scoped(self):
        text = SLEEP_PAIRS[0][0]
        self.assertTrue(self.ask(text)["mutated"])
        self.assertFalse(self.ask(text)["mutated"])
        self.assertTrue(self.ask(text, user="guest")["mutated"])
        self.assertEqual(len(list_sleep_timeline("default", NOW.date())), 2)
        self.assertEqual(len(list_sleep_timeline("guest", NOW.date())), 2)

    def test_explicit_sleep_edit_replaces_one_session_and_preserves_other_days(self):
        old = start_sleep("default", "2026-10-23T09:42:00"); end_sleep(old, "2026-10-23T09:42:01")
        yesterday = start_sleep("default", "2026-10-21T23:00:00"); end_sleep(yesterday, "2026-10-22T07:00:00")
        self.assertTrue(self.ask(SLEEP_PAIRS[0][0])["mutated"])
        self.assertEqual([r["recorded_at"] for r in list_sleep_timeline("default", NOW.date())], [SLEEP_PAIRS[0][1], SLEEP_PAIRS[0][2]])
        self.assertEqual(len(list_sleep_timeline("default", NOW.date().replace(day=22))), 1)

    def test_ambiguous_sleep_edit_and_invalid_clocks_do_not_write(self):
        for clock in ("01:00", "10:00"):
            row = start_sleep("default", "2026-10-23T" + clock + ":00")
            end_sleep(row, "2026-10-23T" + ("08:00:00" if clock == "01:00" else "11:00:00"))
        for text in (SLEEP_PAIRS[0][0], "오늘 25시에 잠들어서 9시에 일어났어", "오늘 10시 99분에 자서 13시에 일어났어"):
            before = self.state()
            self.assertFalse(self.ask(text)["mutated"], text)
            self.assertEqual(self.state(), before)

    def test_sleep_record_selection_survives_restart_and_only_changes_chosen_session(self):
        first = start_sleep('default', '2026-10-23T01:00:00'); end_sleep(first, '2026-10-23T08:00:00')
        second = start_sleep('default', '2026-10-23T10:00:00'); end_sleep(second, '2026-10-23T11:00:00')
        response = self.ask(SLEEP_PAIRS[0][0])
        self.assertEqual(response['intent'], 'sleep_select'); self.assertFalse(response['mutated'])
        dialogue_state.clear_memory()
        self.assertFalse(self.ask('첫번째', user='guest').get('mutated', False))
        self.assertTrue(self.ask('첫번째')['mutated'])
        conn = get_conn()
        rows = dict(conn.execute('SELECT id, sleep_at FROM sleep_logs').fetchall()); conn.close()
        self.assertEqual(rows[first], SLEEP_PAIRS[0][1]); self.assertEqual(rows[second], '2026-10-23T10:00:00')

    def test_sleep_selection_rejects_external_changes_or_another_topic(self):
        for hour in ('01', '10'):
            row = start_sleep('default', '2026-10-23T' + hour + ':00:00')
            end_sleep(row, '2026-10-23T' + ('08:00:00' if hour == '01' else '11:00:00'))
        self.ask(SLEEP_PAIRS[0][0])
        conn = get_conn(); conn.execute("UPDATE sleep_logs SET note='edited elsewhere' WHERE sleep_at='2026-10-23T01:00:00'"); conn.commit(); conn.close()
        before = self.state()
        response = self.ask('첫번째')
        self.assertFalse(response['mutated']); self.assertIn('바뀌었어요', response['answer']); self.assertEqual(self.state(), before)
        self.ask(SLEEP_PAIRS[0][0]); self.ask('물 마셨어?')
        self.assertFalse(self.ask('첫번째').get('mutated', False)); self.assertEqual(self.state(), before)

    def test_sleep_query_and_new_topic_cannot_confirm_stale_alarm(self):
        self.ask("내일 깨워줘")
        self.ask(SLEEP_PAIRS[0][0])
        response = self.ask("오늘 몇 시에 자고 일어났어?")
        self.assertFalse(response["mutated"])
        self.assertIn("04:00", response["answer"]); self.assertIn("09:10", response["answer"])
        self.assertFalse(self.ask("응")["mutated"])
        self.assertEqual(calendar.list_alarms(), self.original_alarms)

    def test_unsupported_past_date_is_clarified_instead_of_defaulting_to_today(self):
        before = self.state()
        for text in ('지난주 금요일에 4시에 자서 9시에 일어났어', '지난주 금요일 수면 기록 몇 시야?'):
            response = self.ask(text)
            self.assertFalse(response['mutated']); self.assertEqual(self.state(), before)

    def test_single_past_wake_and_bedtime_are_recorded_at_stated_time(self):
        response = self.ask("오늘 오전 9시 10분에 일어났어")
        self.assertTrue(response["mutated"], response)
        self.assertEqual(list_sleep_timeline("default", NOW.date())[0]["recorded_at"], "2026-10-23T09:10:00")
        self.assertEqual(calendar.list_alarms(), self.original_alarms)

    def test_explicit_past_alarm_is_not_silently_shifted_to_pm(self):
        before = self.state()
        response = self.ask("오늘 오전 9시에 깨워줘")
        self.assertFalse(response["mutated"])
        self.assertIn("지난", response["answer"])
        self.assertEqual(self.state(), before)

    def test_absolute_alarm_date_and_noon_are_respected(self):
        self.assertTrue(self.ask("10월 25일 오전 7시에 깨워줘")["mutated"])
        self.assertTrue(self.ask("내일 오후 12시에 점심 알람 맞춰줘")["mutated"])
        times = {r['trigger_at'] for r in calendar.list_alarms() if r['alarm_type'] != 'schedule_reminder'}
        self.assertEqual(times, {'2026-10-25T07:00:00', '2026-10-24T12:00:00'})

    def test_alarm_title_does_not_capture_polite_request_endings_or_clock(self):
        for text in ('내일 오전 7시 알람 맞춰줄래?', '내일 08:00 알람 부탁해'):
            result = self.ask(text)
            self.assertTrue(result['mutated'], result)
            self.assertNotIn('자려면', result['answer'])
        alarms = [r for r in calendar.list_alarms() if r['alarm_type'] != 'schedule_reminder']
        self.assertEqual({r['title'] for r in alarms}, {'알림'})

    def test_status_questions_answer_from_records_without_new_actions(self):
        before = self.state()
        answer = self.ask("세탁 할일 완료했어?")
        self.assertIn("아직 완료되지", answer['answer'])
        answer = self.ask("도서관 일정 삭제했어?")
        self.assertIn("도서관", answer['answer']); self.assertIn("남아", answer['answer'])
        self.assertEqual(self.state(), before)

    def test_alarm_query_with_wake_keyword_is_not_a_sleep_query(self):
        self.ask("내일 오전 7시에 깨워줘")
        response = self.ask("기상 알람 언제야?")
        self.assertFalse(response['mutated']); self.assertNotEqual(response['intent'], 'sleep_query')
        self.assertIn("7", response['answer'])

    def test_retry_id_returns_same_sleep_result_without_an_extra_row(self):
        first = self.ask(SLEEP_PAIRS[0][0], request_id="sleep-once")
        second = self.ask(SLEEP_PAIRS[0][0], request_id="sleep-once")
        self.assertTrue(first['mutated']); self.assertTrue(second['replayed'])
        self.assertEqual(len(list_sleep_timeline('default', NOW.date())), 2)

    def test_correction_does_not_override_a_negative_command(self):
        self.ask("내일 오전 7시에 깨워줘")
        before = self.state()
        response = self.ask("기상 알람 삭제하지 마")
        self.assertFalse(response['mutated']); self.assertEqual(self.state(), before)

    def test_storage_error_cannot_leave_half_a_sleep_record_or_claim_success(self):
        before = self.state()
        with patch('aria_core.db.sleep_log.end_sleep', side_effect=RuntimeError('injected failure')):
            response = self.ask(SLEEP_PAIRS[0][0])
        self.assertFalse(response['mutated']); self.assertEqual(response['intent'], 'local_tool_error')
        self.assertEqual(self.state(), before)

    def test_question_clears_a_pending_confirmation(self):
        with patch.object(local_actions, 'interpret', return_value=local_language.Proposal('event_add', '병원', '')):
            self.ask('내일 오전 10시 병원 잊지 않게 해줘')
        self.ask('세탁 할일 완료했어?')
        before = self.state()
        self.assertFalse(self.ask('응')['mutated'])
        self.assertEqual(self.state(), before)

    def test_followup_after_status_question_uses_the_queried_task(self):
        other = calendar.add_task('default', '장보기')
        self.ask('세탁 할일 완료했어?')
        response = self.ask('그거 완료해줘')
        self.assertTrue(response['mutated'], response)
        self.assertEqual([r['id'] for r in calendar.list_tasks()], [other])

    def test_unrelated_status_question_drops_an_old_delete_reference(self):
        self.ask('도서관 일정 삭제했어?')
        self.ask('물 마셨어?')
        before = self.state()
        self.assertFalse(self.ask('그거 삭제해줘')['mutated'])
        self.assertEqual(self.state(), before)

    def test_mobile_http_and_stream_share_the_same_report_and_query_policy(self):
        import json
        from fastapi.testclient import TestClient
        from apps.server.main import app
        client = TestClient(app)
        response = client.post('/server/assistant/respond', json={
            'user_text': SLEEP_PAIRS[0][0], 'user_id': 'default', 'request_id': 'mobile-sleep', 'session_id': 'phone-a'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['intent'], 'sleep_record')
        self.assertIn('5시간 10분', response.json()['answer'])
        before = self.state()
        streamed = client.post('/server/assistant/stream', json={
            'user_text': '물 마셨어?', 'user_id': 'default', 'session_id': 'phone-b'})
        self.assertEqual(streamed.status_code, 200)
        self.assertIn('text/event-stream', streamed.headers['content-type'])
        chunks = [json.loads(line[6:]) for line in streamed.text.splitlines() if line.startswith('data: ') and line != 'data: [DONE]']
        self.assertTrue(chunks)
        self.assertIn('아직', ''.join(str(chunk) for chunk in chunks))
        self.assertEqual(self.state(), before)


def no_write_test(phrase):
    def test(self):
        before = self.state()
        response = self.ask(phrase)
        self.assertFalse(response.get("mutated"), response)
        self.assertEqual(self.state(), before, phrase)
    return test

def sleep_pair_test(phrase, start, end):
    def test(self):
        response = self.ask(phrase)
        self.assertTrue(response.get("mutated"), response)
        timeline = list_sleep_timeline("default", NOW.date())
        # Overnight starts are returned on the preceding calendar day.
        entries = list_sleep_timeline("default", datetime.fromisoformat(start).date()) + timeline if start[:10] != end[:10] else timeline
        self.assertEqual(sorted({r["recorded_at"] for r in entries}), [start, end])
        self.assertEqual(calendar.list_alarms(), self.original_alarms)
    return test

for index, phrase in enumerate(NO_WRITES):
    setattr(IntentBoundaryTests, f"test_no_unrequested_write_{index:02d}", no_write_test(phrase))
for index, row in enumerate(SLEEP_PAIRS):
    setattr(IntentBoundaryTests, f"test_sleep_interval_{index:02d}", sleep_pair_test(*row))


class HistoryOrderingTests(unittest.TestCase):
    def test_multiple_turns_in_same_second_keep_exact_turn_order(self):
        with temporary_sqlite_database(), patch.object(chat_history, "_now_iso", return_value="2026-10-23T14:00:00"):
            for i in range(3): chat_history.save_turn(f"질문{i}", f"답변{i}")
            expected = [f"{role}{i}" for i in range(3) for role in ("질문", "답변")]
            self.assertEqual([r['content'] for r in chat_history.load_history()], expected)
            self.assertEqual([r['content'] for r in chat_history.load_recent_history()], expected)
            self.assertEqual([r['content'] for r in chat_history.load_recent_with_timestamps()], expected)
            self.assertEqual([r['content'] for r in chat_history.load_history(max_pairs=1)], expected[-2:])

    def test_legacy_history_migration_keeps_ids_content_and_insert_order(self):
        from aria_core.db.bootstrap import init_db
        with temporary_sqlite_database():
            conn = get_conn()
            conn.execute('DROP TABLE chat_history')
            conn.execute('CREATE TABLE chat_history (id TEXT PRIMARY KEY, user_id TEXT, session_date TEXT, role TEXT, content TEXT, created_at TEXT)')
            for index, role in enumerate(('user', 'assistant', 'user', 'assistant')):
                conn.execute('INSERT INTO chat_history VALUES (?, ?, ?, ?, ?, ?)', (str(index), 'default', '2026-10-23', role, str(index), '2026-10-23T09:00:00'))
            conn.commit(); conn.close(); init_db(); init_db()
            self.assertEqual([r['content'] for r in chat_history.load_history(session_date='2026-10-23')], ['0', '1', '2', '3'])

    def test_saving_a_turn_rolls_back_both_messages_on_failure(self):
        with temporary_sqlite_database():
            save = chat_history.save_message
            def fail(role, *args, **kwargs):
                if role == 'assistant': raise RuntimeError('response persistence failed')
                return save(role, *args, **kwargs)
            with patch.object(chat_history, 'save_message', side_effect=fail), self.assertRaises(RuntimeError):
                chat_history.save_turn('질문', '답변')
            self.assertEqual(chat_history.load_recent_history(), [])
