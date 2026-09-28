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
import os
import json
import pickle
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
from app_runtime import data_dir

logger = logging.getLogger("voice_verifier")

PROFILE_PATH = data_dir() / "voice_profile.pkl"
CALIBRATION_PATH = data_dir() / "voice_calibration.json"
DEFAULT_THRESHOLD = float(os.getenv("VOICE_VERIFY_THRESHOLD", "0.80"))   # 권장 임계값
STRICT_MODE = os.getenv("VOICE_VERIFY_STRICT", "false").strip().lower() in {"1", "true", "yes", "on"}
FAST_THRESHOLD = float(os.getenv("VOICE_VERIFY_FAST_THRESHOLD", str(max(0.72, DEFAULT_THRESHOLD - 0.05))))
MIN_OWNER_RATIO = float(os.getenv("VOICE_VERIFY_MIN_OWNER_RATIO", "0.45"))
WINDOW_SECONDS = float(os.getenv("VOICE_VERIFY_WINDOW_SEC", "1.6"))
WINDOW_STRIDE_SECONDS = float(os.getenv("VOICE_VERIFY_WINDOW_STRIDE_SEC", "0.8"))
MAX_WINDOWS = int(os.getenv("VOICE_VERIFY_MAX_WINDOWS", "6"))


@dataclass
class VerificationResult:
    is_me: bool
    similarity: float   # cosine similarity 0.0 ~ 1.0
    threshold: float
    early_similarity: float = 0.0
    owner_ratio: float = 0.0
    checked_windows: int = 0


class VoiceVerifier:
    """
    주인 목소리 인증기.

    - 등록 프로필 없음 → is_me=True (패스스루, 인증 비활성)
    - resemblyzer 미설치 → 기본은 is_me=True, STRICT 모드에서는 is_me=False
    """

    def __init__(self, threshold: float | None = None):
        self._calibration = self._load_calibration()
        self.threshold = threshold if threshold is not None else self._setting_float(
            "VOICE_VERIFY_THRESHOLD",
            "threshold",
            DEFAULT_THRESHOLD,
        )
        self.fast_threshold = self._setting_float(
            "VOICE_VERIFY_FAST_THRESHOLD",
            "fast_threshold",
            max(0.72, self.threshold - 0.05),
        )
        self.min_owner_ratio = self._setting_float(
            "VOICE_VERIFY_MIN_OWNER_RATIO",
            "min_owner_ratio",
            MIN_OWNER_RATIO,
        )
        self.window_seconds = self._setting_float(
            "VOICE_VERIFY_WINDOW_SEC",
            "window_seconds",
            WINDOW_SECONDS,
        )
        self.window_stride_seconds = self._setting_float(
            "VOICE_VERIFY_WINDOW_STRIDE_SEC",
            "window_stride_seconds",
            WINDOW_STRIDE_SECONDS,
        )
        self.max_windows = self._setting_int(
            "VOICE_VERIFY_MAX_WINDOWS",
            "max_windows",
            MAX_WINDOWS,
        )
        self.strict_mode = os.getenv("VOICE_VERIFY_STRICT", "").strip().lower() in {"1", "true", "yes", "on"} or (
            os.getenv("VOICE_VERIFY_STRICT") is None and bool(self._calibration.get("strict_mode", STRICT_MODE))
        )
        self._encoder = None
        self._mean_embedding: Optional[np.ndarray] = None
        self._sample_embeddings: Optional[np.ndarray] = None
        self._profile_name: str = ""

        self._load_resemblyzer()
        self._load_profile()

    # ── 초기화 ─────────────────────────────────────────────────────────────

    def _load_calibration(self) -> dict[str, object]:
        if not CALIBRATION_PATH.exists():
            return {}
        try:
            with open(CALIBRATION_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            recommended = data.get("recommended")
            return recommended if isinstance(recommended, dict) else {}
        except Exception:
            logger.exception("음성 보정 파일 로드 실패")
            return {}

    def _setting_float(self, env_name: str, calibration_name: str, default: float) -> float:
        raw = os.getenv(env_name)
        if raw is not None and raw.strip():
            try:
                return float(raw)
            except ValueError:
                return default
        value = self._calibration.get(calibration_name)
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    def _setting_int(self, env_name: str, calibration_name: str, default: int) -> int:
        raw = os.getenv(env_name)
        if raw is not None and raw.strip():
            try:
                return int(raw)
            except ValueError:
                return default
        value = self._calibration.get(calibration_name)
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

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
            embeddings = data.get("embeddings")
            if embeddings:
                self._sample_embeddings = np.asarray(embeddings, dtype=np.float32)
                self._mean_embedding = np.mean(self._sample_embeddings, axis=0)
            else:
                self._mean_embedding = np.asarray(data["mean_embedding"], dtype=np.float32)
                self._sample_embeddings = np.asarray([self._mean_embedding], dtype=np.float32)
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

    def _fallback_result(self) -> VerificationResult:
        return VerificationResult(
            is_me=not self.strict_mode,
            similarity=1.0 if not self.strict_mode else 0.0,
            threshold=self.threshold,
            owner_ratio=1.0 if not self.strict_mode else 0.0,
        )

    def _embed_audio(self, audio_data: np.ndarray, sample_rate: int) -> np.ndarray | None:
        from resemblyzer import preprocess_wav

        wav = preprocess_wav(audio_data, source_sr=sample_rate)
        # preprocess_wav resamples to 16 kHz, so source sample_rate must not be
        # used for the post-resample duration check (notably for 48 kHz mics).
        if len(wav) < 16000 * 0.5:
            return None
        return self._encoder.embed_utterance(wav)

    def _score_embedding(self, embedding: np.ndarray) -> float:
        if self._sample_embeddings is None or self._sample_embeddings.size == 0:
            return 0.0

        emb = np.asarray(embedding, dtype=np.float32)
        emb_norm = np.linalg.norm(emb) + 1e-9
        sample_norms = np.linalg.norm(self._sample_embeddings, axis=1) + 1e-9
        sims = np.dot(self._sample_embeddings, emb) / (sample_norms * emb_norm)

        mean_sim = 0.0
        if self._mean_embedding is not None:
            mean_sim = float(
                np.dot(emb, self._mean_embedding)
                / (np.linalg.norm(emb) * np.linalg.norm(self._mean_embedding) + 1e-9)
            )

        # 샘플 중 하나와 아주 잘 맞는 경우를 살리되, 평균 프로필도 같이 반영한다.
        return max(float(np.max(sims)), mean_sim)

    def _iter_windows(self, audio_data: np.ndarray, sample_rate: int):
        arr = np.asarray(audio_data, dtype=np.float32)
        if arr.ndim > 1:
            arr = arr.mean(axis=1)
        window = max(int(self.window_seconds * sample_rate), int(0.8 * sample_rate))
        stride = max(int(self.window_stride_seconds * sample_rate), int(0.4 * sample_rate))
        if arr.size <= window:
            yield arr
            return

        count = 0
        start = 0
        while start + int(0.5 * sample_rate) < arr.size and count < self.max_windows:
            chunk = arr[start : start + window]
            if chunk.size >= int(0.5 * sample_rate):
                yield chunk
                count += 1
            start += stride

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
            return self._fallback_result()

        try:
            embedding = self._embed_audio(audio_data, sample_rate)
            if embedding is None:
                logger.debug("입력 음성이 너무 짧음 (%d samples)", len(audio_data))
                return VerificationResult(is_me=not self.strict_mode, similarity=0.0, threshold=self.threshold)

            similarity = self._score_embedding(embedding)
            is_me = similarity >= self.threshold
            logger.info(
                "화자 인증: similarity=%.3f / threshold=%.2f → %s",
                similarity, self.threshold, "본인" if is_me else "타인",
            )
            return VerificationResult(is_me=is_me, similarity=similarity, threshold=self.threshold)

        except Exception:
            logger.exception("화자 인증 오류")
            return VerificationResult(is_me=not self.strict_mode, similarity=0.0, threshold=self.threshold)

    def reinforce(
        self,
        audio_data: np.ndarray,
        sample_rate: int = 16000,
    ) -> bool:
        """
        인증에 성공한 음성으로 프로필을 자동 강화한다.

        임계값 + 0.07 이상의 고신뢰도 발화만 수집해 드리프트를 방지한다.
        최대 25개 샘플 풀을 유지하며, 초과 시 가장 오래된 샘플을 제거한다.
        """
        if not self.is_registered or self._sample_embeddings is None:
            return False

        reinforce_min = min(0.95, self.threshold + 0.07)

        try:
            embedding = self._embed_audio(audio_data, sample_rate)
            if embedding is None:
                return False

            score = self._score_embedding(embedding)
            if score < reinforce_min:
                return False

            MAX_POOL = 25
            pool = self._sample_embeddings
            if len(pool) >= MAX_POOL:
                pool = pool[-(MAX_POOL - 1):]
            new_pool = np.vstack([pool, embedding[np.newaxis]])

            self._sample_embeddings = new_pool
            self._mean_embedding = np.mean(new_pool, axis=0)

            data = {
                "name": self._profile_name,
                "embeddings": [e.tolist() for e in new_pool],
                "mean_embedding": self._mean_embedding.tolist(),
                "num_samples": len(new_pool),
            }
            with open(PROFILE_PATH, "wb") as f:
                pickle.dump(data, f)

            logger.debug("프로필 자동 강화: score=%.3f → 총 %d샘플", score, len(new_pool))
            return True
        except Exception:
            logger.exception("프로필 강화 실패")
            return False

    def verify_target_speaker(
        self,
        audio_data: np.ndarray,
        sample_rate: int = 16000,
    ) -> VerificationResult:
        """
        명령 오디오 전체가 등록자 중심인지 판단한다.

        단일 평균 임베딩만 보지 않고, 초반 구간과 여러 짧은 창의 점수를 함께 본다.
        그래서 옆사람 말이 섞인 오디오를 더 보수적으로 거를 수 있다.
        """
        if not self.is_registered:
            return self._fallback_result()

        try:
            arr = np.asarray(audio_data, dtype=np.float32)
            if arr.ndim > 1:
                arr = arr.mean(axis=1)
            if arr.size < int(0.5 * sample_rate):
                return VerificationResult(is_me=not self.strict_mode, similarity=0.0, threshold=self.threshold)

            window_scores: list[float] = []
            for chunk in self._iter_windows(arr, sample_rate):
                emb = self._embed_audio(chunk, sample_rate)
                if emb is not None:
                    window_scores.append(self._score_embedding(emb))

            full_emb = self._embed_audio(arr, sample_rate)
            full_score = self._score_embedding(full_emb) if full_emb is not None else 0.0
            best_score = max([full_score, *window_scores] or [0.0])
            early_score = window_scores[0] if window_scores else full_score
            owner_hits = sum(1 for score in window_scores if score >= self.fast_threshold)
            owner_ratio = owner_hits / len(window_scores) if window_scores else (1.0 if full_score >= self.threshold else 0.0)

            is_me = (
                full_score >= self.threshold
                or (best_score >= self.threshold and owner_ratio >= self.min_owner_ratio)
                or (early_score >= self.threshold and owner_ratio >= max(0.30, self.min_owner_ratio - 0.15))
            )

            logger.info(
                "타깃 화자 게이트: full=%.3f best=%.3f early=%.3f ratio=%.2f windows=%d threshold=%.2f → %s",
                full_score,
                best_score,
                early_score,
                owner_ratio,
                len(window_scores),
                self.threshold,
                "통과" if is_me else "차단",
            )
            return VerificationResult(
                is_me=is_me,
                similarity=best_score,
                threshold=self.threshold,
                early_similarity=early_score,
                owner_ratio=owner_ratio,
                checked_windows=len(window_scores),
            )
        except Exception:
            logger.exception("타깃 화자 게이트 오류")
            return VerificationResult(is_me=not self.strict_mode, similarity=0.0, threshold=self.threshold)
