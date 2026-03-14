"""
웨이크워드 감지 - "자비스" 호출 감지 (로컬, 무료)

faster-whisper tiny 모델 (~75MB) 로 항상 듣다가
"자비스" (또는 등록된 키워드)가 감지되면 콜백 호출.

동작 흐름:
    VAD 가 침묵 필터링 → 말소리 감지 시 tiny whisper 실행
    → "자비스" 포함 여부 확인 → 콜백 호출

특징:
    - 완전 로컬 (API 비용 0)
    - 한국어/영어 동시 지원
    - 말소리 없으면 whisper 미실행 (CPU 절약)
    - 백그라운드 스레드로 동작

사용 예시:
    from wake_word_listener import WakeWordListener

    def on_wake():
        print("웨이크워드 감지!")

    listener = WakeWordListener(on_wake=on_wake)
    listener.start()
    ...
    listener.stop()
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Callable, Optional

import numpy as np
import sounddevice as sd
import webrtcvad

from config import SAMPLE_RATE, CHANNELS, INPUT_DEVICE

logger = logging.getLogger("wake_word")

# 감지할 키워드 (소문자 매칭)
DEFAULT_KEYWORDS = [
    "자비스",
    "jarvis",
    "hey jarvis",
    "야 자비스",
    "하이 자비스",
]

# 웨이크워드 감지 후 재감지 대기 시간 (초) — 명령 처리 중 중복 트리거 방지
COOLDOWN_SECONDS = 3.0

# VAD 캡처 설정
_FRAME_MS = 20          # 20ms 프레임 (webrtcvad 권장)
_SPEECH_THRESHOLD = 3   # N 프레임 연속 음성이면 발화 시작으로 판단
_SILENCE_THRESHOLD = 30 # N 프레임 연속 침묵이면 발화 종료로 판단
_MAX_CAPTURE_FRAMES = 150  # 최대 3초 (150 * 20ms) 캡처 후 판단


class WakeWordListener:
    """
    항상 켜진 웨이크워드 감지기.

    on_wake 콜백이 호출될 때까지 백그라운드에서 지속 실행.
    """

    def __init__(
        self,
        on_wake: Callable[[], None],
        keywords: list[str] | None = None,
        vad_aggressiveness: int = 2,
        cooldown: float = COOLDOWN_SECONDS,
    ):
        self._on_wake = on_wake
        self._keywords = [k.lower() for k in (keywords or DEFAULT_KEYWORDS)]
        self._vad_aggressiveness = vad_aggressiveness
        self._cooldown = cooldown

        self._running = False
        self._last_triggered_at: float = 0.0
        self._model = None          # faster-whisper 모델 (지연 로딩)
        self._model_lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._audio_queue: queue.Queue = queue.Queue()

    # ── 공개 API ───────────────────────────────────────────────────────────

    def start(self) -> None:
        """백그라운드 감지 시작"""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        logger.info("WakeWordListener 시작: keywords=%s", self._keywords)

    def stop(self) -> None:
        """감지 종료"""
        self._running = False
        if self._thread:
            self._thread.join(timeout=3.0)
        logger.info("WakeWordListener 종료")

    def pause(self, duration: float) -> None:
        """
        명령 처리 중 일시 중단 (duration 초).
        음성 명령 녹음 중에 웨이크워드 재감지를 막기 위해 사용.
        """
        self._last_triggered_at = time.time() + duration - self._cooldown

    # ── 내부: 모델 로딩 ────────────────────────────────────────────────────

    def _get_model(self):
        """faster-whisper tiny 모델 지연 로딩 (스레드 안전)"""
        with self._model_lock:
            if self._model is None:
                try:
                    from faster_whisper import WhisperModel
                    logger.info("faster-whisper tiny 모델 로딩 중...")
                    # CPU 사용, int8 양자화로 속도 최적화
                    self._model = WhisperModel(
                        "tiny",
                        device="cpu",
                        compute_type="int8",
                    )
                    logger.info("faster-whisper tiny 모델 로드 완료")
                except ImportError:
                    logger.error(
                        "faster-whisper 미설치: pip install faster-whisper"
                    )
                    return None
                except Exception:
                    logger.exception("faster-whisper 모델 로드 실패")
                    return None
        return self._model

    # ── 내부: 메인 루프 ────────────────────────────────────────────────────

    def _run(self) -> None:
        """VAD + whisper 감지 루프"""
        model = self._get_model()
        if model is None:
            logger.error("모델 로드 실패로 WakeWordListener 종료")
            return

        vad = webrtcvad.Vad(self._vad_aggressiveness)
        frame_size = int(SAMPLE_RATE * _FRAME_MS / 1000)  # 20ms 샘플 수

        speech_frames: list[bytes] = []
        consecutive_speech = 0
        consecutive_silence = 0
        in_speech = False

        def audio_callback(indata, frames, time_info, status):
            if not self._running:
                return
            pcm16 = (indata * 32767).astype(np.int16).tobytes()
            self._audio_queue.put(pcm16)

        try:
            with sd.InputStream(
                samplerate=SAMPLE_RATE,
                channels=CHANNELS,
                dtype="float32",
                device=INPUT_DEVICE,
                blocksize=frame_size,
                callback=audio_callback,
            ):
                logger.info("마이크 스트림 시작")
                while self._running:
                    try:
                        pcm16 = self._audio_queue.get(timeout=0.5)
                    except queue.Empty:
                        continue

                    is_speech = vad.is_speech(pcm16, SAMPLE_RATE)

                    if is_speech:
                        consecutive_speech += 1
                        consecutive_silence = 0
                        if consecutive_speech >= _SPEECH_THRESHOLD:
                            in_speech = True
                        if in_speech:
                            speech_frames.append(pcm16)
                    else:
                        consecutive_silence += 1
                        consecutive_speech = 0
                        if in_speech:
                            speech_frames.append(pcm16)

                    # 발화 종료 조건: 침묵 지속 or 최대 길이 초과
                    if in_speech and (
                        consecutive_silence >= _SILENCE_THRESHOLD
                        or len(speech_frames) >= _MAX_CAPTURE_FRAMES
                    ):
                        self._process_speech(model, speech_frames)
                        speech_frames = []
                        in_speech = False
                        consecutive_speech = 0
                        consecutive_silence = 0

        except Exception:
            logger.exception("마이크 스트림 오류")

    def _process_speech(self, model, frames: list[bytes]) -> None:
        """캡처된 오디오에서 웨이크워드 감지"""
        # 쿨다운 중이면 건너뜀
        if time.time() - self._last_triggered_at < self._cooldown:
            return

        if len(frames) < 5:  # 너무 짧은 발화 무시 (0.1초 미만)
            return

        try:
            # bytes → float32 numpy
            pcm_bytes = b"".join(frames)
            audio = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32767.0

            # faster-whisper 추론 (언어 힌트: 한국어 우선)
            segments, _ = model.transcribe(
                audio,
                language="ko",
                beam_size=1,       # 빠른 추론
                vad_filter=False,  # 이미 VAD 처리함
            )
            text = " ".join(seg.text.strip() for seg in segments).lower().strip()

            if not text:
                return

            logger.debug("웨이크워드 후보: %r", text)

            # 키워드 매칭
            for kw in self._keywords:
                if kw in text:
                    logger.info("웨이크워드 감지: %r (in %r)", kw, text)
                    self._last_triggered_at = time.time()
                    # 별도 스레드에서 콜백 (오디오 루프 블로킹 방지)
                    threading.Thread(
                        target=self._on_wake, daemon=True
                    ).start()
                    return

        except Exception:
            logger.exception("웨이크워드 처리 오류")
