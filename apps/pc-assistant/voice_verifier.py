"""
화자 인증 모듈 - resemblyzer 기반 (로컬, 무료, zero API cost)

GE2E(Generalized End-to-End) 임베딩으로 화자 유사도를 계산.
resemblyzer 미설치 시 graceful fallback → 항상 is_me=True (인증 비활성)

임계값 가이드:
    0.75 : 관대 — 비슷한 목소리도 통과될 수 있음
    0.80 : 균형 (권장) — 피곤하거나 약간 쉰 목소리도 인식
    0.85 : 엄격 — 정확하지만 컨디션 나쁜 날 본인도 거부될 수 있음

사용 예시:
    from voice_verifier import VoiceVerifier
    verifier = VoiceVerifier()
    result = verifier.verify(audio_data, sample_rate=16000)
    if not result.is_me:
        return  # 다른 사람 목소리 → 무시
"""
from __future__ import annotations

import logging
import pickle
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np

logger = logging.getLogger("voice_verifier")

PROFILE_PATH = Path(__file__).parent / "data" / "voice_profile.pkl"
DEFAULT_THRESHOLD = 0.80   # 권장 임계값


@dataclass
class VerificationResult:
    is_me: bool
    similarity: float   # cosine similarity 0.0 ~ 1.0
    threshold: float


class VoiceVerifier:
    """
    주인 목소리 인증기.

    - 등록 프로필 없음 → is_me=True (패스스루, 인증 비활성)
    - resemblyzer 미설치 → is_me=True (패스스루)
    """

    def __init__(self, threshold: float = DEFAULT_THRESHOLD):
        self.threshold = threshold
        self._encoder = None
        self._mean_embedding: Optional[np.ndarray] = None
        self._profile_name: str = ""

        self._load_resemblyzer()
        self._load_profile()

    # ── 초기화 ─────────────────────────────────────────────────────────────

    def _load_resemblyzer(self) -> None:
        try:
            from resemblyzer import VoiceEncoder
            self._encoder = VoiceEncoder()
            logger.info("resemblyzer VoiceEncoder 로드 완료")
        except ImportError:
            logger.warning(
                "resemblyzer 미설치 → 화자 인증 비활성 (pip install resemblyzer)"
            )
        except Exception:
            logger.exception("resemblyzer 로드 실패")

    def _load_profile(self) -> None:
        if not PROFILE_PATH.exists():
            logger.info("음성 프로필 없음 → python voice_registrar.py 로 등록하세요")
            return
        try:
            with open(PROFILE_PATH, "rb") as f:
                data = pickle.load(f)
            self._mean_embedding = np.array(data["mean_embedding"])
            self._profile_name = data.get("name", "주인")
            logger.info(
                "음성 프로필 로드: name=%s, samples=%d",
                self._profile_name,
                data.get("num_samples", "?"),
            )
        except Exception:
            logger.exception("음성 프로필 로드 실패")

    # ── 공개 API ───────────────────────────────────────────────────────────

    @property
    def is_registered(self) -> bool:
        """프로필이 등록되어 있고 resemblyzer도 사용 가능한 경우 True"""
        return self._mean_embedding is not None and self._encoder is not None

    @property
    def name(self) -> str:
        return self._profile_name

    def verify(
        self,
        audio_data: np.ndarray,
        sample_rate: int = 16000,
    ) -> VerificationResult:
        """
        Parameters
        ----------
        audio_data  : float32 numpy 1-D mono 배열
        sample_rate : 원본 샘플레이트 (resemblyzer가 내부에서 16 kHz로 리샘플링)

        Returns
        -------
        VerificationResult
            resemblyzer 미설치 또는 프로필 없으면 → is_me=True 패스스루
        """
        if not self.is_registered:
            return VerificationResult(is_me=True, similarity=1.0, threshold=self.threshold)

        try:
            from resemblyzer import preprocess_wav

            wav = preprocess_wav(audio_data, source_sr=sample_rate)

            # 너무 짧은 오디오는 임베딩 신뢰도 낮음 (0.5초 미만)
            if len(wav) < sample_rate * 0.5:
                logger.debug("입력 음성이 너무 짧음 (%d samples) → 패스스루", len(wav))
                return VerificationResult(is_me=True, similarity=0.0, threshold=self.threshold)

            embedding = self._encoder.embed_utterance(wav)
            similarity = float(
                np.dot(embedding, self._mean_embedding)
                / (np.linalg.norm(embedding) * np.linalg.norm(self._mean_embedding) + 1e-9)
            )
            is_me = similarity >= self.threshold
            logger.info(
                "화자 인증: similarity=%.3f / threshold=%.2f → %s",
                similarity, self.threshold, "본인" if is_me else "타인",
            )
            return VerificationResult(is_me=is_me, similarity=similarity, threshold=self.threshold)

        except Exception:
            logger.exception("화자 인증 오류 → 패스스루")
            return VerificationResult(is_me=True, similarity=0.0, threshold=self.threshold)
