"""Exercise the real voice loop with scripted STT/recording and no physical IO."""
from contextlib import ExitStack
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np
import soundfile as sf

from tests.test_support import ensure_test_import_paths

ensure_test_import_paths()
import voice_assistant as voice
from wake_word_listener import WakeWordListener


class VoiceTurnIntegrationTests(unittest.TestCase):
    def run_voice(self, transcripts, *, carried=None, spoken=None, access="off", profiles=None, home="home"):
        asked, captures, acknowledgements = [], [], []
        payload = {"text": "아리아", "match_score": 1.0}
        if carried:
            payload["command_text"] = carried
            payload["command_audio"] = np.ones(16000, dtype=np.float32)
            if profiles:
                payload["speaker_user_id"] = "owner"

        class Listener:
            is_ready = True
            is_running = False
            error = None

            def __init__(self, on_wake, **_kwargs):
                self.on_wake = on_wake
                self.triggered = False

            def start(self):
                self.is_running = True
                if not self.triggered:
                    self.triggered = True
                    self.on_wake(payload)

            def stop(self):
                self.is_running = False

            def pause(self, **_kwargs):
                pass

            def resume(self, **_kwargs):
                pass

        def respond(_client, history, text, **kwargs):
            asked.append(text)
            if kwargs.get("on_sentence"):
                kwargs["on_sentence"]("확인했어요.")
            return "확인했어요.", history

        with tempfile.TemporaryDirectory(prefix="aria-voice-loop-test-") as folder, ExitStack() as stack:
            pending = iter(enumerate(transcripts))
            texts = {}

            def record(**kwargs):
                captures.append(kwargs)
                index, text = next(pending, (0, None))
                if text is None:
                    return None
                path = Path(folder) / f"turn-{index}.wav"
                sf.write(path, np.zeros(16000, dtype=np.float32), 16000)
                texts[path] = text
                return path

            patches = [
                patch.object(voice, "_client_needs_openai_api", return_value=(False, [])),
                patch.object(voice, "ARIA_ALLOW_PAID_AI", False),
                patch.object(voice, "USE_REMOTE_SERVER", False),
                patch.object(voice, "VOICE_ACCESS_MODE", access),
                patch("local_tts.use_offline_voice"),
                patch.object(voice, "USE_LOCAL_STT", False),
                patch.object(voice, "ENABLE_PROACTIVE_ALERTS", False),
                patch.object(voice, "ENABLE_AUTONOMOUS_TRIGGERS", False),
                patch.object(voice, "TTS_ENABLED", spoken is not None),
                patch.object(voice, "FULL_DUPLEX", False),
                patch.object(voice, "speak_tts", side_effect=lambda _client, text, **_: spoken.append(text)),
                patch.object(voice.sd, "stop"),
                patch.object(voice, "_print_startup_banner"),
                patch.object(voice, "prepare_wake_ack"),
                patch.object(voice, "_acknowledge_wake", side_effect=lambda: acknowledgements.append(True)),
                patch.object(voice, "load_history", return_value=[]),
                patch.object(voice, "record_audio_vad", side_effect=record),
                patch.object(voice, "transcribe_with_whisper", side_effect=lambda _client, path, **_kwargs: texts[path]),
                patch.object(voice, "_refine_wake_command", return_value=carried),
                patch.object(voice, "get_gpt_response_streaming", side_effect=respond),
                patch.object(voice, "get_gpt_response", side_effect=respond),
                patch.object(voice, "poll_console_command", side_effect=[None, "q"]),
                patch.object(voice, "print"),
                patch("config.FOLLOW_UP_WINDOW_SEC", 6),
                patch("init_db.init_db"),
                patch("voice_profiles.VoiceProfileManager", return_value=profiles or SimpleNamespace(
                    has_profiles=False, owner_user_id="owner", refresh_registration=lambda: None)),
                patch("wake_word_listener.WakeWordListener", Listener),
                patch("aria_core.home_audio.home_audio_allowed", return_value=True),
                patch.object(voice, "home_audio_status", return_value=home),
                patch("db.usage_log.new_session_id", return_value="scripted-voice-loop"),
            ]
            for mocked in patches:
                stack.enter_context(mocked)
            voice.main()
        return asked, captures, acknowledgements

    def test_owner_mode_without_profile_gives_setup_prompt_and_never_dispatches(self):
        spoken = []
        asked, captures, _ = self.run_voice(["오늘 일정 알려줘"], access="owner",
                                            carried="할 일 추가해", spoken=spoken)
        self.assertFalse(asked)
        self.assertFalse(captures)
        self.assertEqual(len(spoken), 1)
        self.assertIn("등록", spoken[0])

    def test_away_or_unknown_home_state_stays_quiet_even_before_enrollment(self):
        for status in ("away", "unavailable"):
            spoken = []
            asked, captures, acknowledgements = self.run_voice(["내일 일정 알려줘"], access="owner",
                                                              spoken=spoken, home=status)
            self.assertEqual((asked, captures, acknowledgements, spoken), ([], [], [], []))

    def test_another_speaker_cannot_continue_an_owners_command(self):
        profiles = Mock(has_profiles=True, owner_user_id="owner")
        profiles.list_users.return_value = [{"user_id": "owner", "name": "주인"}]
        profiles.identify_detailed.side_effect = [
            SimpleNamespace(accepted=True, user_id="owner"),
            SimpleNamespace(accepted=False, similarity=0.4, window_ratio=0.2, snr_db=25),
        ]
        asked, _, _ = self.run_voice(["우유 사기 할 일 추가해"], carried="오늘 일정 알려줘",
                                     access="owner", profiles=profiles)
        self.assertEqual(asked, ["오늘 일정 알려줘"])
        for call in profiles.identify_detailed.call_args_list:
            self.assertEqual(call.kwargs["required_user_id"], "owner")

    def test_failed_speaker_match_blocks_inline_and_followup_capture(self):
        profiles = Mock(has_profiles=True, owner_user_id="owner")
        profiles.list_users.return_value = [{"user_id": "owner", "name": "주인"}]
        profiles.identify_detailed.return_value = SimpleNamespace(accepted=False, similarity=0.5,
                                                                window_ratio=0.2, snr_db=25)
        asked, captures, _ = self.run_voice(["지금 몇 시야"], access="owner",
                                            carried="오늘 일정 알려줘", profiles=profiles)
        self.assertEqual(asked, [])
        self.assertEqual(len(captures), 1)
        self.assertEqual(profiles.identify_detailed.call_count, 2)
        profiles.reinforce.assert_not_called()

    def test_initial_silence_or_empty_transcription_prompts_once(self):
        for missed in (None, ""):
            with self.subTest(missed=missed):
                spoken = []
                asked, captures, _ = self.run_voice([missed, None, "내일 일정 알려줘"], spoken=spoken)
                self.assertFalse(asked)
                self.assertEqual(len(captures), 2)
                self.assertEqual(len(spoken), 1)
                self.assertEqual(captures[0]["no_speech_timeout"], 5)

    def test_one_character_replies_and_spoken_choices_are_valid(self):
        for text in ("응", "응.", "네", "네!", "예", "어", "켜", "꺼", "1", "2", "0"):
            with self.subTest(text=text):
                self.assertTrue(voice._is_valid_user_text(text))
        for text in ("", "ㄱ", "ㅋ", "?", "a", "ㅋ."):
            with self.subTest(noise=text):
                self.assertFalse(voice._is_valid_user_text(text))

    def test_short_confirmation_reaches_the_assistant_during_followup(self):
        asked, captures, _ = self.run_voice(["내일 일정 알려줘", "응.", None])
        self.assertEqual(asked, ["내일 일정 알려줘", "응."])
        self.assertEqual(captures[1]["no_speech_timeout"], 6)

    def test_combined_wake_command_keeps_the_followup_window_open(self):
        asked, captures, acknowledgements = self.run_voice(["남은 할일 알려줘", None], carried="내일 일정 알려줘")
        self.assertEqual(asked, ["내일 일정 알려줘", "남은 할일 알려줘"])
        self.assertEqual(captures[0].get("no_speech_timeout"), 6)
        self.assertEqual(len(acknowledgements), 1)

    def test_calling_the_name_again_replies_with_chime_and_keeps_listening(self):
        asked, _, acknowledgements = self.run_voice(["아리아.", "내일 일정 알려줘", None])
        self.assertEqual(asked, ["내일 일정 알려줘"])
        self.assertEqual(len(acknowledgements), 2)

    def test_cancel_ends_followup_without_consuming_another_command(self):
        asked, captures, _ = self.run_voice(["내일 일정 알려줘", "취소", "우유 사기 할일 추가해줘"])
        self.assertEqual(asked, ["내일 일정 알려줘", "취소"])
        self.assertEqual(len(captures), 2)

    def test_quiet_turns_keep_server_processing_but_never_speak_or_listen_again(self):
        for phrase in ("아니야 조용히", "대답하지 마", "오늘 할 일로 책 반납 추가해줘. 대답은 하지 마"):
            with self.subTest(phrase=phrase):
                spoken = []
                asked, captures, _ = self.run_voice([phrase, "응"], spoken=spoken)
                self.assertEqual(asked, [phrase])
                self.assertEqual(spoken, [])
                self.assertEqual(len(captures), 1)

    def test_questions_and_quotes_reach_the_server_without_becoming_actions(self):
        for phrase in ("내가 지금 일어났어?", '"내일 오전 9시에 병원 일정 등록해줘"', '"취소"', '"내 목소리 등록해줘"', "내 목소리 등록하지 마", "목소리 등록하는 방법 알려줘"):
            with self.subTest(phrase=phrase):
                asked, _, _ = self.run_voice([phrase, None])
                self.assertEqual(asked, [phrase])

    def test_polite_call_prefix_keeps_its_command_and_does_not_match_other_names(self):
        listener = WakeWordListener(lambda *_: None)
        for phrase in ("헤이 요 아리아", "저기 아리아", "어 아리아"):
            with self.subTest(phrase=phrase):
                self.assertIsNotNone(listener._match_keyword(phrase)[0])
                self.assertIsNone(listener._extract_command_after_keyword(phrase)[1])
                self.assertEqual(listener._extract_command_after_keyword(phrase + " 내일 일정 알려줘")[1], "내일 일정 알려줘")
        for phrase in ("마리아", "말이야", "아리아드네", "Ariadne", "미안 아리아드네", "그 사람이 아리아라고 불렀어", "hey maria"):
            with self.subTest(distractor=phrase):
                self.assertIsNone(listener._match_keyword(phrase)[0])


if __name__ == "__main__":
    unittest.main()
