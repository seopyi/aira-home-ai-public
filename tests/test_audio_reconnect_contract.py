from __future__ import annotations

import threading
import queue
import unittest
from unittest.mock import patch

import numpy as np

from tests.test_support import ensure_test_import_paths

ensure_test_import_paths()
import audio_input
import local_tts
import wake_word_listener
from wake_word_listener import WakeWordListener


class FakeInputStream:
    def __init__(self, *, active=True, on_enter=None):
        self.active = active
        self.on_enter = on_enter
        self.closed = False

    def __enter__(self):
        if self.on_enter:
            self.on_enter()
        return self

    def __exit__(self, *_args):
        self.closed = True


class AudioReconnectTests(unittest.TestCase):
    def setUp(self):
        mock=patch("aria_core.home_audio.home_audio_allowed",return_value=True)
        mock.start();self.addCleanup(mock.stop)

    def test_reconnected_named_microphone_is_found_after_stale_empty_inventory(self):
        listener = WakeWordListener(lambda *_: None)
        inventory = []
        connected = [
            {"name": "Other microphone", "max_input_channels": 1, "default_samplerate": 48000},
            {"name": "Anker PowerConf", "max_input_channels": 1, "default_samplerate": 16000},
        ]
        stream = FakeInputStream()
        with (
            patch.object(listener, "_get_model", return_value=object()),
            patch.object(wake_word_listener, "INPUT_DEVICE", "Anker PowerConf"),
            patch.object(audio_input.sd, "query_devices", side_effect=lambda: inventory),
            patch.object(audio_input.sd, "check_input_settings"),
            patch.object(audio_input.sd, "_initialized", 1),
            patch.object(audio_input.sd, "stop"),
            patch.object(audio_input.sd, "_terminate"),
            patch.object(audio_input.sd, "_initialize", side_effect=lambda: inventory.extend(connected)) as initialize,
            patch.object(wake_word_listener.sd, "InputStream", return_value=stream) as open_stream,
        ):
            listener.start()
            listener._thread.join(timeout=1)
            self.assertFalse(listener.is_ready)
            self.assertIn("입력", listener.error)
            open_stream.assert_not_called()
            listener.start()
            try:
                self.assertTrue(listener._ready.wait(timeout=1))
                self.assertTrue(listener.is_ready)
                self.assertIsNone(listener.error)
                self.assertFalse(listener._needs_audio_refresh)
                self.assertEqual(open_stream.call_args.kwargs["device"], 1)
                self.assertFalse(audio_input.refresh_audio_devices())
            finally:
                listener.stop()
        initialize.assert_called_once()
        self.assertTrue(stream.closed)

    def test_inactive_stream_clears_readiness_and_requests_refresh(self):
        listener = WakeWordListener(lambda *_: None)
        stream = FakeInputStream(active=False)
        config = audio_input.InputStreamConfig(1, 16000, 1, "Anker PowerConf")
        with (
            patch.object(listener, "_get_model", return_value=object()),
            patch.object(wake_word_listener, "choose_input_stream_config", return_value=config),
            patch.object(wake_word_listener.sd, "InputStream", return_value=stream),
        ):
            listener.start()
            listener._thread.join(timeout=1)
        self.assertFalse(listener.is_running)
        self.assertFalse(listener.is_ready)
        self.assertIn("끊겨", listener.error)
        self.assertTrue(listener._needs_audio_refresh)
        self.assertTrue(stream.closed)

    def test_active_stream_with_no_callbacks_is_recovered_instead_of_waiting_forever(self):
        listener = WakeWordListener(lambda *_: None)
        config = audio_input.InputStreamConfig(1, 16000, 1, "Anker PowerConf")
        stream = FakeInputStream()
        with (
            patch.object(listener, "_get_model", return_value=object()),
            patch.object(wake_word_listener, "choose_input_stream_config", return_value=config),
            patch.object(wake_word_listener.sd, "InputStream", return_value=stream),
            patch.object(wake_word_listener.time, "monotonic", side_effect=[100.0, 106.0]),
        ):
            listener.start()
            listener._thread.join(timeout=1)
        self.assertFalse(listener.is_ready)
        self.assertIn("5초", listener.error)
        self.assertTrue(listener._needs_audio_refresh)
        self.assertTrue(stream.closed)

    def test_silent_audio_callbacks_keep_the_microphone_healthy(self):
        listener = WakeWordListener(lambda *_: None)
        config = audio_input.InputStreamConfig(1, 16000, 1, "Anker PowerConf")
        def open_stream(**kwargs):
            return FakeInputStream(on_enter=lambda: kwargs["callback"](np.zeros((320, 1)), 320, None, None))
        def consume_silent_frame(**_kwargs):
            if _kwargs.get("block") is False:
                raise queue.Empty
            listener._running = False
            return np.zeros(320, dtype=np.int16).tobytes()
        with (
            patch.object(listener, "_get_model", return_value=object()),
            patch.object(wake_word_listener, "choose_input_stream_config", return_value=config),
            patch.object(wake_word_listener.sd, "InputStream", side_effect=open_stream),
            patch.object(wake_word_listener.time, "monotonic", side_effect=[100.0, 110.0, 110.1]),
            patch.object(listener._audio_queue, "get", side_effect=consume_silent_frame),
        ):
            listener.start()
            listener._thread.join(timeout=1)
        self.assertIsNone(listener.error)
        self.assertFalse(listener._needs_audio_refresh)

    def test_refresh_waits_until_tts_playback_has_finished(self):
        playing = threading.Event()
        finish = threading.Event()
        def play(*_args, **_kwargs):
            playing.set()
            finish.wait(timeout=2)
        with (
            patch.object(audio_input.sd, "query_devices", return_value={"name": "Anker PowerConf", "default_samplerate": 16000}),
            patch.object(audio_input.sd, "check_output_settings"),
            patch.object(audio_input.sd, "play", side_effect=play),
            patch.object(audio_input.sd, "_initialized", 1),
            patch.object(audio_input.sd, "stop") as stop,
            patch.object(audio_input.sd, "_terminate") as terminate,
            patch.object(audio_input.sd, "_initialize") as initialize,
        ):
            thread = threading.Thread(target=local_tts._play_pcm, args=(np.zeros(320), 16000, "Anker PowerConf"))
            thread.start()
            try:
                self.assertTrue(playing.wait(timeout=1))
                self.assertFalse(audio_input.refresh_audio_devices())
                stop.assert_not_called()
                terminate.assert_not_called()
                initialize.assert_not_called()
                listener = WakeWordListener(lambda *_: None)
                listener.error = "마이크 연결 실패"
                listener._needs_audio_refresh = True
                listener.start()
                self.assertFalse(listener.is_running)
                self.assertEqual(listener.error, "마이크 연결 실패")
            finally:
                finish.set()
                thread.join(timeout=1)
            self.assertTrue(audio_input.refresh_audio_devices())
        stop.assert_called_once()
        terminate.assert_called_once()
        initialize.assert_called_once()

    def test_failed_reinitialization_can_retry_without_terminating_uninitialized_audio(self):
        attempts = []
        def terminate():
            audio_input.sd._initialized = 0
        def initialize():
            attempts.append(True)
            if len(attempts) == 1:
                raise RuntimeError("temporary CoreAudio failure")
            audio_input.sd._initialized = 1
        with (
            patch.object(audio_input.sd, "_initialized", 1),
            patch.object(audio_input.sd, "stop") as stop,
            patch.object(audio_input.sd, "_terminate", side_effect=terminate) as terminate_mock,
            patch.object(audio_input.sd, "_initialize", side_effect=initialize),
        ):
            self.assertFalse(audio_input.refresh_audio_devices())
            self.assertTrue(audio_input.refresh_audio_devices())
        self.assertEqual(len(attempts), 2)
        stop.assert_called_once()
        terminate_mock.assert_called_once()

    def test_failed_recording_releases_session_before_the_next_refresh(self):
        with (
            patch.object(audio_input.sd, "_initialized", 1),
            patch.object(audio_input.sd, "stop"),
            patch.object(audio_input.sd, "_terminate"),
            patch.object(audio_input.sd, "_initialize"),
        ):
            with self.assertRaises(RuntimeError):
                with audio_input.audio_device_session():
                    with audio_input.audio_device_session():
                        self.assertFalse(audio_input.refresh_audio_devices())
                        raise RuntimeError("device removed")
            self.assertTrue(audio_input.refresh_audio_devices())

    def test_disconnected_tts_output_refreshes_then_resolves_the_named_speaker_again(self):
        with (
            patch.object(audio_input.sd, "query_devices", side_effect=[RuntimeError("device removed"), {"name": "Anker PowerConf", "default_samplerate": 16000}]) as query,
            patch.object(audio_input.sd, "check_output_settings"),
            patch.object(audio_input.sd, "play") as play,
            patch.object(local_tts, "refresh_audio_devices", return_value=True) as refresh,
        ):
            self.assertTrue(local_tts._play_pcm(np.zeros(2205), 22050, "Anker PowerConf"))
        self.assertEqual(query.call_args_list[0].args, ("Anker PowerConf", "output"))
        self.assertEqual(query.call_args_list[1].args, ("Anker PowerConf", "output"))
        refresh.assert_called_once()
        self.assertEqual(play.call_args.args[1], 16000)
        self.assertEqual(play.call_args.kwargs["device"], "Anker PowerConf")


if __name__ == "__main__":
    unittest.main()
