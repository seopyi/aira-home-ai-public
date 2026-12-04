from __future__ import annotations

from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf

from tests.test_support import ensure_test_import_paths

ensure_test_import_paths()
import audio_enhancement
import local_stt
import voice_assistant
from wake_word_listener import WakeWordListener


class VoiceQualityTests(unittest.TestCase):
    def test_away_wake_confirmation_is_logged_as_skipped_without_playback(self):
        with patch("aria_core.home_audio.home_audio_allowed", return_value=False), patch.object(voice_assistant, "pause_media_for_wake") as pause, patch.object(voice_assistant, "play_wake_ack") as ack, self.assertLogs("assistant", level="INFO") as logs:
            self.assertFalse(voice_assistant._acknowledge_wake())
        pause.assert_not_called()
        ack.assert_not_called()
        self.assertTrue(any("skipped: home audio disabled" in line for line in logs.output))

    def test_wake_confirmation_reports_failed_audio_instead_of_completion(self):
        with patch("aria_core.home_audio.home_audio_allowed", return_value=True), patch.object(voice_assistant, "pause_media_for_wake"), patch.object(voice_assistant, "play_wake_ack", return_value=False), self.assertLogs("assistant", level="INFO") as logs:
            self.assertFalse(voice_assistant._acknowledge_wake())
        self.assertTrue(any("played=False" in line for line in logs.output))

    def test_wake_pauses_media_before_chime(self):
        played = []
        with (
            patch("aria_core.home_audio.home_audio_allowed", return_value=True),
            patch.object(voice_assistant, "pause_media_for_wake", side_effect=lambda: played.append("pause")),
            patch.object(voice_assistant, "play_wake_ack", side_effect=lambda *args, **kwargs: played.append("chime") or True),
        ):
            self.assertTrue(voice_assistant._acknowledge_wake())
        self.assertEqual(played, ["pause", "chime"])

    def test_repeated_model_setting_keeps_the_loaded_model(self):
        model = object()
        with patch.object(local_stt, "_MODEL_SIZE", "small"), patch.object(local_stt, "_MODEL", model):
            local_stt.set_model_size("small")
            local_stt.set_model_size("small")
            self.assertIs(local_stt._get_model(), model)
            local_stt.set_model_size("base")
            self.assertIsNone(local_stt._MODEL)

    def test_sparse_keyboard_click_is_rejected_but_quiet_speech_is_kept(self):
        click = np.zeros(320, dtype=np.float32)
        click[120:122] = 0.4
        speech = (0.008 * np.sin(2 * np.pi * 180 * np.arange(320) / 16000)).astype(np.float32)
        self.assertTrue(audio_enhancement.is_impulsive_noise(click))
        self.assertFalse(audio_enhancement.is_impulsive_noise(speech))
        self.assertFalse(audio_enhancement.is_impulsive_noise(np.zeros(320)))

    def test_click_suppression_preserves_surrounding_speech_and_input(self):
        speech = (0.02 * np.sin(2 * np.pi * 180 * np.arange(320) / 16000)).astype(np.float32)
        click = np.zeros(320, dtype=np.float32)
        click[120] = 0.5
        audio = np.concatenate([speech, click, speech])
        original = audio.copy()
        cleaned = audio_enhancement._suppress_clicks(audio, 16000)
        np.testing.assert_array_equal(cleaned[:320], speech)
        np.testing.assert_array_equal(cleaned[-320:], speech)
        np.testing.assert_array_equal(audio, original)
        self.assertLess(abs(cleaned[440]), abs(audio[440]) * 0.5)

    def test_loud_non_speech_does_not_keep_the_wake_segment_open(self):
        listener = WakeWordListener(lambda *_: None)
        listener._running = True
        speech = (0.05 * np.sin(np.arange(320) * 0.1)).astype(np.float32)
        noise = (0.10 * np.sin(np.arange(320) * 0.7)).astype(np.float32)
        frames = iter([(speech * 32767).astype(np.int16).tobytes()] * 12 + [(noise * 32767).astype(np.int16).tobytes()] * 30)
        def get_frame(**_kwargs):
            try:
                return next(frames)
            except StopIteration:
                listener._running = False
                return np.zeros(320, dtype=np.int16).tobytes()
        class Stream:
            active = True
            def __enter__(self):
                return self
            def __exit__(self, *_):
                return False
        with (
            patch.object(listener, "_get_model", return_value=object()),
            patch.object(listener._audio_queue, "get", side_effect=get_frame),
            patch.object(listener, "_process_speech") as process,
            patch("wake_word_listener.choose_input_stream_config", return_value=SimpleNamespace(device=0, device_name="test", samplerate=16000, channels=1)),
            patch("wake_word_listener.sd.InputStream", return_value=Stream()),
            patch("wake_word_listener.time.monotonic", return_value=0.0),
            patch("wake_word_listener.webrtcvad.Vad", return_value=SimpleNamespace(is_speech=lambda pcm, _rate: np.max(np.abs(np.frombuffer(pcm, dtype=np.int16))) < 2000)),
        ):
            listener._run()
        process.assert_called_once()
        self.assertLess(len(process.call_args.args[1]), 30)

    def _capture(self, frames, max_duration=4, *, silence_duration=0.75, semantic_enabled=False):
        now = [0.0]
        callback = [None]
        position = [0]

        class Stream:
            def __init__(self, **kwargs):
                callback[0] = kwargs["callback"]
            def __enter__(self):
                return self
            def __exit__(self, *_):
                return False

        def tick(_ms):
            now[0] += 0.02
            frame = frames[position[0]] if position[0] < len(frames) else np.zeros(320, dtype=np.float32)
            position[0] += 1
            callback[0](frame[:, None], 320, None, None)

        with ExitStack() as stack:
            stack.enter_context(patch("voice_assistant.time.time", side_effect=lambda: now[0]))
            stack.enter_context(patch("voice_assistant.sd.InputStream", Stream))
            stack.enter_context(patch("voice_assistant.sd.sleep", side_effect=tick))
            # Simulate a VAD that mistakes every click for speech.
            stack.enter_context(patch("voice_assistant.webrtcvad.Vad", return_value=SimpleNamespace(is_speech=lambda *_: True)))
            stack.enter_context(patch("voice_assistant.choose_input_stream_config", return_value=SimpleNamespace(device=0, samplerate=16000, channels=1)))
            stack.enter_context(patch("config.SEMANTIC_ENDPOINTING", semantic_enabled))
            stack.enter_context(patch("voice_assistant.COMMAND_MIN_SPEECH_SEC", 0.45))
            return voice_assistant.record_audio_vad(max_duration=max_duration, silence_duration=silence_duration), now[0]

    def test_clicks_alone_do_not_start_recording_or_create_a_wav(self):
        click = np.zeros(320, dtype=np.float32)
        click[120] = 0.4
        with patch("voice_assistant.sf.write") as write:
            path, _ = self._capture([click] * 150, max_duration=2)
        self.assertIsNone(path)
        write.assert_not_called()

    def test_typing_after_speech_does_not_delay_termination_and_raw_audio_is_saved(self):
        silence = np.zeros(320, dtype=np.float32)
        speech = (0.08 * np.sin(2 * np.pi * 180 * np.arange(320) / 16000)).astype(np.float32)
        click = silence.copy()
        click[120] = 0.4
        frames = [silence] * 50 + [speech] * 40 + [click] * 100
        with (
            tempfile.TemporaryDirectory() as temp_dir,
            patch("voice_assistant.tempfile.gettempdir", return_value=temp_dir),
            patch("voice_assistant._prepare_audio_for_stt", side_effect=AssertionError("recording must stay raw")),
        ):
            path, stopped_at = self._capture(frames)
            audio, rate = sf.read(path, dtype="float32")
        self.assertEqual(rate, 16000)
        self.assertLess(stopped_at, 3.3)
        self.assertLess(audio.size / rate, stopped_at - 0.7)
        self.assertAlmostEqual(float(audio.max()), 0.4, places=3)

    def test_brief_sustained_reply_ends_after_silence_instead_of_recording_to_cap(self):
        speech = (0.08 * np.sin(2 * np.pi * 180 * np.arange(320) / 16000)).astype(np.float32)
        with patch("voice_assistant.sf.write"):
            path, stopped_at = self._capture([speech] * 10, max_duration=18)
        self.assertIsNotNone(path)
        self.assertGreater(stopped_at, 1.3)
        self.assertLess(stopped_at, 2.0)

    def test_short_reply_still_preserves_a_natural_pause_before_more_speech(self):
        speech = (0.08 * np.sin(2 * np.pi * 180 * np.arange(320) / 16000)).astype(np.float32)
        silence = np.zeros(320, dtype=np.float32)
        with patch("voice_assistant.sf.write") as write:
            _, stopped_at = self._capture([speech] * 10 + [silence] * 45 + [speech] * 15)
        self.assertGreater(stopped_at, 2.6)
        self.assertLess(stopped_at, 3.0)
        self.assertGreater(len(write.call_args.args[1]), 320 * 70)

    def test_short_vad_tail_avoids_a_duplicate_cpu_endpoint_decode(self):
        speech = (0.08 * np.sin(2 * np.pi * 180 * np.arange(320) / 16000)).astype(np.float32)
        with (
            patch("voice_assistant.sf.write"),
            patch("local_stt.transcribe_array_quick") as probe,
            patch("config.ENDPOINT_EARLY_SILENCE_SEC", 0.9),
        ):
            path, stopped_at = self._capture([speech] * 40, silence_duration=1.2, semantic_enabled=True)
        self.assertIsNotNone(path)
        self.assertLess(stopped_at, 3.0)
        probe.assert_not_called()

    def test_long_pause_setting_still_uses_semantic_endpoint_for_a_complete_sentence(self):
        speech = (0.08 * np.sin(2 * np.pi * 180 * np.arange(320) / 16000)).astype(np.float32)

        class InlineProbe:
            def __init__(self, target, args, **_kwargs):
                self.run = lambda: target(*args)
            def start(self):
                self.run()

        with (
            patch("voice_assistant.sf.write"),
            patch("local_stt.transcribe_array_quick", return_value="오늘 일정 알려줘") as probe,
            patch("threading.Thread", InlineProbe),
            patch("config.ENDPOINT_EARLY_SILENCE_SEC", 0.9),
        ):
            path, stopped_at = self._capture([speech] * 40, silence_duration=2.2, semantic_enabled=True)
        self.assertIsNotNone(path)
        self.assertGreater(stopped_at, 1.6)
        self.assertLess(stopped_at, 2.0)
        probe.assert_called_once()

    def test_normal_stt_receives_a_single_cleanup_pass(self):
        audio = np.ones(16000, dtype=np.float32) * 0.04
        cleaned = audio * 0.5
        info = SimpleNamespace(language="ko", language_probability=1.0)
        model = SimpleNamespace(transcribe=lambda *_args, **_kwargs: ([SimpleNamespace(text="내일 일정 알려줘")], info))
        with (
            patch("local_stt.sf.read", return_value=(audio, 16000)),
            patch("local_stt._prepare_audio", return_value=cleaned) as cleanup,
            patch("local_stt._use_mlx", return_value=False),
            patch("local_stt._get_model", return_value=model),
            patch("local_stt._has_voice_frames", return_value=True),
        ):
            self.assertEqual(local_stt.transcribe(Path("unused.wav")), "내일 일정 알려줘")
        cleanup.assert_called_once_with(audio, 16000)

    def test_silence_and_typing_never_reach_the_speech_decoder(self):
        silence = np.zeros(48000, dtype=np.float32)
        clicks = silence.copy()
        for position in range(1000, 47000, 2500):
            clicks[position:position+2] = 0.35
        for audio in (silence, clicks):
            with self.subTest(typing=bool(audio.max())), patch("local_stt.sf.read", return_value=(audio, 16000)), patch("local_stt._transcribe_mlx") as decode:
                self.assertEqual(local_stt.transcribe(Path("unused.wav")), "")
                decode.assert_not_called()

    def test_model_repetition_and_weak_non_speech_are_discarded(self):
        for result in ({"text": "아리아, 일정, " + "할 일정, "*12},
                       {"text": "무관한 문장", "segments": [{"no_speech_prob": .95, "avg_logprob": -1.3}]}):
            model = SimpleNamespace(transcribe=lambda *_args, **_kwargs: result)
            core = SimpleNamespace(set_cache_limit=lambda *_: None)
            with patch.dict("sys.modules", {"mlx_whisper": model, "mlx": SimpleNamespace(core=core), "mlx.core": core}):
                self.assertEqual(local_stt._transcribe_mlx(np.zeros(16000, dtype=np.float32), "ko"), "")

    def test_short_genuine_reply_is_kept_by_confidence_filter(self):
        model = SimpleNamespace(transcribe=lambda *_args, **_kwargs: {"text": "응", "segments": [{"no_speech_prob": .9, "avg_logprob": -.1}]})
        core = SimpleNamespace(set_cache_limit=lambda *_: None)
        with patch.dict("sys.modules", {"mlx_whisper": model, "mlx": SimpleNamespace(core=core), "mlx.core": core}):
            self.assertEqual(local_stt._transcribe_mlx(np.ones(3200, dtype=np.float32)*.01, "ko"), "응")

    def test_captured_command_is_recognized_again_instead_of_using_wrong_wake_text(self):
        audio = (0.04 * np.sin(np.arange(16000) * 0.1)).astype(np.float32)
        payload = {"command_audio": audio, "command_text": "내일 오후 세 시", "match_score": 1.0}
        seen = []
        def recognize(_client, path, session_id=None):
            samples, rate = sf.read(path, dtype="float32")
            np.testing.assert_allclose(samples, audio, atol=0.00004)
            self.assertEqual(rate, 16000)
            seen.append(path)
            return "아리아 내일 오후 네 시에 장보기 추가해줘"
        with patch("voice_assistant.transcribe_with_whisper", side_effect=recognize):
            command = voice_assistant._refine_wake_command(None, payload)
        self.assertEqual(command, "내일 오후 네 시에 장보기 추가해줘")
        self.assertFalse(seen[0].exists())

    def test_missing_audio_or_empty_refinement_does_not_reuse_wrong_command(self):
        with patch("voice_assistant.transcribe_with_whisper", return_value="") as recognize:
            self.assertIsNone(voice_assistant._refine_wake_command(None, {"command_text": "엉뚱한 명령"}))
            recognize.assert_not_called()
            self.assertIsNone(voice_assistant._refine_wake_command(None, {"command_audio": np.zeros(16000)}))

    def test_failed_refinement_returns_to_live_capture_without_executing_wake_text(self):
        payload = {"command_audio": np.zeros(16000), "command_text": "엉뚱한 명령"}
        with patch("voice_assistant.transcribe_with_whisper", side_effect=RuntimeError("local model unavailable")):
            self.assertIsNone(voice_assistant._refine_wake_command(None, payload))

    def test_local_preload_never_uses_api_and_falls_back_to_cached_cpu_model(self):
        with (
            patch("local_stt._use_mlx", return_value=True),
            patch("local_stt._transcribe_mlx", return_value=None),
            patch("local_stt._get_model") as cpu_model,
        ):
            local_stt.preload()
        cpu_model.assert_called_once()


if __name__ == "__main__":
    unittest.main()
