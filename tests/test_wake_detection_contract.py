from __future__ import annotations

from types import SimpleNamespace
import threading
import unittest
from unittest.mock import patch
from io import StringIO

import numpy as np
from tests.test_support import ensure_test_import_paths

ensure_test_import_paths()
from wake_word_listener import WakeWordListener
from desktop_platform import poll_console_command
import local_stt
import wake_word_listener


class WakeDetectionTests(unittest.TestCase):
    def test_apple_silicon_wake_reuses_local_command_model_without_cpu_reload(self):
        listener = WakeWordListener(lambda *_: None)
        with (
            patch.object(wake_word_listener, "WAKE_STT_BACKEND", "auto"),
            patch.object(local_stt, "_use_mlx", return_value=True),
            patch.object(local_stt, "_transcribe_mlx", return_value="아리아") as mlx,
            patch.object(local_stt, "_get_model") as cpu,
        ):
            model = listener._get_model()
            self.assertIs(listener._get_model(), model)
            segments, _ = model.transcribe(np.zeros(3200), language="ko", beam_size=3)
        self.assertEqual(segments[0].text, "아리아")
        mlx.assert_called_once()
        self.assertEqual(mlx.call_args.kwargs["initial_prompt"], "")
        cpu.assert_not_called()

    def test_mlx_error_recovers_with_local_cpu_model(self):
        audio = np.zeros(3200)
        model = wake_word_listener._SharedLocalWakeModel()
        with (
            patch.object(local_stt, "_transcribe_mlx", return_value=None),
            patch.object(local_stt, "_get_model") as cpu,
        ):
            cpu.return_value.transcribe.return_value = ([SimpleNamespace(text="아리아")], None)
            segments, _ = model.transcribe(audio, language="ko", beam_size=3)
        self.assertEqual(segments[0].text, "아리아")
        cpu.return_value.transcribe.assert_called_once_with(audio, language="ko", beam_size=3)

    def test_quiet_voiced_call_is_amplified_without_lifting_sparse_clicks_into_speech(self):
        listener = WakeWordListener(lambda *_: None)
        samples = np.arange(16000, dtype=np.float32)
        speech = (.004 * np.sin(samples * .1)).astype(np.float32)
        prepared = listener._prepare_audio(speech)
        self.assertTrue(listener._looks_like_speech(prepared, 16000))
        click = np.zeros(3200, dtype=np.float32)
        click[1000] = .004
        self.assertFalse(listener._looks_like_speech(listener._prepare_audio(click), 16000))

    def test_call_aliases_and_command_tail(self):
        listener = WakeWordListener(lambda *_: None)
        for text in ("아리아", "아리야", "아리아야", "헤이 아리아", "아 리 아", "hey aria"):
            with self.subTest(text=text):
                self.assertIsNotNone(listener._match_keyword(text)[0])
        alias, command = listener._extract_command_after_keyword("아리아야 내일 일정 알려줘")
        self.assertEqual(alias, "아리아야")
        self.assertEqual(command, "내일 일정 알려줘")

    def test_unrelated_similar_names_and_quoted_mentions_do_not_wake(self):
        listener = WakeWordListener(lambda *_: None)
        for text in ("마리아", "마리아 오늘 일정 알려줘", "말이야", "감사합니다", "이 노래 제목은 아리아 오늘 재생해줘", "maria hello"):
            with self.subTest(text=text):
                self.assertIsNone(listener._match_keyword(text)[0])
                self.assertIsNone(listener._extract_command_after_keyword(text)[0])

    def _process(self, gate):
        captured = []
        event = threading.Event()
        listener = WakeWordListener(lambda *_: None, verify_speaker=gate)
        def dispatch(payload):
            captured.append(payload)
            event.set()
        listener._dispatch_wake = dispatch
        model = SimpleNamespace(transcribe=lambda *_args, **_kwargs: ([SimpleNamespace(text="아리아 내일 일정 알려줘")], None))
        audio = (0.15 * np.sin(np.arange(16000) * 0.1)).astype(np.float32)
        frames = [(audio[i:i + 320] * 32767).astype(np.int16).tobytes() for i in range(0, len(audio), 320)]
        with patch.object(listener, "_looks_like_speech", return_value=True):
            listener._process_speech(model, frames, sample_rate=16000)
        event.wait(0.1)
        return captured

    def test_verified_speaker_identity_and_command_are_forwarded(self):
        payloads = self._process(lambda *_: {"accepted": True, "user_id": "owner"})
        self.assertEqual(len(payloads), 1)
        self.assertEqual(payloads[0]["speaker_user_id"], "owner")
        self.assertEqual(payloads[0]["command_text"], "내일 일정 알려줘")

    def test_rejected_speaker_or_auth_error_never_wakes(self):
        self.assertEqual(self._process(lambda *_: False), [])
        def broken(*_):
            raise RuntimeError("speaker encoder unavailable")
        self.assertEqual(self._process(broken), [])

    def test_failed_model_is_never_reported_as_ready(self):
        listener = WakeWordListener(lambda *_: None)
        with patch.object(listener, "_get_model", return_value=None):
            listener.start()
            listener._thread.join(timeout=1)
        self.assertFalse(listener.is_ready)
        self.assertFalse(listener.is_running)
        self.assertIn("모델", listener.error)

    def test_failed_microphone_is_never_reported_as_ready(self):
        listener = WakeWordListener(lambda *_: None)
        with patch.object(listener, "_get_model", return_value=object()), patch("wake_word_listener.choose_input_stream_config", side_effect=RuntimeError("no input device")):
            listener.start()
            listener._thread.join(timeout=1)
        self.assertFalse(listener.is_ready)
        self.assertFalse(listener.is_running)
        self.assertIn("마이크", listener.error)

    def test_background_stdin_eof_is_not_an_enter_command(self):
        with patch("sys.platform", "darwin"), patch("sys.stdin", StringIO("")), patch("select.select", return_value=([object()], [], [])):
            self.assertIsNone(poll_console_command())


if __name__ == "__main__":
    unittest.main()
