from __future__ import annotations

import threading
import unittest
from unittest.mock import patch

import numpy as np

from tests.test_support import ensure_test_import_paths

ensure_test_import_paths()
import local_tts
import desktop_platform
from desktop_platform import play_wake_ack, prepare_wake_ack


class LocalTTSRuntimeTests(unittest.TestCase):
    def setUp(self):
        desktop_platform._wake_ack_pcm.cache_clear()
        self.addCleanup(desktop_platform._wake_ack_pcm.cache_clear)
        mock=patch("aria_core.home_audio.home_audio_allowed",return_value=True)
        mock.start();self.addCleanup(mock.stop)

    def test_explicit_macos_engine_never_contacts_edge_tts(self):
        audio = np.zeros(2205, dtype=np.float32)
        with (
            patch.object(local_tts, "LOCAL_TTS_ENGINE", "macos"),
            patch.object(local_tts, "_synth_macos_pcm", return_value=(audio, 22050)),
            patch.object(local_tts, "_play_pcm", return_value=True) as playback,
            patch.object(local_tts, "_edge_tts_bytes", side_effect=AssertionError("network TTS used")),
        ):
            self.assertTrue(local_tts.speak("네?", output_device="Anker PowerConf"))
            pcm, rate = local_tts.synth_pcm("안녕하세요")
        playback.assert_called_once_with(audio, 22050, "Anker PowerConf")
        self.assertIs(pcm, audio)
        self.assertEqual(rate, 22050)

    def test_bluetooth_playback_preserves_pitch_and_duration_at_16khz(self):
        audio = np.sin(2 * np.pi * 440 * np.arange(2205) / 22050).astype(np.float32)
        with (
            patch("sounddevice.query_devices", return_value={"default_samplerate": 16000, "name": "Anker PowerConf"}),
            patch("sounddevice.check_output_settings"),
            patch("sounddevice.play") as playback,
        ):
            self.assertTrue(local_tts._play_pcm(audio, 22050, "Anker PowerConf"))
        samples, rate = playback.call_args.args
        self.assertEqual(rate, 16000)
        self.assertEqual(len(samples), 1600)
        expected = np.sin(2 * np.pi * 440 * np.arange(1600) / 16000)
        np.testing.assert_allclose(samples, expected, atol=0.003)
        self.assertEqual(playback.call_args.kwargs, {"device": "Anker PowerConf", "blocking": True})
        self.assertFalse(local_tts._PLAYBACK_ACTIVE.is_set())

    def test_ack_finishes_in_calling_thread_before_recording_can_start(self):
        called_from = []
        with (
            patch.object(local_tts, "synth_pcm", return_value=(np.zeros(1600), 16000)),
            patch.object(local_tts, "_play_pcm", side_effect=lambda *_args, **_kwargs: called_from.append(threading.get_ident()) or True),
        ):
            play_wake_ack("tts", "네?", output_device="Anker PowerConf")
        self.assertEqual(called_from, [threading.get_ident()])

    def test_failed_ack_uses_beep_fallback(self):
        with patch.object(local_tts, "synth_pcm", return_value=None), patch("desktop_platform.play_beep") as beep:
            play_wake_ack("tts", "네?", output_device="Anker PowerConf")
        beep.assert_called_once_with(output_device="Anker PowerConf")

    def test_wake_speech_is_prepared_once_and_reused_without_synthesis_at_call_time(self):
        audio = np.ones(3200, dtype=np.float32)
        with (
            patch.object(local_tts, "synth_pcm", return_value=(audio, 16000)) as synth,
            patch.object(local_tts, "_play_pcm", return_value=True) as playback,
        ):
            prepare_wake_ack("tts", "네?", local_tts_voice="test-voice")
            for _ in range(3):
                play_wake_ack("tts", "네?", local_tts_voice="test-voice", output_device="Anker PowerConf")
        synth.assert_called_once_with("네?", voice="test-voice", timeout=3.0)
        self.assertEqual(playback.call_count, 3)
        for call in playback.call_args_list:
            self.assertIs(call.args[0], audio)
            self.assertEqual(call.args[1:], (16000, "Anker PowerConf"))

    def test_failed_preparation_does_not_block_later_calls_with_synthesis_retries(self):
        with (
            patch.object(local_tts, "synth_pcm", return_value=None) as synth,
            patch("desktop_platform.play_beep") as beep,
        ):
            prepare_wake_ack("tts", "네?")
            play_wake_ack("tts", "네?", output_device="Anker PowerConf")
            play_wake_ack("tts", "네?", output_device="Anker PowerConf")
        synth.assert_called_once()
        self.assertEqual(beep.call_count, 2)

    def test_daemon_beep_plays_real_audio_to_selected_speaker(self):
        with (
            patch("desktop_platform.sys.platform", "darwin"),
            patch.object(local_tts, "_play_pcm", return_value=True) as playback,
            patch("desktop_platform._terminal_bell") as bell,
        ):
            play_wake_ack("beep", None, output_device="Anker PowerConf")
        pcm, rate, device = playback.call_args.args
        self.assertEqual(device, "Anker PowerConf")
        self.assertEqual(rate, 16000)
        self.assertAlmostEqual(len(pcm) / rate, .16)
        self.assertGreater(float(np.max(np.abs(pcm))), .15)
        self.assertAlmostEqual(float(pcm[-1]), 0)
        bell.assert_not_called()


if __name__ == "__main__":
    unittest.main()
