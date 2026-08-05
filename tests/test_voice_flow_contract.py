from __future__ import annotations

import unittest
from unittest.mock import patch

from tests.test_support import ensure_test_import_paths


ensure_test_import_paths()

from wake_word_listener import WakeWordListener  # noqa: E402


class VoiceFlowContractTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
