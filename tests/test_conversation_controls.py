from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from tests.test_support import temporary_sqlite_database
from aria_core.text.conversation import conversation_control
from aria_core.text.stt_corrections import correct_stt_text
from aria_core.db.calendar import add_task, list_alarms, list_events, list_tasks
from aria_core.db.daily_plan import list_items
from aria_core.time_utils import now_local
from apps.server import assistant_service as service, dialogue_state
import voice_assistant as voice


class ConversationControlTests(unittest.TestCase):
    def setUp(self):
        db = temporary_sqlite_database()
        db.__enter__()
        self.addCleanup(db.__exit__, None, None, None)
        dialogue_state.clear_memory()
        self.addCleanup(dialogue_state.clear_memory)
        for mock in (patch.dict(os.environ, {"LOCAL_LLM_CHAT_MODEL": "", "ARIA_ALLOW_PAID_AI": "false"}),
                     patch.object(service, "ensure_proactive_alarms", return_value={})):
            mock.start()
            self.addCleanup(mock.stop)

    def ask(self, text, user="default", session="control-test"):
        return service.respond_to_user_text(text, user_id=user, session_id=session)

    def test_dismissals_never_become_phone_questions_or_call_a_model(self):
        phrases = ("안 불렀어", "응? 안 불렀어.", "너 안 불렀어", "너를 부른 거 아니야",
                   "내가 너 부른 게 아니라고", "아리아, 잘못 불렀어", "대기 모드", "잠깐만",
                   "아니 취소해줘")
        with patch.object(service, "_chat_backend", side_effect=AssertionError("conversation control used a model")):
            for text in phrases:
                with self.subTest(text=text):
                    self.assertEqual(conversation_control(text), "standby")
                    result = self.ask(text)
                    self.assertEqual(result["intent"], "conversation_standby")
                    self.assertFalse(result["mutated"])
                    self.assertTrue(result["end_conversation"])
                    self.assertNotIn("전화", result["answer"])

    def test_spoken_complaints_about_no_response_answer_without_waiting_for_a_model(self):
        with patch.object(service, "_chat_backend", side_effect=AssertionError("listening check used a model")):
            for text in ("대답 안 하잖아", "시빨 대답 안 하잖아.", "왜 대답 안 하냐", "제발 반응 좀 해", "내 말 안 들려?"):
                with self.subTest(text=text):
                    result = self.ask(text)
                    self.assertEqual(result["intent"], "conversation_listening")
                    self.assertFalse(result["mutated"])
                    self.assertFalse(result["end_conversation"])
        for text in ('"대답 안 하잖아"', "대답 안 하잖아라고 친구가 말했어", "대답 안 하잖아 내일 일정 알려줘"):
            with self.subTest(other=text):
                self.assertIsNone(conversation_control(text))

    def test_real_commands_corrections_and_quoted_phrases_are_not_dismissals(self):
        for text in ("아니 오전 10시로", "도서관 일정 취소해줘", "삭제하지 말고 오후 3시로 옮겨줘",
                     "엄마는 안 불렀어", "안 불렀어라고 말했는데 왜 그랬어", "내일 오전 9시에 깨워줘",
                     "그냥 우유 사기 할일 추가해줘", "노래 듣고 있어", "내가 너 부른 거 맞아"):
            with self.subTest(text=text):
                self.assertIsNone(conversation_control(text))

    def test_repeated_dismissals_and_requests_for_quiet_end_the_turn_without_a_model(self):
        phrases = ("아니야 아니야 조용해", "나도 안 불렀다고", "아니, 아니야. 조용히 해줘",
                   "조용히", "아니야 조용히", "대답하지 마", "답변은 안 해도 돼",
                   "아니야 아니야", "조용히 해주세요", "좀 조용해", "내가 안 불렀다니까",
                   "아니 나도 너 안 불렀어요")
        with patch.object(service, "_respond_single", side_effect=AssertionError("dismissal used routing")):
            for text in phrases:
                with self.subTest(text=text):
                    self.assertEqual(conversation_control(text), "standby")
                    result = self.ask(text)
                    self.assertEqual(result["intent"], "conversation_standby")
                    self.assertTrue(result["end_conversation"])
                    self.assertTrue(result["suppress_speech"])
                    self.assertFalse(result["mutated"])

    def test_dismissals_do_not_capture_quotes_other_people_or_following_commands(self):
        for text in ('"안 불렀어"', "'아니야 아니야 조용해'", "“나도 안 불렀다고”",
                     "엄마도 안 불렀다고", "엄마가 조용히 해달라고 했어", "조용해 무슨 뜻이야",
                     "아니야 아니야 오전 10시로 바꿔줘", "조용한 카페 일정 잡아줘",
                     "나도 안 불렀다고 말했어", "조용히 하지 마", ""):
            with self.subTest(text=text):
                self.assertIsNone(conversation_control(text))

    def test_new_dismissal_forms_clear_pending_for_the_speaker_across_restart(self):
        for index, text in enumerate(("아니야 조용히", "대답하지 마", "나도 안 불렀다고")):
            with self.subTest(text=text):
                guest = f"guest-{index}"
                self.ask("내일 병원 일정 등록해줘", session="before-dismissal")
                self.ask("내일 치과 일정 등록해줘", user=guest, session="guest-before")
                self.ask(text, session="dismissal")
                dialogue_state.clear_memory()
                self.assertFalse(self.ask("오전 9시", session="after-dismissal").get("mutated", False))
                self.assertEqual(list_events(), [])
                self.assertTrue(self.ask("오전 9시", user=guest, session="guest-after")["mutated"])
                self.assertEqual(list_events(user_id=guest)[0]["title"], "치과")

    def test_silent_suffix_preserves_action_and_ends_conversation(self):
        day = now_local().date().isoformat()
        for phrase, title in (
            ("오늘 할 일로 책 반납 추가해줘. 대답은 하지 마", "책 반납"),
            ("오늘 할 일로 과제 제출 추가해줘 답변은 안 해도 돼요", "과제 제출"),
            ("오늘 할 일로 분리수거 추가해줘, 조용히", "분리수거"),
        ):
            with self.subTest(phrase=phrase):
                result = self.ask(phrase)
                self.assertTrue(result["mutated"], result)
                self.assertTrue(result["suppress_speech"])
                self.assertTrue(result["end_conversation"])
                self.assertEqual(list_items("default", day)[-1]["title"], title)

    def test_silent_suffix_does_not_turn_question_into_report_or_leave_a_pending_action(self):
        result = self.ask("오늘 운동했어? 대답하지 마")
        self.assertFalse(result["mutated"])
        self.assertTrue(result["suppress_speech"])
        result = self.ask("내일 병원 일정 등록해줘 답변은 하지 마")
        self.assertFalse(result["mutated"])
        dialogue_state.clear_memory()
        self.assertFalse(self.ask("오전 9시")["mutated"])
        self.assertFalse(self.ask("응")["mutated"])
        self.assertEqual(list_events(), [])

    def test_silent_delivery_hint_still_schedules_future_phone_notification(self):
        result = self.ask("3분 뒤에 조용히 알려줘")
        self.assertTrue(result["mutated"])
        self.assertFalse(result.get("suppress_speech", False))
        alarm = list_alarms()[0]
        self.assertEqual(alarm["delivery_mode"], "notification")
        self.assertEqual(alarm["title"], "3분 뒤 알림")

    def test_voice_quiet_request_is_sent_to_server_before_standby(self):
        payload = {"handled": True, "intent": "conversation_standby", "answer": "알겠어요. 대기할게요.", "mutated": False}
        with patch.object(voice, "USE_REMOTE_SERVER", True), patch.object(voice, "RemoteServerClient") as server:
            server.return_value.assistant_respond.return_value = payload
            answer, history, keep_listening = voice._conversation_control_turn(
                None, [], "아니야 아니야 조용해", "default", "voice-quiet")
        self.assertFalse(keep_listening)
        self.assertEqual(answer, payload["answer"])
        server.return_value.assistant_respond.assert_called_once_with(
            "아니야 아니야 조용해", user_id="default", history=[], session_id="voice-quiet", voice=True)

    def test_casual_calls_reply_without_entering_command_or_model_routing(self):
        phrases = ("그냥 불러봤어", "그냥 불러 봤어.", "그냥 불러갔어.",
                   "아리아, 그냥 불러 봤어", "아리아, 그냥 불러갔어.",
                   "헤이 아리아, 그냥 불러갔어.", "ARIA 그냥 불러갔어요", "한 번 불러봤어요",
                   "내가 그냥 너를 불러본 거야", "그냥 한번 불러봤는데요")
        with patch.object(service, "_respond_single", side_effect=AssertionError("casual call used routing")), \
             patch("apps.server.command_plan.handle", side_effect=AssertionError("casual call used planning")):
            for text in phrases:
                with self.subTest(text=text):
                    self.assertEqual(conversation_control(text), "casual_call")
                    result = self.ask(text)
                    self.assertEqual(result["intent"], "conversation_casual_call")
                    self.assertEqual(result["answer"], "네, 여기 있어요.")
                    self.assertFalse(result["mutated"])
                    self.assertTrue(result["end_conversation"])

    def test_call_correction_is_limited_to_the_confirmed_whole_utterance(self):
        for wrong, right in (("그냥 불러갔어.", "그냥 불러봤어"),
                             ("그냥 불러 갔어요", "그냥 불러봤어요")):
            with self.subTest(text=wrong):
                self.assertEqual(correct_stt_text(wrong), right)
        for text in ("엄마를 그냥 불러갔어", "데리러 갔어", "그냥 불러갔어라고 말했어",
                     "그냥 불러갔어? 무슨 뜻이야"):
            with self.subTest(text=text):
                self.assertEqual(correct_stt_text(text), text)
        for text in ("그냥 엄마를 불러봤어", "엄마가 그냥 불러봤어", "그냥 물어봤어",
                     "그냥 불러봤어라고 말했는데", "그냥 불러봤어 오늘 일정 알려줘",
                     '"그냥 불러봤어"', "'그냥 불러봤어'", "“그냥 불러봤어”",
                     "아리아, ‘그냥 불러봤어’", '"그냥 불러갔어"'):
            with self.subTest(text=text):
                self.assertIsNone(conversation_control(text))

    def test_casual_call_discards_an_unfinished_command_without_changing_records(self):
        add_task("default", "세탁")
        self.ask("내일 병원 일정 등록해줘")
        self.ask("그냥 불러봤어")
        dialogue_state.clear_memory()
        result = self.ask("오전 9시", session="after-call")
        self.assertFalse(result.get("mutated", False))
        self.assertEqual(list_events(), [])
        self.assertEqual([row["title"] for row in list_tasks()], ["세탁"])

    def test_dismissal_clears_persisted_pending_across_restart_and_other_sessions(self):
        self.assertFalse(self.ask("내일 병원 일정 등록해줘", session="first")["mutated"])
        self.assertIsNotNone(service._ctx_get(service._session_pending, "first", "default"))
        self.ask("안 불렀어", session="second")
        dialogue_state.clear_memory()
        result = self.ask("오전 9시", session="third")
        self.assertFalse(result.get("mutated", False))
        self.assertEqual(list_events(), [])
        self.assertIsNone(service._ctx_get(service._session_pending, "first", "default"))

    def test_dismissal_is_scoped_to_the_speaker_and_preserves_another_users_pending(self):
        self.ask("내일 병원 일정 등록해줘")
        self.ask("내일 치과 일정 등록해줘", user="guest")
        self.ask("안 불렀어")
        self.assertTrue(self.ask("오전 9시", user="guest")["mutated"])
        self.assertEqual(list_events(), [])
        self.assertEqual(list_events(user_id="guest")[0]["title"], "치과")

    def test_standby_preserves_saved_records_and_undo_for_completed_writes(self):
        add_task("default", "세탁")
        add_task("default", "장보기")
        self.assertTrue(self.ask("세탁 할일 삭제해줘")["mutated"])
        self.ask("안 불렀어")
        self.assertEqual([row["title"] for row in list_tasks()], ["장보기"])
        self.assertTrue(self.ask("방금 삭제한 거 되돌려줘")["mutated"])
        self.assertEqual({row["title"] for row in list_tasks()}, {"세탁", "장보기"})

    def test_listening_check_retains_pending_but_repair_discards_old_interpretation(self):
        self.ask("내일 병원 일정 등록해줘")
        result = self.ask("내 말 듣고 있어?")
        self.assertEqual(result["intent"], "conversation_listening")
        self.assertFalse(result["end_conversation"])
        self.assertTrue(self.ask("오전 9시")["mutated"])
        self.ask("내일 치과 일정 등록해줘")
        result = self.ask("그 말이 아니야")
        self.assertEqual(result["intent"], "conversation_repair")
        self.assertFalse(self.ask("오후 4시").get("mutated", False))
        self.assertEqual(len(list_events()), 1)

    def test_voice_dismissal_is_sent_to_central_server_before_standby(self):
        payload = {"handled": True, "intent": "conversation_standby", "answer": "알겠어요. 대기할게요.", "mutated": False}
        with patch.object(voice, "USE_REMOTE_SERVER", True), patch.object(voice, "RemoteServerClient") as server:
            server.return_value.assistant_respond.return_value = payload
            answer, history, keep_listening = voice._conversation_control_turn(
                None, [], "응? 안 불렀어", "guest", "voice-session")
        self.assertEqual(answer, payload["answer"])
        self.assertFalse(keep_listening)
        self.assertEqual(history[-1]["content"], answer)
        server.return_value.assistant_respond.assert_called_once_with(
            "응? 안 불렀어", user_id="guest", history=[], session_id="voice-session", voice=True)

    def test_voice_casual_call_returns_to_standby_after_the_short_reply(self):
        payload = {"handled": True, "intent": "conversation_casual_call", "answer": "네, 여기 있어요.", "mutated": False}
        with patch.object(voice, "USE_REMOTE_SERVER", True), patch.object(voice, "RemoteServerClient") as server:
            server.return_value.assistant_respond.return_value = payload
            answer, history, keep_listening = voice._conversation_control_turn(
                None, [], "그냥 불러봤어", "default", "voice-session")
        self.assertEqual(answer, payload["answer"])
        self.assertFalse(keep_listening)
        server.return_value.assistant_respond.assert_called_once_with(
            "그냥 불러봤어", user_id="default", history=[], session_id="voice-session", voice=True)


if __name__ == "__main__":
    unittest.main()
