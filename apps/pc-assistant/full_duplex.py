"""
풀듀플렉스 오디오 — TTS를 말하면서 동시에 듣는다.

핵심 아이디어:
  우리가 내보내는 TTS의 원본 PCM을 알고 있으므로, 하나의 duplex 스트림에서
  출력(TTS)과 입력(마이크)을 같은 클럭으로 돌리고, 스피커에서 나간 소리(far-end)를
  마이크 신호(near-end)에서 빼면(AEC) 순수한 사용자 목소리만 남는다.
  → AI가 말하는 도중에도 사용자 발화를 깨끗하게 감지·캡처 = 진짜 티키타카.

AEC 백엔드:
  speexdsp (권장, 맥에서 검증된 조합):
      brew install speexdsp && pip install speexdsp
  미설치 시: 에너지 게이트 폴백 — 기존 barge-in과 비슷한 보수적 감지.
      (에코 제거가 없으므로 TTS 소리에 오탐하지 않게 감지 조건이 엄격해짐)

사용:
    from full_duplex import DuplexSpeaker
    spk = DuplexSpeaker()
    interrupted, captured_16k = spk.play_and_listen(pcm_float32, samplerate)
"""
from __future__ import annotations

import logging
import time

import numpy as np
import sounddevice as sd
import webrtcvad

from audio_input import audio_device_session, resample_audio

logger = logging.getLogger("full_duplex")

_FRAME_MS = 20
_TARGET_RATE = 16000          # AEC/VAD/STT 공통 샘플레이트
_AEC_FILTER_MS = 200          # speex 에코 필터 길이 (에코 경로 지연 허용치)
_BARGE_IN_FRAMES_AEC = 6      # AEC 있을 때: 120ms 연속 발화면 끼어들기
_BARGE_IN_FRAMES_RAW = 10     # AEC 없을 때: 200ms + 높은 게이트 (에코 오탐 방지)
_WARMUP_SEC_AEC = 0.30        # AEC 수렴 대기
_WARMUP_SEC_RAW = 0.50
_POST_CAPTURE_SEC = 1.2       # 끼어들기 후 이어서 캡처할 시간


def _load_aec(frame_size: int, rate: int):
    """speexdsp EchoCanceller 로드. 실패 시 None (폴백 모드)."""
    try:
        from speexdsp import EchoCanceller  # type: ignore
        filter_length = int(rate * _AEC_FILTER_MS / 1000)
        ec = EchoCanceller.create(frame_size, filter_length, rate)
        logger.info("AEC 활성 (speexdsp, filter=%dms)", _AEC_FILTER_MS)
        return ec
    except Exception as e:
        logger.info("speexdsp 미설치 → AEC 없이 보수적 barge-in 모드 (%s)", e)
        return None


class DuplexSpeaker:
    """TTS 재생 + 동시 청취. 인스턴스는 재사용 가능."""

    def __init__(self, input_device=None, output_device=None):
        self._input_device = input_device
        self._output_device = output_device

    @audio_device_session()
    def play_and_listen(
        self,
        pcm: np.ndarray,
        samplerate: int,
    ) -> tuple[bool, np.ndarray | None]:
        """
        pcm(float32 mono)을 재생하면서 마이크를 동시에 듣는다.

        Returns
        -------
        (interrupted, captured)
            interrupted: 사용자가 말을 끊었는지
            captured   : 끼어든 발화 (16kHz float32) — 다음 녹음의 lead-in용
        """
        # 출력 PCM을 16k로 통일 (AEC near/far 같은 레이트 필요)
        from aria_core.home_audio import home_audio_allowed
        if not home_audio_allowed():return False,None
        far = np.asarray(pcm, dtype=np.float32)
        if far.ndim > 1:
            far = far.mean(axis=1)
        if samplerate != _TARGET_RATE:
            far = resample_audio(far, samplerate, _TARGET_RATE)

        frame_size = int(_TARGET_RATE * _FRAME_MS / 1000)
        total_frames = int(np.ceil(far.size / frame_size))
        # 마지막 프레임 제로패딩
        padded = np.zeros(total_frames * frame_size, dtype=np.float32)
        padded[: far.size] = far

        aec = _load_aec(frame_size, _TARGET_RATE)
        vad = webrtcvad.Vad(2)
        warmup = _WARMUP_SEC_AEC if aec else _WARMUP_SEC_RAW
        need_frames = _BARGE_IN_FRAMES_AEC if aec else _BARGE_IN_FRAMES_RAW

        interrupted = False
        captured: list[np.ndarray] = []
        consecutive = 0
        noise_floor = 0.003
        started = time.time()
        played_audio = False

        try:
            with sd.Stream(
                samplerate=_TARGET_RATE,
                blocksize=frame_size,
                channels=1,
                dtype="float32",
                device=(self._input_device, self._output_device),
            ) as stream:
                for i in range(total_frames):
                    if i % 20 == 0 and not home_audio_allowed():
                        return False,None
                    out_frame = padded[i * frame_size : (i + 1) * frame_size]
                    stream.write(out_frame.reshape(-1, 1))
                    played_audio = True
                    in_frame, _overflow = stream.read(frame_size)
                    near = np.asarray(in_frame, dtype=np.float32).reshape(-1)

                    # ── AEC: 마이크 신호에서 방금 내보낸 TTS를 뺀다 ──────────
                    if aec is not None:
                        near_i16 = (np.clip(near, -1, 1) * 32767).astype(np.int16).tobytes()
                        far_i16 = (np.clip(out_frame, -1, 1) * 32767).astype(np.int16).tobytes()
                        try:
                            clean_bytes = aec.process(near_i16, far_i16)
                            clean = np.frombuffer(clean_bytes, dtype=np.int16).astype(np.float32) / 32767.0
                        except Exception:
                            clean = near
                    else:
                        clean = near

                    # ── 발화 감지 (에코 제거된 신호 기준) ────────────────────
                    rms = float(np.sqrt(np.mean(clean ** 2))) if clean.size else 0.0
                    observed = min(rms, noise_floor * 2.0 if noise_floor > 0 else rms)
                    noise_floor = (noise_floor * 0.985) + (observed * 0.015)
                    gate_mult = 1.8 if aec else 3.2  # AEC 없으면 훨씬 엄격하게
                    gate = max(0.007 if aec else 0.02, noise_floor * gate_mult)

                    pcm16 = (np.clip(clean, -1, 1) * 32767).astype(np.int16).tobytes()
                    try:
                        voiced = vad.is_speech(pcm16, _TARGET_RATE) and rms >= gate
                    except Exception:
                        voiced = rms >= gate

                    if voiced and (time.time() - started) >= warmup:
                        consecutive += 1
                        captured.append(clean.copy())
                        if consecutive >= need_frames:
                            interrupted = True
                            logger.info("풀듀플렉스 barge-in 감지 (%dms)", consecutive * _FRAME_MS)
                            break  # 즉시 재생 중단 — 사용자가 말하는 중
                    else:
                        consecutive = max(0, consecutive - 1)
                        if not voiced:
                            captured = captured[-6:]  # 발화 직전 문맥만 유지

                # ── 끼어들기 시: 재생 멈춘 상태로 발화를 이어서 캡처 ─────────
                if interrupted:
                    deadline = time.time() + _POST_CAPTURE_SEC
                    while time.time() < deadline:
                        in_frame, _overflow = stream.read(frame_size)
                        near = np.asarray(in_frame, dtype=np.float32).reshape(-1)
                        if near.size:
                            captured.append(near.copy())
        except Exception:
            if not played_audio:
                raise
            logger.exception("듀플렉스 재생 중 스트림이 끊겼습니다")
            return False, None

        if interrupted and captured:
            return True, np.concatenate(captured)
        return False, None


@audio_device_session()
def is_supported() -> bool:
    """duplex 스트림 열 수 있는 환경인지 가볍게 확인."""
    try:
        frame = int(_TARGET_RATE * _FRAME_MS / 1000)
        with sd.Stream(samplerate=_TARGET_RATE, blocksize=frame, channels=1, dtype="float32"):
            pass
        return True
    except Exception:
        return False
