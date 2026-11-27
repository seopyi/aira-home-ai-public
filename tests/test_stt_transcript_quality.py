from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch, Mock

import numpy as np

from tests.test_support import ensure_test_import_paths

ensure_test_import_paths()
import local_stt


class STTTranscriptQualityTests(unittest.TestCase):
    def test_wake_can_decode_without_a_trigger_prompt_while_commands_keep_the_default(self):
        modules = self._mlx_modules("아리야", speech=True)
        transcribe = Mock(return_value={"text": "아리야", "segments": []})
        modules["mlx_whisper"].transcribe = transcribe
        with patch.dict("sys.modules", modules):
            local_stt._transcribe_mlx(np.zeros(16000), "ko", initial_prompt="")
            self.assertEqual(transcribe.call_args.kwargs["initial_prompt"], "")
            local_stt._transcribe_mlx(np.zeros(16000), "ko")
            self.assertEqual(transcribe.call_args.kwargs["initial_prompt"], "아리아.")

    def _mlx_modules(self, text: str, *, speech: bool):
        result = {
            "text": text,
            "segments": [{
                "no_speech_prob": 0.02 if speech else 0.95,
                "avg_logprob": -0.1 if speech else -1.3,
            }],
        }
        core = SimpleNamespace(set_cache_limit=lambda *_: None)
        model = SimpleNamespace(transcribe=lambda *_args, **_kwargs: result)
        return {"mlx_whisper": model, "mlx": SimpleNamespace(core=core), "mlx.core": core}

    def test_mlx_keeps_spoken_thanks_and_rejects_low_confidence_nonspeech(self):
        audio = np.ones(16000, dtype=np.float32) * 0.02
        for text in ("감사합니다.", "고맙습니다."):
            for speech in (True, False):
                with self.subTest(text=text, speech=speech), patch.dict(
                    "sys.modules", self._mlx_modules(text, speech=speech),
                ):
                    expected = text if speech else ""
                    self.assertEqual(local_stt._transcribe_mlx(audio, "ko"), expected)

    def test_mlx_still_rejects_subtitle_boilerplate(self):
        text = "시청해 주셔서 감사합니다."
        with patch.dict("sys.modules", self._mlx_modules(text, speech=True)):
            self.assertEqual(local_stt._transcribe_mlx(np.zeros(16000), "ko"), "")

    def test_cpu_backend_keeps_spoken_thanks(self):
        audio = np.ones(16000, dtype=np.float32) * 0.02
        info = SimpleNamespace(language="ko", language_probability=1.0)
        for text in ("감사합니다.", "고맙습니다."):
            model = SimpleNamespace(transcribe=lambda *_args, **_kwargs: ([SimpleNamespace(text=text)], info))
            with (
                self.subTest(text=text),
                patch("local_stt.sf.read", return_value=(audio, 16000)),
                patch("local_stt._has_voice_frames", return_value=True),
                patch("local_stt._prepare_audio", return_value=audio),
                patch("local_stt._use_mlx", return_value=False),
                patch("local_stt._get_model", return_value=model),
            ):
                self.assertEqual(local_stt.transcribe(Path("unused.wav")), text)


if __name__ == "__main__":
    unittest.main()
