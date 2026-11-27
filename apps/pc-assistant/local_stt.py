"""
로컬 STT - faster-whisper / mlx-whisper 기반 (무료, 오프라인)

OpenAI Whisper API 대신 사용 → STT 비용 $0

백엔드 (STT_BACKEND = auto | mlx | faster):
  mlx    : Apple Silicon 전용 (Metal GPU 가속), 로컬 large-v3-turbo 사용.
           pip install mlx-whisper
  faster : CPU (CTranslate2 int8). Windows/Linux/인텔맥.
  auto   : macOS+Apple Silicon이고 mlx-whisper 설치돼 있으면 mlx, 아니면 faster.

모델별 정확도와 지연은 실제 마이크, 잡음, 장비에 따라 달라진다.
"""
from __future__ import annotations

import logging
import os
import platform
import re
import sys
import threading
from pathlib import Path

import numpy as np
import soundfile as sf

from config import ARIA_ALLOW_PAID_AI, LOCAL_STT_BEAM_SIZE, LOCAL_STT_VAD_MIN_SILENCE_MS
from audio_enhancement import audio_quality_stats, enhance_for_stt, is_impulsive_noise

logger = logging.getLogger("local_stt")

_MODEL = None
_MODEL_LOCK = threading.Lock()
_MODEL_SIZE = "base"
_INITIAL_PROMPT = (
    "아리아 개인 AI 비서와의 한국어 음성 대화입니다. "
    "자주 나오는 말: 아리아, 일정, 할 일, 알람, 깨워줘, 브리핑, 날씨, "
    "출발, 집, 오늘, 내일, 모레, 오전, 오후, 마이 웹사이트, My website, "
    "세미나, 메모, 목표, 몸무게, 물, 기록."
)
# Keep ordinary replies such as "감사합니다"; confidence/voice checks handle silence.
_COMMON_FALSE_TRANSCRIPTS = {
    "시청해주셔서 감사합니다",
    "시청해 주셔서 감사합니다",
}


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


_API_FALLBACK_ON_WEAK_LOCAL = (
    ARIA_ALLOW_PAID_AI
    and _env_bool("STT_API_FALLBACK_ON_WEAK_LOCAL", True)
    and bool(os.getenv("OPENAI_API_KEY", "").strip())
)
_MIN_LANGUAGE_PROB = _env_float("LOCAL_STT_MIN_LANGUAGE_PROB", 0.55)
_WEAK_RETRY_MIN_SEC = _env_float("LOCAL_STT_WEAK_RETRY_MIN_SEC", 0.9)


def _audio_stats(audio_data: np.ndarray, sample_rate: int) -> dict[str, float]:
    arr = np.asarray(audio_data, dtype=np.float32)
    if arr.ndim > 1:
        arr = arr.mean(axis=1)
    if arr.size == 0:
        return {"duration": 0.0, "rms": 0.0, "activity": 0.0}
    rms = float(np.sqrt(np.mean(arr ** 2)))
    activity_gate = max(0.006, rms * 0.55)
    activity = float(np.mean(np.abs(arr) >= activity_gate))
    return {
        "duration": arr.size / float(sample_rate or 16000),
        "rms": rms,
        "activity": activity,
    }


def _sounds_like_speech(audio_data: np.ndarray, sample_rate: int) -> bool:
    stats = _audio_stats(audio_data, sample_rate)
    if stats["duration"] < _WEAK_RETRY_MIN_SEC:
        return False
    if stats["rms"] < 0.0045 and stats["activity"] < 0.12:
        return False
    return stats["activity"] >= 0.08


def _prepare_audio(audio_data: np.ndarray, sample_rate: int) -> np.ndarray:
    return enhance_for_stt(audio_data, sample_rate)


def _has_voice_frames(audio: np.ndarray, sample_rate: int = 16000) -> bool:
    """Reject silence/typing before decoding; retain short and quiet replies."""
    import webrtcvad
    vad = webrtcvad.Vad(2)
    width = sample_rate // 50
    count = run = longest = 0
    for start in range(0, len(audio)-width+1, width):
        frame = audio[start:start+width]
        active = (float(np.sqrt(np.mean(frame**2))) >= 0.0025 and not is_impulsive_noise(frame)
                  and vad.is_speech((np.clip(frame, -1, 1)*32767).astype(np.int16).tobytes(), sample_rate))
        count += int(active)
        run = run+1 if active else 0
        longest = max(longest, run)
    return count >= 5 and longest >= 3


def _repeated_transcript(text: str) -> bool:
    compact = re.sub(r"[\s,.!?]", "", text)
    return bool(re.search(r"(.{2,40}?)\1{3,}", compact))


def set_model_size(size: str) -> None:
    """Reload only when the requested model actually changes."""
    global _MODEL_SIZE, _MODEL
    with _MODEL_LOCK:
        if size != _MODEL_SIZE:
            _MODEL_SIZE = size
            _MODEL = None


def _get_model():
    global _MODEL
    with _MODEL_LOCK:
        if _MODEL is None:
            try:
                from faster_whisper import WhisperModel
                logger.info("faster-whisper [%s] 모델 로딩 중...", _MODEL_SIZE)
                _MODEL = WhisperModel(
                    _MODEL_SIZE,
                    device="cpu",
                    compute_type="int8",
                )
                logger.info("faster-whisper [%s] 로드 완료", _MODEL_SIZE)
            except ImportError:
                logger.error("faster-whisper 미설치 → pip install faster-whisper")
                return None
            except Exception:
                logger.exception("faster-whisper 모델 로드 실패")
                return None
    return _MODEL


_QUICK_MODEL = None
_QUICK_MODEL_LOCK = threading.Lock()


def transcribe_array_quick(audio: np.ndarray, sample_rate: int = 16000) -> str:
    """
    시맨틱 엔드포인팅용 초고속 부분 전사.
    품질보다 속도 우선 (beam 1, 경량 모델). 실패 시 빈 문자열.
    """
    global _QUICK_MODEL
    try:
        with _QUICK_MODEL_LOCK:
            if _QUICK_MODEL is None:
                from faster_whisper import WhisperModel
                size = os.getenv("ENDPOINT_STT_MODEL", "base")
                logger.info("엔드포인팅 STT [%s] 로딩 중...", size)
                _QUICK_MODEL = WhisperModel(size, device="cpu", compute_type="int8")
        arr = np.asarray(audio, dtype=np.float32)
        if arr.ndim > 1:
            arr = arr.mean(axis=1)
        segments, _ = _QUICK_MODEL.transcribe(
            arr,
            language="ko",
            beam_size=1,
            vad_filter=False,
            condition_on_previous_text=False,
            temperature=0.0,
        )
        return " ".join(s.text.strip() for s in segments).strip()
    except Exception:
        logger.debug("quick transcribe 실패", exc_info=True)
        return ""


# ─────────────────────────────────────────────
# MLX 백엔드 (Apple Silicon Metal 가속)
# ─────────────────────────────────────────────

_STT_BACKEND = os.getenv("STT_BACKEND", "auto").strip().lower()
_MLX_STT_MODEL = os.getenv("MLX_STT_MODEL", "mlx-community/whisper-large-v3-turbo")
_MLX_CACHE_LIMIT_MB = max(0, _env_int("MLX_STT_CACHE_LIMIT_MB", 128))
_mlx_ready: bool | None = None
_MLX_TRANSCRIBE_LOCK = threading.Lock()


def _use_mlx() -> bool:
    global _mlx_ready
    if _mlx_ready is not None:
        return _mlx_ready
    if _STT_BACKEND == "faster":
        _mlx_ready = False
        return False
    is_apple_silicon = sys.platform == "darwin" and platform.machine() == "arm64"
    if _STT_BACKEND == "auto" and not is_apple_silicon:
        _mlx_ready = False
        return False
    try:
        import mlx_whisper  # noqa: F401
        _mlx_ready = True
        logger.info("STT 백엔드: mlx-whisper (%s)", _MLX_STT_MODEL)
    except ImportError:
        if _STT_BACKEND == "mlx":
            logger.warning("STT_BACKEND=mlx인데 mlx-whisper 미설치 → faster-whisper 사용. pip install mlx-whisper")
        _mlx_ready = False
    return _mlx_ready


def _transcribe_mlx(audio_data: np.ndarray, language: str, *, initial_prompt: str = "아리아.") -> str | None:
    """mlx-whisper 전사. 실패 시 None (faster-whisper 폴백 신호)."""
    try:
        import mlx_whisper
        with _MLX_TRANSCRIBE_LOCK:
            # MLX otherwise keeps freed temporary tensors up to its memory limit.
            # Bound that cache without restricting the model's active tensors.
            import mlx.core as mx
            mx.set_cache_limit(_MLX_CACHE_LIMIT_MB * 1024 * 1024)
            result = mlx_whisper.transcribe(
                audio_data,
                path_or_hf_repo=_MLX_STT_MODEL,
                language=language,
                initial_prompt=initial_prompt,
                condition_on_previous_text=False,
                temperature=0.0,
            )
        text = str(result.get("text") or "").strip()
        segments = result.get("segments") or []
        if _repeated_transcript(text) or segments and all(
            segment.get("no_speech_prob", 0) > 0.6 and segment.get("avg_logprob", 0) < -0.5
            for segment in segments
        ):
            logger.info("MLX STT 반복/비음성 결과 제외: %r", text[:120])
            return ""
        if text.replace(".", "").strip() in _COMMON_FALSE_TRANSCRIPTS:
            logger.info("MLX STT 흔한 무음 환각 필터링: %r", text)
            return ""
        logger.info("MLX STT: %r", text)
        return text
    except Exception:
        logger.exception("MLX STT 오류 → faster-whisper 폴백")
        return None


def preload() -> None:
    """Prepare the selected local model at startup, without any paid fallback."""
    if _use_mlx() and _transcribe_mlx(np.zeros(4000, dtype=np.float32), "ko") is not None:
        return
    _get_model()


def transcribe(audio_path: Path, language: str = "ko") -> str:
    """
    로컬 음성 파일 → 텍스트 변환.
    Apple Silicon + mlx-whisper면 Metal 가속, 아니면 faster-whisper CPU.

    Returns
    -------
    str
        인식된 텍스트. 빈 문자열 = 무음/노이즈, None = API 폴백 신호.
    """
    try:
        audio_data, sr = sf.read(str(audio_path), dtype="float32")
        if audio_data.ndim > 1:
            audio_data = audio_data.mean(axis=1)  # 스테레오 → 모노

        # 16kHz 리샘플 (whisper 계열 공통 요구)
        if sr != 16000:
            from audio_input import resample_audio
            audio_data = resample_audio(audio_data, int(sr), 16000)
        before_stats = audio_quality_stats(audio_data, 16000)
        if not _has_voice_frames(audio_data, 16000):
            logger.info("STT 비음성 입력 제외: %r", before_stats)
            return ""
        audio_data = _prepare_audio(audio_data, 16000)
        logger.info("STT audio quality before=%r after=%r", before_stats, audio_quality_stats(audio_data, 16000))
    except Exception:
        logger.exception("오디오 로드 오류")
        return None

    # ── MLX 경로: 비음성/반복 결과를 필터링하며 유료 폴백은 사용하지 않음 ──
    if _use_mlx():
        mlx_text = _transcribe_mlx(audio_data, language)
        if mlx_text is not None:
            return mlx_text
        # mlx 오류 시 faster-whisper로 계속 진행

    model = _get_model()
    if model is None:
        return None  # 모델 로드 실패 → None으로 API 폴백 신호

    try:
        sounds_like_speech = _sounds_like_speech(audio_data, 16000)

        segments, info = model.transcribe(
            audio_data,
            language=language,
            beam_size=max(1, int(LOCAL_STT_BEAM_SIZE)),
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": max(150, int(LOCAL_STT_VAD_MIN_SILENCE_MS))},
            initial_prompt=_INITIAL_PROMPT,
            condition_on_previous_text=False,
            no_speech_threshold=0.65,
            compression_ratio_threshold=2.4,
            log_prob_threshold=-1.0,
        )
        segment_list = list(segments)
        text = " ".join(seg.text.strip() for seg in segment_list).strip()
        if text.replace(".", "").strip() in _COMMON_FALSE_TRANSCRIPTS:
            logger.info("로컬 STT 흔한 무음 환각 필터링: %r", text)
            return ""

        language_probability = float(getattr(info, "language_probability", 0.0) or 0.0)
        if _API_FALLBACK_ON_WEAK_LOCAL:
            if sounds_like_speech and not text:
                logger.warning("로컬 STT가 발화 후보를 빈 텍스트로 반환해 API 폴백을 요청합니다.")
                return None
            if text and language_probability < _MIN_LANGUAGE_PROB:
                logger.warning(
                    "로컬 STT 언어 신뢰도가 낮아 API 폴백을 요청합니다. text=%r prob=%.2f",
                    text,
                    language_probability,
                )
                return None

        logger.info(
            "로컬 STT: %r (언어=%s, 신뢰도=%.2f)",
            text, info.language, language_probability,
        )
        return text

    except Exception:
        logger.exception("로컬 STT 변환 오류")
        return None  # 변환 오류 → None으로 API 폴백 신호
