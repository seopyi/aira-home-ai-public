"""
로컬 STT - faster-whisper 기반 (무료, 오프라인)

OpenAI Whisper API 대신 사용 → STT 비용 $0

모델 크기별 특성 (CPU 기준):
  tiny  : ~75MB, 한국어 정확도 낮음, 웨이크워드 전용
  base  : ~150MB, 한국어 95~97% 정확도, 일반 명령어 충분
  small : ~480MB, 한국어 98% 정확도, 느림
  medium: ~1.5GB, 거의 API 수준, 매우 느림 (N100 권장 아님)

권장: base (균형잡힌 정확도 + 속도)
"""
from __future__ import annotations

import logging
import threading
from pathlib import Path

import numpy as np
import soundfile as sf

logger = logging.getLogger("local_stt")

_MODEL = None
_MODEL_LOCK = threading.Lock()
_MODEL_SIZE = "base"
_INITIAL_PROMPT = (
    "아리아 개인 AI 비서와의 한국어 음성 대화입니다. "
    "자주 나오는 말: 아리아, 일정, 할 일, 알람, 깨워줘, 브리핑, 날씨, "
    "출발, 집, 오늘, 내일, 모레, 오전, 오후."
)
_COMMON_FALSE_TRANSCRIPTS = {
    "시청해주셔서 감사합니다",
    "시청해 주셔서 감사합니다",
    "감사합니다",
    "고맙습니다",
}


def _prepare_audio(audio_data: np.ndarray) -> np.ndarray:
    arr = np.asarray(audio_data, dtype=np.float32)
    if arr.ndim > 1:
        arr = arr.mean(axis=1)
    if arr.size == 0:
        return arr

    arr = arr - float(np.mean(arr))
    rms = float(np.sqrt(np.mean(arr ** 2))) if arr.size else 0.0
    gate = max(0.003, rms * 0.15)
    arr = np.where(np.abs(arr) < gate, arr * 0.35, arr)

    peak = float(np.max(np.abs(arr))) if arr.size else 0.0
    if peak > 1e-6:
        arr = arr * min(4.0, 0.82 / peak)

    return np.clip(arr, -1.0, 1.0)


def set_model_size(size: str) -> None:
    """모델 크기 변경. 다음 transcribe 호출 시 재로딩."""
    global _MODEL_SIZE, _MODEL
    with _MODEL_LOCK:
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


def transcribe(audio_path: Path, language: str = "ko") -> str:
    """
    faster-whisper로 음성 파일 → 텍스트 변환.

    Parameters
    ----------
    audio_path : Path
        WAV 파일 경로 (16kHz mono 권장)
    language : str
        언어 코드 (기본 "ko")

    Returns
    -------
    str
        인식된 텍스트. 실패 시 빈 문자열.
    """
    model = _get_model()
    if model is None:
        return None  # 모델 로드 실패 → None으로 API 폴백 신호

    try:
        audio_data, sr = sf.read(str(audio_path), dtype="float32")
        audio_data = _prepare_audio(audio_data)
        if audio_data.ndim > 1:
            audio_data = audio_data.mean(axis=1)  # 스테레오 → 모노

        # 16kHz 리샘플 (faster-whisper 요구)
        if sr != 16000:
            try:
                import scipy.signal as signal
                audio_data = signal.resample(
                    audio_data, int(len(audio_data) * 16000 / sr)
                )
            except ImportError:
                logger.warning("scipy 미설치 → 리샘플 생략. 정확도 저하 가능")

        segments, info = model.transcribe(
            audio_data,
            language=language,
            beam_size=5,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 500},
            initial_prompt=_INITIAL_PROMPT,
            condition_on_previous_text=False,
            no_speech_threshold=0.65,
            compression_ratio_threshold=2.4,
            log_prob_threshold=-1.0,
        )
        text = " ".join(seg.text.strip() for seg in segments).strip()
        if text.replace(".", "").strip() in _COMMON_FALSE_TRANSCRIPTS:
            logger.info("로컬 STT 흔한 무음 환각 필터링: %r", text)
            return ""

        logger.info(
            "로컬 STT: %r (언어=%s, 신뢰도=%.2f)",
            text, info.language, info.language_probability,
        )
        return text

    except Exception:
        logger.exception("로컬 STT 변환 오류")
        return None  # 변환 오류 → None으로 API 폴백 신호
