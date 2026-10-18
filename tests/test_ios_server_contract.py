from __future__ import annotations

import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from tests.test_support import ensure_test_import_paths, temporary_sqlite_database


ensure_test_import_paths()

from apps.server import assistant_service  # noqa: E402
from aria_core.db import chat_history, qa_cache  # noqa: E402
from aria_core.db import user_memory as canonical_user_memory  # noqa: E402
from db.user_memory import fetch_memories, save_memory  # noqa: E402


class IOSServerContractTests(unittest.TestCase):
    def test_memory_list_contains_stable_id(self) -> None:
        with temporary_sqlite_database():
            self.assertEqual(save_memory.__module__, canonical_user_memory.__name__)
            save_memory("ios-user", "fact", "테스트 키/한글", "테스트 값")
            rows = fetch_memories("ios-user")

        self.assertEqual(len(rows), 1)
        self.assertIsInstance(rows[0].get("id"), str)
        self.assertEqual(rows[0]["key"], "테스트 키/한글")

    def test_stream_fast_path_skips_general_chat(self) -> None:
        seen: dict[str, object] = {}

        def fake_respond(text: str, **kwargs):
            seen.update(kwargs)
            return {"handled": True, "intent": "now_time", "answer": "빠른 응답"}

        with patch.object(assistant_service, "respond_to_user_text", side_effect=fake_respond):
            events = list(assistant_service.stream_assistant_response("몇 시야?", user_id="ios-user"))

        self.assertIs(seen.get("_skip_general_chat"), True)
        self.assertTrue(any("빠른 응답" in event for event in events))
        self.assertEqual(events[-1], "data: [DONE]\n\n")

    def test_stream_hides_split_memory_markers_and_calls_openai_once(self) -> None:
        class FakeCompletions:
            calls = 0

            def create(self, **kwargs):
                type(self).calls += 1
                parts = ["안녕하세요. <!", "-- MEMORY:fact|이름|진 ", "-->끝."]
                return [
                    SimpleNamespace(
                        choices=[SimpleNamespace(delta=SimpleNamespace(content=part))]
                    )
                    for part in parts
                ]

        class FakeOpenAI:
            def __init__(self, api_key: str):
                self.chat = SimpleNamespace(completions=FakeCompletions())

        with (
            patch.object(assistant_service, "respond_to_user_text", return_value={"handled": False}),
            patch.object(qa_cache, "find_cached", return_value=None),
            patch.object(assistant_service, "_chat_backend", return_value=(FakeOpenAI("ollama"), "local-test-model", True)),
            patch.object(assistant_service, "_build_server_general_prompt", return_value="prompt"),
            patch.object(chat_history, "save_turn"),
            patch.object(qa_cache, "save_qa"),
            patch.object(
                assistant_service,
                "_parse_save_marker",
                side_effect=lambda value: (value, None),
            ),
            patch.object(
                assistant_service,
                "_parse_memory_markers",
                side_effect=lambda value, user_id: value,
            ),
            patch.dict(
                os.environ,
                {"OPENAI_API_KEY": "test-key", "ARIA_ALLOW_PAID_AI": "true"},
            ),
        ):
            events = list(
                assistant_service.stream_assistant_response("테스트", user_id="ios-user")
            )

        visible = ""
        for event in events:
            if not event.startswith("data: {"):
                continue
            visible += json.loads(event[6:]).get("delta", "")

        self.assertEqual(visible, "안녕하세요. 끝.")
        self.assertEqual(FakeCompletions.calls, 1)

    def test_stream_returns_readable_error_without_model_configuration(self) -> None:
        with (
            patch.object(assistant_service, "respond_to_user_text", return_value={"handled": False}),
            patch.object(qa_cache, "find_cached", return_value=None),
            patch.dict(
                os.environ,
                {"OPENAI_API_KEY": "", "ARIA_ALLOW_PAID_AI": "false"},
            ),
        ):
            events = list(
                assistant_service.stream_assistant_response("일반 대화", user_id="ios-user")
            )

        payloads = [json.loads(event[6:]) for event in events if event.startswith("data: {")]
        self.assertTrue(payloads)
        self.assertIn("설정", payloads[0].get("error", ""))


if __name__ == "__main__":
    unittest.main()
