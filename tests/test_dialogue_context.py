from datetime import datetime, timedelta
import os
import unittest
from unittest.mock import patch

from tests.test_support import temporary_sqlite_database
from apps.server import assistant_service as service, local_actions as actions, local_language, schedule_commands as calendar
from aria_core.db.calendar import add_event, add_task, delete_task, get_event, list_alarms, list_events, list_tasks, update_alarm, update_task, update_event


class DialogueContextTests(unittest.TestCase):
    def setUp(self):
        db = temporary_sqlite_database(); db.__enter__(); self.addCleanup(db.__exit__, None, None, None)
        for store in (actions._pending, actions._recent_tasks, actions._recent_alarms, actions._task_undo,
                      calendar._pending, calendar._recent, calendar._undo, service._session_pending,
                      service._pending_schedule_decision, service._session_last_entity):
            store.clear(); self.addCleanup(store.clear)
        for module in (actions, service, local_language, calendar):
            mock = patch.object(module, "now_local", return_value=datetime(2026, 10, 4, 14))
            mock.start(); self.addCleanup(mock.stop)
        mock = patch.object(service, "ensure_proactive_alarms", return_value={}); mock.start(); self.addCleanup(mock.stop)
        mock = patch.dict(os.environ, {"LOCAL_LLM_CHAT_MODEL": ""}); mock.start(); self.addCleanup(mock.stop)

    def event(self, title="도서관", day=5):
        start = datetime(2026, 10, day, 9)
        return add_event("default", title, start.isoformat(), (start+timedelta(hours=1)).isoformat())

    def proposal(self, text, intent, subject):
        with patch.object(actions, "interpret", return_value=local_language.Proposal(intent, subject, "")):
            return actions.handle(text, "default")

    def test_query_named_and_future_appointments_without_today_default(self):
        self.event(); self.event("치과", 6)
        result = service.respond_to_user_text("앞으로 잡힌 약속 보여줘")
        self.assertIn("도서관", result["answer"]); self.assertIn("치과", result["answer"])
        result = service.respond_to_user_text("도서관 일정 언제야?")
        self.assertIn("10월 5일", result["answer"]); self.assertNotIn("치과", result["answer"])
        self.assertFalse(result["mutated"])

    def test_missing_named_query_does_not_show_unrelated_todays_appointment(self):
        self.event(day=4)
        result = service.respond_to_user_text("병원 일정 언제야?")
        self.assertNotIn("도서관", result["answer"])
        self.assertIn("없어요", result["answer"])

    def test_prohibited_delete_does_not_cancel_requested_move(self):
        event = self.event()
        result = service.respond_to_user_text("도서관 일정 삭제하지 말고 내일 오후 3시로 옮겨줘")
        self.assertTrue(result["mutated"]); self.assertEqual(get_event(event)["start_at"], "2026-10-05T15:00:00")

    def test_plain_prohibition_and_hypothetical_do_not_change_database(self):
        self.event()
        for text in ("도서관 일정 삭제하지 마", "도서관 약속 취소했으면 어떻게 되냐고 물어본 거야"):
            self.assertFalse(service.respond_to_user_text(text)["mutated"])
        self.assertEqual(len(list_events()), 1)

    def test_hypothetical_cancellation_is_explained_without_claiming_it_happened(self):
        self.event()
        with patch.object(service, "_handle_general_chat", side_effect=AssertionError("supported hypothetical used a model")):
            result = service.respond_to_user_text("도서관 약속 취소했으면 어떻게 되냐고 물어본 거야")
        self.assertFalse(result["mutated"])
        self.assertIn("취소하면", result["answer"])
        self.assertIn("실제 기록을 바꾸지 않았", result["answer"])
        self.assertEqual(len(list_events()), 1)

    def test_natural_confirmation_uses_validated_pending_proposal(self):
        self.event(); self.proposal("도서관 가는 건 없던 걸로 하자", "event_delete", "도서관")
        self.assertTrue(service.respond_to_user_text("그래 그렇게 해")["mutated"])
        self.assertEqual(list_events(), [])

    def test_natural_decline_does_not_execute_previous_proposal(self):
        event = self.event()
        for phrase in ("아니 취소해줘", "아니 취소했죠"):
            self.proposal("도서관 가는 건 없던 걸로 하자", "event_delete", "도서관")
            self.assertFalse(service.respond_to_user_text(phrase)["mutated"])
            self.assertIsNotNone(get_event(event))
            self.assertIsNone(actions.handle_pending("응", "default"))

    def test_correct_time_keeps_original_date_and_waits_for_yes(self):
        self.proposal("모레 오전 9시 병원 기억해 둬", "event_add", "병원")
        self.assertFalse(service.respond_to_user_text("아니 오전 10시로", session_id="other")["mutated"])
        self.assertEqual(list_events(), [])
        self.assertTrue(service.respond_to_user_text("응")["mutated"])
        self.assertEqual(list_events()[0]["start_at"], "2026-10-06T10:00:00")

    def test_time_correction_after_saving_an_event_keeps_context_across_sessions(self):
        result = service.respond_to_user_text("내일 오전 9시에 도서관 일정 등록해줘", session_id="first")
        self.assertTrue(result["mutated"])
        from apps.server import dialogue_state
        dialogue_state.clear_memory()
        preview = service.respond_to_user_text("아니 오전 10시로", session_id="second")
        self.assertFalse(preview["mutated"])
        self.assertEqual(list_events()[0]["start_at"], "2026-10-05T09:00:00")
        self.assertIn("10:00", preview["answer"])
        self.assertTrue(service.respond_to_user_text("네", session_id="third")["mutated"])
        self.assertEqual(list_events()[0]["start_at"], "2026-10-05T10:00:00")

    def test_time_correction_does_not_retarget_an_event_changed_on_another_device(self):
        service.respond_to_user_text("내일 오전 9시에 도서관 일정 등록해줘")
        row = list_events()[0]
        update_event(row["id"], title="다른 기기에서 수정")
        preview = service.respond_to_user_text("아니 오전 10시로")
        self.assertFalse(preview["mutated"])
        self.assertIn("변경", preview["answer"])
        self.assertFalse(service.respond_to_user_text("응")["mutated"])
        self.assertEqual(list_events()[0]["start_at"], "2026-10-05T09:00:00")

    def test_time_slot_is_not_filled_by_another_topic_with_date(self):
        add_task("default", "세탁")
        self.proposal("모레 병원 가야 하니까 기억해 둬", "event_add", "병원")
        result = service.respond_to_user_text("오늘 남은 할일 뭐야?")
        self.assertIn("세탁", result["answer"]); self.assertFalse(result["mutated"])
        service.respond_to_user_text("오전 9시")
        self.assertEqual(list_events(), [])

    def test_choice_accepts_names_and_colloquial_ordinal(self):
        for choice in ("이불 세탁", "두번째꺼"):
            with self.subTest(choice=choice):
                for row in list_tasks(): delete_task(row["id"])
                add_task("default", "수건 세탁", due_at="2026-10-04T18:00:00")
                add_task("default", "이불 세탁", due_at="2026-10-05T18:00:00")
                self.proposal("세탁 할일 목록에서 내려줘", "task_delete", "세탁")
                self.assertTrue(service.respond_to_user_text(choice)["mutated"])
                self.assertEqual([row["title"] for row in list_tasks()], ["수건 세탁"])

    def test_task_query_then_ordinal_completion_and_undo(self):
        first = add_task("default", "수건", due_at="2026-10-04T18:00:00")
        add_task("default", "이불", due_at="2026-10-05T18:00:00")
        service.respond_to_user_text("남은 할일 알려줘")
        self.assertTrue(service.respond_to_user_text("첫 번째 거 완료해줘")["mutated"])
        self.assertNotIn(first, [row["id"] for row in list_tasks()])
        self.assertTrue(service.respond_to_user_text("방금 완료한 거 되돌려줘")["mutated"])
        self.assertIn(first, [row["id"] for row in list_tasks()])

    def test_deleted_task_restores_metadata_once_and_keeps_other_owner(self):
        add_task("default", "이불 세탁", due_at="2026-10-05T18:00:00", description="울 세제", priority=4)
        add_task("guest", "이불 세탁")
        self.assertTrue(service.respond_to_user_text("이불 세탁 할일 삭제해줘")["mutated"])
        self.assertEqual(list_tasks(), [])
        self.assertTrue(service.respond_to_user_text("방금 삭제한 거 되돌려줘")["mutated"])
        row = list_tasks()[0]; self.assertEqual(row["description"], "울 세제"); self.assertEqual(row["priority"], 4)
        self.assertFalse(service.respond_to_user_text("방금 삭제한 거 되돌려줘")["mutated"])
        self.assertEqual(len(list_tasks()), 1); self.assertEqual(len(list_tasks(user_id="guest")), 1)

    def test_task_delete_and_completion_cancel_linked_alarm_and_undo_restores_it(self):
        from aria_core.alarms.service import create_or_update_alarm
        for action in ("삭제해줘", "완료해줘"):
            with self.subTest(action=action):
                for row in list_tasks(include_completed=True): delete_task(row["id"])
                task = add_task("default", "세탁")
                create_or_update_alarm(user_id="default", task_id=task, trigger_at="2026-10-05T18:00:00", title="세탁", alarm_type="reminder", delivery_mode="alarm", dedupe_key=f"task:{task}", payload={"task_id": task})
                self.assertTrue(service.respond_to_user_text("세탁 할일 "+action)["mutated"])
                self.assertEqual(list_alarms(), [])
                self.assertTrue(service.respond_to_user_text("방금 변경한 거 되돌려줘")["mutated"])
                alarm = list_alarms()[0]
                self.assertEqual(alarm["delivery_mode"], "alarm"); self.assertEqual(alarm["task_id"], list_tasks()[0]["id"])

    def test_ordinal_does_not_shift_when_first_task_was_deleted_elsewhere(self):
        first = add_task("default", "수건", due_at="2026-10-04T18:00:00")
        second = add_task("default", "이불", due_at="2026-10-05T18:00:00")
        service.respond_to_user_text("할일 알려줘"); delete_task(first)
        self.assertFalse(service.respond_to_user_text("첫번째 거 삭제해줘")["mutated"])
        self.assertEqual(list_tasks()[0]["id"], second)

    def test_task_reference_rejects_mobile_edit_and_other_owner(self):
        task = add_task("default", "수건")
        service.respond_to_user_text("할일 알려줘"); update_task(task, title="변경된 수건")
        self.assertFalse(service.respond_to_user_text("첫번째 거 완료해줘")["mutated"])
        self.assertFalse(actions.handle_reference("첫번째 거 완료해줘", "guest"))
        self.assertEqual(len(list_tasks()), 1)

    def test_partial_task_title_selects_task_without_touching_calendar(self):
        self.event("세탁")
        add_task("default", "수건 세탁"); add_task("default", "이불 세탁")
        self.assertFalse(service.respond_to_user_text("세탁 할일 삭제해줘")["mutated"])
        self.assertTrue(service.respond_to_user_text("이불 세탁")["mutated"])
        self.assertEqual([row["title"] for row in list_tasks()], ["수건 세탁"])
        self.assertEqual(len(list_events()), 1)

    def test_other_topic_expires_task_reference_and_undo_tracks_latest_action(self):
        task = add_task("default", "수건")
        service.respond_to_user_text("할일 알려줘")
        actions.handle_reference("오늘 날씨 알려줘", "default")
        self.assertIsNone(actions.handle_reference("첫번째 거 완료해줘", "default"))
        self.assertTrue(service.respond_to_user_text("수건 할일 삭제해줘")["mutated"])
        self.event()
        self.assertTrue(service.respond_to_user_text("도서관 일정 지워줘")["mutated"])
        self.assertTrue(service.respond_to_user_text("방금 삭제한 거 되돌려줘")["mutated"])
        self.assertEqual(len(list_tasks()), 0)
        self.assertFalse(service.respond_to_user_text("방금 삭제한 거 되돌려줘")["mutated"])

    def test_alarm_correction_updates_one_row_and_preserves_day(self):
        service.respond_to_user_text("모레 오전 7시에 물 마시라고 알려 줄래")
        alarm = list_alarms()[0]
        self.assertEqual(alarm["title"], "물 마시기")
        self.assertFalse(service.respond_to_user_text("아니 오전 8시로")["mutated"])
        self.assertTrue(service.respond_to_user_text("응")["mutated"])
        self.assertEqual(len(list_alarms()), 1); self.assertEqual(list_alarms()[0]["id"], alarm["id"])
        self.assertEqual(list_alarms()[0]["trigger_at"], "2026-10-06T08:00:00")

    def test_alarm_correction_rechecks_external_change(self):
        service.respond_to_user_text("모레 오전 7시 알람 맞춰줘")
        self.assertFalse(service.respond_to_user_text("아니 오전 8시로")["mutated"])
        alarm = list_alarms()[0]; update_alarm(alarm["id"], trigger_at="2026-10-06T09:00:00")
        self.assertFalse(service.respond_to_user_text("응")["mutated"])
        self.assertEqual(list_alarms()[0]["trigger_at"], "2026-10-06T09:00:00")

    def test_spoken_range_preserves_end_time(self):
        self.proposal("모레 오후 2시부터 4시까지 병원 가야해", "event_add", "병원")
        self.assertTrue(service.respond_to_user_text("응")["mutated"])
        self.assertEqual(list_events()[0]["end_at"], "2026-10-06T16:00:00")

    def test_ai_subscription_expense_is_not_an_ai_policy_question(self):
        from aria_core.db.finance import summary
        self.assertTrue(service.respond_to_user_text("오늘 유료 AI 구독료 2만원 썼어")["mutated"])
        self.assertEqual(summary(user_id="default")["expense_krw"], 20000)


if __name__ == "__main__": unittest.main()
