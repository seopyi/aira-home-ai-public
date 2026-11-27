"""
Runtime configuration for the ARIA desktop voice assistant.

This file is intentionally simple and package-friendly:
- load environment files from the app folder first
- keep sane defaults for local desktop use
- allow EXE users to tweak common settings via `.env`
"""

from __future__ import annotations

import os
import sys

from dotenv import load_dotenv

from app_runtime import app_home, env_paths, project_root


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_str(name: str, default: str) -> str:
    raw = os.getenv(name)
    if raw is None:
        return default
    value = raw.strip()
    return value if value else default


def _env_audio_device(name: str, default):
    raw = os.getenv(name)
    if raw is None:
        return default

    value = raw.strip()
    if not value or value.lower() in {"none", "default"}:
        return None

    try:
        return int(value)
    except ValueError:
        return value


BASE_DIR = str(app_home())
PROJECT_ROOT = str(project_root())

for _env_path in env_paths():
    load_dotenv(_env_path)


IS_WINDOWS = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")
IS_RASPBERRY_PI = IS_LINUX


INPUT_DEVICE = _env_audio_device("INPUT_DEVICE", None)
OUTPUT_DEVICE = _env_audio_device("OUTPUT_DEVICE", None)

SAMPLE_RATE = _env_int("SAMPLE_RATE", 16000)
CHANNELS = _env_int("CHANNELS", 1)
RECORD_SECONDS = _env_int("RECORD_SECONDS", 5)
COMMAND_END_SILENCE_SEC = _env_float("COMMAND_END_SILENCE_SEC", 1.2)
COMMAND_MIN_SPEECH_SEC = _env_float("COMMAND_MIN_SPEECH_SEC", 0.55)
COMMAND_MAX_RECORD_SEC = _env_int("COMMAND_MAX_RECORD_SEC", 18)

WHISPER_MODEL = _env_str("WHISPER_MODEL", "whisper-1")
GPT_MODEL = _env_str("GPT_MODEL", "gpt-4o-mini")
TTS_MODEL = _env_str("TTS_MODEL", "tts-1")
TTS_VOICE = _env_str("TTS_VOICE", "nova")
TTS_SPEED = _env_float("TTS_SPEED", 0.92)

# ARIA is free-only, including explicit cloud requests and environment overrides.
from aria_core.ai_policy import paid_ai_allowed
ARIA_ALLOW_PAID_AI = paid_ai_allowed()

GPT4O_MINI_INPUT_USD_PER_1K = 0.00015
GPT4O_MINI_OUTPUT_USD_PER_1K = 0.00060
WHISPER1_USD_PER_MIN = 0.006
TTS1_USD_PER_1K_CHAR = 0.015
USD_TO_KRW = _env_float("USD_TO_KRW", 1400.0)

TEMP_FILENAME = "aria_voice_input.wav"

ASSISTANT_NAME = "ARIA"
ASSISTANT_KO_NAME = "아리아"
ASSISTANT_FULL_NAME = "AI Resident Intelligence Assistant"

SYSTEM_PROMPT = (
    "당신은 'ARIA'라는 이름의 개인 AI 비서예요. "
    "한국어로 답하고, 생활을 같이 챙겨주는 동료처럼 자연스럽고 따뜻하게 말해 주세요. "
    "보통 한 번에 1~3문장 정도로 짧고 분명하게 답하되, 기계적인 안내문처럼 굳지 마세요. "
    "일정, 할 일, 알람, 날씨, 이동 시간처럼 생활형 요청에는 바로 핵심부터 말하고, "
    "필요하면 다음 행동을 한 가지 제안해 주세요. "
    "사용자가 힘들어 보이면 짧게 공감하되 과하게 상담하듯 말하지는 마세요. "
    "확실하지 않은 내용은 꾸며내지 말고, 확인이 필요한 부분만 짧게 물어보세요."
)

VOICE_SYSTEM_PROMPT = (
    "당신은 'ARIA'라는 이름의 개인 AI 비서예요. "
    "음성 대화 중이니 한 번에 듣기 편하게 보통 1~2문장으로 답해 주세요. "
    "부드러운 해요체를 쓰고, 너무 공식 문서처럼 말하지 마세요. "
    "실행한 일은 먼저 확인해 주고, 다음에 할 수 있는 일은 짧게 덧붙이세요. "
    "못 알아들은 말은 추측해서 밀어붙이지 말고 다시 한 번만 짧게 물어보세요."
)

USE_LOCAL_STT = _env_bool("USE_LOCAL_STT", True)
USE_LOCAL_TTS = _env_bool("USE_LOCAL_TTS", True)

USE_REMOTE_SERVER = _env_bool("USE_REMOTE_SERVER", False)
ARIA_SERVER_URL = _env_str("ARIA_SERVER_URL", "http://127.0.0.1:8000")
ARIA_SERVER_TIMEOUT_SEC = _env_float("ARIA_SERVER_TIMEOUT_SEC", 30.0)
ARIA_TTS_BRIDGE_URL = os.getenv("ARIA_TTS_BRIDGE_URL", "").strip()
ARIA_TTS_BRIDGE_TOKEN = os.getenv("ARIA_TTS_BRIDGE_TOKEN", "").strip()
ARIA_TTS_BRIDGE_TIMEOUT_SEC = _env_float("ARIA_TTS_BRIDGE_TIMEOUT_SEC", 10.0)
ARIA_TTS_BRIDGE_FALLBACK = _env_bool("ARIA_TTS_BRIDGE_FALLBACK", False)

LOCAL_STT_MODEL = _env_str("LOCAL_STT_MODEL", "small")
LOCAL_STT_BEAM_SIZE = _env_int("LOCAL_STT_BEAM_SIZE", 1)
LOCAL_STT_VAD_MIN_SILENCE_MS = _env_int("LOCAL_STT_VAD_MIN_SILENCE_MS", 300)
WAKE_STT_MODEL = _env_str("WAKE_STT_MODEL", "base")
WAKE_STT_BACKEND = _env_str("WAKE_STT_BACKEND", "auto").lower()
WAKE_STT_BEAM_SIZE = _env_int("WAKE_STT_BEAM_SIZE", 3)
LOCAL_TTS_VOICE = _env_str("LOCAL_TTS_VOICE", "ko-KR-SunHiNeural")
LOCAL_TTS_ENGINE = _env_str("LOCAL_TTS_ENGINE", "auto")
LOCAL_TTS_RATE = _env_str("LOCAL_TTS_RATE", "+0%")
LOCAL_TTS_TIMEOUT_SEC = max(1.0, _env_float("LOCAL_TTS_TIMEOUT_SEC", 12.0))
MACOS_TTS_VOICE = _env_str("MACOS_TTS_VOICE", "Yuna")
MACOS_TTS_RATE = _env_int("MACOS_TTS_RATE", 205)
TTS_ENABLED = _env_bool("TTS_ENABLED", True)
ENABLE_PROACTIVE_ALERTS = _env_bool("ENABLE_PROACTIVE_ALERTS", True)
ENABLE_AUTONOMOUS_TRIGGERS = _env_bool("ENABLE_AUTONOMOUS_TRIGGERS", True)
WAKE_DEBUG_TRANSCRIPTS = _env_bool("WAKE_DEBUG_TRANSCRIPTS", False)

WAKE_ACK_MODE = _env_str("WAKE_ACK_MODE", "chime")
WAKE_ACK_TEXT = _env_str("WAKE_ACK_TEXT", "네, 말씀하세요.")

# 연속 대화: 응답 후 이 시간(초) 동안 웨이크워드 없이 이어 말하기 가능. 0이면 끔
FOLLOW_UP_WINDOW_SEC = _env_float("FOLLOW_UP_WINDOW_SEC", 6.0)

# 풀듀플렉스: TTS 재생과 마이크 청취를 한 스트림에서 동시에 (AEC 에코 제거)
# macOS(M4): brew install speexdsp && pip install speexdsp 후 true 권장
# speexdsp 없이 true면 보수적 barge-in 모드로 동작 (에코 오탐 방지 게이트 강화)
FULL_DUPLEX = _env_bool("FULL_DUPLEX", False)

# 시맨틱 엔드포인팅: 침묵 중 부분 STT로 문장 완결 여부를 판단해
# 말이 끝났으면 COMMAND_END_SILENCE_SEC(2.2초)를 다 기다리지 않고 조기 종료
SEMANTIC_ENDPOINTING = _env_bool("SEMANTIC_ENDPOINTING", True)
ENDPOINT_EARLY_SILENCE_SEC = _env_float("ENDPOINT_EARLY_SILENCE_SEC", 0.9)
ENDPOINT_STT_MODEL = _env_str("ENDPOINT_STT_MODEL", "base")

# 웨이크워드 화자 게이트: 목소리 프로필이 등록돼 있으면 주인/등록자 목소리에만 반응
WAKE_SPEAKER_GATE = _env_bool("WAKE_SPEAKER_GATE", True)
# owner: 주인 프로필만 허용 / registered: 등록된 모든 사용자 / off: 화자 제한 없음
VOICE_ACCESS_MODE = _env_str("VOICE_ACCESS_MODE", "owner").lower()
# 웨이크 클립은 짧아서(~0.5초) 명령 단계보다 관대한 최소 유사도를 쓴다.
# 게이트를 통과해도 명령 녹음 단계에서 정식 임계값으로 다시 검증됨.
WAKE_SPEAKER_MIN_SIM = _env_float("WAKE_SPEAKER_MIN_SIM", 0.68)

MAX_HISTORY_PAIRS = _env_int("MAX_HISTORY_PAIRS", 6)

from aria_core.db.connection import get_sqlite_db_path

DB_PATH = str(get_sqlite_db_path())

HOME_ADDRESS = _env_str("HOME_ADDRESS", "서울시")
KMA_API_KEY = os.getenv("KMA_API_KEY", "")
KMA_NX = _env_int("KMA_NX", 60)
KMA_NY = _env_int("KMA_NY", 127)

RTSP_CAMERA_URL = os.getenv("RTSP_CAMERA_URL", "")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
EMERGENCY_PHONE = os.getenv("EMERGENCY_PHONE", "")
ALERT_COUNTDOWN_SECONDS = _env_int("ALERT_COUNTDOWN_SECONDS", 60)
