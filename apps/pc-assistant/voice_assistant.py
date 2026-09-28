"""
Aria_home_ai - ARIA 음성 비서
마이크 → 로컬 STT → 규칙/서버 응답 → 로컬 TTS + 캘린더 연동

실행: python voice_assistant.py
OpenAI API는 ARIA_ALLOW_PAID_AI=true일 때만 자동 사용

크로스플랫폼: Windows / Linux(라즈베리파이)
 - 설정은 config.py에서 관리 (하드웨어 경로 등)
 - 소스 코드 배포 → 이식 시 pip install + config 수정만 하면 됨
"""

import builtins
import concurrent.futures
import json
import logging
import os
import random
import sys
import tempfile
import webbrowser
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path
import re
import time
import io
from urllib.parse import urlparse

import numpy as np
import webrtcvad
from dotenv import load_dotenv
from app_runtime import env_paths, logs_dir

for _env_path in env_paths():
    load_dotenv(_env_path)
import sounddevice as sd
import soundfile as sf
from openai import OpenAI
from time_utils import now_local

from audio_input import VAD_COMPATIBLE_SAMPLE_RATES, choose_input_stream_config, resample_audio
from audio_enhancement import audio_quality_stats, enhance_for_stt
from stt_corrections import correct_stt_text_with_flag
from config import (
    CHANNELS,
    COMMAND_END_SILENCE_SEC,
    COMMAND_MAX_RECORD_SEC,
    COMMAND_MIN_SPEECH_SEC,
    GPT_MODEL,
    INPUT_DEVICE,
    MAX_HISTORY_PAIRS,
    RECORD_SECONDS,
    SAMPLE_RATE,
    SYSTEM_PROMPT,
    VOICE_SYSTEM_PROMPT,
    TTS_ENABLED,
    ENABLE_AUTONOMOUS_TRIGGERS,
    ENABLE_PROACTIVE_ALERTS,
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
    ARIA_ALLOW_PAID_AI,
    VOICE_ACCESS_MODE,
)
from remote_server_client import RemoteServerClient
from desktop_platform import get_desktop_platform_profile, play_wake_ack, poll_console_command
from tts_client import speak_tts as shared_speak_tts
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
from intent_handlers import (
    _needs_calendar_context,
    _format_korean_time,
    _format_alarm_datetime,
    _get_guard_response,
    _local_fast_response,
    _enrich_response,
    RULES,
)

STT_INITIAL_PROMPT = (
    "아리아 개인 AI 비서와의 한국어 음성 대화입니다. "
    "자주 나오는 말: 아리아, 일정, 할 일, 알람, 깨워줘, 브리핑, 날씨, "
    "출발, 집, 오늘, 내일, 모레, 오전, 오후."
)

COMMON_FALSE_TRANSCRIPTS = {
    "시청해주셔서 감사합니다",
    "시청해 주셔서 감사합니다",
    "감사합니다",
    "고맙습니다",
}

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
    _log_dir = logs_dir() # 로그 디렉토리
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
    """Give immediate feedback right after wake detection."""
    play_wake_ack(
        WAKE_ACK_MODE,
        WAKE_ACK_TEXT,
        output_device=OUTPUT_DEVICE,
        local_tts_voice=LOCAL_TTS_VOICE,
    )


def _prepare_audio_for_stt(audio_data: np.ndarray, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Lightweight cleanup so STT is more tolerant of weak or noisy input."""
    if audio_data is None:
        return audio_data
    return enhance_for_stt(audio_data, sample_rate)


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

    normalized, corrected = correct_stt_text_with_flag(normalized)
    if corrected:
        logger.info("STT correction applied: %r -> %r", text, normalized)

    normalized = normalized.replace('"', "").replace("'", "")
    normalized = re.sub(r"\s+", " ", normalized).strip()
    normalized = re.sub(r"^(아리아|aria)[,.\s]*(야|아|야아)?\s*", "", normalized, flags=re.IGNORECASE).strip()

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

    if re.search(r"(일정|할\s*일|메모|기록|브리핑)", normalized):
        normalized = re.sub(r"해 조", "해줘", normalized)
        normalized = re.sub(r"알려 조", "알려줘", normalized)
        normalized = re.sub(r"정리 해", "정리해", normalized)

    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized


def record_audio(duration_sec: int = RECORD_SECONDS) -> Path:
    """마이크로부터 오디오를 녹음하고 WAV 파일로 저장 (고정 길이)"""
    print(f"\n🎤 {duration_sec}초 동안 말씀해 주세요... (녹음 중)")
    stream_config = choose_input_stream_config(
        INPUT_DEVICE,
        requested_samplerate=SAMPLE_RATE,
        channels=CHANNELS,
        candidate_samplerates=VAD_COMPATIBLE_SAMPLE_RATES,
    )
    audio_data = sd.rec(
        int(duration_sec * stream_config.samplerate),
        samplerate=stream_config.samplerate,
        channels=stream_config.channels,
        dtype=np.float32,
        device=stream_config.device,
    )
    sd.wait()
    print("   ✓ 녹음 완료. 처리 중...")

    before_stats = audio_quality_stats(audio_data, int(stream_config.samplerate))
    audio_data = _prepare_audio_for_stt(audio_data, int(stream_config.samplerate))
    after_stats = audio_quality_stats(audio_data, int(stream_config.samplerate))
    logger.info("Audio quality fixed-record before=%r after=%r", before_stats, after_stats)
    tmp_file = Path(tempfile.gettempdir()) / TEMP_FILENAME
    sf.write(tmp_file, audio_data, stream_config.samplerate)
    return tmp_file


# ── 시맨틱 엔드포인팅: 부분 전사로 문장 완결 여부 판단 ────────────────────────
# 한국어는 동사-종결어미로 끝나므로, 조사/연결어미로 끝나면 아직 말이 남은 것.
_INCOMPLETE_ENDINGS = (
    "그리고", "그래서", "하고", "인데", "면서", "다가", "라서",
    "은", "는", "이", "가", "을", "를", "에", "에서", "로", "으로",
    "의", "도", "와", "과", "랑", "이랑", "부터", "까지", "보다",
    "한테", "께", "같이", "말고", "근데", "고", "서",
)
_COMPLETE_ENDINGS = (
    "줘", "요", "다", "까", "니", "야", "해", "자", "어", "지",
    "라", "게", "죠", "네", "래", "봐", "워", "춰", "켜", "꺼", "때",
)


def _utterance_looks_complete(text: str) -> bool:
    """부분 전사 텍스트가 완결된 명령/문장으로 보이는지 판단. 애매하면 False(안전)."""
    t = re.sub(r"[\s.,!?~…]+$", "", (text or "").strip())
    if len(t) < 2:
        return False
    for ending in sorted(_INCOMPLETE_ENDINGS, key=len, reverse=True):
        if t.endswith(ending):
            return False
    return t.endswith(_COMPLETE_ENDINGS)


def record_audio_vad(
    max_duration: int = 20,
    silence_duration: float = 2.0,
    vad_aggressiveness: int = 2,
    lead_in_audio: np.ndarray | None = None,
    no_speech_timeout: float | None = None,
) -> Path | None:
    """
    VAD 기반 녹음: 사용자가 말하는 동안 계속 듣다가
    일정 시간(기본 2초) 이상 조용하면 자동으로 종료.
    webrtcvad를 사용해 사람 말 위주의 구간만 인식.
    짧은 생각 시간(1초 이내 정적)은 허용.

    lead_in_audio: barge-in 등에서 이미 캡처된 발화(16kHz float32).
    녹음 결과 앞에 이어붙여 첫 마디가 유실되지 않게 한다.
    no_speech_timeout: 이 시간(초) 안에 발화가 없으면 None 반환 (연속 대화 창).
    """
    if no_speech_timeout is None:
        print("\n🎤 말씀하시면 됩니다. (잠깐 생각하는 정도의 침묵은 괜찮아요)")

    vad = webrtcvad.Vad(vad_aggressiveness)
    audio_frames: list[bytes] = []
    silence_start: float | None = None
    last_speech_at: float | None = None
    start_time = time.time()
    speech_seen = False
    consecutive_speech = 0
    min_speech_frames = 5
    speech_frame_count = 0
    noise_floor = 0.003

    # lead-in이 있으면 이미 발화가 시작된 상태로 간주 —
    # 사용자가 lead-in 안에서 말을 끝냈어도 max_duration까지 기다리지 않게 한다.
    if lead_in_audio is not None and getattr(lead_in_audio, "size", 0):
        speech_seen = True
        last_speech_at = start_time
        speech_frame_count = int((lead_in_audio.size / float(SAMPLE_RATE)) / 0.02)

    stream_config = choose_input_stream_config(
        INPUT_DEVICE,
        requested_samplerate=SAMPLE_RATE,
        channels=CHANNELS,
        candidate_samplerates=VAD_COMPATIBLE_SAMPLE_RATES,
    )
    actual_sample_rate = stream_config.samplerate
    frame_duration = 0.02  # 20ms (webrtcvad 권장)
    frame_size = int(actual_sample_rate * frame_duration)  # 샘플 개수
    block_duration = frame_duration
    min_speech_seconds = max(COMMAND_MIN_SPEECH_SEC, min_speech_frames * frame_duration)

    def callback(indata, frames, time_info, status):
        nonlocal audio_frames, silence_start, speech_seen, consecutive_speech, noise_floor, last_speech_at, speech_frame_count
        if status:
            print(status, file=sys.stderr)
        # int16 PCM으로 변환 후 VAD 적용
        frame = np.asarray(indata, dtype=np.float32)
        if frame.ndim > 1:
            frame = frame[:, 0]
        rms = float(np.sqrt(np.mean(frame ** 2))) if frame.size else 0.0
        observed = min(rms, noise_floor * 2.0 if noise_floor > 0 else rms)
        noise_floor = (noise_floor * 0.985) + (observed * 0.015)
        speech_gate = max(0.005, noise_floor * 1.6)
        pcm16 = (np.clip(frame, -1.0, 1.0) * 32767).astype(np.int16).tobytes()
        # webrtcvad는 정확히 10/20/30ms 프레임을 기대하므로, 잘 맞는 blocksize 사용
        is_speech = vad.is_speech(pcm16, actual_sample_rate) and rms >= speech_gate
        audio_frames.append(pcm16)
        now = time.time()
        if is_speech:
            consecutive_speech += 1
            speech_frame_count += 1
            if consecutive_speech >= min_speech_frames:
                speech_seen = True
                last_speech_at = now
            silence_start = None
        else:
            consecutive_speech = 0
            if speech_seen and silence_start is None:
                silence_start = now

    # ── 시맨틱 엔드포인팅 준비 ────────────────────────────────────────────────
    try:
        from config import ENDPOINT_EARLY_SILENCE_SEC, SEMANTIC_ENDPOINTING
        endpointing_enabled = SEMANTIC_ENDPOINTING and USE_LOCAL_STT
    except ImportError:
        endpointing_enabled = False
        ENDPOINT_EARLY_SILENCE_SEC = 0.9

    import threading as _ep_threading
    endpoint_state = {"busy": False, "checked_count": -1, "complete": False}

    def _endpoint_probe(snapshot: bytes, snap_count: int) -> None:
        """침묵 중 부분 전사 → 문장 완결 여부 저장. 별도 스레드에서 실행."""
        try:
            arr = np.frombuffer(snapshot, dtype=np.int16).astype(np.float32) / 32767.0
            if actual_sample_rate != SAMPLE_RATE:
                arr = resample_audio(arr, actual_sample_rate, SAMPLE_RATE)
            import local_stt
            partial = local_stt.transcribe_array_quick(arr, SAMPLE_RATE)
            endpoint_state["complete"] = _utterance_looks_complete(partial)
            if endpoint_state["complete"]:
                logger.info("Semantic endpoint: utterance complete %r", partial)
        except Exception:
            endpoint_state["complete"] = False
        finally:
            endpoint_state["checked_count"] = snap_count
            endpoint_state["busy"] = False

    try:
        with sd.InputStream(
            samplerate=actual_sample_rate,
            channels=stream_config.channels,
            dtype="float32",  # we convert to int16 ourselves
            device=stream_config.device,
            blocksize=frame_size,
            callback=callback,
        ):
            while True:
                sd.sleep(int(block_duration * 1000))
                now = time.time()
                spoken_duration = speech_frame_count * frame_duration
                adaptive_silence = silence_duration
                if spoken_duration < 1.5:
                    adaptive_silence = max(adaptive_silence, silence_duration + 0.55)
                elif spoken_duration < 3.0:
                    adaptive_silence = max(adaptive_silence, silence_duration + 0.25)

                # ── 시맨틱 엔드포인팅: 문장이 끝났으면 침묵을 다 안 기다리고 종료 ──
                if endpointing_enabled and speech_seen and silence_start is not None:
                    silence_elapsed = now - silence_start
                    # 새 발화가 쌓였고 여유 침묵이 생기면 백그라운드 부분 전사
                    if (
                        not endpoint_state["busy"]
                        and endpoint_state["checked_count"] != speech_frame_count
                        and silence_elapsed >= 0.55
                        and spoken_duration >= min_speech_seconds
                    ):
                        endpoint_state["busy"] = True
                        snap = b"".join(audio_frames)
                        _ep_threading.Thread(
                            target=_endpoint_probe,
                            args=(snap, speech_frame_count),
                            daemon=True,
                        ).start()
                    # 판정이 '완결'이고 그 뒤 새 발화가 없으면 조기 종료
                    if (
                        endpoint_state["complete"]
                        and endpoint_state["checked_count"] == speech_frame_count
                        and last_speech_at is not None
                        and silence_elapsed >= ENDPOINT_EARLY_SILENCE_SEC
                        and (now - last_speech_at) >= ENDPOINT_EARLY_SILENCE_SEC
                        and (now - start_time) > 1.1
                    ):
                        logger.info("Semantic endpoint: early stop after %.2fs silence", silence_elapsed)
                        break

                # 연속 대화 창: 제한 시간 안에 발화가 없으면 조용히 포기
                if (
                    no_speech_timeout is not None
                    and not speech_seen
                    and (now - start_time) >= no_speech_timeout
                ):
                    return None

                # 최소 1초 이상은 들어보고 판단 (너무 빨리 끊기지 않도록)
                if (
                    speech_seen
                    and silence_start is not None
                    and last_speech_at is not None
                    and spoken_duration >= min_speech_seconds
                    and (now - silence_start) >= adaptive_silence
                    and (now - last_speech_at) >= adaptive_silence
                    and (now - start_time) > 1.1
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
    if actual_sample_rate != SAMPLE_RATE:
        audio_data = resample_audio(audio_data, actual_sample_rate, SAMPLE_RATE)
    if lead_in_audio is not None and getattr(lead_in_audio, "size", 0):
        audio_data = np.concatenate([np.asarray(lead_in_audio, dtype=np.float32), audio_data])
    before_stats = audio_quality_stats(audio_data, SAMPLE_RATE)
    audio_data = _prepare_audio_for_stt(audio_data, SAMPLE_RATE)
    after_stats = audio_quality_stats(audio_data, SAMPLE_RATE)
    logger.info("Audio quality vad-record before=%r after=%r", before_stats, after_stats)
    print("   ✓ 녹음 종료. 처리 중...")

    tmp_file = Path(tempfile.gettempdir()) / TEMP_FILENAME
    sf.write(tmp_file, audio_data, SAMPLE_RATE)
    return tmp_file


def transcribe_with_whisper(client: OpenAI | None, audio_path: Path, session_id: str | None = None) -> str:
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

    if client is None:
        raise RuntimeError("OpenAI STT client is not available. Enable local STT or configure OPENAI_API_KEY.")

    with open(audio_path, "rb") as f:
        transcript = client.audio.transcriptions.create(
            model=WHISPER_MODEL,
            file=f,
            response_format="text",
            language="ko",
            prompt=STT_INITIAL_PROMPT,
        )
    text = transcript.text if hasattr(transcript, "text") else str(transcript)
    if text.replace(".", "").strip() in COMMON_FALSE_TRANSCRIPTS:
        logger.info("Whisper API 흔한 무음 환각 필터링: %r", text)
        return ""
    return text


from user_profile import update_preference, build_profile_prompt, profile_summary
from db.chat_history import save_turn, load_history, clear_history as clear_chat_history


def _console_safe(value) -> str:
    text = str(value)
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    return text.encode(encoding, errors="replace").decode(encoding, errors="replace")


def print(*args, **kwargs):  # type: ignore[override]
    safe_args = tuple(_console_safe(arg) for arg in args)
    return builtins.print(*safe_args, **kwargs)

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
    "앞으로", "지시사항", "규칙",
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
    compact = re.sub(r"\s+", "", text)
    has_calendar_word = any(k in text for k in ("일정", "스케줄", "약속", "회의", "미팅", "병원", "예약"))
    has_task_word = any(k in text for k in ("할 일", "할일", "해야", "해야 돼", "해야해", "체크리스트", "todo"))
    has_time_hint = bool(re.search(r"\d|오늘|내일|모레|오전|오후|새벽|저녁|밤|시|분|다음\s*주|이번\s*주", text))
    has_query = any(k in text for k in ("보여", "알려", "확인", "뭐", "언제", "목록", "리스트", "있어"))
    has_add_action = any(k in text for k in ("추가", "등록", "잡아", "넣어", "예약", "기억", "적어", "메모", "저장"))
    has_del = any(k in text for k in ("삭제", "제거", "취소", "없애", "지워", "빼"))
    has_done = any(k in text for k in ("완료", "끝냈", "끝냄", "끝났", "했어", "처리했"))
    has_add = (
        has_add_action
        or (has_calendar_word and has_time_hint and not has_query and not has_del)
        or (has_task_word and not has_query and not has_del and not has_done)
        or bool(re.search(r"(해야|챙겨|잊지|기억해)", compact))
    )
    has_profile = any(k in text for k in _PROFILE_KEYWORDS) and not (
        (has_calendar_word or has_task_word) and (has_add or has_del or has_done or has_query)
    )
    has_lifelog = any(k in text for k in _LIFELOG_KEYWORDS)

    tools = []
    if has_profile:
        tools.append(PROFILE_TOOL)
    if has_add:
        tools.extend([CALENDAR_TOOLS[0], CALENDAR_TOOLS[1]])
    if has_query and (has_calendar_word or has_task_word):
        tools.extend([CALENDAR_TOOLS[2], CALENDAR_TOOLS[5]])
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


# ── 텍스트 검증 / 오디오 분석 (메인 루프용) ──────────────────────────────────

_VALID_SHORT_UTTERANCES = {
    "네", "응", "아니", "아냐", "안녕", "잘자", "꺼", "켜",
    "멈춰", "정지", "취소", "다시", "계속", "잠깐",
    "bye", "hi", "hey", "stop",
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


def _analyze_audio_signal(audio: np.ndarray, sample_rate: int = SAMPLE_RATE) -> dict[str, float]:
    arr = np.asarray(audio, dtype=np.float32)
    if arr.size == 0:
        return {"duration": 0.0, "rms": 0.0, "zcr": 1.0, "flatness": 1.0, "crest": 99.0, "activity": 0.0}
    duration = arr.size / float(sample_rate)
    rms = float(np.sqrt(np.mean(arr ** 2)))
    peak = float(np.max(np.abs(arr)))
    crest = peak / (rms + 1e-6)
    zcr = float(np.mean(arr[:-1] * arr[1:] < 0)) if arr.size > 1 else 1.0
    window = np.hanning(arr.size)
    spectrum = np.abs(np.fft.rfft(arr * window)) + 1e-8
    flatness = float(np.exp(np.mean(np.log(spectrum))) / np.mean(spectrum))
    activity_gate = max(0.012, rms * 0.60)
    activity = float(np.mean(np.abs(arr) >= activity_gate))
    return {"duration": duration, "rms": rms, "zcr": zcr, "flatness": flatness, "crest": crest, "activity": activity}


def _looks_like_barge_in_speech(audio: np.ndarray, sample_rate: int = SAMPLE_RATE) -> bool:
    stats = _analyze_audio_signal(audio, sample_rate=sample_rate)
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
    client: OpenAI | None,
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
                    _handle_remote_client_action(remote_payload.get("client_action"))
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
        if client is None:
            answer = "지금은 서버 응답이 없고 이 클라이언트에는 OpenAI API 키도 없어서 하루 계획까지는 바로 생성하지 못했어요. 서버 연결이나 클라이언트 API 키를 먼저 확인해 주세요."
        else:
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

    if client is None:
        answer = "지금은 서버 응답이 닿지 않았고 이 클라이언트에는 OpenAI API 키가 없어서 일반 대화를 이어가기 어려워요. 서버 상태나 클라이언트 API 키를 확인해 주세요."
        new_history = trimmed_history + [
            {"role": "user", "content": user_text},
            {"role": "assistant", "content": answer},
        ]
        logger.info("No OpenAI client available for fallback chat. user_text=%r", user_text)
        return answer, new_history

    profile_prompt = build_profile_prompt()
    # 음성 모드: 컨디션/무드 컨텍스트 제외 (토큰 절약)
    base_prompt = VOICE_SYSTEM_PROMPT + profile_prompt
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
            max_tokens=150,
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



class _SentenceBuf:
    _END = re.compile(r'(?<=[.!?])\s+')

    def __init__(self) -> None:
        self._buf = ''

    def feed(self, chunk: str) -> list[str]:
        self._buf += chunk
        out: list[str] = []
        while True:
            m = self._END.search(self._buf)
            if not m:
                break
            sentence = self._buf[:m.start() + 1].strip()
            if sentence:
                out.append(sentence)
            self._buf = self._buf[m.end():]
        return out

    def flush(self) -> list[str]:
        s = self._buf.strip()
        self._buf = ''
        return [s] if s else []


_ENROLL_TRIGGER = re.compile(
    r"(내|우리)?\s*(동생|언니|오빠|형|누나|남편|아내|부인|엄마|아빠|친구|가족)"
    r".{0,10}(목소리.{0,6}(기억|등록|저장|추가)|기억해줘|등록해줘|저장해줘)",
    re.IGNORECASE,
)

_OWNER_ENROLL_TRIGGER = re.compile(
    r"((내|제)\s*)?(목소리|음성|화자).{0,8}(등록|기억|저장|학습)"
    r"|(목소리|음성|화자)\s*(등록|기억|저장|학습)\s*(시작|해줘|할게|하자)",
    re.IGNORECASE,
)

_ENROLL_PROMPTS = [
    "아리아, 안녕!",
    "오늘 일정 알려줘.",
    "할 일 추가해줘.",
    "지금 날씨 어때?",
    "타이머 5분 맞춰줘.",
    "내일 오전 10시에 알람 맞춰줘.",
    "오늘 하루 브리핑해줘.",
]

_RELATION_TO_ID: dict[str, str] = {
    "동생": "sibling", "언니": "sister", "오빠": "brother", "형": "hyung",
    "누나": "nuna", "남편": "spouse", "아내": "spouse", "부인": "spouse",
    "엄마": "mom", "아빠": "dad", "친구": "friend", "가족": "family",
}


def get_gpt_response_streaming(
    client: OpenAI | None,
    history: list[dict],
    user_text: str,
    session_id: str | None = None,
    on_sentence=None,
    user_id: str = "default",
) -> tuple[str, list[dict]]:
    """
    GPT 응답을 스트리밍으로 받아 문장 단위로 on_sentence(sentence) 콜백 호출.
    on_sentence가 False를 반환하면 즉시 중단.
    remote/local/dayplan fast path는 on_sentence를 전체 답변으로 한 번 호출.
    """
    def _emit(text: str) -> bool:
        if not on_sentence or not text.strip():
            return True
        result = on_sentence(text.strip())
        return result is not False

    trimmed_history = history[-(MAX_HISTORY_PAIRS * 2):]

    if USE_REMOTE_SERVER:
        try:
            remote_payload = RemoteServerClient().assistant_respond(
                user_text, user_id=user_id,
                history=trimmed_history, session_id=session_id,
            )
            if remote_payload.get('handled'):
                answer = str(remote_payload.get('answer') or '').strip()
                if answer:
                    _handle_remote_client_action(remote_payload.get('client_action'))
                    answer = _enrich_response(answer, user_text)
                    _emit(answer)
                    new_history = trimmed_history + [
                        {'role': 'user', 'content': user_text},
                        {'role': 'assistant', 'content': answer},
                    ]
                    logger.info('Remote response (stream). user_text=%r', user_text)
                    return answer, new_history
        except Exception:
            logger.debug('Remote assistant unavailable', exc_info=True)

    if is_day_plan(user_text):
        base_date = now_local()
        if '모레' in user_text:
            base_date += timedelta(days=2)
        elif '내일' in user_text:
            base_date += timedelta(days=1)
        answer = (
            plan_from_text(client, user_text, base_date=base_date) if client
            else '서버 응답이 없고 API 키도 없어요.'
        )
        _emit(answer)
        new_history = trimmed_history + [
            {'role': 'user', 'content': user_text},
            {'role': 'assistant', 'content': answer},
        ]
        return answer, new_history

    local_answer = _local_fast_response(user_text)
    if local_answer is not None:
        local_answer = _enrich_response(local_answer, user_text)
        _emit(local_answer)
        new_history = trimmed_history + [
            {'role': 'user', 'content': user_text},
            {'role': 'assistant', 'content': local_answer},
        ]
        logger.info('Local response (stream). user_text=%r', user_text)
        return local_answer, new_history

    if client is None:
        answer = '서버 응답이 닿지 않았고 API 키가 없어요.'
        _emit(answer)
        new_history = trimmed_history + [
            {'role': 'user', 'content': user_text},
            {'role': 'assistant', 'content': answer},
        ]
        return answer, new_history

    profile_prompt = build_profile_prompt()
    base_prompt = VOICE_SYSTEM_PROMPT + profile_prompt
    system_content = base_prompt
    if _needs_calendar_context(user_text):
        system_content = f'{base_prompt}\n\n{_get_calendar_context()}'

    messages = [{'role': 'system', 'content': system_content}]
    messages.extend(trimmed_history)
    messages.append({'role': 'user', 'content': user_text})

    tools = _select_tools(user_text)
    full_answer = ''

    while True:
        buf = _SentenceBuf()
        tool_calls_acc: list[dict] = []
        stopped_early = False

        with client.chat.completions.create(
            model=GPT_MODEL,
            messages=messages,
            tools=tools if tools else None,
            tool_choice='auto' if tools else None,
            max_tokens=150,
            stream=True,
        ) as stream:
            for chunk in stream:
                choice = chunk.choices[0] if chunk.choices else None
                if not choice:
                    continue
                delta = choice.delta

                if delta.content:
                    for sentence in buf.feed(delta.content):
                        full_answer += sentence + ' '
                        if not _emit(sentence):
                            stopped_early = True
                            break
                    if stopped_early:
                        break

                if delta.tool_calls:
                    for tc_delta in delta.tool_calls:
                        idx = tc_delta.index
                        while len(tool_calls_acc) <= idx:
                            tool_calls_acc.append(
                                {'id': '', 'type': 'function',
                                 'function': {'name': '', 'arguments': ''}}
                            )
                        if tc_delta.id:
                            tool_calls_acc[idx]['id'] = tc_delta.id
                        if tc_delta.function:
                            if tc_delta.function.name:
                                tool_calls_acc[idx]['function']['name'] += tc_delta.function.name
                            if tc_delta.function.arguments:
                                tool_calls_acc[idx]['function']['arguments'] += tc_delta.function.arguments

        if not stopped_early:
            for sentence in buf.flush():
                full_answer += sentence + ' '
                if not _emit(sentence):
                    stopped_early = True
                    break

        if stopped_early or not tool_calls_acc:
            break

        tool_msg = {
            'role': 'assistant', 'content': None,
            'tool_calls': [
                {'id': tc['id'], 'type': 'function',
                 'function': {'name': tc['function']['name'],
                              'arguments': tc['function']['arguments']}}
                for tc in tool_calls_acc
            ],
        }
        messages.append(tool_msg)
        for tc in tool_calls_acc:
            name = tc['function']['name']
            try:
                args = json.loads(tc['function']['arguments'])
            except Exception:
                args = {}
            result = _run_tool(name, args, user_text=user_text)
            logger.info('Tool (stream): %s args=%r result=%r', name, args, result)
            messages.append({'role': 'tool', 'tool_call_id': tc['id'], 'content': result})

    answer = full_answer.strip() or '(응답 없음)'
    answer = _enrich_response(answer, user_text)
    new_history = trimmed_history + [
        {'role': 'user', 'content': user_text},
        {'role': 'assistant', 'content': answer},
    ]
    logger.info('GPT streaming done. user_text=%r answer=%r', user_text, answer)
    return answer, new_history


def speak_tts(client: OpenAI | None, text: str, session_id: str | None = None) -> None:
    shared_speak_tts(client, text, session_id=session_id)


def _handle_remote_client_action(action: dict | None) -> None:
    if not isinstance(action, dict):
        return

    action_type = str(action.get("type") or "").strip()
    if action_type != "open_url":
        logger.info("Unsupported remote client action ignored: %r", action)
        return

    url = str(action.get("url") or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        logger.warning("Remote client action blocked invalid URL: %r", url)
        return

    try:
        webbrowser.open(url, new=2)
        logger.info("Remote client action opened URL. label=%r url=%r", action.get("label"), url)
    except Exception:
        error_logger.exception("Remote client action failed: %r", action)


def _client_needs_openai_api() -> tuple[bool, list[str]]:
    if not ARIA_ALLOW_PAID_AI:
        return False, []
    reasons: list[str] = []
    if not USE_REMOTE_SERVER:
        reasons.append("로컬 GPT 응답")
    if not USE_LOCAL_STT:
        reasons.append("OpenAI STT")
    if TTS_ENABLED and not USE_LOCAL_TTS:
        reasons.append("OpenAI TTS")
    return bool(reasons), reasons


def _print_startup_banner(remote_server: RemoteServerClient | None) -> None:
    profile = get_desktop_platform_profile()
    print("=" * 50)
    print("  ARIA Desktop Voice Client")
    print("  wake word + microphone + speaker + server bridge")
    print(f"  Platform: {profile.os_label}")

    if USE_REMOTE_SERVER and remote_server:
        health = remote_server.safe_health()
        diagnostics = remote_server.safe_diagnostics()
        if health and health.get("ok"):
            print(f"  Remote server: {ARIA_SERVER_URL} connected")
            if diagnostics and diagnostics.get("summary"):
                print(f"  Server readiness: {diagnostics.get('summary')}")
        else:
            print(f"  Remote server: {ARIA_SERVER_URL} unavailable")
    else:
        print("  Local mode: rules run on this desktop client")

    print(f"  Paid AI fallback: {'enabled' if ARIA_ALLOW_PAID_AI else 'disabled'}")

    needs_api, reasons = _client_needs_openai_api()
    if needs_api:
        print(f"  OpenAI key on client: required ({', '.join(reasons)})")
    else:
        print("  OpenAI key on client: not required in current mode")
    print("=" * 50)


def main():
    api_key = (os.getenv("OPENAI_API_KEY") or "").strip()
    remote_server = RemoteServerClient() if USE_REMOTE_SERVER else None
    needs_openai_api, api_reasons = _client_needs_openai_api()
    if needs_openai_api and not api_key:
        print("OPENAI_API_KEY가 필요해요.")
        print("  이 클라이언트는 현재 다음 기능 때문에 API 키가 필요합니다:")
        for reason in api_reasons:
            print(f"   - {reason}")
        print("  서버 모드에서 local STT/TTS를 쓰면 클라이언트에서 API 키 없이도 실행할 수 있어요.")
        sys.exit(1)

    client = OpenAI(api_key=api_key) if api_key and ARIA_ALLOW_PAID_AI else None

    # DB ?????(?????
    try:
        from init_db import init_db
        init_db()
    except Exception:
        pass

    _print_startup_banner(remote_server)

    # ── 선제적 알림 스레드 시작 ──────────────────────────────────────────
    if ENABLE_PROACTIVE_ALERTS:
        try:
            from proactive_alert import start_alert_thread
            start_alert_thread(client=client)
        except Exception:
            pass

    # ── 자율 트리거 스레드 시작 ───────────────────────────────────────────
    if ENABLE_AUTONOMOUS_TRIGGERS:
        try:
            from autonomous_triggers import start_trigger_thread
            start_trigger_thread(client=client)
        except Exception:
            pass

    from voice_profiles import VoiceProfileManager
    _voice_profiles = VoiceProfileManager()
    _current_user_id: list[str] = ["default"]   # 리스트로 감싸 클로저에서 수정 가능
    _enrolling: list[dict | None] = [None]       # 등록 진행 상태
    _voice_access_mode = VOICE_ACCESS_MODE if VOICE_ACCESS_MODE in {"owner", "registered", "off"} else "owner"

    def _required_speaker_id() -> str | None:
        if _voice_access_mode == "owner":
            return _voice_profiles.owner_user_id
        return None

    if _voice_profiles.has_profiles:
        users = _voice_profiles.list_users()
        names = " · ".join(f"{u['name']}({u['user_id']})" for u in users)
        access_label = {
            "owner": "주인만",
            "registered": "등록 사용자",
            "off": "제한 없음",
        }[_voice_access_mode]
        print(f"  🔐 화자 식별 활성: {names} · 접근={access_label}")
    else:
        print("  🔓 화자 보호 비활성: 등록된 프로필이 없습니다")
        print("     먼저 python voice_registrar.py --name 이름 으로 주인 목소리를 등록하세요")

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

        def _wake_speaker_gate(audio, sample_rate: int) -> bool:
            """웨이크 세그먼트가 등록된 목소리인지 검사. 프로필 없으면 통과."""
            if not _voice_profiles.has_profiles or _voice_access_mode == "off":
                return True
            try:
                from config import WAKE_SPEAKER_MIN_SIM
                match = _voice_profiles.identify_detailed(
                    audio,
                    sample_rate,
                    required_user_id=_required_speaker_id(),
                    threshold_override=WAKE_SPEAKER_MIN_SIM,
                    min_window_ratio=0.34,
                )
                if match.accepted:
                    return True
                print(
                    "  🔒 웨이크 무시 — 대상 화자 불일치 "
                    f"(유사도 {match.similarity:.0%}, 구간 일치 {match.window_ratio:.0%})",
                    flush=True,
                )
                return False
            except Exception:
                logger.exception("Wake speaker gate failed; rejecting wake")
                return False

        from config import WAKE_SPEAKER_GATE
        _wake_listener = WakeWordListener(
            on_wake=_on_wake,
            verify_speaker=_wake_speaker_gate if WAKE_SPEAKER_GATE else None,
        )
        _wake_listener.start()
        _wake_mode = True
        gate_label = (
            " (화자 게이트 ON)"
            if WAKE_SPEAKER_GATE and _voice_profiles.has_profiles and _voice_access_mode != "off"
            else ""
        )
        print(f"  🎙  웨이크워드 활성: \"아리아\"/\"아리야\" 라고 부르면 시작해요{gate_label}")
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

    # 연속 노이즈 카운터 — 첫 번째는 조용히 무시, 두 번째부터 짧은 안내
    _noise_count = 0

    # 마지막 barge-in에서 캡처한 사용자 발화 (다음 녹음의 선두 버퍼)
    _last_barge_in_audio: list = [None]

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

    def _watch_for_barge_in(tts_thread) -> tuple[bool, np.ndarray | None]:
        """
        TTS 재생 중 끼어들기 감시.
        감지 시 즉시 TTS를 멈추고, 사용자가 말을 잇는 동안 최대 1.2초 이어서
        캡처한 오디오(16kHz)를 함께 반환 — 끼어든 첫 마디가 유실되지 않게.
        """
        vad = webrtcvad.Vad(2)
        frame_duration = 0.02
        stream_config = choose_input_stream_config(
            INPUT_DEVICE,
            requested_samplerate=SAMPLE_RATE,
            channels=CHANNELS,
            candidate_samplerates=VAD_COMPATIBLE_SAMPLE_RATES,
        )
        actual_sample_rate = stream_config.samplerate
        frame_size = int(actual_sample_rate * frame_duration)
        consecutive_speech = 0
        noise_floor = 0.003
        recent_frames: deque[np.ndarray] = deque(maxlen=24)
        started_at = time.time()

        try:
            with sd.InputStream(
                samplerate=actual_sample_rate,
                channels=stream_config.channels,
                dtype="float32",
                device=stream_config.device,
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
                    is_speech = vad.is_speech(pcm16, actual_sample_rate) and rms >= speech_gate

                    if is_speech:
                        if (time.time() - started_at) < 0.45:
                            continue
                        consecutive_speech += 1
                    else:
                        consecutive_speech = max(0, consecutive_speech - 1)

                    if consecutive_speech >= 9:
                        candidate = np.concatenate(list(recent_frames)) if recent_frames else frame
                        if _looks_like_barge_in_speech(candidate, sample_rate=actual_sample_rate):
                            logger.info("Barge-in detected during TTS")
                            # 즉시 TTS 중지 — 사용자가 말하는 동안 스피커를 멈춘다
                            _stop_tts_playback()
                            # 전환 구간 발화 이어서 캡처 (다음 녹음의 선두 버퍼가 됨)
                            captured: list[np.ndarray] = list(recent_frames)
                            deadline = time.time() + 1.2
                            while time.time() < deadline:
                                try:
                                    extra, _ = stream.read(frame_size)
                                except Exception:
                                    break
                                extra = np.asarray(extra, dtype=np.float32)
                                if extra.ndim > 1:
                                    extra = extra[:, 0]
                                if extra.size:
                                    captured.append(extra.copy())
                            audio = np.concatenate(captured) if captured else candidate
                            if actual_sample_rate != SAMPLE_RATE:
                                audio = resample_audio(audio, actual_sample_rate, SAMPLE_RATE)
                            return True, audio
                        consecutive_speech = max(0, consecutive_speech - 4)
        except Exception:
            logger.debug("Barge-in monitor unavailable", exc_info=True)

        return False, None

    def _try_full_duplex_speak(text: str) -> bool | None:
        """
        풀듀플렉스 경로: TTS PCM을 직접 재생하면서 동시에 청취 (AEC).
        성공 시 interrupted 여부(bool), 사용 불가/실패 시 None (기존 경로 폴백).
        """
        try:
            from config import FULL_DUPLEX
            if not FULL_DUPLEX or not USE_LOCAL_TTS:
                return None
            import local_tts
            from full_duplex import DuplexSpeaker
            synth = local_tts.synth_pcm(text)
            if synth is None:
                return None
            pcm, sr = synth
            spk = DuplexSpeaker(input_device=INPUT_DEVICE, output_device=OUTPUT_DEVICE)
            interrupted, captured = spk.play_and_listen(pcm, sr)
            if interrupted:
                _last_barge_in_audio[0] = captured
            return interrupted
        except Exception:
            logger.debug("풀듀플렉스 경로 실패 → 기존 TTS 경로 폴백", exc_info=True)
            return None

    def _speak_tts_interruptible(text: str, session_id: str | None = None) -> bool:
        restart_wake_listener = bool(_wake_listener and _wake_mode)
        if restart_wake_listener:
            try:
                _wake_listener.stop()
            except Exception:
                logger.debug("Failed to stop wake listener before TTS", exc_info=True)

        # ── 풀듀플렉스: 말하면서 동시에 듣기 (가능하면) ─────────────────────
        duplex_result = _try_full_duplex_speak(text)
        if duplex_result is not None:
            if restart_wake_listener:
                try:
                    _wake_listener.start()
                    _wake_listener.pause(duration=0.4)
                except Exception:
                    logger.debug("Failed to restart wake listener after TTS", exc_info=True)
            return duplex_result

        tts_thread = _threading.Thread(
            target=speak_tts,
            args=(client, text),
            kwargs={"session_id": session_id},
            daemon=True,
        )
        tts_thread.start()

        interrupted, barge_audio = _watch_for_barge_in(tts_thread)
        if interrupted:
            _last_barge_in_audio[0] = barge_audio
            _stop_tts_playback()

        tts_thread.join(timeout=2.0)

        if restart_wake_listener:
            try:
                _wake_listener.start()
                _wake_listener.pause(duration=0.4)
            except Exception:
                logger.debug("Failed to restart wake listener after TTS", exc_info=True)

        return interrupted

    def _start_voice_enrollment(*, user_id: str, name: str, relation: str) -> None:
        _enrolling[0] = {
            "relation": relation,
            "user_id": user_id,
            "name": name,
            "samples": [],
        }
        _speak_tts_interruptible(
            f"{name} 목소리를 등록할게요. 제가 말하는 문장을 평소 목소리로 따라 해주세요. "
            f"총 {len(_ENROLL_PROMPTS)}개 문장을 녹음할게요."
        )
        _speak_tts_interruptible(f"첫 번째 문장입니다. '{_ENROLL_PROMPTS[0]}'")

    def _handle_transcribed_text(transcribed: str, session_id: str | None = None) -> bool:
        """인식된 텍스트 처리. 반환값: 연속 대화를 이어갈지 여부."""
        nonlocal history

        if not transcribed or not transcribed.strip():
            print("   음성이 감지되지 않았습니다.")
            return False

        normalized_text = _normalize_domain_text(transcribed)
        print(f"\n   📝 인식된 말: {normalized_text}")
        logger.info("STT recognized text: raw=%r normalized=%r", transcribed, normalized_text)

        _CANCEL_PHRASES = {
            "아니야", "아니", "아냐", "됐어", "됐다", "취소", "취소해", "취소해줘",
            "그냥", "그냥 됐어", "대기", "대기모드", "대기 모드", "잠깐", "잠깐만",
            "괜찮아", "괜찮아요", "아무것도 아니야", "아무것도아니야",
        }
        compact_text = re.sub(r"\s+", "", normalized_text.strip().rstrip(".!?"))
        if compact_text in {re.sub(r"\s+", "", phrase) for phrase in _CANCEL_PHRASES}:
            logger.info("Cancel phrase detected, returning to standby: %r", normalized_text)
            print("   ↩ 대기 모드로 돌아갑니다.")
            return False

        # 프로필이 없어도 음성만으로 최초 주인 등록을 시작할 수 있다.
        if _OWNER_ENROLL_TRIGGER.search(normalized_text):
            if (
                _voice_profiles.has_profiles
                and _current_user_id[0] != _voice_profiles.owner_user_id
            ):
                _speak_tts_interruptible("주인 목소리로 확인된 경우에만 다시 등록할 수 있어요.")
                return False
            _start_voice_enrollment(user_id="owner", name="주인", relation="owner")
            return True

        # ── 가족 목소리 등록 트리거 (주인만 새 사용자 등록 가능) ────────────
        if _current_user_id[0] == _voice_profiles.owner_user_id:
            enroll_match = _ENROLL_TRIGGER.search(normalized_text)
            if enroll_match:
                relation = enroll_match.group(2)
                user_id_key = _RELATION_TO_ID.get(relation, relation)
                _start_voice_enrollment(
                    user_id=user_id_key,
                    name=relation,
                    relation=relation,
                )
                return True

        if not _is_valid_user_text(normalized_text):
            msg = _get_guard_response("noise")
            logger.info("User text filtered as noise. text=%r", normalized_text)
            print(f"\n   🤖 AI 응답:\n   {msg}\n")
            if TTS_ENABLED:
                try:
                    _speak_tts_interruptible(msg, session_id=session_id)
                except Exception as tts_err:
                    print(f"   ⚠ TTS 재생 실패: {tts_err}")
                    error_logger.exception("TTS error (noise response)")
            return False

        _interrupted = [False]

        def _on_sentence(sentence: str) -> bool:
            if not TTS_ENABLED:
                return True
            try:
                interrupted = _speak_tts_interruptible(sentence, session_id=session_id)
                if interrupted:
                    _interrupted[0] = True
                    return False
                return True
            except Exception as tts_err:
                print(f'   ⚠ TTS 실행 실패: {tts_err}')
                error_logger.exception('TTS error')
                return True

        # ── 로컬 PC 제어 (서버 왕복 없이 즉시 처리) ──────────────────────────
        try:
            from pc_controller import handle_pc_command
            pc_result = handle_pc_command(normalized_text)
            if pc_result is not None:
                _, pc_msg = pc_result
                print(f'\n   🖥️  PC 제어:\n   {pc_msg}\n')
                if TTS_ENABLED and pc_msg:
                    try:
                        _speak_tts_interruptible(pc_msg, session_id=session_id)
                    except Exception:
                        pass
                history = history + [
                    {'role': 'user', 'content': normalized_text},
                    {'role': 'assistant', 'content': pc_msg},
                ]
                try:
                    save_turn(normalized_text, pc_msg)
                except Exception:
                    pass
                return True
        except Exception:
            pass

        answer, history = get_gpt_response_streaming(
            client, history, normalized_text,
            session_id=session_id,
            on_sentence=_on_sentence,
            user_id=_current_user_id[0],
        )
        print(f'\n   🤖 AI 답변:\n   {answer}\n')

        try:
            save_turn(normalized_text, answer)
        except Exception:
            pass

        if _interrupted[0]:
            print('   목소리를 끊으셨군요. 계속 듣고 있어요.')
            lead_in = _last_barge_in_audio[0]
            _last_barge_in_audio[0] = None
            _process_command(lead_in_audio=lead_in)
            return False  # 중첩 호출이 대화를 이어받음

        return True

    def _process_command(
        prefilled_text: str | None = None,
        wake_payload: dict | None = None,
        lead_in_audio: np.ndarray | None = None,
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
            if _voice_profiles.has_profiles and _voice_access_mode != "off":
                logger.info(
                    "Wake carry-over ignored because speaker identification is active. text=%r",
                    carry_over_text,
                )
            elif _should_use_wake_carry_over(carry_over_text, match_score=carry_over_score):
                logger.info("Using wake carry-over command text: %r", carry_over_text)
                _handle_transcribed_text(carry_over_text, session_id=session_id)
                if _enrolling[0] is None:
                    return
            else:
                logger.info(
                    "Wake carry-over rejected. Falling back to live capture. text=%r score=%.3f",
                    carry_over_text,
                    carry_over_score,
                )
            if _enrolling[0] is None:
                _acknowledge_wake()
                time.sleep(0.18)

        try:
            from config import FOLLOW_UP_WINDOW_SEC
        except ImportError:
            FOLLOW_UP_WINDOW_SEC = 0.0

        first_turn = True
        while True:
            if first_turn:
                first_turn = False
                audio_path = record_audio_vad(
                    max_duration=COMMAND_MAX_RECORD_SEC,
                    silence_duration=COMMAND_END_SILENCE_SEC,
                    vad_aggressiveness=2,
                    lead_in_audio=lead_in_audio,
                )
            else:
                # ── 연속 대화 창: 응답 직후엔 웨이크워드 없이 이어 말하기 ────
                if _wake_listener:
                    _wake_listener.pause(duration=FOLLOW_UP_WINDOW_SEC + COMMAND_MAX_RECORD_SEC)
                print(f"   💬 {int(FOLLOW_UP_WINDOW_SEC)}초 안에 이어서 말씀하시면 계속 들어요")
                audio_path = record_audio_vad(
                    max_duration=COMMAND_MAX_RECORD_SEC,
                    silence_duration=COMMAND_END_SILENCE_SEC,
                    vad_aggressiveness=2,
                    no_speech_timeout=float(FOLLOW_UP_WINDOW_SEC),
                )
                if audio_path is None:
                    print("   ↩ 대기 모드로 돌아갑니다.")
                    break

            # ── 등록 모드: 샘플 수집 중이면 명령 처리 건너뜀 ──────────────────
            if _enrolling[0] is not None:
                try:
                    audio_data, sr = sf.read(str(audio_path), dtype="float32")
                    if audio_data.ndim > 1:
                        audio_data = audio_data[:, 0]
                    state = _enrolling[0]
                    quality = audio_quality_stats(audio_data, int(sr))
                    if (
                        quality["duration_sec"] < 0.6
                        or quality["rms"] < 0.003
                        or quality["activity"] < 0.05
                    ):
                        prompt_index = len(state["samples"])
                        _speak_tts_interruptible(
                            "목소리가 너무 작거나 짧게 들렸어요. "
                            f"같은 문장을 다시 말해주세요. '{_ENROLL_PROMPTS[prompt_index]}'"
                        )
                        continue

                    normalized_audio = (
                        resample_audio(audio_data, int(sr), SAMPLE_RATE)
                        if int(sr) != SAMPLE_RATE
                        else np.asarray(audio_data, dtype=np.float32)
                    )
                    state["samples"].append(normalized_audio)
                    idx = len(state["samples"])
                    needed = len(_ENROLL_PROMPTS)
                    if idx < needed:
                        _speak_tts_interruptible(
                            f"좋아요. {idx + 1}번째 문장입니다. '{_ENROLL_PROMPTS[idx]}'"
                        )
                    else:
                        count = _voice_profiles.enroll(
                            state["user_id"], state["name"], state["relation"],
                            state["samples"], SAMPLE_RATE,
                        )
                        if count >= 3:
                            _current_user_id[0] = state["user_id"]
                            _speak_tts_interruptible(
                                f"{state['name']} 목소리 등록이 끝났어요. "
                                "이제 등록된 목소리인지 확인하고 명령을 들을게요."
                            )
                            print(f"  ✅ 등록 완료: {state['name']} ({state['user_id']}) — 샘플 {count}개")
                        else:
                            _speak_tts_interruptible("등록 중 문제가 생겼어요. 다시 시도해 주세요.")
                        _enrolling[0] = None
                except Exception:
                    error_logger.exception("Enrollment sample collection failed")
                    _enrolling[0] = None
                finally:
                    audio_path.unlink(missing_ok=True)
                if _enrolling[0] is not None:
                    continue  # 다음 샘플을 바로 이어서 녹음
                break

            transcribed = ""

            # ── 화자 식별 + STT 병렬 실행 ───────────────────────────────────
            if _voice_profiles.has_profiles and _voice_access_mode != "off":
                try:
                    audio_data, sr = sf.read(str(audio_path), dtype="float32")
                    if audio_data.ndim > 1:
                        audio_data = audio_data[:, 0]

                    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
                        identify_future = executor.submit(
                            _voice_profiles.identify_detailed,
                            audio_data,
                            sr,
                            required_user_id=_required_speaker_id(),
                        )
                        stt_future = executor.submit(transcribe_with_whisper, client, audio_path, session_id)

                        speaker_match = identify_future.result()

                        if not speaker_match.accepted:
                            stt_future.cancel()
                            print(
                                "   🔒 대상 목소리가 아닙니다. "
                                f"(유사도 {speaker_match.similarity:.0%}, "
                                f"구간 일치 {speaker_match.window_ratio:.0%}, "
                                f"SNR {speaker_match.snr_db:.1f}dB)"
                            )
                            audio_path.unlink(missing_ok=True)
                            break

                        identified_uid = speaker_match.user_id
                        identified_name = speaker_match.name
                        _current_user_id[0] = identified_uid
                        if identified_uid != _voice_profiles.owner_user_id:
                            print(f"   👤 {identified_name} 으로 인식됨 (유사도: {speaker_match.similarity:.0%})")
                        else:
                            print(
                                "   🔐 주인 목소리 확인 "
                                f"(유사도 {speaker_match.similarity:.0%}, "
                                f"구간 일치 {speaker_match.window_ratio:.0%})"
                            )

                        transcribed = stt_future.result()

                        # 고신뢰도 발화로 프로필 자동 강화
                        try:
                            _voice_profiles.reinforce(identified_uid, audio_data, sr)
                        except Exception:
                            pass

                except Exception:
                    error_logger.exception("Speaker identification path failed")
                    if _voice_profiles.has_profiles and _voice_access_mode != "off":
                        audio_path.unlink(missing_ok=True)
                        print("   🔒 화자 식별 중 오류가 생겨 이번 명령은 처리하지 않았어요.")
                        break
            else:
                try:
                    transcribed = transcribe_with_whisper(client, audio_path, session_id=session_id)
                finally:
                    audio_path.unlink(missing_ok=True)

            if audio_path.exists():
                audio_path.unlink(missing_ok=True)

            keep_going = _handle_transcribed_text(transcribed, session_id=session_id)
            if keep_going is False or FOLLOW_UP_WINDOW_SEC <= 0:
                break
        return

    try:
        if _wake_mode:
            # ── 웨이크워드 모드 ─────────────────────────────────────────
            print("\n  대기 중... \"아리아\" 라고 부르거나 Enter를 눌러 시작")
            print("  (q + Enter: 종료  |  h + Enter: 대화 초기화)\n")

            while True:
                # 웨이크워드 또는 키 입력 대기 (0.2초 폴링)
                _wake_event.wait(timeout=0.05)

                # 키보드 입력 확인 (논블로킹)
                kb_input = poll_console_command() or ""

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
