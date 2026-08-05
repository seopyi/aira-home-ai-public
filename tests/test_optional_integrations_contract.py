from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aria_core.integrations import music, price, tapo
from aria_core.text import stt_corrections
from tests.test_support import ensure_test_import_paths


ensure_test_import_paths()


class OptionalIntegrationsContractTests(unittest.TestCase):
    def test_desktop_modules_reuse_canonical_functions(self) -> None:
        desktop_stt = importlib.import_module("stt_corrections")
        desktop_price = importlib.import_module("price_checker")
        desktop_tapo = importlib.import_module("tapo_controller")
        desktop_music = importlib.import_module("music_player")

        self.assertIs(desktop_stt.correct_stt_text, stt_corrections.correct_stt_text)
        self.assertIs(desktop_price.get_lowest_price, price.get_lowest_price)
        self.assertIs(desktop_tapo.get_controller, tapo.get_controller)
        self.assertIs(desktop_music.play, music.play)

    def test_stt_user_corrections_use_explicit_path(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            corrections_path = Path(temp_dir) / "corrections.json"
            corrections_path.write_text(
                json.dumps({"phrases": {"alpha beta": "replacement"}}),
                encoding="utf-8",
            )
            with patch.dict(os.environ, {"STT_CORRECTIONS_PATH": str(corrections_path)}):
                stt_corrections._USER_CORRECTIONS_CACHE = (None, {"phrases": {}, "words": {}})
                self.assertEqual(stt_corrections.correct_stt_text("alpha beta"), "replacement")

    def test_optional_integrations_are_safe_when_unconfigured(self) -> None:
        with patch.dict(os.environ, {"NAVER_CLIENT_ID": "", "NAVER_CLIENT_SECRET": "", "TAPO_EMAIL": "", "TAPO_PASSWORD": ""}, clear=False):
            self.assertFalse(price.is_configured())
            self.assertIsNone(price.get_lowest_price("keyboard"))
            controller = tapo.TapoController()
            self.assertFalse(controller.is_available)

    def test_music_asset_defaults_preserve_pc_directory(self) -> None:
        normalized = str(music._PC_ASSET_DIR).replace("\\", "/")
        self.assertTrue(normalized.endswith("apps/pc-assistant"))

    def test_music_play_does_not_start_process_when_lookup_fails(self) -> None:
        with (
            patch.object(music, "_search_video_id", return_value=None),
            patch.object(music, "_ytdlp_audio_url", return_value=None),
            patch.object(music.subprocess, "Popen") as popen,
        ):
            ok, _ = music.play("missing song")
        self.assertFalse(ok)
        popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
