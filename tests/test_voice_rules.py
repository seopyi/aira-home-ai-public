"""Exercise the desktop voice endpoint with the web chat models configured."""
from contextlib import ExitStack
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from tests.test_support import temporary_sqlite_database
from apps.server.main import app
from aria_core import local_ai
from aria_core.db.calendar import list_tasks


class VoiceRuleTests(unittest.TestCase):
    def test_voice_turns_use_rules_and_restore_web_chat_configuration(self):
        with temporary_sqlite_database(), ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, {"LOCAL_LLM_CHAT_MODEL": "configured",
                                                        "LOCAL_LLM_CONVERSATION_MODEL": "configured"}))
            client = TestClient(app)
            stack.callback(client.close)
            forbidden = [stack.enter_context(patch(target, side_effect=AssertionError(target))) for target in (
                "aria_core.local_ai.request", "apps.server.assistant_service._ollama_alive",
                "apps.server.nlp.intent_classifier.classify_ml", "apps.server.nlp.semantic_router.get_router",
            )]

            def ask(text, request_id=None):
                payload = {"user_text": text, "user_id": "voice-test"}
                if request_id:
                    payload["request_id"] = request_id
                response = client.post("/server/assistant/voice", json=payload)
                self.assertEqual(response.status_code, 200)
                return response.json()

            self.assertIn("시", ask("지금 몇 시야")["answer"])
            added = ask("우유 사기 할 일 추가해줘", "task-once")
            self.assertTrue(added["mutated"], added)
            self.assertTrue(ask("우유 사기 할 일 추가해줘", "task-once")["replayed"])
            self.assertEqual(len(list_tasks(user_id="voice-test")), 1)
            self.assertFalse(ask("블랙홀에 대해 설명해줘")["mutated"])
            self.assertTrue(ask("취소")["end_conversation"])
            for method in forbidden:
                method.assert_not_called()
            self.assertEqual(local_ai.model_name(), "configured")
