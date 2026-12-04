from __future__ import annotations

import unittest
import threading
import tempfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
import sounddevice as sd

from tests.test_support import ensure_test_import_paths


ensure_test_import_paths()

from voice_assistant import _OWNER_ENROLL_TRIGGER, _assistant_answer, _wait_for_tts_playback, _wait_for_voice_result  # noqa: E402
from wake_word_listener import WakeWordListener  # noqa: E402
from voice_profiles import VoiceProfileManager, save_profiles  # noqa: E402


class VoiceFlowContractTests(unittest.TestCase):
    def test_running_listener_picks_up_registration_and_revocation(self):
        with (
            tempfile.TemporaryDirectory() as temp,
            patch("voice_profiles.PROFILES_PATH", Path(temp) / "profiles.pkl"),
            patch("voice_profiles.LEGACY_PATH", Path(temp) / "legacy.pkl"),
            patch.object(VoiceProfileManager, "_load_encoder", lambda manager: setattr(manager, "_encoder", object())),
        ):
            manager = VoiceProfileManager()
            self.assertFalse(manager.has_profiles)
            save_profiles({"owner": {"name": "주인"}})
            manager.refresh_registration()
            self.assertTrue(manager.has_profiles)
            save_profiles({})
            manager.refresh_registration()
            match = manager.identify_detailed(np.zeros(16000), required_user_id="owner")
            self.assertFalse(match.accepted)
            self.assertEqual(match.user_id, "unknown")

    def test_half_duplex_waits_for_playback_without_opening_a_monitor(self) -> None:
        finished = threading.Event()
        def play():
            threading.Event().wait(0.02)
            finished.set()
        thread = threading.Thread(target=play)
        with patch("voice_assistant.FULL_DUPLEX", False), patch("voice_assistant.sd.InputStream", side_effect=AssertionError("microphone opened during half-duplex playback")):
            thread.start()
            interrupted, audio = _wait_for_tts_playback(thread, lambda _thread: sd.InputStream())
        self.assertTrue(finished.is_set())
        self.assertFalse(interrupted)
        self.assertIsNone(audio)

    def test_unhandled_server_reason_is_in_client_log(self) -> None:
        payload = {"handled": False, "reason": "no_server_fast_rule", "parsed_intent": "query", "confidence": 1.0}
        with (
            patch("voice_assistant.USE_REMOTE_SERVER", True),
            patch("voice_assistant.RemoteServerClient") as server,
            self.assertLogs("assistant", level="WARNING") as logs,
        ):
            server.return_value.assistant_respond.return_value = payload
            _assistant_answer("일정이 뭔지 알려줄 수 있어", [], "default", None)
        self.assertIn("no_server_fast_rule", " ".join(logs.output))
        self.assertIn("parsed_intent=query", " ".join(logs.output))

    def test_full_duplex_keeps_explicit_barge_in_monitor(self) -> None:
        audio = np.ones(3200, dtype=np.float32)
        thread = object()
        with patch("voice_assistant.FULL_DUPLEX", True), patch("voice_assistant.sd.InputStream") as stream:
            stream.return_value = (True, audio)
            result = _wait_for_tts_playback(thread, lambda _thread: sd.InputStream())
        self.assertTrue(result[0])
        self.assertIs(result[1], audio)
        stream.assert_called_once()

    def test_interruption_discards_response_that_only_finishes_after_capture(self) -> None:
        spoken = []
        capture = np.ones(3200, dtype=np.float32)
        started = threading.Event()
        release = threading.Event()
        worker_finished = threading.Event()

        def fetch(cancelled):
            started.set()
            try:
                release.wait(2)
                if not cancelled():
                    spoken.append("late client action")
                return "늦은 답변"
            finally:
                worker_finished.set()

        def watch(_worker, *, during_playback, on_interrupt):
            self.assertFalse(during_playback)
            self.assertTrue(started.wait(2))
            on_interrupt()
            return True, capture

        result, audio = _wait_for_voice_result(fetch, watch)
        self.assertIsNone(result)
        self.assertIs(audio, capture)
        release.set()
        self.assertTrue(worker_finished.wait(2))
        self.assertEqual(spoken, [])

    def test_owner_enrollment_phrases_are_recognized(self) -> None:
        phrases = [
            "내 목소리 등록해줘",
            "제 음성을 기억해줘",
            "화자 등록 시작해줘",
            "목소리 학습할게",
        ]

        for phrase in phrases:
            with self.subTest(phrase=phrase):
                self.assertIsNotNone(_OWNER_ENROLL_TRIGGER.search(phrase))

    def test_pause_and_resume_drain_stale_audio(self) -> None:
        listener = WakeWordListener(lambda *_: None, cooldown=1.0)
        listener._audio_queue.put(b"stale")

        with patch("wake_word_listener.time.time", return_value=100.0):
            listener.pause(10.0)

        self.assertTrue(listener._audio_queue.empty())
        self.assertEqual(listener._paused_until, 110.0)

        listener._audio_queue.put(b"queued-during-command")
        with patch("wake_word_listener.time.time", return_value=200.0):
            listener.resume(cooldown=0.4)

        self.assertTrue(listener._audio_queue.empty())
        self.assertEqual(listener._paused_until, 200.4)
        self.assertEqual(listener._last_triggered_at, 199.4)

    def _speaker_manager(self, windows: list[float]) -> VoiceProfileManager:
        manager = VoiceProfileManager.__new__(VoiceProfileManager)
        manager._profiles = {
            "owner": {
                "name": "주인",
                "relation": "owner",
                "user_id": "owner",
                "embeddings": [[1.0, 0.0]],
                "mean_embedding": [1.0, 0.0],
                "num_samples": 1,
                "threshold": 0.80,
            },
            "other": {
                "name": "다른 사람",
                "relation": "guest",
                "user_id": "other",
                "embeddings": [[0.0, 1.0]],
                "mean_embedding": [0.0, 1.0],
                "num_samples": 1,
                "threshold": 0.80,
            },
        }
        manager._encoder = object()
        manager.verify_threshold = None
        manager.fast_threshold = 0.73
        manager.min_window_ratio = 0.55
        manager.window_seconds = 1.6
        manager.window_stride_seconds = 0.8
        manager.max_windows = 6
        manager.min_profile_margin = 0.025
        manager._embed = lambda audio, _sr: (
            np.asarray([1.0, 0.0], dtype=np.float32)
            if float(np.asarray(audio)[0]) >= 0
            else np.asarray([0.0, 1.0], dtype=np.float32)
        )
        manager._iter_windows = lambda _audio, _sr: (
            np.asarray([marker], dtype=np.float32) for marker in windows
        )
        return manager

    def test_owner_voice_passes_when_all_windows_are_consistent(self) -> None:
        manager = self._speaker_manager([1.0, 1.0, 1.0])

        match = manager.identify_detailed(
            np.ones(32000, dtype=np.float32),
            16000,
            required_user_id="owner",
        )

        self.assertTrue(match.accepted)
        self.assertEqual(match.user_id, "owner")
        self.assertEqual(match.window_ratio, 1.0)

    def test_mixed_media_voice_is_rejected_even_when_full_clip_matches_owner(self) -> None:
        manager = self._speaker_manager([1.0, -1.0, 1.0, -1.0])

        match = manager.identify_detailed(
            np.ones(64000, dtype=np.float32),
            16000,
            required_user_id="owner",
        )

        self.assertFalse(match.accepted)
        self.assertEqual(match.user_id, "unknown")
        self.assertEqual(match.window_ratio, 0.5)
        self.assertIn("not dominant", match.reason)

    def test_other_speaker_is_rejected_in_owner_only_mode(self) -> None:
        manager = self._speaker_manager([-1.0, -1.0, -1.0])

        match = manager.identify_detailed(
            -np.ones(32000, dtype=np.float32),
            16000,
            required_user_id="owner",
        )

        self.assertFalse(match.accepted)
        self.assertEqual(match.user_id, "unknown")


if __name__ == "__main__":
    unittest.main()
