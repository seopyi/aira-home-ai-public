from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from tests.test_support import ensure_test_import_paths

ensure_test_import_paths()
import local_stt
import remote_server_client
from aria_core import local_ai


class MemoryLatencyTests(unittest.TestCase):
    def test_assistant_waits_for_local_generation_with_legacy_short_timeout(self):
        client = remote_server_client.RemoteServerClient("http://127.0.0.1:8000", timeout=5)
        with patch.object(remote_server_client, "urlopen") as opening:
            opening.return_value.__enter__.return_value.read.return_value = b'{}'
            client.assistant_respond("안녕", request_id="stable-id")
            self.assertEqual(opening.call_args.kwargs["timeout"], 30)
            self.assertIn(b'stable-id', opening.call_args.args[0].data)
            opening.assert_called_once()
            client.health()
            self.assertEqual(opening.call_args.kwargs["timeout"], 5)

    def test_longer_explicit_assistant_timeout_is_preserved(self):
        client = remote_server_client.RemoteServerClient("http://127.0.0.1:8000", timeout=60)
        with patch.object(remote_server_client, "urlopen") as opening:
            opening.return_value.__enter__.return_value.read.return_value = b'{}'
            client.assistant_respond("안녕")
            self.assertEqual(opening.call_args.kwargs["timeout"], 60)

    def test_idle_model_has_finite_default_and_preserves_generation_quality(self):
        with patch.dict(os.environ, {"LOCAL_LLM_CHAT_MODEL": "qwen3.5:4b", "LOCAL_LLM_KEEP_ALIVE": ""}), \
                patch.object(local_ai, "request", side_effect=[{}, {"message": {"content": "{}"}}]) as request:
            local_ai.generate([], {"type": "object"})
            payload = request.call_args.args[1]
            self.assertEqual(payload["keep_alive"], "2m")
            self.assertEqual(payload["model"], "qwen3.5:4b")
            self.assertEqual(payload["options"]["num_ctx"], 4096)
            self.assertEqual(payload["format"], {"type": "object"})
        with patch.dict(os.environ, {"LOCAL_LLM_KEEP_ALIVE": "10m"}):
            self.assertEqual(local_ai.keep_alive(), "10m")

    def test_mlx_freed_tensor_cache_is_bounded_without_limiting_active_memory(self):
        try:
            import mlx.core as mx
            import mlx_whisper
        except ImportError:
            self.skipTest("MLX is optional outside Apple Silicon")
        with patch.object(mx, "set_cache_limit") as cache_limit, \
                patch.object(mlx_whisper, "transcribe", return_value={"text": "아리아 오늘 일정 알려줘"}) as transcribe, \
                patch.object(local_stt, "_MLX_CACHE_LIMIT_MB", 128), \
                patch.object(local_stt, "_MLX_STT_MODEL", "/private/local-model"):
            self.assertEqual(local_stt._transcribe_mlx([], "ko"), "아리아 오늘 일정 알려줘")
            cache_limit.assert_called_once_with(128 * 1024 * 1024)
            self.assertEqual(transcribe.call_args.kwargs["path_or_hf_repo"], "/private/local-model")


if __name__ == "__main__":
    unittest.main()
