from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from tests.test_support import temporary_sqlite_database
from aria_core.text.conversation import conversation_control
from aria_core.db.calendar import add_task, list_events, list_tasks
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

    def test_real_commands_corrections_and_quoted_phrases_are_not_dismissals(self):
        for text in ("아니 오전 10시로", "도서관 일정 취소해줘", "삭제하지 말고 오후 3시로 옮겨줘",
                     "엄마는 안 불렀어", "안 불렀어라고 말했는데 왜 그랬어", "내일 오전 9시에 깨워줘",
                     "그냥 우유 사기 할일 추가해줘", "노래 듣고 있어", "내가 너 부른 거 맞아"):
            with self.subTest(text=text):
                self.assertIsNone(conversation_control(text))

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
            "응? 안 불렀어", user_id="guest", history=[], session_id="voice-session")


if __name__ == "__main__":
    unittest.main()
