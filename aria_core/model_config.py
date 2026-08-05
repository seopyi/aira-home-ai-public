"""Environment-backed defaults needed by shared model usage accounting."""

from __future__ import annotations

import os


def _env_str(name: str, default: str) -> str:
    value = os.getenv(name, "").strip()
    return value or default


def _env_float(name: str, default: float) -> float:
    value = os.getenv(name, "").strip()
    if not value:
        return default
    try:
        return float(value)
    except ValueError:
        return default


WHISPER_MODEL = _env_str("WHISPER_MODEL", "whisper-1")
GPT_MODEL = _env_str("GPT_MODEL", "gpt-4o-mini")
TTS_MODEL = _env_str("TTS_MODEL", "tts-1")
LOCAL_STT_MODEL = _env_str("LOCAL_STT_MODEL", "small")
LOCAL_TTS_VOICE = _env_str("LOCAL_TTS_VOICE", "ko-KR-SunHiNeural")

GPT4O_MINI_INPUT_USD_PER_1K = 0.00015
GPT4O_MINI_OUTPUT_USD_PER_1K = 0.00060
WHISPER1_USD_PER_MIN = 0.006
TTS1_USD_PER_1K_CHAR = 0.015
USD_TO_KRW = _env_float("USD_TO_KRW", 1400.0)
