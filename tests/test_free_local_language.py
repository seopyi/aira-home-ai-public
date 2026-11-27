from __future__ import annotations

from datetime import datetime, timedelta
import json
import os
import unittest
from unittest.mock import MagicMock, patch

from tests.test_support import temporary_sqlite_database
from apps.server import assistant_service as service, local_actions as actions, local_language as language
from apps.server import schedule_commands as calendar, usage_service
from aria_core import ai_policy, local_ai
from aria_core.db.calendar import add_event, add_task, get_event, list_events, list_tasks, update_event


class FreeLocalLanguageTests(unittest.TestCase):
    def setUp(self):
        for store in (actions._pending, actions._recent_tasks, calendar._recent, calendar._pending, calendar._undo,
                      service._session_pending, service._pending_schedule_decision):
            store.clear()
            self.addCleanup(store.clear)
        usage_service._SCHEMA_READY = False
        self.addCleanup(setattr, usage_service, "_SCHEMA_READY", False)
        for target in (service, actions, language, calendar):
            mock = patch.object(target, "now_local", return_value=datetime(2026, 10, 3, 14))
            mock.start(); self.addCleanup(mock.stop)

    def event(self, title="도서관", user="default", day=4, hour=9):
        start = datetime(2026, 10, day, hour)
        return add_event(user, title, start.isoformat(), (start + timedelta(minutes=90)).isoformat())

    def handle(self, text, intent, subject="", user="default", reply=""):
        with patch.object(actions, "interpret", return_value=language.Proposal(intent, subject, reply)):
            return actions.handle(text, user)

    def test_explicit_task_list_removal_keeps_named_and_spoken_number_choices(self):
        for choice in ("이불 세탁", "두번째꺼", "2"):
            with self.subTest(choice=choice), temporary_sqlite_database(), patch.object(actions, "interpret", side_effect=AssertionError("literal removal needed a model")):
                add_task("default", "수건 세탁")
                add_task("default", "이불 세탁")
                add_task("guest", "이불 세탁")
                intent, _, changed = actions.handle("세탁할 일은 목록에서 내려 줘", "default")
                self.assertEqual(intent, "local_select")
                self.assertFalse(changed)
                self.assertTrue(actions.handle_pending(choice, "default")[2])
                self.assertEqual([row["title"] for row in list_tasks(user_id="default")], ["수건 세탁"])
                self.assertEqual(len(list_tasks(user_id="guest")), 1)

    def test_yes_is_a_confirmation_and_never_a_guess_at_the_fourth_candidate(self):
        with temporary_sqlite_database():
            for index in range(4):
                add_task("default", f"세탁 {index+1}")
            actions.handle("세탁할 일은 목록에서 내려 줘", "default")
            self.assertFalse(actions.handle_pending("네", "default")[2])
            self.assertEqual(len(list_tasks()), 4)
            self.assertTrue(actions.handle_pending("네 번째 거", "default")[2])
            self.assertEqual(len(list_tasks()), 3)

    def test_paid_flags_keys_and_explicit_overrides_cannot_enable_cloud(self):
        with temporary_sqlite_database(), patch.dict(os.environ, {"ARIA_ALLOW_PAID_AI": "true", "OPENAI_API_KEY": "fake", "LOCAL_LLM_CHAT_MODEL": ""}), patch.object(service, "OpenAI") as api:
            self.assertFalse(ai_policy.paid_ai_allowed())
            self.assertIsNone(service._chat_backend(allow_paid_override=True, force_paid=True)[0])
            self.assertIsNone(service._openai_fallback_backend(allow_paid_override=True)[0])
            self.assertEqual(service.respond_to_user_text("온라인 AI로 답해줘: 일정 지워줘")["intent"], "paid_ai_blocked")
            api.assert_not_called()

    def test_remote_url_credentials_and_cloud_models_are_rejected(self):
        for url in ("https://api.openai.com/v1", "http://10.0.0.1:11434", "http://127.0.0.1.evil.test", "http://x:y@localhost:11434", "http://localhost:11434?url=bad"):
            with self.subTest(url=url), self.assertRaises(ValueError): ai_policy.require_local_url(url)
        for model in ("qwen-cloud", "vendor/cloud", "../local", ""):
            with self.subTest(model=model), self.assertRaises(ValueError): ai_policy.require_local_model(model)

    def test_cost_status_uses_policy_without_loading_a_model(self):
        with temporary_sqlite_database(), patch.object(actions, "interpret", side_effect=AssertionError("status must be immediate")):
            result = service.respond_to_user_text("아리아 너 지금 유료 AI 써?")
            self.assertEqual(result["intent"], "free_ai_status")
            self.assertIn("0원", result["answer"])
            self.assertFalse(result["mutated"])

    def test_local_transport_disables_proxies_and_redirects(self):
        with patch.object(local_ai.urllib.request, "build_opener") as opener:
            opener.return_value.open.return_value.__enter__.return_value.read.return_value = b'{}'
            local_ai.request("/api/version")
            handlers = opener.call_args.args
            self.assertEqual(handlers[0].proxies, {})
            self.assertIsInstance(handlers[1], local_ai._NoRedirect)
            self.assertIsNone(handlers[1].redirect_request(None, None, 302, "", {}, "https://api.openai.com"))

    def test_cloud_alias_is_rejected_before_generation(self):
        with patch.dict(os.environ, {"LOCAL_LLM_CHAT_MODEL": "friendly-local-name"}), patch.object(local_ai, "request", return_value={"remote_host": "cloud"}) as request:
            with self.assertRaises(ValueError): local_ai.generate([])
            request.assert_called_once_with("/api/show", {"model": "friendly-local-name"}, timeout=2)

    def test_model_subject_must_come_from_current_user_words(self):
        payload = {"message": {"content": json.dumps({"intent": "event_delete", "subject": "병원", "reply": ""})}}
        with temporary_sqlite_database(), patch.object(language, "model_name", return_value="local"), patch.object(language, "generate", return_value=payload):
            self.event()
            with self.assertRaises(ValueError): language.interpret("도서관 가는 거 없던 걸로 해", "default")

    def test_personal_context_contains_only_current_owner(self):
        payload = {"message": {"content": '{"intent":"chat","subject":"","reply":"알겠어요."}'}}
        with temporary_sqlite_database(), patch.object(language, "model_name", return_value="local"), patch.object(language, "generate", return_value=payload) as generate:
            self.event("주인 일정")
            self.event("다른 사람 비밀", user="guest")
            language.interpret("안녕", "default")
            context = generate.call_args.args[0][1]["content"]
            self.assertIn("주인 일정", context)
            self.assertNotIn("다른 사람 비밀", context)

    def test_semantic_add_confirms_and_uses_original_date_and_time(self):
        with temporary_sqlite_database():
            result = self.handle("내일 오전 9시에 도서관 가야 해 기억해 둘래", "event_add", "도서관")
            self.assertFalse(result[2]); self.assertEqual(list_events(), [])
            result = actions.handle_pending("응", "default")
            self.assertTrue(result[2]); event = list_events()[0]
            self.assertEqual(event["title"], "도서관")
            self.assertEqual(event["start_at"], "2026-10-04T09:00:00")

    def test_time_missing_asks_and_follows_up_across_voice_sessions(self):
        with temporary_sqlite_database(), patch.object(service, "ensure_proactive_alarms", return_value={}):
            result = self.handle("내일 도서관 가야 되니까 기억해 둬", "event_add", "도서관")
            self.assertFalse(result[2]); self.assertEqual(list_events(), [])
            result = service.respond_to_user_text("오전 9시", session_id="new-voice-session")
            self.assertTrue(result["mutated"], result)
            self.assertEqual(list_events()[0]["start_at"], "2026-10-04T09:00:00")

    def test_free_form_service_route_overrides_wrong_keyword_mutations(self):
        cases = (("내일 아홉 시쯤 도서관 가야 돼. 기억해 둘래?", "event_add", "도서관"),
                 ("치과 가는 건 없던 걸로 해", "event_delete", "치과"),
                 ("세탁은 끝냈으니까 체크해 둬", "task_done", "세탁"),
                 ("택배 보내야 되는 것도 할일 목록에 같이 올려 둬", "task_add", "택배"))
        for text, intent, subject in cases:
            with self.subTest(text=text), temporary_sqlite_database(), patch.dict(os.environ, {"LOCAL_LLM_CHAT_MODEL": "configured-local-model"}), patch.object(actions, "interpret", return_value=language.Proposal(intent, subject)):
                self.event("치과"); add_task("default", "세탁")
                result = service.respond_to_user_text(text)
                self.assertEqual(result["intent"], "local_confirm", result)
                self.assertFalse(result["mutated"])
                actions.clear_pending("default")

    def test_service_model_failure_never_mutates_or_uses_cloud(self):
        with temporary_sqlite_database(), patch.dict(os.environ, {"LOCAL_LLM_CHAT_MODEL": "configured-local-model"}), patch.object(actions, "interpret", side_effect=TimeoutError), patch.object(service, "OpenAI") as api:
            result = service.respond_to_user_text("내일 도서관 가야 돼. 기억해 둘래?")
            self.assertEqual(result["intent"], "local_unavailable", result)
            self.assertFalse(result["mutated"])
            self.assertEqual(list_events(), []); self.assertEqual(list_tasks(), [])
            api.assert_not_called()

    def test_semantic_delete_confirms_preserves_other_owner_and_undo(self):
        with temporary_sqlite_database():
            event = self.event(); other = self.event(user="guest")
            self.assertFalse(self.handle("도서관 가는 건 없던 걸로 해", "event_delete", "도서관")[2])
            self.assertTrue(actions.handle_pending("응", "default")[2])
            self.assertIsNone(get_event(event)); self.assertIsNotNone(get_event(other))
            self.assertTrue(self.handle("아까 지운 거 다시 살려", "undo")[2])
            self.assertEqual(len(list_events()), 1)

    def test_undo_words_reach_calendar_before_the_memo_parser(self):
        for phrase in ("방금 지운 거 다시 살려 줘", "취소한 일정 원상태로 돌려 줘"):
            with self.subTest(phrase=phrase), temporary_sqlite_database():
                self.event()
                self.assertTrue(service.respond_to_user_text("도서관 일정 지워줘")["mutated"])
                self.assertEqual(list_events(), [])
                result = service.respond_to_user_text(phrase)
                self.assertEqual(result["intent"], "schedule_undo", result)
                self.assertTrue(result["mutated"])
                self.assertEqual(len(list_events()), 1)

    def test_semantic_update_preserves_day_and_duration(self):
        with temporary_sqlite_database():
            event = self.event()
            self.handle("도서관은 오후 3시가 낫겠어", "event_update", "도서관")
            self.assertTrue(actions.handle_pending("응", "default")[2])
            updated = get_event(event)
            self.assertEqual(updated["start_at"], "2026-10-04T15:00:00")
            self.assertEqual(updated["end_at"], "2026-10-04T16:30:00")

    def test_semantic_task_complete_delete_and_add_are_verified(self):
        with temporary_sqlite_database():
            for action in ("task_done", "task_delete"):
                add_task("default", "세탁")
                guest = add_task("guest", "세탁")
                self.handle("세탁은 끝났으니 체크해 둬", action, "세탁")
                self.assertTrue(actions.handle_pending("응", "default")[2])
                self.assertEqual(list_tasks(), [])
                self.assertTrue(any(row["id"] == guest for row in list_tasks(user_id="guest")))
            self.handle("우유 사는 것도 할일에 넣어 줘", "task_add", "우유")
            self.assertTrue(actions.handle_pending("응", "default")[2])
            self.assertEqual(list_tasks()[0]["title"], "우유")

    def test_copied_title_clause_drops_conversation_filler(self):
        with temporary_sqlite_database():
            result = self.handle("택배 보내야 되는 것도 할일 목록에 같이 올려 둬", "task_add", "택배 보내야 되는 것")
            self.assertIn("'택배'", result[1])
            self.assertTrue(actions.handle_pending("응", "default")[2])
            self.assertEqual(list_tasks()[0]["title"], "택배")

    def test_ambiguous_tasks_need_selection_and_can_use_new_session(self):
        with temporary_sqlite_database():
            first = add_task("default", "세탁 수건"); add_task("default", "세탁 이불")
            self.assertEqual(self.handle("세탁은 끝났어", "task_done", "세탁")[0], "local_select")
            self.assertFalse(actions.handle_pending("응", "default")[2])
            self.assertTrue(service.respond_to_user_text("첫 번째 거", session_id="other")["mutated"])
            self.assertFalse(any(t["id"] == first for t in list_tasks()))

    def test_confirmation_revalidates_mobile_changes_and_user_scope(self):
        with temporary_sqlite_database():
            event = self.event()
            self.handle("도서관 가는 건 없던 걸로 해", "event_delete", "도서관")
            self.assertIsNone(actions.handle_pending("응", "guest"))
            update_event(event, title="변경된 일정")
            result = actions.handle_pending("응", "default")
            self.assertFalse(result[2]); self.assertIsNotNone(get_event(event))

    def test_new_topic_cancels_confirmation(self):
        with temporary_sqlite_database():
            event = self.event()
            self.handle("도서관 가는 건 없던 걸로 해", "event_delete", "도서관")
            self.assertIsNone(actions.handle_pending("오늘 날씨 어때", "default"))
            self.assertIsNone(actions.handle_pending("응", "default")); self.assertIsNotNone(get_event(event))

    def test_noop_chat_cannot_claim_it_saved_something(self):
        with temporary_sqlite_database():
            result = self.handle("그냥 생각 중이야", "chat", reply="일정을 추가했어요.")
            self.assertFalse(result[2]); self.assertIn("변경한 항목은 없어요", result[1])
            self.assertEqual(list_events(), [])

    def test_negative_requests_do_not_mutate_even_with_fast_parser(self):
        with temporary_sqlite_database():
            for text in ("내일 오전 9시 도서관 일정 추가하지 마", "도서관 일정 삭제하지 마", "세탁 할일 완료하지 마", "도서관 일정 지우지 마"):
                result = service.respond_to_user_text(text)
                self.assertFalse(result["mutated"]); self.assertEqual(result["intent"], "action_cancelled")
            self.assertEqual(list_events(), [])

    def test_hypothetical_and_quoted_delete_never_execute(self):
        with temporary_sqlite_database():
            event = self.event()
            for text in ("도서관 약속 없애는 게 좋을까 고민 중이야", "도서관 일정 지워줘라고 하면 되는 거야?", "도서관 일정 취소할 수 있어? 설명만"):
                result = service.respond_to_user_text(text)
                self.assertFalse(result["mutated"], result)
                self.assertIsNotNone(get_event(event))

    def test_expired_confirmation_does_not_execute(self):
        with temporary_sqlite_database():
            self.event()
            self.handle("도서관 가는 건 없던 걸로 해", "event_delete", "도서관")
            actions._pending["default"]["expires"] = 0
            self.assertIsNone(actions.handle_pending("응", "default"))
            self.assertEqual(len(list_events()), 1)

    def test_usage_records_local_tokens_with_zero_cost(self):
        with temporary_sqlite_database():
            usage_service.log_gpt_usage(user_id="default", feature="local_language", model="qwen3.5:4b", input_tokens=900, output_tokens=120, is_local=True)
            row = usage_service.get_usage_dashboard_data()["recent"][0]
            self.assertEqual(row["call_type"], "llm_local"); self.assertEqual(row["krw"], 0)

    def test_failed_local_speech_never_uses_supplied_cloud_client(self):
        import tts_client
        with patch.object(tts_client, "USE_LOCAL_TTS", False), patch("local_tts.speak", return_value=False), patch("aria_core.home_audio.home_audio_allowed",return_value=True):
            cloud = MagicMock()
            with self.assertRaises(RuntimeError): tts_client.speak_tts(cloud, "테스트")
            cloud.audio.speech.create.assert_not_called()


if __name__ == "__main__":
    unittest.main()
