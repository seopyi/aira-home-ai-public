"""
Aria_home_ai - ARIA 음성 비서
마이크 → Whisper API (STT) → GPT-4o-mini → 텍스트 출력 + 캘린더 연동

실행: python voice_assistant.py
필요: OPENAI_API_KEY 환경변수 또는 .env 파일

크로스플랫폼: Windows / Linux(라즈베리파이)
 - 설정은 config.py에서 관리 (하드웨어 경로 등)
 - 소스 코드 배포 → 이식 시 pip install + config 수정만 하면 됨
"""

import json
import logging
import os
import random
import sys
import tempfile
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path
import re
import time
import io

import numpy as np
import webrtcvad
from dotenv import load_dotenv

load_dotenv()
import sounddevice as sd
import soundfile as sf
from openai import OpenAI
from time_utils import now_local

from config import (
    CHANNELS,
    GPT_MODEL,
    INPUT_DEVICE,
    MAX_HISTORY_PAIRS,
    RECORD_SECONDS,
    SAMPLE_RATE,
    SYSTEM_PROMPT,
    TTS_ENABLED,
    TEMP_FILENAME,
    TTS_MODEL,
    TTS_VOICE,
    WHISPER_MODEL,
    OUTPUT_DEVICE,
    WHISPER1_USD_PER_MIN,
    TTS1_USD_PER_1K_CHAR,
    USE_LOCAL_STT,
    USE_LOCAL_TTS,
    LOCAL_STT_MODEL,
    LOCAL_TTS_VOICE,
    USE_REMOTE_SERVER,
    ARIA_SERVER_URL,
)
from remote_server_client import RemoteServerClient
try:
    from config import WAKE_ACK_MODE, WAKE_ACK_TEXT
except ImportError:
    WAKE_ACK_MODE = "beep"
    WAKE_ACK_TEXT = "네?"
from db.calendar import (
    add_event,
    add_task,
    add_alarm,
    add_weight_log,
    add_water_log,
    complete_task,
    delete_event,
    delete_task,
    format_events_for_gpt,
    format_tasks_for_gpt,
    get_today_water_count,
    get_today_weight_logs,
    list_events,
    list_tasks,
    list_pending_alarms,
)
from wake_planner import recommend_wake_time, generate_wake_message
from day_planner import is_day_plan, plan_from_text
from route_calculator import (
    get_route_times,
    format_route_times_message,
    calculate_departure_time,
    parse_transport_hint,
)
from weather_client import get_weather_brief, get_weather_report
from home_location import describe_current_home_location, get_current_home_address, set_home_from_address

# FCM 푸시 (선택적 - firebase-admin 미설치 시 자동 비활성화)
try:
    from fcm_sender import FCMSender as _FCMSender
    _fcm = _FCMSender()
    _HAS_FCM = True
except Exception:
    _fcm = None
    _HAS_FCM = False


# ========== 로깅 설정 ==========
logger = logging.getLogger("assistant") # 일반 로그
error_logger = logging.getLogger("assistant_error") # 에러 로그
if not logger.handlers: # 로그 핸들러가 없으면 생성
    logger.setLevel(logging.INFO) # 일반 로그 레벨
    error_logger.setLevel(logging.ERROR) # 에러 로그 레벨
    _log_dir = Path(__file__).parent / "logs" # 로그 디렉토리
    _log_dir.mkdir(parents=True, exist_ok=True) # 로그 디렉토리 생성
    _fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s") # 로그 포맷
    # logging 라이브러리가 약속해놓은 예약 키워드들이다.
    fh = logging.FileHandler(_log_dir / "assistant.log", encoding="utf-8") # 일반 로그 파일
    fh.setLevel(logging.INFO) # 일반 로그 레벨
    fh.setFormatter(_fmt)

    eh = logging.FileHandler(_log_dir / "error.log", encoding="utf-8") # 에러 로그 파일
    eh.setLevel(logging.ERROR) # 에러 로그 레벨
    eh.setFormatter(_fmt)

    sh = logging.StreamHandler(sys.stdout) # 콘솔 핸들러
    sh.setLevel(logging.INFO) # 일반 로그 레벨
    sh.setFormatter(_fmt) # 로그 포맷

    logger.addHandler(fh) # 일반 로그 핸들러
    logger.addHandler(sh) # 일반 로그 핸들러
    error_logger.addHandler(eh) # 에러 로그 핸들러


def _acknowledge_wake() -> None:
    """웨이크워드 감지 직후 즉시 피드백을 준다."""
    mode = (WAKE_ACK_MODE or "beep").strip().lower()
    if mode == "none":
        return

    if mode == "beep":
        try:
            if sys.platform == "win32":
                import winsound
                winsound.MessageBeep()
            else:
                print("\a", end="", flush=True)
        except Exception:
            print("\a", end="", flush=True)
        return

    if mode == "tts":
        def _speak_ack():
            try:
                import local_tts
                local_tts.speak(
                    WAKE_ACK_TEXT or "네?",
                    voice=LOCAL_TTS_VOICE,
                    output_device=OUTPUT_DEVICE,
                )
            except Exception:
                try:
                    if sys.platform == "win32":
                        import winsound
                        winsound.MessageBeep()
                    else:
                        print("\a", end="", flush=True)
                except Exception:
                    pass

        import threading as _threading
        _threading.Thread(target=_speak_ack, daemon=True).start()


def _prepare_audio_for_stt(audio_data: np.ndarray) -> np.ndarray:
    """Lightweight cleanup so STT is more tolerant of weak or noisy input."""
    if audio_data is None:
        return audio_data

    arr = np.asarray(audio_data, dtype=np.float32)
    if arr.ndim > 1:
        arr = arr.mean(axis=1)

    if arr.size == 0:
        return arr

    # Remove DC offset.
    arr = arr - float(np.mean(arr))

    # Gentle noise gate based on signal level.
    rms = float(np.sqrt(np.mean(arr ** 2))) if arr.size else 0.0
    gate = max(0.003, rms * 0.15)
    arr = np.where(np.abs(arr) < gate, arr * 0.35, arr)

    # Normalize to a consistent peak without overdriving.
    peak = float(np.max(np.abs(arr))) if arr.size else 0.0
    if peak > 1e-6:
        target_peak = 0.82
        gain = min(4.0, target_peak / peak)
        arr = arr * gain

    # Tiny fade to avoid clicks at segment boundaries.
    fade = min(160, arr.size // 8)
    if fade > 1:
        ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
        arr[:fade] *= ramp
        arr[-fade:] *= ramp[::-1]

    return np.clip(arr, -1.0, 1.0)


_NATIVE_HOUR_WORDS = {
    "한": 1,
    "하나": 1,
    "두": 2,
    "둘": 2,
    "세": 3,
    "셋": 3,
    "네": 4,
    "넷": 4,
    "다섯": 5,
    "여섯": 6,
    "일곱": 7,
    "여덟": 8,
    "아홉": 9,
    "열": 10,
    "열한": 11,
    "열한시": 11,
    "열두": 12,
    "열두시": 12,
}

_SINO_DIGITS = {
    "영": 0,
    "공": 0,
    "일": 1,
    "이": 2,
    "삼": 3,
    "사": 4,
    "오": 5,
    "육": 6,
    "륙": 6,
    "칠": 7,
    "팔": 8,
    "구": 9,
}


def _parse_korean_number_token(token: str) -> int | None:
    token = (token or "").strip()
    token = re.sub(r"\s+", "", token)
    if not token:
        return None
    if token.isdigit():
        return int(token)
    if token in _NATIVE_HOUR_WORDS:
        return _NATIVE_HOUR_WORDS[token]
    if token == "반":
        return 30

    total = 0
    current = 0
    matched = False
    i = 0
    while i < len(token):
        ch = token[i]
        if ch in _SINO_DIGITS:
            current = _SINO_DIGITS[ch]
            matched = True
            i += 1
            continue
        if ch == "십":
            matched = True
            total += (current or 1) * 10
            current = 0
            i += 1
            continue
        return None

    if not matched:
        return None
    return total + current


def _replace_korean_number_before_unit(text: str, unit: str) -> str:
    pattern = rf"(?P<num>[0-9가-힣]+)\s*{unit}"

    def _repl(match: re.Match[str]) -> str:
        value = _parse_korean_number_token(match.group("num"))
        if value is None:
            return match.group(0)
        return f"{value}{unit}"

    return re.sub(pattern, _repl, text)


def _normalize_domain_text(text: str) -> str:
    normalized = (text or "").strip()
    if not normalized:
        return normalized

    normalized = normalized.replace('"', "").replace("'", "")
    normalized = re.sub(r"\s+", " ", normalized).strip()

    normalized = re.sub(
        r"\b(새벽)\s*(\d{1,2})시",
        lambda m: f"오전 {m.group(2)}시",
        normalized,
    )
    normalized = re.sub(
        r"\b(저녁|밤)\s*(\d{1,2})시",
        lambda m: f"오후 {m.group(2)}시",
        normalized,
    )

    normalized = re.sub(
        r"(?P<num>[0-9가-힣]+)\s*시\s*반",
        lambda m: (
            f"{_parse_korean_number_token(m.group('num'))}시 30분"
            if _parse_korean_number_token(m.group("num")) is not None
            else m.group(0)
        ),
        normalized,
    )
    normalized = _replace_korean_number_before_unit(normalized, "시")
    normalized = _replace_korean_number_before_unit(normalized, "분")
    normalized = _replace_korean_number_before_unit(normalized, "시간")

    if re.search(r"(알람|깨워|기상)", normalized):
        normalized = re.sub(r"마쳐\s*줘", "맞춰줘", normalized)
        normalized = re.sub(r"마처\s*줘", "맞춰줘", normalized)
        normalized = re.sub(r"마춰\s*줘", "맞춰줘", normalized)
        normalized = re.sub(r"맞처\s*줘", "맞춰줘", normalized)
        normalized = re.sub(r"맛춰\s*줘", "맞춰줘", normalized)
        normalized = re.sub(r"알람\s*좀", "알람", normalized)

    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized


def record_audio(duration_sec: int = RECORD_SECONDS) -> Path:
    """마이크로부터 오디오를 녹음하고 WAV 파일로 저장 (고정 길이)"""
    print(f"\n🎤 {duration_sec}초 동안 말씀해 주세요... (녹음 중)")
    audio_data = sd.rec(
        int(duration_sec * SAMPLE_RATE),
        samplerate=SAMPLE_RATE,
        channels=CHANNELS,
        dtype=np.float32,
        device=INPUT_DEVICE,  # config에서 지정 (None=기본 장치)
    )
    sd.wait()
    print("   ✓ 녹음 완료. 처리 중...")

    audio_data = _prepare_audio_for_stt(audio_data)
    tmp_file = Path(tempfile.gettempdir()) / TEMP_FILENAME
    sf.write(tmp_file, audio_data, SAMPLE_RATE)
    return tmp_file


def record_audio_vad(
    max_duration: int = 20,
    silence_duration: float = 2.0,
    vad_aggressiveness: int = 2,
) -> Path:
    """
    VAD 기반 녹음: 사용자가 말하는 동안 계속 듣다가
    일정 시간(기본 2초) 이상 조용하면 자동으로 종료.
    webrtcvad를 사용해 사람 말 위주의 구간만 인식.
    짧은 생각 시간(1초 이내 정적)은 허용.
    """
    print("\n🎤 말씀하시면 됩니다. (잠깐 생각하는 정도의 침묵은 괜찮아요)")

    vad = webrtcvad.Vad(vad_aggressiveness)
    audio_frames: list[bytes] = []
    silence_start: float | None = None
    start_time = time.time()
    speech_seen = False
    consecutive_speech = 0
    min_speech_frames = 3

    frame_duration = 0.02  # 20ms (webrtcvad 권장)
    frame_size = int(SAMPLE_RATE * frame_duration)  # 샘플 개수
    block_duration = frame_duration

    def callback(indata, frames, time_info, status):
        nonlocal audio_frames, silence_start, speech_seen, consecutive_speech
        if status:
            print(status, file=sys.stderr)
        # int16 PCM으로 변환 후 VAD 적용
        pcm16 = (indata * 32767).astype(np.int16).tobytes()
        # webrtcvad는 정확히 10/20/30ms 프레임을 기대하므로, 잘 맞는 blocksize 사용
        is_speech = vad.is_speech(pcm16, SAMPLE_RATE)
        audio_frames.append(pcm16)
        now = time.time()
        if is_speech:
            consecutive_speech += 1
            if consecutive_speech >= min_speech_frames:
                speech_seen = True
            silence_start = None
        else:
            consecutive_speech = 0
            if speech_seen and silence_start is None:
                silence_start = now

    try:
        with sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=CHANNELS,
            dtype="float32",  # we convert to int16 ourselves
            device=INPUT_DEVICE,
            blocksize=frame_size,
            callback=callback,
        ):
            while True:
                sd.sleep(int(block_duration * 1000))
                now = time.time()
                # 최소 1초 이상은 들어보고 판단 (너무 빨리 끊기지 않도록)
                if (
                    speech_seen
                    and silence_start is not None
                    and (now - silence_start) >= silence_duration
                    and (now - start_time) > 1.0
                ):
                    break
                if (now - start_time) >= max_duration:
                    break
    except Exception as e:
        print(f"   ⚠ VAD 녹음 중 오류: {e} (고정 {RECORD_SECONDS}초 녹음으로 대체)")
        return record_audio(RECORD_SECONDS)

    if not audio_frames:
        print("   ⚠ 녹음된 내용이 없습니다. (고정 녹음으로 재시도)")
        return record_audio(RECORD_SECONDS)

    # webrtcvad에 맞춰 쌓은 PCM16 바이트들을 하나의 스트림으로 합치고,
    # 다시 float32 numpy 배열로 변환해 Whisper에 넘긴다.
    pcm_bytes = b"".join(audio_frames)
    audio_data = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32767.0
    audio_data = _prepare_audio_for_stt(audio_data)
    print("   ✓ 녹음 종료. 처리 중...")

    tmp_file = Path(tempfile.gettempdir()) / TEMP_FILENAME
    sf.write(tmp_file, audio_data, SAMPLE_RATE)
    return tmp_file


def transcribe_with_whisper(client: OpenAI, audio_path: Path, session_id: str | None = None) -> str:
    """
    음성 파일을 텍스트로 변환.

    USE_LOCAL_STT=True  → faster-whisper (로컬, 무료)
    USE_LOCAL_STT=False → OpenAI Whisper API (유료)
    로컬 실패 시 자동으로 API 폴백.
    """
    # 오디오 길이 (로컬/API 공통으로 미리 측정)
    try:
        _af_info = sf.info(str(audio_path))
        _audio_seconds = _af_info.frames / float(_af_info.samplerate or SAMPLE_RATE)
    except Exception:
        _audio_seconds = float(RECORD_SECONDS)

    if USE_LOCAL_STT:
        import local_stt
        local_stt.set_model_size(LOCAL_STT_MODEL)
        text = local_stt.transcribe(audio_path)
        if text is not None:  # None이면 모델 로드 실패 → API 폴백, 빈 문자열은 무음으로 정상
            try:
                from db.usage_log import log_stt
                log_stt(session_id, _audio_seconds, is_local=True, user_text=(text or "")[:100])
            except Exception:
                pass
            return text
        logger.warning("로컬 STT 실패 → OpenAI Whisper API 폴백")

    # OpenAI Whisper API
    minutes = _audio_seconds / 60.0
    stt_usd = minutes * WHISPER1_USD_PER_MIN
    if _audio_seconds > 0:
        logger.info(
            "STT API usage: seconds=%.3f minutes=%.3f usd=%.6f", _audio_seconds, minutes, stt_usd
        )
        try:
            from db.usage_log import log_stt
            log_stt(session_id, _audio_seconds, is_local=False)
        except Exception:
            pass

    with open(audio_path, "rb") as f:
        transcript = client.audio.transcriptions.create(
            model=WHISPER_MODEL,
            file=f,
            response_format="text",
        )
    return transcript.text if hasattr(transcript, "text") else str(transcript)


from user_profile import update_preference, build_profile_prompt, profile_summary
from db.chat_history import save_turn, load_history, clear_history as clear_chat_history

# ── 프로필 커스텀 도구 ────────────────────────────────────────────────────────
PROFILE_TOOL = {
    "type": "function",
    "function": {
        "name": "update_user_preference",
        "description": (
            "사용자가 AI 이름, 자신의 호칭, 말투, 추가 지시사항을 변경하려 할 때 호출. "
            "예: '앞으로 넌 알파야', '나를 민준이라고 불러줘', '반말로 해줘', "
            "'답변 짧게 해줘', '현재 설정 알려줘'"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "key": {
                    "type": "string",
                    "enum": [
                        "ai_name",
                        "user_name",
                        "speech_style",
                        "add_instruction",
                        "remove_instruction",
                        "show_profile",
                    ],
                    "description": (
                        "ai_name: AI 이름 변경 / "
                        "user_name: 사용자 호칭 / "
                        "speech_style: 'formal'(존댓말) or 'casual'(반말) / "
                        "add_instruction: 규칙 추가 / "
                        "remove_instruction: 규칙 제거 / "
                        "show_profile: 현재 설정 조회"
                    ),
                },
                "value": {
                    "type": "string",
                    "description": "변경할 값. show_profile이면 빈 문자열.",
                },
            },
            "required": ["key", "value"],
        },
    },
}

CALENDAR_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "add_event",
            "description": "일정 추가",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "일정 제목"},
                    "start_at": {"type": "string", "description": "시작 ISO8601 (예: 2025-02-10T14:00:00)"},
                    "end_at": {"type": "string", "description": "종료 ISO8601"},
                    "location": {"type": "string", "description": "장소"},
                },
                "required": ["title", "start_at", "end_at"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_task",
            "description": "할일 추가",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "할일 제목"},
                    "due_at": {"type": "string", "description": "마감일시 ISO8601 (필요시)"},
                },
                "required": ["title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_events",
            "description": "일정 검색",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "검색 키워드 (제목 포함 여부)"},
                    "start_date": {"type": "string", "description": "시작 ISO8601 (선택)"},
                    "end_date": {"type": "string", "description": "종료 ISO8601 (선택)"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_event",
            "description": "일정 삭제",
            "parameters": {
                "type": "object",
                "properties": {
                    "event_id": {"type": "string", "description": "일정 ID"},
                },
                "required": ["event_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_task",
            "description": "할일 삭제",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "string", "description": "할일 ID"},
                },
                "required": ["task_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_tasks",
            "description": "할일 검색",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "검색 키워드 (제목 포함 여부)"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "complete_task",
            "description": "할일 완료",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "string", "description": "할일 ID"},
                },
                "required": ["task_id"],
            },
        },
    },
]

# ── 라이프로그 도구 ──────────────────────────────────────────────────────────
LIFELOG_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "add_exercise",
            "description": "운동 기록 추가. '30분 걸었어', '헬스 1시간 했어' 같은 말에 호출.",
            "parameters": {
                "type": "object",
                "properties": {
                    "exercise_type": {"type": "string", "description": "운동 종류 (걷기, 달리기, 헬스, 스트레칭 등)"},
                    "duration_minutes": {"type": "integer", "description": "운동 시간(분)"},
                    "note": {"type": "string", "description": "메모 (선택)"},
                },
                "required": ["exercise_type", "duration_minutes"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_meal",
            "description": "식사 기록 추가. '아침 먹었어', '점심으로 비빔밥 먹었어' 같은 말에 호출.",
            "parameters": {
                "type": "object",
                "properties": {
                    "meal_type": {"type": "string", "enum": ["breakfast", "lunch", "dinner", "snack"], "description": "식사 종류"},
                    "description": {"type": "string", "description": "메뉴 내용 (예: 닭가슴살 샐러드)"},
                },
                "required": ["meal_type", "description"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_journal",
            "description": "하루 일기/메모 저장. '오늘 일기 써줘', '오늘 힘들었어 기록해줘' 같은 말에 호출.",
            "parameters": {
                "type": "object",
                "properties": {
                    "content": {"type": "string", "description": "일기 내용"},
                    "mood": {"type": "string", "enum": ["happy", "neutral", "tired", "stressed", "sad"], "description": "기분"},
                    "mood_score": {"type": "integer", "description": "기분 점수 1~10"},
                    "tags": {"type": "string", "description": "태그 쉼표 구분 (예: 공부,운동)"},
                },
                "required": ["content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_lifelog",
            "description": (
                "라이프로그 자연어 질의. '요즘 수면 어때', '이번달 운동 얼마나 했어', "
                "'최근 한달 패턴 알려줘', '오늘 뭐 먹었어' 같은 말에 호출."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query_type": {
                        "type": "string",
                        "enum": ["sleep", "exercise", "meal", "journal", "condition", "weekly_summary", "monthly_summary"],
                        "description": "조회 종류",
                    },
                    "days": {"type": "integer", "description": "조회 기간(일). 기본 7."},
                },
                "required": ["query_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_condition_score",
            "description": "오늘 컨디션/에너지 스코어 조회. '오늘 컨디션 어때', '내 에너지 점수 알려줘' 에 호출.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_condition_score",
            "description": "사용자가 직접 컨디션/기분/에너지 점수를 말할 때 호출. '오늘 컨디션 8점', '기분이 6점이야', '에너지 3점' 등.",
            "parameters": {
                "type": "object",
                "properties": {
                    "score": {
                        "type": "integer",
                        "description": "컨디션 점수 (1~10)",
                        "minimum": 1,
                        "maximum": 10,
                    },
                    "note": {
                        "type": "string",
                        "description": "추가 메모 (선택). 예: '어제 늦게 잠들어서', '운동 후라 피곤함'",
                    },
                },
                "required": ["score"],
            },
        },
    },
]


def _get_calendar_context() -> str:
    """오늘+내일 일정, 할일, 오늘 몸무게 기록을 GPT용 텍스트로. (일정 조율 시 DB 상태 인지)"""
    today = now_local().strftime("%Y-%m-%d")
    tomorrow = (now_local() + timedelta(days=1)).strftime("%Y-%m-%d")
    day_after = (now_local() + timedelta(days=2)).strftime("%Y-%m-%d")

    events = list_events(start_date=today + "T00:00:00", end_date=day_after + "T23:59:59")
    tasks = list_tasks(include_completed=False)
    weight_logs = get_today_weight_logs(user_id="default")

    ev_text = format_events_for_gpt(events)
    tk_text = format_tasks_for_gpt(tasks)
    parts = [f"[오늘·내일 일정]\n{ev_text}\n\n[할일]\n{tk_text}"]

    if weight_logs:
        w_parts = []
        for row in weight_logs:
            try:
                at = datetime.fromisoformat(row["recorded_at"])
                h, m = at.hour, at.minute
                label = "아침" if 5 <= h < 12 else "낮" if 12 <= h < 17 else "저녁"
                w_parts.append(f"{label} {row['weight_kg']}kg")
            except Exception:
                continue
        if w_parts:
            parts.append("[오늘 몸무게 기록]\n" + ", ".join(w_parts))

    return "\n\n".join(parts)


def _needs_calendar_context(user_text: str) -> bool:
    """일정/할일 관련 질문에만 캘린더 컨텍스트 붙이기."""
    kw = ("일정", "스케줄", "할일", "할 일", "미팅", "회의", "약속", "알람", "예약", "출발", "시간", "오늘", "내일")
    return any(k in user_text for k in kw)


_PROFILE_KEYWORDS = (
    "넌", "너는", "이름은", "이름이", "불러줘", "불러",
    "반말", "존댓말", "말투", "설정", "커스텀",
    "앞으로", "지시사항", "규칙", "취소해줘",
)

_LIFELOG_KEYWORDS = (
    "운동", "걸었", "달렸", "헬스", "스트레칭", "자전거",
    "아침 먹", "점심 먹", "저녁 먹", "간식", "먹었어", "먹었다",
    "일기", "메모해줘", "기록해줘", "오늘 어땠",
    "수면 어때", "컨디션", "에너지 점수", "라이프로그",
    "이번주 운동", "이번달", "최근 한달", "패턴 알려",
)


def _select_tools(user_text: str):
    """요청 유형에 따라 필요한 도구만 보냄."""
    text = user_text.strip()
    has_add = any(k in text for k in ("추가", "등록", "잡아", "넣어"))
    has_del = any(k in text for k in ("삭제", "제거", "취소", "없애"))
    has_done = any(k in text for k in ("완료", "끝냈", "끝냄", "끝났"))
    has_profile = any(k in text for k in _PROFILE_KEYWORDS)
    has_lifelog = any(k in text for k in _LIFELOG_KEYWORDS)

    tools = []
    if has_profile:
        tools.append(PROFILE_TOOL)
    if has_add:
        tools.extend([CALENDAR_TOOLS[0], CALENDAR_TOOLS[1]])
    if has_del:
        tools.extend([CALENDAR_TOOLS[2], CALENDAR_TOOLS[3], CALENDAR_TOOLS[4], CALENDAR_TOOLS[5]])
    if has_done:
        tools.append(CALENDAR_TOOLS[6])
    if has_lifelog:
        tools.extend(LIFELOG_TOOLS)

    # 중복 제거 (name 기준)
    seen = set()
    uniq = []
    for t in tools:
        name = t["function"]["name"]
        if name not in seen:
            seen.add(name)
            uniq.append(t)
    return uniq


def _format_korean_time(dt: datetime) -> str:
    """2026-02-10T09:00:00 -> '오전 9시', '오후 3시 30분' 형태로 변환."""
    hour = dt.hour
    minute = dt.minute
    ampm = "오전" if hour < 12 else "오후"
    h12 = hour % 12
    if h12 == 0:
        h12 = 12
    if minute == 0:
        return f"{ampm} {h12}시"
    return f"{ampm} {h12}시 {minute}분"


def _format_alarm_datetime(dt: datetime, base: datetime | None = None) -> str:
    base = base or now_local()
    day_diff = (dt.date() - base.date()).days
    if day_diff == 0:
        return _format_korean_time(dt)
    if day_diff == 1:
        return f"내일 {_format_korean_time(dt)}"
    if day_diff == 2:
        return f"모레 {_format_korean_time(dt)}"
    return f"{dt.month}월 {dt.day}일 {_format_korean_time(dt)}"


_FOCUS_KEYWORDS = (
    "운동",
    "헬스",
    "러닝",
    "조깅",
    "공부",
    "스터디",
    "과제",
    "숙제",
    "알바",
    "근무",
    "업무",
    "일하기",
    "일할",
    "프로젝트",
    "코딩",
    "개발",
)


def _is_focus_work_title(title: str) -> bool:
    """집중도가 높은 '일/공부/운동' 계열 일정인지 간단히 판별."""
    text = (title or "").strip()
    return any(k in text for k in _FOCUS_KEYWORDS)


def _format_events_for_speech(events: list, base_date: datetime) -> str:
    """사용자에게 읽어줄 때 쓰는 일정 요약 텍스트 (TTS 친화적)."""
    if not events:
        day = "오늘"  # 기본
        today = now_local().date()
        if base_date.date() > today:
            day = "내일"
        return f"{day}은(는) 아직 일정이 없어요."

    lines: list[str] = []
    parsed_events: list[tuple[dict, datetime, datetime]] = []

    for e in events:
        start = datetime.fromisoformat(e["start_at"])
        end = datetime.fromisoformat(e["end_at"])
        title = e.get("title") or "일정"
        where = e.get("location")
        s_txt = _format_korean_time(start)
        e_txt = _format_korean_time(end)
        if where:
            lines.append(f"{s_txt}부터 {e_txt}까지 '{title}' 일정이 {where}에서 있습니다.")
        else:
            lines.append(f"{s_txt}부터 {e_txt}까지 '{title}' 일정이 있습니다.")
        parsed_events.append((e, start, end))

    # === 연속/겹치는 일정 가드: 준비 시간이 거의 없거나 겹치는 경우 경고 문장 추가 ===
    if len(parsed_events) >= 2:
        tight_msgs: list[str] = []
        # events는 start_at 기준으로 정렬되어 있다고 가정
        for (prev_e, _prev_start, prev_end), (cur_e, cur_start, _cur_end) in zip(
            parsed_events, parsed_events[1:]
        ):
            gap_min = (cur_start - prev_end).total_seconds() / 60.0
            prev_title = prev_e.get("title") or "이전 일정"
            cur_title = cur_e.get("title") or "다음 일정"

            if gap_min < 0:
                # 시간이 겹치는 일정
                tight_msgs.append(
                    f"'{prev_title}' 일정과 '{cur_title}' 일정의 시간이 서로 겹쳐 있습니다. "
                    "실제로 가능한 조합인지 한 번 더 확인해 보시는 게 좋겠습니다."
                )
            elif 0 <= gap_min <= 10:
                # 준비 시간이 거의 없는 백투백 일정
                tight_msgs.append(
                    f"또한 '{prev_title}' 일정과 '{cur_title}' 일정 사이 준비 시간이 약 {int(gap_min)}분밖에 없습니다. "
                    "이동이나 정리 시간을 고려해 일정을 조금 띄워 두는 것도 좋겠습니다."
                )

        if tight_msgs:
            lines.append("\n".join(tight_msgs))

    return "\n".join(lines)


# ========== 사람 같은 가드 응답 (노이즈/에러/인사/감정 등) ==========
_GUARD_RESPONSES = {
    # ── 기본 가드 ──
    "noise": [
        "잘 못 알아들었어요. 한 번만 더 말씀해 주실래요?",
        "어? 제가 놓친 것 같아요. 다시 한 번 말해 주세요.",
        "음… 잘 안 들렸어요. 조금만 더 크게 말해 주시면 좋겠어요.",
        "혹시 한 번만 더 말해 주실 수 있을까요? 제가 잘 못 들은 것 같아요.",
        "주변이 좀 시끄러운 것 같아요. 다시 한 번만 말씀해 주세요.",
        "이번엔 제가 잘 못 잡았어요. 천천히 다시 말해 주실래요?",
    ],
    "error": [
        "어, 지금 뭔가 막혔네요. 잠시 후에 다시 말씀해 주시면 될 것 같아요.",
        "음, 처리하다가 꼬인 것 같아요. 잠깐 뒤에 다시 시도해 주실래요?",
        "아, 이번에는 제가 좀 헤맸어요. 조금 있다가 다시 말씀해 주세요.",
        "잠깐 삐끗했어요. 한 번 더 해보시면 될 거예요.",
        "일시적으로 좀 꼬인 것 같은데, 잠깐만 기다렸다가 다시 해볼까요?",
    ],
    # ── 시간대별 인사 ──
    "greeting_morning": [
        "좋은 아침이에요! 오늘 하루도 잘 보내시죠.",
        "안녕하세요! 오늘 일정 같이 확인해 볼까요?",
        "일어나셨군요! 상쾌한 아침이길 바라요.",
        "굿모닝! 오늘도 힘차게 시작해 봐요.",
        "아침부터 부지런하시네요. 오늘 뭐 도와드릴까요?",
    ],
    "greeting_afternoon": [
        "안녕하세요! 오늘 하루 잘 보내고 계시죠?",
        "반가워요! 뭐 도와드릴까요?",
        "오후도 파이팅이에요! 필요한 거 있으면 말해 주세요.",
        "점심은 드셨어요? 뭐 정리할 거 있으면 같이 해요.",
        "좋은 오후예요! 남은 일정 확인해 볼까요?",
    ],
    "greeting_evening": [
        "안녕하세요! 오늘 하루 고생 많으셨어요.",
        "반가워요! 이제 좀 쉬셔도 돼요.",
        "저녁이네요. 오늘 남은 할일 같이 정리해 볼까요?",
        "수고하셨어요! 편하게 쉬시면서 필요하면 불러 주세요.",
        "오늘도 하루 잘 보내셨죠? 내일 준비할 것도 같이 봐드릴게요.",
    ],
    "greeting_general": [
        "안녕하세요! 뭐라도 도와드릴까요?",
        "네, 편하게 말씀해 주세요.",
        "반가워요! 일정이든 할일이든 뭐든 좋아요.",
        "여기 있어요! 뭐 필요하세요?",
        "불러 주셔서 고마워요. 뭘 도와드릴까요?",
    ],
    "thanks": [
        "천만에요! 또 필요하면 언제든 불러 주세요.",
        "뭘요! 도움이 됐다니 다행이에요.",
        "고맙다니 제가 더 고마워요. 또 부르세요!",
        "별말씀을요. 이 정도는 기본이죠.",
        "도움이 됐으면 됐지, 뭐. 또 말해 주세요.",
        "기꺼이요! 다음에도 편하게 말해 주세요.",
    ],
    "bye": [
        "네, 잘 가세요! 오늘 하루도 화이팅이에요.",
        "그럼 또 불러 주세요. 좋은 하루 되세요!",
        "다녀오세요! 저 여기 있을게요.",
        "네, 나중에 또 봐요! 좋은 시간 보내세요.",
        "잘 다녀오세요. 필요하면 언제든 말 걸어 주세요.",
    ],
    # ── 감정 인식 가드 ──
    "stressed": [
        "좀 힘드시죠. 잠깐 숨 한 번 고르시고, 제가 도울 수 있는 건 말해 주세요.",
        "많이 지치신 것 같아요. 오늘 일정 좀 줄여볼까요?",
        "무리하지 마세요. 급한 것만 먼저 하고 나머지는 내일로 미뤄도 돼요.",
        "힘든 날도 있죠. 일단 오늘 꼭 해야 할 것만 같이 골라볼까요?",
        "스트레스 받을 땐 잠깐 쉬는 것도 실력이에요. 제가 정리 좀 도와드릴까요?",
    ],
    "happy": [
        "오, 기분 좋은 일 있나 봐요! 좋은 에너지네요.",
        "기분이 좋아 보여요! 이 기세로 오늘도 잘 해봐요.",
        "뭔가 좋은 일 있었죠? 저도 덩달아 기분 좋아지네요.",
        "좋은 소식 있으면 저도 같이 기뻐할 준비 되어 있어요!",
        "활력이 넘치시네요! 오늘 뭔가 잘 풀릴 것 같은 예감이에요.",
    ],
    "apologetic": [
        "괜찮아요, 전혀 신경 쓸 거 없어요!",
        "미안할 거 하나도 없어요. 편하게 말씀하세요.",
        "아니에요, 그럴 수 있죠. 신경 쓰지 마세요.",
        "에이, 뭘요. 그런 건 전혀 걱정 안 해도 돼요.",
    ],
    "confused": [
        "좀 헷갈리시나 봐요. 하나씩 정리해 볼까요?",
        "복잡하죠? 제가 간단하게 정리해 드릴게요.",
        "천천히 생각하셔도 돼요. 뭐가 궁금한지 말해 주시면 같이 풀어봐요.",
        "어디서부터 헷갈리는지 말해 주시면 제가 딱 짚어드릴게요.",
    ],
    # ── 상황별 가드 ──
    "late_night": [
        "벌써 늦은 시간이네요. 내일 일정 생각하면 슬슬 마무리하는 게 좋을 것 같아요.",
        "이 시간까지 수고 많으세요. 급한 거 아니면 내일 이어서 해도 돼요.",
        "밤이 깊어요. 오늘은 이 정도로 하고 푹 주무시는 건 어때요?",
        "늦은 시간인데 괜찮으세요? 내일 일정도 있으니 적당히 쉬어가세요.",
        "야근 모드시군요. 무리하지 마시고, 급한 것만 끝내고 쉬세요.",
    ],
    "overloaded_day": [
        "오늘 일정이 꽤 빡빡해 보여요. 혹시 미룰 수 있는 건 내일로 옮겨볼까요?",
        "하루에 이렇게 많으면 좀 벅찰 수 있어요. 우선순위 정리 도와드릴까요?",
        "일정이 좀 몰려 있네요. 중간에 쉬는 시간 넣어두는 것도 추천해요.",
    ],
    "empty_day": [
        "오늘은 여유로운 날이네요. 뭔가 계획 세워볼까요, 아니면 그냥 쉴까요?",
        "특별히 잡힌 건 없어요. 이럴 때 밀린 할일 좀 정리해 보는 것도 좋죠.",
        "오늘은 프리데이네요! 쉬든 뭘 하든 편하게 말해 주세요.",
    ],
    "quick_confirm": [
        "네, 알겠어요.",
        "그렇게 할게요.",
        "네, 바로 할게요.",
        "오케이, 처리할게요.",
    ],
}


def _get_guard_response(category: str) -> str:
    """카테고리별 사람 같은 가드 응답 1개를 랜덤 반환."""
    options = _GUARD_RESPONSES.get(category, _GUARD_RESPONSES["noise"])
    return random.choice(options)


_VALID_SHORT_UTTERANCES = {
    "네",
    "응",
    "아니",
    "아냐",
    "안녕",
    "잘자",
    "꺼",
    "켜",
    "멈춰",
    "정지",
    "취소",
    "다시",
    "계속",
    "잠깐",
    "bye",
    "hi",
    "hey",
    "stop",
}
_COMMAND_HINT_RE = re.compile(
    r"(알람|일정|날씨|시간|타이머|브리핑|메모|루틴|음악|볼륨|불|조명|"
    r"검색|추천|확인|기록|저장|정리|추가|삭제|설정|예약|계산|번역|"
    r"켜|꺼|열어|닫아|말해|알려|보여|찾아|줘|해|어때|뭐야|뭐해|뭐지|"
    r"왜|언제|어디|누구|가능해|될까|맞아|알아|괜찮아)$"
)


def _normalize_user_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _looks_like_command_text(text: str) -> bool:
    normalized = _normalize_user_text(text)
    if not normalized:
        return False
    if re.fullmatch(r"[ㄱ-ㅎㅏ-ㅣ\s]+", normalized):
        return False

    compact = normalized.replace(" ", "")
    if compact in _VALID_SHORT_UTTERANCES or compact.lower() in _VALID_SHORT_UTTERANCES:
        return True
    if re.search(r"\d", normalized):
        return True
    if _COMMAND_HINT_RE.search(normalized):
        return True
    if len(normalized.split()) >= 2 and len(compact) >= 3:
        return True

    return False


def _is_valid_user_text(text: str) -> bool:
    """STT 결과가 의미 있는 발화인지 간단히 검사 (노이즈 필터)."""
    t = _normalize_user_text(text)
    if not t:
        return False
    if len(t) < 2:
        return False
    compact = t.replace(" ", "")
    if compact in _VALID_SHORT_UTTERANCES or compact.lower() in _VALID_SHORT_UTTERANCES:
        return True
    if re.fullmatch(r"[A-Za-z]+", compact):
        return len(compact) >= 4
    if re.fullmatch(r"[ㄱ-ㅎㅏ-ㅣ\s]+", t):
        return False
    if not re.search(r"[가-힣A-Za-z0-9]", t):
        return False
    if len(t.split()) == 1 and len(compact) <= 2 and not _looks_like_command_text(t):
        return False
    return True


def _should_use_wake_carry_over(text: str, match_score: float = 0.0) -> bool:
    normalized = _normalize_user_text(text)
    if not _is_valid_user_text(normalized):
        return False
    if _looks_like_command_text(normalized):
        return True
    return match_score >= 0.94 and len(normalized.replace(" ", "")) >= 5


def _analyze_audio_signal(audio: np.ndarray) -> dict[str, float]:
    arr = np.asarray(audio, dtype=np.float32)
    if arr.size == 0:
        return {
            "duration": 0.0,
            "rms": 0.0,
            "zcr": 1.0,
            "flatness": 1.0,
            "crest": 99.0,
            "activity": 0.0,
        }

    duration = arr.size / float(SAMPLE_RATE)
    rms = float(np.sqrt(np.mean(arr ** 2)))
    peak = float(np.max(np.abs(arr)))
    crest = peak / (rms + 1e-6)
    zcr = float(np.mean(arr[:-1] * arr[1:] < 0)) if arr.size > 1 else 1.0
    window = np.hanning(arr.size)
    spectrum = np.abs(np.fft.rfft(arr * window)) + 1e-8
    flatness = float(np.exp(np.mean(np.log(spectrum))) / np.mean(spectrum))
    activity_gate = max(0.012, rms * 0.60)
    activity = float(np.mean(np.abs(arr) >= activity_gate))

    return {
        "duration": duration,
        "rms": rms,
        "zcr": zcr,
        "flatness": flatness,
        "crest": crest,
        "activity": activity,
    }


def _looks_like_barge_in_speech(audio: np.ndarray) -> bool:
    stats = _analyze_audio_signal(audio)
    if stats["duration"] < 0.24:
        return False
    if stats["rms"] < 0.006 and stats["activity"] < 0.14:
        return False
    if stats["activity"] < 0.12:
        return False
    if stats["zcr"] > 0.25 and stats["flatness"] > 0.60:
        return False
    if stats["crest"] > 6.6 and stats["duration"] < 0.6:
        return False
    return True


def _handle_today_events(text: str) -> str:
    base = now_local()
    if "내일" in text:
        base = base + timedelta(days=1)
    start = base.strftime("%Y-%m-%d") + "T00:00:00"
    end = base.strftime("%Y-%m-%d") + "T23:59:59"
    events = list_events(start_date=start, end_date=end)
    return _format_events_for_speech(events, base)


def _safe_iso_parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except Exception:
        return None


def _count_event_conflicts(events: list[dict]) -> int:
    ordered = sorted(events, key=lambda event: event.get("start_at") or "")
    count = 0
    for index, current in enumerate(ordered[:-1]):
        current_end = _safe_iso_parse(current.get("end_at"))
        if not current_end:
            continue
        for other in ordered[index + 1 :]:
            other_start = _safe_iso_parse(other.get("start_at"))
            if not other_start:
                continue
            if other_start >= current_end:
                break
            count += 1
    return count


def _build_local_today_briefing_snapshot() -> dict[str, object]:
    now = now_local()
    today_start = now.strftime("%Y-%m-%d") + "T00:00:00"
    today_end = now.strftime("%Y-%m-%d") + "T23:59:59"
    events = list_events(start_date=today_start, end_date=today_end)
    tasks = list_tasks(include_completed=False)
    alarms = list_pending_alarms(now_iso=now.isoformat(timespec="seconds"), user_id="default")

    future_events = []
    for event in events:
        start_dt = _safe_iso_parse(event.get("start_at"))
        if start_dt and start_dt >= now:
            future_events.append(event)

    next_event = future_events[0] if future_events else None
    next_alarm = alarms[0] if alarms else None
    due_today_count = 0
    overdue_task_count = 0
    for task in tasks:
        due_dt = _safe_iso_parse(task.get("due_at"))
        if not due_dt:
            continue
        if due_dt.date() == now.date():
            due_today_count += 1
        elif due_dt < now:
            overdue_task_count += 1

    next_event_weather = None
    if next_event and next_event.get("location"):
        next_event_weather = get_weather_report(
            hours_ahead=_hours_until_target(_safe_iso_parse(next_event.get("start_at"))),
            address=str(next_event.get("location") or "").strip() or None,
        )

    return {
        "next_event": next_event,
        "next_alarm": next_alarm,
        "due_today_count": due_today_count,
        "overdue_task_count": overdue_task_count,
        "conflict_count": _count_event_conflicts(events),
        "weather_now": get_weather_report(hours_ahead=0),
        "next_event_weather": next_event_weather,
    }


def _format_today_briefing_snapshot(snapshot: dict[str, object]) -> str:
    parts: list[str] = []

    weather_now = snapshot.get("weather_now") if isinstance(snapshot, dict) else None
    if isinstance(weather_now, dict) and weather_now.get("summary"):
        address = weather_now.get("address") or get_current_home_address()
        parts.append(f"우선 {address} 기준 날씨는 {weather_now['summary']}")

    next_event = snapshot.get("next_event") if isinstance(snapshot, dict) else None
    if isinstance(next_event, dict) and next_event.get("start_at"):
        start_dt = _safe_iso_parse(next_event.get("start_at"))
        title = next_event.get("title") or "일정"
        where = next_event.get("location") or ""
        if start_dt:
            event_part = f"가장 가까운 일정은 {_format_korean_time(start_dt)}에 '{title}'"
        else:
            event_part = f"가장 가까운 일정은 '{title}'"
        if where:
            event_part += f"이고 장소는 {where}예요"
        else:
            event_part += "예요"
        next_event_weather = snapshot.get("next_event_weather")
        if isinstance(next_event_weather, dict) and next_event_weather.get("summary"):
            event_part += f". 그쪽 날씨는 {next_event_weather['summary']}"
        parts.append(event_part)
    else:
        parts.append("오늘 남은 일정은 아직 없어요")

    conflict_count = int(snapshot.get("conflict_count") or 0) if isinstance(snapshot, dict) else 0
    if conflict_count > 0:
        parts.append(f"겹치는 일정은 {conflict_count}건 있어서 한 번 정리하는 게 좋아 보여요")

    overdue_task_count = int(snapshot.get("overdue_task_count") or 0) if isinstance(snapshot, dict) else 0
    due_today_count = int(snapshot.get("due_today_count") or 0) if isinstance(snapshot, dict) else 0
    if overdue_task_count > 0:
        parts.append(f"마감이 지난 할 일은 {overdue_task_count}개 남아 있어요")
    elif due_today_count > 0:
        parts.append(f"오늘 안에 볼 할 일은 {due_today_count}개예요")

    next_alarm = snapshot.get("next_alarm") if isinstance(snapshot, dict) else None
    if isinstance(next_alarm, dict) and next_alarm.get("trigger_at"):
        alarm_dt = _safe_iso_parse(next_alarm.get("trigger_at"))
        if alarm_dt:
            parts.append(f"가장 가까운 알람은 {_format_alarm_datetime(alarm_dt)}에 예정돼 있어요")

    return " ".join(part.strip() for part in parts if part).strip()


def _handle_today_briefing(text: str) -> str:
    if USE_REMOTE_SERVER:
        try:
            remote_client = RemoteServerClient()
            remote_payload = remote_client.briefing_today(user_id="default")
            remote_briefing = str(remote_payload.get("briefing") or "").strip()
            if remote_briefing:
                return remote_briefing
            snapshot = remote_payload.get("snapshot") or remote_client.agenda_today(user_id="default")
            formatted = _format_today_briefing_snapshot(snapshot)
            if formatted:
                return formatted
        except Exception:
            logger.debug("Remote agenda briefing unavailable", exc_info=True)

    formatted = _format_today_briefing_snapshot(_build_local_today_briefing_snapshot())
    if formatted:
        return formatted
    return "오늘 브리핑을 만들 정보가 아직 부족해요. 일정이나 할 일을 조금 더 알려주시면 바로 정리해 드릴게요."


def _handle_task_list(text: str) -> str:
    tasks = list_tasks(include_completed=False)
    return format_tasks_for_gpt(tasks)


def _handle_daily_summary(text: str) -> str:
    """오늘(또는 지정된 날짜) 기준으로 간단한 하루 회고 요약."""
    base = now_local()
    # "내일 하루 정리" 같은 표현이 들어오면 날짜를 조정
    if "내일" in text:
        base = base + timedelta(days=1)
    elif "어제" in text:
        base = base - timedelta(days=1)

    day_label = "오늘"
    today = now_local().date()
    if base.date() == today - timedelta(days=1):
        day_label = "어제"
    elif base.date() == today + timedelta(days=1):
        day_label = "내일"

    date_str = base.strftime("%Y-%m-%d")
    start = f"{date_str}T00:00:00"
    end = f"{date_str}T23:59:59"

    events = list_events(start_date=start, end_date=end)

    now = now_local()
    past_events = []
    future_events = []
    for e in events:
        try:
            e_start = datetime.fromisoformat(e["start_at"])
            e_end = datetime.fromisoformat(e["end_at"])
        except Exception:
            continue
        if e_end < now:
            past_events.append(e)
        elif e_start > now:
            future_events.append(e)

    # 할일은 완료/미완료 기준으로 요약
    tasks = list_tasks(include_completed=True)
    completed_tasks = [t for t in tasks if t.get("is_completed")]
    pending_tasks = [t for t in tasks if not t.get("is_completed")]

    ev_total = len(events)
    ev_past = len(past_events)
    ev_future = len(future_events)
    t_total = len(tasks)
    t_done = len(completed_tasks)
    t_pending = len(pending_tasks)

    parts: list[str] = []
    if ev_total > 0:
        parts.append(
            f"{day_label}은(는) 총 {ev_total}개 일정이 있었고, {ev_past}개는 이미 지나갔고 "
            f"{ev_future}개가 남아 있어요."
        )
    else:
        parts.append(f"{day_label}은(는) 일정이 없었어요.")

    if t_total > 0:
        parts.append(
            f"할일은 {t_total}개 중 {t_done}개 끝냈고, {t_pending}개가 남아 있어요."
        )
    else:
        parts.append("할일은 없었어요.")

    parts.append("남은 일정이랑 할일 같이 정리해 보고 싶으면 말해 주세요.")
    return " ".join(parts)


def _handle_weekly_summary(text: str) -> str:
    """이번 주 종합 리포트 (weekly_report 모듈 우선, 폴백: 캘린더 요약)."""
    weeks_ago = 1 if re.search(r"지난\s*(주|번주)", text) else 0
    try:
        from weekly_report import get_weekly_report_text
        return get_weekly_report_text(weeks_ago=weeks_ago)
    except Exception:
        pass
    # ── 폴백: 캘린더 기반 간단 요약 ─────────────────────────────────
    today = now_local().date()
    monday = today - timedelta(days=today.weekday()) - timedelta(weeks=weeks_ago)
    sunday = monday + timedelta(days=6)
    start = f"{monday.strftime('%Y-%m-%d')}T00:00:00"
    end = f"{sunday.strftime('%Y-%m-%d')}T23:59:59"
    events = list_events(start_date=start, end_date=end)
    total_minutes = 0
    focus_minutes = 0
    for e in events:
        try:
            s = datetime.fromisoformat(e["start_at"])
            ed = datetime.fromisoformat(e["end_at"])
        except Exception:
            continue
        dur = max(0, int((ed - s).total_seconds() / 60))
        total_minutes += dur
        if _is_focus_work_title(e.get("title") or ""):
            focus_minutes += dur
    ev_count = len(events)
    if ev_count == 0:
        label = "지난 주" if weeks_ago else "이번 주"
        return f"{label}엔 아직 일정이 없어요. 이번 주 목표 한두 개 정해 보는 것도 좋을 것 같아요."
    total_hours = total_minutes / 60.0
    focus_hours = focus_minutes / 60.0
    avg_focus_per_day = focus_hours / 7.0 if focus_hours > 0 else 0.0
    return (
        f"{'지난 주' if weeks_ago else '이번 주'}는 총 {ev_count}개 일정이 있고, 전체 약 {total_hours:.1f}시간이에요. "
        f"집중 작업은 약 {focus_hours:.1f}시간, 하루 평균 {avg_focus_per_day:.1f}시간 정도예요. "
        "너무 벅차면 일부는 다음 주로 미루거나 휴식 시간 좀 더 넣어 보세요."
    )


def _handle_monthly_summary(text: str) -> str:
    """이번 달 / 지난 달 종합 리포트."""
    months_ago = 1 if re.search(r"지난\s*(달|달|월)", text) else 0
    try:
        from weekly_report import get_monthly_report_text
        return get_monthly_report_text(months_ago=months_ago)
    except Exception as e:
        label = "지난 달" if months_ago else "이번 달"
        return f"{label} 리포트를 불러오는 중 오류가 발생했어요: {e}"


def _handle_leave_home_checklist(text: str) -> str:
    """외출 전 체크를 서버 브리핑 우선으로 처리한다."""
    if USE_REMOTE_SERVER:
        try:
            remote_payload = RemoteServerClient().briefing_leave(user_id="default")
            remote_briefing = str(remote_payload.get("briefing") or "").strip()
            if remote_briefing:
                return remote_briefing
        except Exception:
            logger.debug("Remote leave briefing unavailable", exc_info=True)

    now = now_local()
    today_str = now.strftime("%Y-%m-%d")
    start = now.isoformat(timespec="seconds")
    end = f"{today_str}T23:59:59"

    events = list_events(start_date=start, end_date=end)
    next_event = None
    next_start_dt: datetime | None = None

    for e in events:
        try:
            s = datetime.fromisoformat(e["start_at"])
        except Exception:
            continue
        if s < now:
            continue
        if next_start_dt is None or s < next_start_dt:
            next_start_dt = s
            next_event = e

    parts: list[str] = []
    if next_event and next_start_dt is not None:
        t_txt = _format_korean_time(next_start_dt)
        title = next_event.get("title") or "일정"
        where = next_event.get("location") or ""
        if where:
            route_times = get_route_times(origin=get_current_home_address(), destination=where)
            drive_minutes = int(route_times.get("driving") or 30)
            dep_iso, dep_korean = calculate_departure_time(next_event["start_at"], commute_minutes=drive_minutes, prep_minutes=12)
            dep_dt = _safe_iso_parse(dep_iso)
            if dep_dt and dep_dt <= now:
                parts.append(
                    f"오늘 {t_txt}에 '{title}' 일정이 {where}에서 있어요. 준비 출발 시간은 이미 가까워졌으니 바로 움직이는 편이 좋겠어요."
                )
            elif dep_korean:
                parts.append(
                    f"오늘 {t_txt}에 '{title}' 일정이 {where}에서 있고, 지금 흐름이면 {dep_korean}부터 준비를 시작하는 쪽이 좋아 보여요."
                )
            else:
                parts.append(f"오늘 {t_txt}에 '{title}' 일정이 {where}에서 예정되어 있어요.")
        else:
            parts.append(f"오늘 {t_txt}에 '{title}' 일정이 예정되어 있어요. 집을 나가기 전에 시간 여유를 한 번 더 확인해 보세요.")

    parts.append("이제 지갑, 휴대폰, 열쇠, 충전 상태를 한 번만 더 확인해 주세요.")
    parts.append("가스 밸브, 창문, 전기 제품, 냉난방 상태도 같이 점검해 두면 마음이 훨씬 편해져요.")
    weather_msg = get_weather_brief(hours_ahead=5)
    if weather_msg:
        parts.append(weather_msg)
    else:
        parts.append("우산이나 이어폰, 약, 보조 배터리처럼 자주 빠뜨리는 물건도 지금 챙겨 두면 좋아요.")
    return " ".join(parts)


def _handle_sleep_briefing(text: str) -> str:
    if USE_REMOTE_SERVER:
        try:
            remote_payload = RemoteServerClient().briefing_sleep(user_id="default")
            remote_briefing = str(remote_payload.get("briefing") or "").strip()
            if remote_briefing:
                return remote_briefing
        except Exception:
            logger.debug("Remote sleep briefing unavailable", exc_info=True)

    tomorrow = now_local().date() + timedelta(days=1)
    start = f"{tomorrow.strftime('%Y-%m-%d')}T00:00:00"
    end = f"{tomorrow.strftime('%Y-%m-%d')}T23:59:59"
    events = list_events(start_date=start, end_date=end)
    if not events:
        return "내일 이른 일정이 아직 안 보여서, 오늘은 평소 리듬대로 너무 늦지 않게 쉬는 쪽을 추천해요."

    next_event = None
    next_start_dt: datetime | None = None
    for event in events:
        candidate = _safe_iso_parse(event.get("start_at"))
        if not candidate:
            continue
        if next_start_dt is None or candidate < next_start_dt:
            next_start_dt = candidate
            next_event = event

    if not next_event or not next_start_dt:
        return "내일 일정 정보를 정리하는 중에 시간이 조금 꼬였어요. 조금 뒤에 한 번만 더 물어봐 주세요."

    location = str(next_event.get("location") or "").strip()
    route_times = get_route_times(origin=get_current_home_address(), destination=location)
    commute_minutes = int(route_times.get("driving") or 30)
    dep_iso, dep_korean = calculate_departure_time(next_event["start_at"], commute_minutes=commute_minutes, prep_minutes=15)
    dep_dt = _safe_iso_parse(dep_iso)
    bedtime_dt = dep_dt - timedelta(hours=7, minutes=30) if dep_dt else None
    title = next_event.get("title") or "일정"

    parts = [f"내일 가장 이른 일정은 {_format_korean_time(next_start_dt)}에 '{title}'이에요."]
    if bedtime_dt:
        parts.append(f"오늘은 {_format_korean_time(bedtime_dt)} 전후로 쉬는 흐름이 무난하고, {dep_korean}쯤부터 준비를 시작하면 좋아 보여요.")
    if location:
        parts.append(f"장소는 {location}라서 내일 챙길 물건도 미리 꺼내 두면 좋아요.")
    parts.append("자기 전에 알람이랑 충전 상태만 한 번 더 확인해 주세요.")
    return " ".join(parts)


def _handle_replan_request(text: str) -> str:
    if USE_REMOTE_SERVER:
        try:
            remote_payload = RemoteServerClient().replan_summary(user_id="default")
            remote_summary = str(remote_payload.get("summary") or "").strip()
            if remote_summary:
                return remote_summary
        except Exception:
            logger.debug("Remote replan summary unavailable", exc_info=True)

    snapshot = _build_local_today_briefing_snapshot()
    conflict_count = int(snapshot.get("conflict_count") or 0)
    overdue_task_count = int(snapshot.get("overdue_task_count") or 0)
    due_today_count = int(snapshot.get("due_today_count") or 0)

    parts: list[str] = []
    if conflict_count > 0:
        parts.append(f"지금 겹치는 일정이 {conflict_count}건 보여서 우선 시간 충돌부터 푸는 게 좋아 보여요.")
    if overdue_task_count > 0:
        parts.append(f"마감이 지난 할 일은 {overdue_task_count}개라서 새 일정보다 overdue 항목부터 먼저 정리하는 편이 좋아요.")
    elif due_today_count > 0:
        parts.append(f"오늘 안에 볼 할 일은 {due_today_count}개 정도라서 남는 시간 한 블록에 묶어 처리하면 흐름이 좋아질 것 같아요.")

    next_event = snapshot.get("next_event") if isinstance(snapshot, dict) else None
    if isinstance(next_event, dict) and next_event.get("start_at"):
        start_dt = _safe_iso_parse(next_event.get("start_at"))
        if start_dt:
            parts.append(f"가장 가까운 일정은 {_format_korean_time(start_dt)}에 있어서 그 전후 여유 시간을 먼저 확보하는 쪽으로 다시 짜볼게요.")

    if not parts:
        return "지금 일정 흐름은 크게 꼬여 보이진 않아요. 그래도 중요한 것 하나만 먼저 끝내고 나머지는 가볍게 분산하면 더 안정적일 것 같아요."
    return " ".join(parts)


def _handle_condition_check(text: str) -> str:
    """
    '오늘 너무 피곤해', '어제 잠 4시간밖에 못 잤어' 같은 말을 했을 때
    오늘 일정 강도를 가볍게 조정하도록 제안하는 로컬 가드.
    """
    # 수면 시간 힌트 추출 (예: '4시간', '4 시간밖에')
    sleep_hours: float | None = None
    m = re.search(r"(\d+(?:\.\d+)?)\s*시간", text)
    if m:
        try:
            sleep_hours = float(m.group(1))
        except Exception:
            sleep_hours = None

    today = now_local().strftime("%Y-%m-%d")
    start = f"{today}T00:00:00"
    end = f"{today}T23:59:59"
    events = list_events(start_date=start, end_date=end)

    focus_minutes = 0
    for e in events:
        title = e.get("title") or ""
        if not _is_focus_work_title(title):
            continue
        try:
            s = datetime.fromisoformat(e["start_at"])
            ed = datetime.fromisoformat(e["end_at"])
        except Exception:
            continue
        focus_minutes += max(0, int((ed - s).total_seconds() / 60))

    focus_hours = focus_minutes / 60.0

    # 메시지 구성
    base_msg_parts: list[str] = []
    if sleep_hours is not None:
        base_msg_parts.append(f"어제 {sleep_hours:.1f}시간 정도 주무신 거로 이해했어요.")

    if focus_hours == 0:
        base_msg_parts.append(
            "오늘은 운동·공부·일 같은 집중 작업 일정은 없어요. "
            "무리하지 말고 가볍게 정리하거나 휴식 위주로 보내도 괜찮아요."
        )
    elif focus_hours <= 6:
        base_msg_parts.append(
            f"오늘 집중 작업 시간은 합쳐서 약 {focus_hours:.1f}시간 정도네요. "
            "컨디션 봐가면서 중요한 거 위주로만 차분히 하시면 될 것 같아요."
        )
    elif focus_hours <= 10:
        base_msg_parts.append(
            f"오늘 집중 작업이 약 {focus_hours:.1f}시간이라 꽤 긴 편이에요. "
            "컨디션이 안 좋으면 덜 중요한 건 내일로 미뤄도 괜찮아요."
        )
    else:
        base_msg_parts.append(
            f"오늘 집중 작업이 약 {focus_hours:.1f}시간이라 꽤 빡빡해요. "
            "가능하면 일부는 줄이거나 나눠서 하고, 중간중간 휴식 꼭 넣어 주세요."
        )

    base_msg_parts.append("어떤 걸 줄이거나 옮기면 좋을지 같이 보면서 고민해 줄게요.")
    return " ".join(base_msg_parts)


def _format_relative_alarm_label(amount: int, unit: str) -> str:
    return f"{amount}{unit}"


def _build_relative_alarm_title(amount: int, unit: str) -> str:
    return f"{_format_relative_alarm_label(amount, unit)} 뒤 알람"


def _handle_relative_alarm(text: str) -> str:
    m = re.search(r"(\d+)\s*(분|시간)\s*(뒤|후|있다가|있다)", text)
    if not m:
        return "시간 표현을 한 번 더 말해 주세요. 예를 들면 30분 뒤에 알람 맞춰줘처럼 말씀하시면 돼요."
    amount = int(m.group(1))
    unit = m.group(2)
    from datetime import timedelta  # 지역 import로 토큰/가독성 절충

    if amount <= 0:
        return "0분보다는 조금 뒤로 잡아야 해서요. 1분 이상으로 말씀해 주세요."
    if unit == "분" and amount > 24 * 60:
        return "분 단위가 너무 길어서요. 그 정도면 시간이나 날짜로 말씀해 주시면 더 정확하게 잡아드릴 수 있어요."
    if unit == "시간" and amount > 24 * 14:
        return "시간 단위가 너무 길어서요. 날짜나 구체적인 시각으로 말씀해 주시면 더 정확하게 잡아드릴게요."

    delta = timedelta(minutes=amount) if unit == "분" else timedelta(hours=amount)
    now = now_local()
    trigger_dt = now + delta
    trigger_at = trigger_dt.isoformat(timespec="seconds")
    title = _build_relative_alarm_title(amount, unit)
    add_alarm(user_id="default", trigger_at=trigger_at, title=title, alarm_type="relative")
    return f"{_format_relative_alarm_label(amount, unit)} 뒤인 {_format_alarm_datetime(trigger_dt, base=now)}에 알람으로 알려드릴게요."


def _handle_wake_recommend(text: str) -> str:
    base = now_local()
    if "모레" in text:
        base = base + timedelta(days=2)
    elif "내일" in text:
        base = base + timedelta(days=1)

    # 이동 시간(분) 힌트 추출: "30분 걸려", "30분 거리" 등
    commute_minutes = 30
    m = re.search(r"(\d+)\s*분.*(걸려|거리|가는데)", text)
    if m:
        try:
            commute_minutes = int(m.group(1))
        except Exception:
            commute_minutes = 30

    wake_time, first_event = recommend_wake_time(
        base,
        commute_minutes=commute_minutes,
        prep_minutes=40,   # 기본 준비 시간 40분
        buffer_minutes=10, # 여유 10분
    )
    if not wake_time or not first_event:
        return "그 날엔 아직 일정이 없어서 기상 시간 추천이 어렵네요. 일정 먼저 넣어 주시면 계산해 드릴게요."

    # 기상 알람 자동 등록 (wake_up → 아침 멘트 + 5분 재촉)
    trigger_at = wake_time.isoformat(timespec="seconds")
    add_alarm(user_id="default", trigger_at=trigger_at, title="기상", alarm_type="wake_up")

    # 전날 마지막 일정과의 수면 시간 계산 (수면 부족 가드)
    prev_day = base - timedelta(days=1)
    prev_str = prev_day.strftime("%Y-%m-%d")
    prev_start = f"{prev_str}T00:00:00"
    prev_end = f"{prev_str}T23:59:59"
    prev_events = list_events(start_date=prev_start, end_date=prev_end)
    last_end = None
    for e in prev_events:
        try:
            e_dt = datetime.fromisoformat(e["end_at"])
            if (last_end is None) or (e_dt > last_end):
                last_end = e_dt
        except Exception:
            continue

    msg = generate_wake_message(wake_time, first_event, base)
    msg += " 그 시간에 깨워줄게요."

    if last_end is not None:
        sleep_hours = (wake_time - last_end).total_seconds() / 3600.0
        if sleep_hours < 5:
            msg += f" 다만 이전 일정 기준으로 예상 수면 시간이 약 {sleep_hours:.1f}시간이라 조금 부족할 수 있어요. 가능하다면 조금 더 늦게 일어나거나, 오늘 일정을 줄이는 것도 고려해 보세요."

    logger.info(
        "Wake recommendation used (local). day=%s wake_time=%s title=%s",
        base.strftime("%Y-%m-%d"),
        wake_time,
        first_event.get("title"),
    )
    return msg


def _handle_wake_up_at_time(text: str) -> str:
    """'7시에 깨워줘', '오후 7시에 깨워줘', '내일 6시 30분에 깨워줘' → 해당 시각에 wake_up 알람 등록. 오전/오후 구분."""
    base = now_local()
    if "모레" in text:
        base = base + timedelta(days=2)
    elif "내일" in text:
        base = base + timedelta(days=1)
    hour, minute = None, 0
    # 오후/저녁/밤 → PM(13~23), 오전/아침 없거나 있으면 AM(0~11). 구분 없으면 기상이라 오전으로 간주
    is_pm = bool(re.search(r"(오후|저녁|밤)\s*(\d{1,2})\s*시|(\d{1,2})\s*시\s*(오후|저녁|밤)", text))
    if "반" in text:
        m = re.search(r"(\d{1,2})\s*시\s*반", text)
        if m:
            hour = int(m.group(1))
            minute = 30
    if hour is None:
        m = re.search(r"(\d{1,2})\s*시\s*(\d{1,2})?\s*분?", text)
        if m:
            hour = int(m.group(1))
            minute = int(m.group(2)) if m.group(2) else 0
        if hour is None:
            m = re.search(r"깨워.*(\d{1,2})\s*시", text)
            if m:
                hour = int(m.group(1))
                minute = 0
    if hour is None:
        return "몇 시에 깨울지 말해 줄래요? 예: 7시에 깨워줘, 오후 7시에 깨워줘, 내일 6시 30분에 깨워줘."
    # 12시: 오전 12시=0(자정), 오후 12시=12(낮). 1~11: 오후면 +12
    if is_pm and 1 <= hour <= 11:
        hour += 12
    elif is_pm and hour == 12:
        hour = 12  # 오후 12시 = 정오
    elif not is_pm and hour == 12:
        hour = 0   # 오전 12시 = 자정
    wake_dt = base.replace(hour=hour % 24, minute=minute, second=0, microsecond=0)
    now = now_local()
    # 구분 없이 "7시"만 말한 경우: 이미 그 시각이 지났으면 오후로 해석 (오전 5시에 "7시" → 오전 7시, 오전 8시에 "7시" → 오후 7시)
    if not is_pm and 1 <= hour <= 11 and wake_dt <= now and base.date() == now.date():
        wake_dt = base.replace(hour=hour + 12, minute=minute, second=0, microsecond=0)
    if wake_dt <= now:
        wake_dt = wake_dt + timedelta(days=1)
    trigger_at = wake_dt.isoformat(timespec="seconds")
    add_alarm(user_id="default", trigger_at=trigger_at, title="기상", alarm_type="wake_up")
    t_txt = _format_korean_time(wake_dt)
    return f"{t_txt}에 깨워줄게요."


def _handle_duplicate_events(text: str) -> str:
    """오늘 중복 일정이 있으면 각 그룹에서 하나씩 삭제."""
    today = now_local().strftime("%Y-%m-%d")
    start = today + "T00:00:00"
    end = today + "T23:59:59"
    events = list_events(start_date=start, end_date=end)
    if not events:
        return "오늘은 일정이 없어요."

    from collections import defaultdict

    groups: dict[tuple, list[dict]] = defaultdict(list)
    for e in events:
        key = (
            e.get("title"),
            e.get("start_at"),
            e.get("end_at"),
            e.get("location"),
        )
        groups[key].append(e)

    deleted_titles: list[str] = []
    for key, items in groups.items():
        if len(items) >= 2:
            target = items[0]
            delete_event(target["id"])
            deleted_titles.append(target.get("title") or "일정")

    if not deleted_titles:
        return "오늘은 중복된 일정이 없어요."

    # 중복된 제목은 한 번만 보여주기
    unique_titles = sorted(set(deleted_titles))
    titles_txt = ", ".join(f"'{t}'" for t in unique_titles)
    return f"오늘 중복된 일정 중에서 {titles_txt}에서 각각 하나씩 정리해 뒀어요."


def _handle_now_time(text: str) -> str:
    """현재 시각 알려주기."""
    now = now_local()
    t_txt = _format_korean_time(now)
    return f"지금은 {t_txt}예요."


def _time_of_day_label(dt: datetime) -> str:
    """기록 시각 기준 아침/낮/저녁 (응답 문장용, DB는 recorded_at 그대로)."""
    h = dt.hour
    if 5 <= h < 12:
        return "아침"
    if 12 <= h < 17:
        return "낮"
    return "저녁"


def _handle_weight_record(text: str) -> str:
    """
    '오늘 70키로야', '몸무게 65' 등 → weight_logs에 기록. recorded_at은 현재 시각 저장.
    응답은 짧게: 아침/저녁 몸무게 몇 kg로 저장했습니다.
    """
    weight = None
    for pat in (
        r"몸무게\s*(\d+(?:\.\d+)?)\s*(?:키로|kg|킬로)?",
        r"(\d+(?:\.\d+)?)\s*(?:키로|kg|킬로)",
        r"(?:아침|저녁|낮)\s*(?:에)?\s*(\d+(?:\.\d+)?)\s*(?:키로|kg|킬로)?",
        r"(?:오늘)\s*(?:아침|저녁)?\s*(\d+(?:\.\d+)?)\s*(?:키로|kg|킬로)?",
    ):
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            try:
                weight = float(m.group(1))
                break
            except (ValueError, IndexError):
                continue
    if weight is None:
        return "몸무게를 잘 못 알아들었어요. '오늘 70키로야'처럼 말해 줄래요?"

    if not (20 <= weight <= 300):
        return "몸무게가 보통 범위 밖인 것 같아요. 다시 한 번 말해 줄래요?"

    now = now_local()
    recorded_at = now.isoformat(timespec="seconds")
    add_weight_log(user_id="default", weight_kg=weight, recorded_at=recorded_at)
    label = _time_of_day_label(now)
    return f"{label} 몸무게 {weight}kg로 저장해 뒀어요."


def _handle_weight_query(text: str) -> str:
    """오늘 몸무게 기록 요약 (아침/저녁만, 토큰 절약)."""
    logs = get_today_weight_logs(user_id="default")
    if not logs:
        return "오늘은 아직 몸무게 기록이 없어요. 재보고 말해 주시면 저장해 줄게요."
    parts = []
    for row in logs:
        try:
            at = datetime.fromisoformat(row["recorded_at"])
            label = _time_of_day_label(at)
            w = row["weight_kg"]
            parts.append(f"{label} {w}kg")
        except Exception:
            continue
    if not parts:
        return "오늘 몸무게 기록은 있는데, 읽는 중에 오류가 났어요."
    return "오늘 기록: " + ", ".join(parts) + "."


def _handle_water_record(text: str) -> str:
    """'물 마셨어', '물 한 잔 마셔' → water_logs에 1잔 기록."""
    add_water_log(user_id="default")
    return "물 한 잔 기록해 뒀어요."


def _handle_water_query(text: str) -> str:
    """'오늘 물 몇 잔 마셨어?' → 오늘 water_logs 개수."""
    n = get_today_water_count(user_id="default")
    if n == 0:
        return "오늘은 아직 물 기록이 없어요. 마시고 말해 주시면 기록할게요."
    return f"오늘 물 {n}잔 기록돼 있어요."


def _extract_weather_query_location(text: str) -> str | None:
    compact = re.sub(r"\s+", " ", text).strip()
    if not compact:
        return None
    if any(token in compact for token in ("우리 집", "우리집", "집 기준", "집 날씨", "우리 집 날씨", "우리집 날씨")):
        return None

    keyword_match = re.search(r"(날씨|기온)", compact)
    if not keyword_match:
        return None

    candidate = compact[: keyword_match.start()].strip(" ,.?")
    if not candidate:
        return None

    candidate = re.sub(r"\d+\s*(분|시간)\s*(뒤|후)", " ", candidate)
    candidate = re.sub(r"(오늘|내일|모레|지금|현재|아침|오전|점심|오후|저녁|밤|새벽)", " ", candidate)
    candidate = re.sub(r"\s+", " ", candidate).strip(" ,.?")
    if candidate in {"", "날씨", "기온"}:
        return None
    return candidate


def _hours_until_target(target_dt: datetime) -> int:
    delta_seconds = (target_dt - now_local()).total_seconds()
    if delta_seconds <= 0:
        return 0
    return max(1, int((delta_seconds + 3599) // 3600))


def _guess_weather_target_hour(text: str) -> int | None:
    if "새벽" in text:
        return 6
    if "아침" in text or "오전" in text:
        return 9
    if "점심" in text:
        return 12
    if "오후" in text:
        return 15
    if "저녁" in text:
        return 19
    if "밤" in text:
        return 21
    return None


def _extract_weather_horizon_hours(text: str) -> int:
    relative_hours = re.search(r"(\d+)\s*시간\s*(뒤|후)", text)
    if relative_hours:
        return max(1, int(relative_hours.group(1)))

    relative_minutes = re.search(r"(\d+)\s*분\s*(뒤|후)", text)
    if relative_minutes:
        minutes = int(relative_minutes.group(1))
        if minutes < 45:
            return 0
        return max(1, int((minutes + 59) // 60))

    now = now_local()
    target_hour = _guess_weather_target_hour(text)
    day_offset = None
    if "모레" in text:
        day_offset = 2
    elif "내일" in text:
        day_offset = 1
    elif "오늘" in text or target_hour is not None:
        day_offset = 0

    if day_offset is None:
        return 0

    if target_hour is None:
        target_hour = 9 if day_offset > 0 else 0

    target_dt = now.replace(hour=target_hour, minute=0, second=0, microsecond=0) + timedelta(days=day_offset)
    if day_offset == 0 and target_dt <= now:
        return 0
    return _hours_until_target(target_dt)


def _handle_weather_query(text: str) -> str:
    """현재 또는 가까운 미래 날씨를 집 위치나 임의 주소 기준으로 안내한다."""
    address = _extract_weather_query_location(text)
    hours_ahead = _extract_weather_horizon_hours(text)
    report = get_weather_report(hours_ahead=hours_ahead, address=address)
    address_label = address or get_current_home_address()
    if not report:
        return (
            f"{address_label} 기준으로 날씨 정보를 가져오지 못했어요. "
            "잠시 후에 다시 한 번만 물어봐 줄래요?"
        )

    resolved_address = str(report.get("address") or address_label)
    summary = str(report.get("summary") or "").strip()
    return f"{resolved_address} 기준으로 {summary}"


def _handle_set_home_location(text: str) -> str:
    """
    사용자가 집 위치를 말해 줄 때:
    예: "우리 집은 부천시 원미구야", "집은 서울시 강남구야"

    전체 문장에서 주소 부분을 추출해서 set_home_from_address로 넘긴다.
    """
    m = re.search(r"(우리\s*집은|집\s*주소는|집은)\s*(.+)", text)
    if m:
        addr = m.group(2)
    else:
        parts = re.split(r"집은", text, maxsplit=1)
        addr = parts[1] if len(parts) == 2 else text

    addr = addr.strip()
    splitter = re.search(r"(현재|지금|오늘|내일|모레|날씨|기온)", addr)
    if splitter:
        addr = addr[: splitter.start()].strip()

    m_end = re.search(r"(야|이야)\s", addr)
    if m_end:
        addr = addr[: m_end.start()].strip()

    addr = re.sub(r"(야|이야|입니다|에요|예요)[.!?]*$", "", addr).strip()

    if not addr:
        return "집 위치를 잘 못 알아들었어요. '우리 집은 부천시 ○○동이야'처럼 말해 줄래요?"

    msg = set_home_from_address(addr)

    if "날씨" in text or "기온" in text:
        weather_hours = _extract_weather_horizon_hours(text)
        report = get_weather_report(hours_ahead=weather_hours)
        if report and report.get("summary"):
            msg += f" 그리고 {report['address']} 기준으로 {report['summary']}"

    return msg


def _handle_home_location_query(text: str) -> str:
    """현재 저장된 집 주소와 좌표 정보를 알려준다."""
    description = describe_current_home_location()
    if description:
        return description
    return (
        "아직 집 주소를 제대로 저장해 두지 않았어요. "
        "'우리 집은 경기도 부천시 ○○동이야'처럼 한 번만 알려주면 기억해 둘게요."
    )


def _handle_transport_selection(text: str) -> str:
    """
    사용자가 교통수단을 선택했을 때, 오늘 가장 가까운 일정의 출발 시간을 추천.
    예: "차로 갈게" → 오늘 일정 중 가장 가까운 것 찾아서 출발 시간 추천
    """
    transport = parse_transport_hint(text)
    if not transport:
        return "어떤 교통수단으로 가실 건가요? 도보, 차, 대중교통 중에 말씀해 주세요."

    now = now_local()
    today_str = now.strftime("%Y-%m-%d")
    start = now.isoformat(timespec="seconds")
    end = f"{today_str}T23:59:59"

    events = list_events(start_date=start, end_date=end)
    if not events:
        return "오늘 남은 일정이 없어서 출발 시간 추천이 어렵네요."

    # 가장 가까운 일정 찾기
    next_event = None
    next_start_dt: datetime | None = None

    for e in events:
        try:
            s = datetime.fromisoformat(e["start_at"])
        except Exception:
            continue
        if s < now:
            continue
        if next_start_dt is None or s < next_start_dt:
            next_start_dt = s
            next_event = e

    if not next_event or not next_start_dt:
        return "오늘 남은 일정이 없어서 출발 시간 추천이 어렵네요."

    # 이동 시간 계산 (location이 있으면 힌트 파싱, 없으면 기본값)
    location = next_event.get("location") or ""
    route_times = get_route_times(
        origin=get_current_home_address(),
        destination=location,
        user_text=text,
    )

    commute_min = route_times.get(transport, 30)

    # 출발 시간 계산
    dep_iso, dep_korean = calculate_departure_time(
        next_event["start_at"],
        commute_minutes=commute_min,
        prep_minutes=10,
    )

    if not dep_korean:
        return "출발 시간을 계산하는 중 문제가 생겼어요."

    title = next_event.get("title") or "일정"
    event_time = _format_korean_time(next_start_dt)

    transport_name = {"walking": "도보", "driving": "차", "transit": "대중교통"}.get(transport, "그 교통수단")

    # 지금 시간 기준으로 늦었는지 체크
    now_dt = now_local()
    dep_dt = datetime.fromisoformat(dep_iso) if dep_iso else None

    parts = []
    if dep_dt and dep_dt < now_dt:
        parts.append(
            f"지금 시간 기준으로는 {dep_korean}에 출발해야 하는데, 이미 시간이 지나서 약간 늦을 수 있어요. "
            "가능하면 빠르게 준비하시거나 일정 시간을 조정하는 것도 고려해 보세요."
        )
    else:
        parts.append(
            f"'{title}' 일정({event_time})까지 {transport_name}로 약 {commute_min}분 걸리니까, "
            f"{dep_korean}쯤 출발하시면 여유 있을 것 같아요."
        )

    return " ".join(parts)


def _handle_greeting(text: str) -> str:
    """인사에 대한 사람 같은 응답 (시간대별 + 일정 힌트 + 루틴 제안)."""
    now = now_local()
    hour = now.hour

    if 5 <= hour < 12:
        base = _get_guard_response("greeting_morning")
    elif 12 <= hour < 18:
        base = _get_guard_response("greeting_afternoon")
    elif 18 <= hour or hour < 2:
        base = _get_guard_response("greeting_evening")
    else:
        base = _get_guard_response("greeting_general")

    # 오늘 남은 일정 개수를 슬쩍 알려주기 (선제적 배려)
    today_str = now.strftime("%Y-%m-%d")
    events = list_events(
        start_date=now.isoformat(timespec="seconds"),
        end_date=f"{today_str}T23:59:59",
    )
    if events and len(events) >= 3:
        base += f" 참고로 오늘 남은 일정이 {len(events)}개나 있어요. 확인해 볼까요?"
    elif events and len(events) >= 1:
        base += f" 오늘 남은 일정이 {len(events)}개 있어요."

    # 루틴 학습 기반 프리액티브 제안
    try:
        from routine_learner import RoutineLearner
        suggestion = RoutineLearner().get_suggestions_text()
        if suggestion:
            base += " " + suggestion
    except Exception:
        pass

    return base


def _handle_thanks(text: str) -> str:
    """감사 표현에 대한 자연스러운 응답."""
    return _get_guard_response("thanks")


def _handle_bye(text: str) -> str:
    """작별 인사에 대한 자연스러운 응답 (시간대 반영)."""
    now = now_local()
    hour = now.hour
    base = _get_guard_response("bye")
    if 22 <= hour or hour < 5:
        base += " 늦은 시간이니 푹 주무세요!"
    return base


def _handle_stressed(text: str) -> str:
    """스트레스/짜증/화남 감정 인식 시 공감 + 일정 부담 체크."""
    base = _get_guard_response("stressed")

    # 오늘 남은 집중 작업 시간을 확인해서 부담을 정량화
    today = now_local().strftime("%Y-%m-%d")
    events = list_events(
        start_date=f"{today}T00:00:00",
        end_date=f"{today}T23:59:59",
    )
    focus_minutes = 0
    for e in events:
        if _is_focus_work_title(e.get("title") or ""):
            try:
                s = datetime.fromisoformat(e["start_at"])
                ed = datetime.fromisoformat(e["end_at"])
                focus_minutes += max(0, int((ed - s).total_seconds() / 60))
            except Exception:
                continue

    if focus_minutes > 360:  # 6시간 이상
        base += f" 오늘 집중 작업이 약 {focus_minutes // 60}시간이라 좀 많긴 해요. 덜 급한 건 내일로 미뤄도 괜찮아요."
    elif focus_minutes > 0:
        base += f" 오늘 집중 작업은 약 {focus_minutes // 60}시간 정도예요. 무리하지 않는 선에서 해봐요."

    return base


def _handle_happy(text: str) -> str:
    """기쁨/좋은 일 감정 인식 시 함께 기뻐하기."""
    return _get_guard_response("happy")


def _handle_apologetic(text: str) -> str:
    """사과/미안 표현에 대한 부드러운 응답."""
    return _get_guard_response("apologetic")


def _handle_confused(text: str) -> str:
    """혼란/모르겠다 표현에 대한 정리 제안."""
    return _get_guard_response("confused")


def _handle_condition_manual(text: str) -> str:
    """'오늘 컨디션 7점', '기분 6점이야' → journal에 mood_score 저장."""
    m = re.search(r"(\d+)\s*점", text)
    if not m:
        return "몇 점인지 말해 줄래요? 예: 오늘 컨디션 7점이야"
    score = int(m.group(1))
    if not (1 <= score <= 10):
        return "컨디션은 1~10점 사이로 말해 줄래요."
    from db.lifelog import add_journal
    mood = "happy" if score >= 8 else "neutral" if score >= 5 else "tired"
    add_journal(
        content=f"컨디션 {score}점 (수동 입력)",
        mood=mood,
        mood_score=score,
        tags="condition",
    )
    msg_map = {
        (9, 10): f"컨디션 {score}점! 오늘 최상이네요. 기록해 뒀어요.",
        (7, 8): f"컨디션 {score}점, 좋아요! 기록해 뒀어요.",
        (5, 6): f"컨디션 {score}점이군요. 무리하지 말고 차근차근 해봐요.",
        (3, 4): f"컨디션 {score}점, 좀 떨어졌네요. 중요한 것만 처리하고 쉬어요.",
        (1, 2): f"컨디션 {score}점… 오늘은 푹 쉬는 게 최우선이에요.",
    }
    for (lo, hi), msg in msg_map.items():
        if lo <= score <= hi:
            return msg
    return f"컨디션 {score}점으로 기록해 뒀어요."


def _handle_sleep_manual(text: str) -> str:
    """
    '방금 잠들었어', '자러 갈게' → start_sleep
    '지금 일어났어', '기상했어'  → end_sleep (진행 중 세션 있으면 종료)
    """
    from db.sleep_log import start_sleep, end_sleep, get_open_session
    is_sleep = re.search(r"(방금\s*잠들었|자러\s*갈|잘게요?|취침|지금\s*잔다)", text)
    is_wake = re.search(r"(방금\s*일어났|지금\s*일어났|기상했|잠\s*깼|깨어났)", text)

    if is_sleep:
        start_sleep(note="수동 기록")
        return "취침 기록했어요. 잘 자요! 일어나면 말해 줄래요?"

    if is_wake:
        session = get_open_session()
        if session:
            mins = end_sleep(session["id"])
            if mins is not None:
                h, m = divmod(mins, 60)
                duration = f"{h}시간 {m}분" if h > 0 else f"{m}분"
                return f"기상 기록했어요. {duration} 주무셨네요. 오늘도 힘내요!"
            return "기상 기록했어요."
        return "진행 중인 수면 기록이 없어요. '방금 잠들었어'라고 말하면 다음부터 자동으로 기록할게요."

    return "잠들었어요, 또는 일어났어요 라고 말해 줄래요?"


def _handle_late_night_warning(text: str) -> str:
    """
    자정~새벽 4시 사이에 일정 추가/작업 요청이 들어오면
    부드럽게 수면을 권유하는 가드.
    단, 사용자가 명시적으로 작업을 원하면 그냥 실행해야 하므로
    경고만 붙이고 None이 아닌 문자열을 반환하지 않음 → GPT로 넘김.
    이 함수는 RULES에서 직접 호출하지 않고, _enrich_response에서 사용.
    """
    return _get_guard_response("late_night")


def _enrich_response(answer: str, user_text: str) -> str:
    """
    GPT 또는 로컬 응답에 상황별 가드를 자연스럽게 덧붙이는 후처리.
    - 늦은 시간 경고
    - 과밀 일정 경고
    - 빈 하루 힌트
    """
    now = now_local()
    hour = now.hour

    # 늦은 시간 (자정~새벽 4시) 경고: 일정/할일 관련 답변에만 붙임
    if (0 <= hour < 5) and _needs_calendar_context(user_text):
        late_msg = random.choice(_GUARD_RESPONSES["late_night"])
        answer = answer.rstrip() + " " + late_msg

    return answer


RULES = [
    # ── 인사/일상 (우선 매칭, 단 순수 인사만 - 일정/할일 포함 시 제외) ──
    {
        "name": "greeting",
        "pattern": r"^(안녕|하이|헬로|반가워|뭐해|잘\s*지내|오랜만|좋은\s*아침|굿모닝)",
        "exclude": ("일정", "할일", "스케줄", "약속", "미팅", "회의"),
        "handler": _handle_greeting,
    },
    {
        "name": "thanks",
        "pattern": r"(고마워|감사해|땡큐|thanks|감사합니다|고맙습니다|잘\s*됐어|덕분)",
        "handler": _handle_thanks,
    },
    {
        "name": "bye",
        "pattern": r"(잘\s*가|바이|종료|나갈게|다음에|끝낼게|그만할게|잘\s*자)",
        "handler": _handle_bye,
    },
    # ── 감정 인식 (일정/할일 키워드 없을 때만) ──
    {
        "name": "stressed",
        "pattern": r"(짜증|빡쳐|열받|스트레스|미치겠|힘들어|지겨워|귀찮|싫어|짜증나|화나|답답)",
        "exclude": ("일정", "할일", "스케줄"),
        "handler": _handle_stressed,
    },
    {
        "name": "happy",
        "pattern": r"(기분\s*좋|신나|행복|좋은\s*일|잘\s*됐|성공했|합격|붙었|기쁘|최고야|대박)",
        "exclude": ("일정", "할일", "스케줄"),
        "handler": _handle_happy,
    },
    {
        "name": "apologetic",
        "pattern": r"(미안|죄송|잘못했|실수했|sorry|괜히)",
        "exclude": ("일정", "할일", "삭제"),
        "handler": _handle_apologetic,
    },
    {
        "name": "confused",
        "pattern": r"(모르겠|헷갈|어떻게\s*해야|뭘\s*해야|어디서부터|감이\s*안|뭐부터)",
        "exclude": ("일정", "할일", "날씨"),
        "handler": _handle_confused,
    },
    {
        "name": "now_time",
        "pattern": r"(지금|현재).*(몇시|시간)|몇시야|몇 시야",
        "handler": _handle_now_time,
    },
    {
        "name": "weight_query",
        "pattern": r"(오늘\s*)?몸무게\s*(어때|얼마|알려|보여|확인)",
        "handler": _handle_weight_query,
    },
    {
        "name": "weight_record",
        "pattern": r"(몸무게\s*\d|\d+\s*(키로|kg|킬로)|(아침|저녁|낮)\s*\d)",
        "handler": _handle_weight_record,
    },
    {
        "name": "weather_query",
        "pattern": r"(오늘|지금).*(날씨|기온)|날씨(가|는|좀|어때|어떄| 어떠냐| 알려줘)|기온이",
        # 집 위치 설정 문장과 섞여 있으면 이 규칙은 건너뛰고,
        # set_home_location 쪽에서 주소+날씨를 한 번에 처리하도록 한다.
        "exclude": ("우리집", "우리 집", "집은", "집 주소"),
        "handler": _handle_weather_query,
    },
    {
        "name": "set_home_location",
        "pattern": r"(우리\s*집은|집\s*주소는|집은)",
        "handler": _handle_set_home_location,
    },
    {
        "name": "home_location_query",
        "pattern": r"(우리\s*집.*어디|우리집이\s*어디|집이\s*어디|집\s*주소.*뭐였지|집\s*주소.*어디)",
        "handler": _handle_home_location_query,
    },
    {
        "name": "daily_summary",
        "pattern": r"(오늘|어제|내일).*(정리|요약|리뷰|회고)|하루\s*(정리|요약|리뷰|회고)",
        "handler": _handle_daily_summary,
    },
    {
        "name": "weekly_summary",
        "pattern": r"(이번\s*주|지난\s*주|이번주|지난주).*(정리|요약|리포트|리뷰|회고|알려줘|보여줘)",
        "handler": _handle_weekly_summary,
    },
    {
        "name": "monthly_summary",
        "pattern": r"(이번\s*달|지난\s*달|이번달|지난달|이번\s*월|지난\s*월).*(정리|요약|리포트|리뷰|회고|알려줘|보여줘)",
        "handler": _handle_monthly_summary,
    },
    {
        "name": "leave_home_checklist",
        "pattern": r"(외출|나갈|집\s*나가|출근|학교\s*가).*(준비|체크|점검|확인|브리핑|정리)|외출\s*준비|출발\s*브리핑",
        "handler": _handle_leave_home_checklist,
    },
    {
        "name": "sleep_briefing",
        "pattern": r"(취침|자기\s*전|잘\s*시간|잠들기\s*전).*(브리핑|정리|체크)|내일.*(언제\s*자|몇\s*시.*자면)",
        "handler": _handle_sleep_briefing,
    },
    {
        "name": "condition_check",
        "pattern": r"(너무\s*피곤|컨디션이\s*안좋|기운이\s*없|지쳤어|잠을\s*.*\s*시간|잠을\s*못잤)",
        "handler": _handle_condition_check,
    },
    {
        "name": "replan_day",
        "pattern": r"(일정|할일|할\s*일|오늘).*(다시\s*짜|재조정|재정리|재배치)|겹치는\s*일정.*(정리|조정)|밀린\s*할\s*일.*(정리|배치)",
        "handler": _handle_replan_request,
    },
    {
        "name": "duplicate_events_delete",
        "pattern": r"(중복|겹치).*(일정)",
        "handler": _handle_duplicate_events,
    },
    {
        "name": "relative_alarm",
        "pattern": r"\d+\s*(분|시간)\s*(뒤|후|있다가|있다)",
        "handler": _handle_relative_alarm,
    },
    {
        "name": "wake_up_at_time",
        "pattern": r"(\d{1,2})\s*시(\s*\d{1,2}\s*분?|\s*반)?\s*(에)?\s*깨워|깨워.*(\d{1,2})\s*시",
        "handler": _handle_wake_up_at_time,
    },
    {
        "name": "wake_recommend",
        "pattern": r"(오늘|내일).*(깨워|기상|알람)",
        "handler": _handle_wake_recommend,
    },
    {
        "name": "water_record",
        "pattern": r"물\s*(마셨어|마셔|한\s*잔\s*마셔)",
        "handler": _handle_water_record,
    },
    {
        "name": "water_query",
        "pattern": r"(오늘\s*)?물\s*(몇\s*잔|얼마나)\s*(마셨어|드셨어)",
        "handler": _handle_water_query,
    },
    {
        "name": "today_briefing",
        "pattern": r"(오늘|지금|아침).*(브리핑|체크)|브리핑.*(오늘|일정|알람|할일)",
        "handler": _handle_today_briefing,
    },
    {
        "name": "today_events_simple",
        "pattern": r"(오늘|내일).*(일정|스케줄|약속|미팅|회의)",
        "exclude": ("브리핑", "요약", "정리", "삭제", "중복", "겹치"),
        "handler": _handle_today_events,
    },
    {
        "name": "task_list",
        "pattern": r"(할일|할 일)",
        "handler": _handle_task_list,
    },
    {
        "name": "transport_selection",
        "pattern": r"(차로|도보로|대중교통으로|지하철|버스).*(갈게|갈래|가|갈|타고)",
        "handler": _handle_transport_selection,
    },
    {
        "name": "condition_manual",
        "pattern": r"(컨디션|기분|몸\s*상태).{0,10}\d+\s*점|\d+\s*점.{0,10}(컨디션|기분)",
        "exclude": ("일정", "할일"),
        "handler": _handle_condition_manual,
    },
    {
        "name": "sleep_manual",
        "pattern": r"(방금\s*잠들었|자러\s*갈|잘게요?|취침|방금\s*일어났|지금\s*일어났|기상했|잠\s*깼|깨어났)",
        "handler": _handle_sleep_manual,
    },
]


def _local_fast_response(user_text: str) -> str | None:
    """LLM 없이 로컬로 빠르게 응답 가능한 케이스 (RULES 기반)."""
    text = user_text.strip()
    if not text:
        return None

    for rule in RULES:
        if not re.search(rule["pattern"], text):
            continue
        excludes = rule.get("exclude", ())
        if excludes and any(k in text for k in excludes):
            continue
        try:
            result = rule["handler"](text)
            logger.info("Rule %s handled text=%r result=%r", rule["name"], text, result)
            return result
        except Exception as e:
            error_logger.exception("Rule %s failed: %s", rule["name"], e)
            return _get_guard_response("error")

    return None


def _run_tool(name: str, args: dict, user_text: str = "") -> str:
    """도구 실행 후 결과 문자열 반환."""
    try:
        if name == "add_event":
            add_event(
                user_id="default",
                title=args["title"],
                start_at=args["start_at"],
                end_at=args["end_at"],
                location=args.get("location"),
            )
            base_msg = f"일정 '{args['title']}' 추가해 뒀어요."

            # location이 있으면 이동 시간 계산 + 출발 시간 추천
            location = args.get("location")
            if location:
                route_times = get_route_times(
                    origin=get_current_home_address(),
                    destination=location,
                    user_text=user_text,
                )
                route_msg = format_route_times_message(route_times)
                base_msg += " " + route_msg

                # 교통수단이 이미 선택되었으면 출발 시간까지 추천
                selected = route_times.get("selected")
                if selected and args.get("start_at"):
                    commute_min = route_times.get(selected, 30)
                    dep_iso, dep_korean = calculate_departure_time(
                        args["start_at"],
                        commute_minutes=commute_min,
                        prep_minutes=10,
                    )
                    if dep_korean:
                        base_msg += f" 그럼 {dep_korean}쯤 출발하시면 여유 있을 것 같아요."

            return base_msg
        if name == "add_task":
            add_task(user_id="default", title=args["title"], due_at=args.get("due_at"))
            return f"할일 '{args['title']}' 추가해 뒀어요."
        if name == "find_events":
            query = (args.get("query") or "").strip().lower()
            if not query:
                return "검색어가 비었습니다."
            now = now_local()
            start = args.get("start_date") or (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S")
            end = args.get("end_date") or (now + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%S")
            events = list_events(start_date=start, end_date=end)
            matched = [e for e in events if query in (e.get("title") or "").lower()]
            if not matched:
                return "일치하는 일정이 없습니다."
            lines = []
            for e in matched:
                lines.append(
                    f"- id={e['id']} | {e['start_at'][:16]}~{e['end_at'][:16]} | {e['title']}"
                )
            return "검색 결과:\n" + "\n".join(lines)
        if name == "delete_event":
            delete_event(args["event_id"])
            return "일정 삭제해 뒀어요."
        if name == "delete_task":
            delete_task(args["task_id"])
            return "할일 삭제해 뒀어요."
        if name == "find_tasks":
            query = (args.get("query") or "").strip().lower()
            if not query:
                return "검색어가 비었습니다."
            tasks = list_tasks(include_completed=True)
            matched = [t for t in tasks if query in (t.get("title") or "").lower()]
            if not matched:
                return "일치하는 할일이 없습니다."
            lines = []
            for t in matched:
                due = t.get("due_at")[:16] if t.get("due_at") else "-"
                lines.append(f"- id={t['id']} | {due} | {t['title']}")
            return "검색 결과:\n" + "\n".join(lines)
        if name == "complete_task":
            complete_task(args["task_id"])
            return "할일 완료 처리해 뒀어요."
        if name == "update_user_preference":
            key = args.get("key", "")
            value = args.get("value", "")
            if key == "show_profile":
                return profile_summary()
            return update_preference(key, value)

        # ── 라이프로그 도구 ──────────────────────────────────────────────
        if name == "add_exercise":
            from db.lifelog import add_exercise as _add_exercise
            _add_exercise(
                exercise_type=args.get("exercise_type", "운동"),
                duration_minutes=int(args.get("duration_minutes", 30)),
                note=args.get("note"),
            )
            t = args.get("exercise_type", "운동")
            m = args.get("duration_minutes", 30)
            return f"{t} {m}분 운동 기록했어요! 오늘 총 운동 시간에 합산됐어요."

        if name == "add_meal":
            from db.lifelog import add_meal as _add_meal
            _MEAL_KO = {"breakfast": "아침", "lunch": "점심", "dinner": "저녁", "snack": "간식"}
            mt = args.get("meal_type", "meal")
            desc = args.get("description", "")
            _add_meal(meal_type=mt, description=desc)
            return f"{_MEAL_KO.get(mt, mt)} 식사 기록했어요. ({desc})"

        if name == "add_journal":
            from db.lifelog import add_journal as _add_journal
            _add_journal(
                content=args.get("content", ""),
                mood=args.get("mood"),
                mood_score=args.get("mood_score"),
                tags=args.get("tags"),
            )
            return "오늘 일기 저장했어요."

        if name == "query_lifelog":
            from db.lifelog import (
                list_exercise_logs, list_meal_logs, list_journals,
                format_lifelog_for_gpt,
            )
            from db.sleep_log import format_sleep_for_gpt, get_sleep_stats
            qt = args.get("query_type", "weekly_summary")
            days = int(args.get("days", 7))

            if qt == "sleep":
                return format_sleep_for_gpt(user_id="default", days=days)
            elif qt == "exercise":
                logs = list_exercise_logs("default", days)
                if not logs:
                    return f"최근 {days}일간 운동 기록이 없어요."
                total = sum(e.get("duration_minutes", 0) or 0 for e in logs)
                return f"최근 {days}일 운동: {len(logs)}회, 총 {total}분\n" + "\n".join(
                    f"  - {e['recorded_at'][:10]} {e['exercise_type']} {e.get('duration_minutes',0)}분"
                    for e in logs[:5]
                )
            elif qt == "meal":
                logs = list_meal_logs("default", days)
                if not logs:
                    return f"최근 {days}일간 식사 기록이 없어요."
                return f"최근 {days}일 식사 기록 {len(logs)}개:\n" + "\n".join(
                    f"  - {l['recorded_at'][:10]} {l['meal_type']}: {l['description']}"
                    for l in logs[:7]
                )
            elif qt == "journal":
                journals = list_journals("default", days)
                if not journals:
                    return f"최근 {days}일간 일기 기록이 없어요."
                return "\n".join(
                    f"[{j['entry_date']}] {j.get('mood','')} {j['content'][:80]}"
                    for j in journals[:5]
                )
            elif qt == "condition":
                from condition_score import get_score_summary
                return get_score_summary()
            elif qt == "weekly_summary":
                from weekly_report import get_weekly_report_text
                weeks_ago = 1 if days > 7 else 0
                return get_weekly_report_text(weeks_ago=weeks_ago)
            elif qt == "monthly_summary":
                from weekly_report import get_monthly_report_text
                return get_monthly_report_text(months_ago=0)
            else:
                return format_lifelog_for_gpt("default", days)

        if name == "get_condition_score":
            from condition_score import get_score_summary
            return get_score_summary()

        if name == "set_condition_score":
            score = int(args.get("score", 5))
            note = args.get("note", "")
            from db.lifelog import add_journal
            mood = "happy" if score >= 8 else "good" if score >= 6 else "neutral" if score >= 4 else "tired"
            content = f"컨디션 {score}점 (직접 입력)"
            if note:
                content += f" - {note}"
            add_journal(content=content, mood=mood, mood_score=score, tags="condition,manual")
            if _HAS_FCM:
                try:
                    advice = note or ("좋은 컨디션이에요!" if score >= 7 else "무리하지 마세요.")
                    _fcm.condition_alert(score=score, advice=advice)
                except Exception:
                    pass
            label = "아주 좋음" if score >= 9 else "좋음" if score >= 7 else "보통" if score >= 5 else "나쁨" if score >= 3 else "매우 나쁨"
            return f"컨디션 {score}점({label}) 기록했어요.{' ' + note if note else ''}"

    except Exception as e:
        return f"실행 중 오류: {e}"
    return "알 수 없는 도구입니다."


def get_gpt_response(
    client: OpenAI,
    history: list[dict],
    user_text: str,
    session_id: str | None = None,
) -> tuple[str, list[dict]]:
    """GPT-4o-mini로 응답 생성 (캘린더 연동, function calling, day planner)"""
    trimmed_history = history[-(MAX_HISTORY_PAIRS * 2):] if len(history) > (MAX_HISTORY_PAIRS * 2) else history

    if USE_REMOTE_SERVER:
        try:
            remote_payload = RemoteServerClient().assistant_respond(
                user_text,
                user_id="default",
                history=trimmed_history,
                session_id=session_id,
            )
            if remote_payload.get("handled"):
                remote_answer = str(remote_payload.get("answer") or "").strip()
                if remote_answer:
                    remote_answer = _enrich_response(remote_answer, user_text)
                    new_history = trimmed_history + [
                        {"role": "user", "content": user_text},
                        {"role": "assistant", "content": remote_answer},
                    ]
                    logger.info(
                        "Remote assistant response selected. user_text=%r intent=%r answer=%r",
                        user_text,
                        remote_payload.get("intent"),
                        remote_answer,
                    )
                    return remote_answer, new_history
        except Exception:
            logger.debug("Remote assistant response unavailable", exc_info=True)

    # 1) 하루 계획 인텐트면 전용 플로우 (GPT 1회 + 로컬 스케줄러)
    if is_day_plan(user_text):
        base_date = now_local()
        if "모레" in user_text:
            base_date = base_date + timedelta(days=2)
        elif "내일" in user_text:
            base_date = base_date + timedelta(days=1)
        answer = plan_from_text(client, user_text, base_date=base_date)
        new_history = trimmed_history + [
            {"role": "user", "content": user_text},
            {"role": "assistant", "content": answer},
        ]
        logger.info("Day plan handled via day_planner. user_text=%r answer=%r", user_text, answer)
        return answer, new_history

    # 2) 로컬 룰로 처리 가능한 경우
    local_answer = _local_fast_response(user_text)
    if local_answer is not None:
        local_answer = _enrich_response(local_answer, user_text)
        new_history = trimmed_history + [
            {"role": "user", "content": user_text},
            {"role": "assistant", "content": local_answer},
        ]
        logger.info("Local response selected. user_text=%r answer=%r", user_text, local_answer)
        return local_answer, new_history

    profile_prompt = build_profile_prompt()
    # ── 컨디션 스코어 컨텍스트 ────────────────────────────────────────
    condition_ctx = ""
    try:
        from condition_score import get_today_score
        condition_ctx = "\n\n" + get_today_score().for_gpt()
    except Exception:
        pass
    # ── 무드 트래커 컨텍스트 ──────────────────────────────────────────
    mood_ctx = ""
    try:
        from mood_tracker import MoodTracker
        # history의 마지막 몇 개 사용자 발화를 분석에 활용
        recent_texts = [
            m["content"] for m in (history or [])[-10:]
            if m.get("role") == "user"
        ]
        mood_state = MoodTracker().analyze(recent_texts=recent_texts, user_id="default")
        mood_ctx = mood_state.for_gpt()
    except Exception:
        pass
    base_prompt = SYSTEM_PROMPT + profile_prompt + condition_ctx + mood_ctx
    system_content = base_prompt
    if _needs_calendar_context(user_text):
        calendar_ctx = _get_calendar_context()
        system_content = f"{base_prompt}\n\n{calendar_ctx}"

    messages = [{"role": "system", "content": system_content}]
    max_items = MAX_HISTORY_PAIRS * 2
    trimmed = history[-max_items:] if len(history) > max_items else history
    messages.extend(trimmed)
    messages.append({"role": "user", "content": user_text})

    tools = _select_tools(user_text)
    while True:
        response = client.chat.completions.create(
            model=GPT_MODEL,
            messages=messages,
            tools=tools if tools else None,
            tool_choice="auto" if tools else None,
        )
        usage = getattr(response, "usage", None)
        if usage:
            input_tokens = getattr(usage, "prompt_tokens", None) or getattr(usage, "input_tokens", None) or 0
            output_tokens = getattr(usage, "completion_tokens", None) or getattr(usage, "output_tokens", None) or 0
            logger.info(
                "GPT call usage: input=%s output=%s total=%s",
                input_tokens,
                output_tokens,
                getattr(usage, "total_tokens", None),
            )
            try:
                from db.usage_log import log_gpt
                log_gpt(session_id, int(input_tokens), int(output_tokens), user_text=user_text)
            except Exception:
                pass

        msg = response.choices[0].message

        if not msg.tool_calls:
            answer = msg.content or ""
            answer = _enrich_response(answer, user_text)
            new_history = trimmed + [
                {"role": "user", "content": user_text},
                {"role": "assistant", "content": answer},
            ]
            logger.info("GPT response used. user_text=%r answer=%r", user_text, answer)
            return answer, new_history

        tool_names = [tc.function.name for tc in msg.tool_calls]
        logger.info("GPT requested tools: %s", tool_names)

        messages.append(msg)
        for tc in msg.tool_calls:
            name = tc.function.name
            args = json.loads(tc.function.arguments)
            result = _run_tool(name, args, user_text=user_text)
            logger.info("Tool executed: %s args=%r result=%r", name, args, result)
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": result,
            })


def speak_tts(client: OpenAI | None, text: str, session_id: str | None = None) -> None:
    """
    텍스트를 음성으로 재생.

    USE_LOCAL_TTS=True  → edge-tts (로컬, 무료, 인터넷 필요)
    USE_LOCAL_TTS=False → OpenAI TTS API (유료)
    로컬 실패 시 자동으로 API 폴백.
    """
    if not text:
        return

    if USE_LOCAL_TTS:
        import local_tts
        success = local_tts.speak(text, voice=LOCAL_TTS_VOICE, output_device=OUTPUT_DEVICE)
        if success:
            try:
                from db.usage_log import log_tts
                log_tts(session_id, len(text), is_local=True)
            except Exception:
                pass
            return
        logger.warning("로컬 TTS 실패 → OpenAI TTS API 폴백")

    # OpenAI TTS API
    chars = len(text)
    tts_usd = (chars / 1000.0) * TTS1_USD_PER_1K_CHAR
    logger.info("TTS API usage: chars=%d usd=%.6f", chars, tts_usd)
    try:
        from db.usage_log import log_tts
        log_tts(session_id, chars, is_local=False)
    except Exception:
        pass

    if client is None:
        raise RuntimeError("OpenAI TTS client is not available.")

    audio_resp = client.audio.speech.create(
        model=TTS_MODEL,
        voice=TTS_VOICE,
        input=text,
        response_format="wav",
    )
    audio_bytes = audio_resp.read()
    data, samplerate = sf.read(io.BytesIO(audio_bytes), dtype="float32")
    sd.play(data, samplerate, device=OUTPUT_DEVICE)
    sd.wait()


def main():
    api_key = os.getenv("OPENAI_API_KEY")
    remote_server = RemoteServerClient() if USE_REMOTE_SERVER else None
    if not api_key:
        print("❌ OPENAI_API_KEY 환경변수를 설정해 주세요.")
        print("   Windows: set OPENAI_API_KEY=sk-...")
        print("   Linux:   export OPENAI_API_KEY=sk-...")
        print("   또는 .env 파일에 OPENAI_API_KEY=sk-... 추가")
        print("   참고: 서버 모드는 준비 중이며, 현재는 로컬 클라이언트도 API 키가 필요합니다.")
        sys.exit(1)

    client = OpenAI(api_key=api_key)

    # DB 초기화 (없으면)
    try:
        from init_db import init_db
        init_db()
    except Exception:
        pass

    print("=" * 50)
    print("  🤖 Aria_home_ai - ARIA 음성 비서")
    print("  마이크 → Whisper → GPT → 텍스트 + 캘린더 연동")
    if USE_REMOTE_SERVER:
        health = remote_server.safe_health() if remote_server else None
        if health and health.get("ok"):
            print(f"  ☁ 서버 모드: {ARIA_SERVER_URL} 연결됨")
        else:
            print(f"  ⚠ 서버 모드: {ARIA_SERVER_URL} 연결 확인 실패")
    else:
        print("  💻 로컬 단독 모드: AI 로직을 이 기기에서 직접 처리합니다")
    print("=" * 50)

    # ── 화자 인증 초기화 ────────────────────────────────────────────────
    from voice_verifier import VoiceVerifier
    _voice_verifier = VoiceVerifier()
    if _voice_verifier.is_registered:
        print(f"  🔐 화자 인증 활성: {_voice_verifier.name} (임계값 {_voice_verifier.threshold:.0%})")
    else:
        print("  🔓 화자 인증 비활성  →  python voice_registrar.py --name 이름")

    # ── 웨이크워드 초기화 ────────────────────────────────────────────────
    import threading as _threading
    _wake_payload: dict | None = None
    _wake_event = _threading.Event()   # 웨이크워드 감지 신호

    _wake_listener = None
    _wake_mode = False
    try:
        from wake_word_listener import WakeWordListener
        def _on_wake(payload=None):
            nonlocal _wake_payload
            _wake_payload = payload if isinstance(payload, dict) else None
            _wake_event.set()

        _wake_listener = WakeWordListener(on_wake=_on_wake)
        _wake_listener.start()
        _wake_mode = True
        print("  🎙  웨이크워드 활성: \"아리아\" 라고 부르면 시작해요")
    except Exception as _we:
        print(f"  ⚠  웨이크워드 비활성 ({_we})")
        print("     설치: pip install faster-whisper")
        print("  Enter: 녹음 | q: 종료 | h: 대화 초기화")

    print("=" * 50)

    # ── 대화 기록 DB 로드 (오늘 세션 이어받기) ──────────────────────────────
    try:
        history: list[dict] = load_history(max_pairs=MAX_HISTORY_PAIRS)
        if history:
            turns = len(history) // 2
            print(f"  💬 오늘 대화 기록 {turns}턴 이어받음")
    except Exception:
        history = []

    def _stop_tts_playback() -> None:
        try:
            import local_tts
            local_tts.stop()
        except Exception:
            pass
        try:
            sd.stop()
        except Exception:
            pass

    def _watch_for_barge_in(tts_thread) -> bool:
        vad = webrtcvad.Vad(2)
        frame_duration = 0.02
        frame_size = int(SAMPLE_RATE * frame_duration)
        consecutive_speech = 0
        noise_floor = 0.003
        recent_frames: deque[np.ndarray] = deque(maxlen=18)
        started_at = time.time()

        try:
            with sd.InputStream(
                samplerate=SAMPLE_RATE,
                channels=CHANNELS,
                dtype="float32",
                device=INPUT_DEVICE,
                blocksize=frame_size,
            ) as stream:
                while tts_thread.is_alive():
                    frame, _overflowed = stream.read(frame_size)
                    frame = np.asarray(frame, dtype=np.float32)
                    if frame.ndim > 1:
                        frame = frame[:, 0]
                    if frame.size == 0:
                        continue

                    recent_frames.append(frame.copy())
                    rms = float(np.sqrt(np.mean(frame ** 2)))
                    observed = min(rms, noise_floor * 2.0 if noise_floor > 0 else rms)
                    noise_floor = (noise_floor * 0.985) + (observed * 0.015)
                    speech_gate = max(0.007, noise_floor * 1.8)
                    pcm16 = (np.clip(frame, -1.0, 1.0) * 32767).astype(np.int16).tobytes()
                    is_speech = vad.is_speech(pcm16, SAMPLE_RATE) and rms >= speech_gate

                    if is_speech:
                        if (time.time() - started_at) < 0.45:
                            continue
                        consecutive_speech += 1
                    else:
                        consecutive_speech = max(0, consecutive_speech - 1)

                    if consecutive_speech >= 12:
                        candidate = np.concatenate(list(recent_frames)) if recent_frames else frame
                        if _looks_like_barge_in_speech(candidate):
                            logger.info("Barge-in detected during TTS")
                            return True
                        consecutive_speech = max(0, consecutive_speech - 4)
        except Exception:
            logger.debug("Barge-in monitor unavailable", exc_info=True)

        return False

    def _speak_tts_interruptible(text: str, session_id: str | None = None) -> bool:
        restart_wake_listener = bool(_wake_listener and _wake_mode)
        if restart_wake_listener:
            try:
                _wake_listener.stop()
            except Exception:
                logger.debug("Failed to stop wake listener before TTS", exc_info=True)

        tts_thread = _threading.Thread(
            target=speak_tts,
            args=(client, text),
            kwargs={"session_id": session_id},
            daemon=True,
        )
        tts_thread.start()

        interrupted = _watch_for_barge_in(tts_thread)
        if interrupted:
            _stop_tts_playback()

        tts_thread.join(timeout=2.0)

        if restart_wake_listener:
            try:
                _wake_listener.start()
                _wake_listener.pause(duration=0.4)
            except Exception:
                logger.debug("Failed to restart wake listener after TTS", exc_info=True)

        return interrupted

    def _handle_transcribed_text(transcribed: str, session_id: str | None = None) -> None:
        nonlocal history

        if not transcribed or not transcribed.strip():
            print("   ???뚯꽦??媛먯??섏? ?딆븯?듬땲??")
            return

        normalized_text = _normalize_domain_text(transcribed)
        print(f"\n   ?뱷 ?몄떇??留? {normalized_text}")
        logger.info("STT recognized text: raw=%r normalized=%r", transcribed, normalized_text)

        if not _is_valid_user_text(normalized_text):
            msg = _get_guard_response("noise")
            logger.info("User text filtered as noise. text=%r", normalized_text)
            print(f"\n   ?쨼 AI ?묐떟:\n   {msg}\n")
            if TTS_ENABLED:
                try:
                    _speak_tts_interruptible(msg, session_id=session_id)
                except Exception as tts_err:
                    print(f"   ??TTS ?ъ깮 ?ㅽ뙣: {tts_err}")
                    error_logger.exception("TTS error (noise response)")
            return

        answer, history = get_gpt_response(client, history, normalized_text, session_id=session_id)
        print(f"\n   ?쨼 AI ?묐떟:\n   {answer}\n")

        try:
            save_turn(normalized_text, answer)
        except Exception:
            pass

        if TTS_ENABLED:
            try:
                interrupted = _speak_tts_interruptible(answer, session_id=session_id)
                if interrupted:
                    print("   ?뚮━瑜??щŹ異췄?댁슂. ?댁뼱??留먰븯硫??붾줈 ?ㅼ쓣寃뚯슂.")
                    _process_command()
            except Exception as tts_err:
                print(f"   ??TTS ?ъ깮 ?ㅽ뙣: {tts_err}")
                error_logger.exception("TTS error")

    def _process_command(
        prefilled_text: str | None = None,
        wake_payload: dict | None = None,
    ):
        """녹음 → 화자 인증 → Whisper → GPT → TTS 공통 처리"""
        nonlocal history

        # 웨이크워드 리스너가 같은 마이크를 쓰므로, 명령 녹음 중 일시 중단
        if _wake_listener:
            _wake_listener.pause(duration=4.0)

        try:
            from db.usage_log import new_session_id
            session_id = new_session_id()
        except Exception:
            session_id = None

        if prefilled_text and prefilled_text.strip():
            carry_over_text = prefilled_text.strip()
            carry_over_score = float((wake_payload or {}).get("match_score") or 0.0)
            if _should_use_wake_carry_over(carry_over_text, match_score=carry_over_score):
                logger.info("Using wake carry-over command text: %r", carry_over_text)
                _handle_transcribed_text(carry_over_text, session_id=session_id)
                return
            logger.info(
                "Wake carry-over rejected. Falling back to live capture. text=%r score=%.3f",
                carry_over_text,
                carry_over_score,
            )
            _acknowledge_wake()
            time.sleep(0.18)

        audio_path = record_audio_vad(max_duration=12, silence_duration=1.1, vad_aggressiveness=2)

        # 화자 인증
        if _voice_verifier.is_registered:
            try:
                audio_data, sr = sf.read(str(audio_path), dtype="float32")
                if audio_data.ndim > 1:
                    audio_data = audio_data[:, 0]
                v_result = _voice_verifier.verify(audio_data, sr)
                if not v_result.is_me:
                    print(
                        f"   🔒 등록된 목소리가 아닙니다. "
                        f"(유사도: {v_result.similarity:.0%} / 기준: {v_result.threshold:.0%})"
                    )
                    audio_path.unlink(missing_ok=True)
                    return
            except Exception:
                pass

        try:
            transcribed = transcribe_with_whisper(client, audio_path, session_id=session_id)
        finally:
            audio_path.unlink(missing_ok=True)

        _handle_transcribed_text(transcribed, session_id=session_id)
        return

        if not transcribed or not transcribed.strip():
            print("   ⚠ 음성이 감지되지 않았습니다.")
            return

        print(f"\n   📝 인식된 말: {transcribed}")
        logger.info("STT recognized text: %r", transcribed)

        if not _is_valid_user_text(transcribed):
            msg = _get_guard_response("noise")
            logger.info("User text filtered as noise. text=%r", transcribed)
            print(f"\n   🤖 AI 응답:\n   {msg}\n")
            if TTS_ENABLED:
                try:
                    _speak_tts_interruptible(msg, session_id=session_id)
                except Exception as tts_err:
                    print(f"   ⚠ TTS 재생 실패: {tts_err}")
                    error_logger.exception("TTS error (noise response)")
            return

        answer, history = get_gpt_response(client, history, transcribed, session_id=session_id)
        print(f"\n   🤖 AI 응답:\n   {answer}\n")

        # 대화 DB 저장 (재시작 후 맥락 유지)
        try:
            save_turn(transcribed, answer)
        except Exception:
            pass

        if TTS_ENABLED:
            try:
                speak_tts(client, answer, session_id=session_id)
            except Exception as tts_err:
                print(f"   ⚠ TTS 재생 실패: {tts_err}")
                error_logger.exception("TTS error")

    try:
        if _wake_mode:
            # ── 웨이크워드 모드 ─────────────────────────────────────────
            print("\n  대기 중... \"아리아\" 라고 부르거나 Enter를 눌러 시작")
            print("  (q + Enter: 종료  |  h + Enter: 대화 초기화)\n")

            import select
            import sys as _sys

            while True:
                # 웨이크워드 또는 키 입력 대기 (0.2초 폴링)
                _wake_event.wait(timeout=0.05)

                # 키보드 입력 확인 (논블로킹)
                kb_input = ""
                if _sys.platform == "win32":
                    import msvcrt
                    if msvcrt.kbhit():
                        line_chars = []
                        while True:
                            ch = msvcrt.getwche()
                            if ch in ("\r", "\n"):
                                print()
                                break
                            line_chars.append(ch)
                        raw = "".join(line_chars).strip().lower()
                        kb_input = raw if raw else "enter"  # Enter만 누르면 "enter"
                else:
                    rlist, _, _ = select.select([_sys.stdin], [], [], 0)
                    if rlist:
                        kb_input = _sys.stdin.readline().strip().lower()

                if kb_input == "q":
                    print("👋 종료합니다.")
                    break
                if kb_input == "h":
                    history = []
                    try:
                        clear_chat_history()
                    except Exception:
                        pass
                    print("   🧹 대화 기록 초기화\n")
                    continue

                # 웨이크워드 또는 Enter 트리거 (빈 문자열은 트리거 아님)
                if _wake_event.is_set() or kb_input == "enter":
                    prefilled_text = None
                    wake_payload = None
                    if _wake_event.is_set():
                        wake_payload = _wake_payload
                        prefilled_text = ((_wake_payload or {}).get("command_text") or "").strip() or None
                        print("\n  [아리아 감지] 명령을 말씀하세요!")
                        if not prefilled_text:
                            _acknowledge_wake()
                    _wake_event.clear()
                    _wake_payload = None
                    try:
                        _process_command(prefilled_text=prefilled_text, wake_payload=wake_payload)
                    except Exception as e:
                        print(f"   ❌ 오류: {e}")
                        error_logger.exception("Command processing error")
                    print("\n  대기 중... \"아리아\" 라고 부르거나 Enter를 눌러 시작")

        else:
            # ── Enter 모드 (fallback) ────────────────────────────────────
            while True:
                user_input = input("\n▶ Enter를 눌러 녹음 시작 (q: 종료, h: 초기화): ").strip().lower()
                if user_input == "q":
                    print("👋 종료합니다.")
                    break
                if user_input == "h":
                    history = []
                    try:
                        clear_chat_history()
                    except Exception:
                        pass
                    print("   🧹 대화 기록 초기화")
                    continue
                try:
                    _process_command()
                except Exception as e:
                    print(f"   ❌ 오류: {e}")
                    error_logger.exception("Command processing error")

    except KeyboardInterrupt:
        print("\n👋 종료합니다.")
    finally:
        if _wake_listener:
            _wake_listener.stop()


if __name__ == "__main__":
    main()



