from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from tests.test_support import ensure_test_import_paths, temporary_sqlite_database


ensure_test_import_paths()

from apps.server import assistant_service  # noqa: E402
from aria_core.db.calendar import get_today_water_count, get_today_weight_logs  # noqa: E402
from aria_core.db.lifelog import get_journal  # noqa: E402
from aria_core.db.sleep_log import get_open_session  # noqa: E402


class LocalFirstContractTests(unittest.TestCase):
    def test_paid_backend_is_disabled_by_default_even_with_api_key(self) -> None:
        with (
            patch.dict(
                os.environ,
                {
                    "OPENAI_API_KEY": "configured-but-disabled",
                    "ARIA_ALLOW_PAID_AI": "false",
                    "LOCAL_LLM_CHAT_MODEL": "",
                },
            ),
            patch.object(assistant_service, "OpenAI") as openai,
        ):
            client, model, is_local = assistant_service._chat_backend()

        self.assertIsNone(client)
        self.assertEqual(model, "")
        self.assertFalse(is_local)
        openai.assert_not_called()

    def test_explicit_paid_backend_override_is_opt_in_for_one_request(self) -> None:
        fake_client = object()
        with (
            patch.dict(
                os.environ,
                {
                    "OPENAI_API_KEY": "test-key",
                    "ARIA_ALLOW_PAID_AI": "false",
                    "LOCAL_LLM_CHAT_MODEL": "",
                },
            ),
            patch.object(assistant_service, "OpenAI", return_value=fake_client) as openai,
        ):
            client, model, is_local = assistant_service._chat_backend(
                allow_paid_override=True,
                force_paid=True,
            )

        self.assertIs(client, fake_client)
        self.assertTrue(model)
        self.assertFalse(is_local)
        openai.assert_called_once_with(api_key="test-key")

    def test_explicit_paid_phrase_routes_only_the_remaining_prompt(self) -> None:
        with temporary_sqlite_database(), patch.object(
            assistant_service,
            "_handle_general_chat",
            return_value=("온라인 답변", False),
        ) as chat:
            result = assistant_service.respond_to_user_text(
                "온라인 AI로 답해줘: 아주 짧게 설명해줘",
                user_id="local-first-user",
            )

        self.assertTrue(result["handled"])
        self.assertEqual(result["intent"], "explicit_paid_ai")
        self.assertEqual(result["answer"], "온라인 답변")
        self.assertEqual(chat.call_args.args[0], "아주 짧게 설명해줘")
        self.assertTrue(chat.call_args.kwargs["allow_paid_override"])
        self.assertTrue(chat.call_args.kwargs["force_paid"])

    def test_daily_lifelog_commands_are_local_and_persisted(self) -> None:
        user_id = "local-first-user"
        with temporary_sqlite_database(), patch.object(
            assistant_service,
            "_handle_general_chat",
            side_effect=AssertionError("daily lifelog must not call an LLM"),
        ):
            weight = assistant_service.respond_to_user_text(
                "몸무게 68.2kg 기록해줘",
                user_id=user_id,
            )
            water = assistant_service.respond_to_user_text(
                "물 한 잔 마셨어",
                user_id=user_id,
            )
            condition = assistant_service.respond_to_user_text(
                "오늘 컨디션 7점이야",
                user_id=user_id,
            )

            self.assertEqual(weight["intent"], "weight_record")
            self.assertEqual(water["intent"], "water_record")
            self.assertEqual(condition["intent"], "condition_manual")
            self.assertEqual(float(get_today_weight_logs(user_id)[0]["weight_kg"]), 68.2)
            self.assertEqual(get_today_water_count(user_id), 1)
            self.assertEqual(get_journal(user_id)["mood_score"], 7)

    def test_sleep_and_simple_talk_are_local(self) -> None:
        user_id = "local-first-user"
        with temporary_sqlite_database(), patch.object(
            assistant_service,
            "_handle_general_chat",
            side_effect=AssertionError("local rules must not call an LLM"),
        ):
            greeting = assistant_service.respond_to_user_text("안녕", user_id=user_id)
            sleeping = assistant_service.respond_to_user_text("자러 갈게", user_id=user_id)
            self.assertIsNotNone(get_open_session(user_id))
            waking = assistant_service.respond_to_user_text("방금 일어났어", user_id=user_id)

            self.assertEqual(greeting["intent"], "greeting")
            self.assertEqual(sleeping["intent"], "sleep_manual")
            self.assertEqual(waking["intent"], "sleep_manual")
            self.assertIsNone(get_open_session(user_id))


if __name__ == "__main__":
    unittest.main()
