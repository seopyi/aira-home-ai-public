"""
다중 사용자 음성 프로필 관리자.

기존 voice_profile.pkl (단일 주인) 을 자동으로 마이그레이션한다.
identify()로 현재 발화자가 누구인지 반환하고, 각 사용자별 user_id를 돌려준다.
그 user_id가 DB 조회·저장 키로 쓰여 사람마다 자기 일정/할일/메모/기억이 분리된다.

등록 흐름 (voice_assistant.py에서 호출):
    owner가 "내 동생이야, 목소리 기억해줘" 발화
    → _start_enrollment("동생") 호출
    → ARIA가 5개 문장 안내 → 새 사람이 따라 말함
    → voice_profiles.enroll("동생", ...) 저장
    → 이후 동생 목소리 → user_id="동생" → 동생 DB 사용
"""
from __future__ import annotations

import logging
import json
import os
import pickle
import tempfile
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

import numpy as np
from app_runtime import data_dir

logger = logging.getLogger("voice_profiles")

PROFILES_PATH = data_dir() / "voice_profiles.pkl"
LEGACY_PATH = data_dir() / "voice_profile.pkl"   # 이전 단일 프로필 자동 마이그레이션용
CALIBRATION_PATH = data_dir() / "voice_calibration.json"


def save_profiles(profiles: dict) -> None:
    """Readers see either the previous complete registration or the new one."""
    PROFILES_PATH.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=PROFILES_PATH.parent, delete=False) as output:
        temporary = output.name
        try:
            pickle.dump({"profiles": profiles}, output)
            output.close()
            os.replace(temporary, PROFILES_PATH)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

IDENTIFY_THRESHOLD = 0.78   # 식별 최소 유사도 (verify보다 약간 낮음)
MAX_POOL = 25               # 프로필당 최대 임베딩 수
EMBEDDING_SAMPLE_RATE = 16000

# 문장 안내 시 사용할 다국어 등록 프롬프트
ENROLL_PROMPTS = [
    "아리아, 안녕!",
    "오늘 일정 알려줘.",
    "할 일 추가해줘.",
    "지금 날씨 어때?",
    "타이머 5분 맞춰줘.",
    "내일 오전 10시 알람 맞춰줘.",
    "오늘 뭐 먹을까?",
]


@dataclass(frozen=True)
class SpeakerMatch:
    user_id: str
    name: str
    accepted: bool
    similarity: float
    median_similarity: float
    threshold: float
    window_ratio: float
    checked_windows: int
    second_similarity: float
    profile_margin: float
    snr_db: float
    activity: float
    reason: str


class VoiceProfileManager:
    """
    여러 사람의 목소리 프로필을 관리한다.

    profiles 내부 구조
    ------------------
    {
        "owner": {
            "name": "주인",
            "relation": "owner",
            "user_id": "owner",          # DB 키
            "embeddings": [[...256d...], ...],
            "mean_embedding": [...256d...],
            "num_samples": 10,
            "threshold": 0.80,
            "registered_at": "ISO",
            "last_seen_at": "ISO",
        },
        "동생": { ... },
        "남편": { ... },
    }
    """

    def __init__(self) -> None:
        self._profiles: dict[str, dict] = {}
        self._encoder = None
        self._calibration = self._load_calibration()
        self.verify_threshold = self._optional_setting_float(
            "VOICE_VERIFY_THRESHOLD", "threshold"
        )
        self.fast_threshold = self._setting_float(
            "VOICE_VERIFY_FAST_THRESHOLD", "fast_threshold", 0.73
        )
        self.min_window_ratio = self._setting_float(
            "VOICE_VERIFY_MIN_OWNER_RATIO", "min_owner_ratio", 0.55
        )
        self.window_seconds = self._setting_float(
            "VOICE_VERIFY_WINDOW_SEC", "window_seconds", 1.6
        )
        self.window_stride_seconds = self._setting_float(
            "VOICE_VERIFY_WINDOW_STRIDE_SEC", "window_stride_seconds", 0.8
        )
        self.max_windows = max(1, int(self._setting_float(
            "VOICE_VERIFY_MAX_WINDOWS", "max_windows", 6
        )))
        self.min_profile_margin = self._setting_float(
            "VOICE_VERIFY_MIN_PROFILE_MARGIN", "min_profile_margin", 0.025
        )
        self._load_encoder()
        self._profile_revision = self._disk_revision()
        self._load_profiles()

    # ── 초기화 ──────────────────────────────────────────────────────────────

    def _load_encoder(self) -> None:
        try:
            from resemblyzer import VoiceEncoder
            self._encoder = VoiceEncoder()
            logger.info("resemblyzer VoiceEncoder 로드 완료")
        except ImportError:
            logger.warning("resemblyzer 미설치 → 화자 식별 비활성 (pip install resemblyzer)")
        except Exception:
            logger.exception("resemblyzer 로드 실패")

    def _load_calibration(self) -> dict[str, object]:
        if not CALIBRATION_PATH.exists():
            return {}
        try:
            with open(CALIBRATION_PATH, "r", encoding="utf-8") as f:
                payload = json.load(f)
            recommended = payload.get("recommended")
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

    def _optional_setting_float(self, env_name: str, calibration_name: str) -> float | None:
        raw = os.getenv(env_name)
        if raw is not None and raw.strip():
            try:
                return float(raw)
            except ValueError:
                return None
        value = self._calibration.get(calibration_name)
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    def _load_profiles(self) -> None:
        # 새 다중 프로필 파일 우선 로드
        if PROFILES_PATH.exists():
            try:
                with open(PROFILES_PATH, "rb") as f:
                    data = pickle.load(f)
                self._profiles = data.get("profiles", {})
                logger.info("음성 프로필 로드: %d명", len(self._profiles))
                return
            except Exception:
                logger.exception("voice_profiles.pkl 로드 실패")
                return

        # 기존 단일 주인 프로필 → owner로 마이그레이션
        if LEGACY_PATH.exists():
            try:
                with open(LEGACY_PATH, "rb") as f:
                    legacy = pickle.load(f)
                raw_embs = legacy.get("embeddings") or [legacy["mean_embedding"]]
                embs = [np.asarray(e, dtype=np.float32) for e in raw_embs]
                mean_emb = np.mean(embs, axis=0)
                self._profiles["owner"] = {
                    "name": legacy.get("name", "주인"),
                    "relation": "owner",
                    "user_id": "owner",
                    "embeddings": [e.tolist() for e in embs],
                    "mean_embedding": mean_emb.tolist(),
                    "num_samples": len(embs),
                    "threshold": 0.80,
                    "registered_at": datetime.now().isoformat(),
                    "last_seen_at": datetime.now().isoformat(),
                }
                self._save()
                logger.info("기존 단일 프로필 → owner 마이그레이션 완료")
            except Exception:
                logger.exception("기존 프로필 마이그레이션 실패")

    def _save(self) -> None:
        save_profiles(self._profiles)

    # ── 공개 프로퍼티 ────────────────────────────────────────────────────────

    @property
    def has_profiles(self) -> bool:
        return bool(self._profiles) and self._encoder is not None

    @property
    def owner_user_id(self) -> str:
        return "owner"

    @staticmethod
    def _disk_revision():
        try:
            info = PROFILES_PATH.stat()
            return info.st_ino, info.st_mtime_ns, info.st_size
        except FileNotFoundError:
            return None

    def refresh_registration(self) -> None:
        """Apply local registrations and revocations before accepting speech."""
        revision = self._disk_revision()
        if revision == self._profile_revision:
            return
        self._profiles = {}
        self._profile_revision = revision
        if revision is not None:
            self._load_profiles()

    def list_users(self) -> list[dict]:
        return [
            {
                "user_id": uid,
                "name": p["name"],
                "relation": p["relation"],
                "num_samples": p["num_samples"],
                "last_seen_at": p.get("last_seen_at", ""),
            }
            for uid, p in self._profiles.items()
        ]

    # ── 내부 임베딩 유틸 ────────────────────────────────────────────────────

    def _embed(self, audio: np.ndarray, sr: int) -> Optional[np.ndarray]:
        if self._encoder is None:
            return None
        try:
            from resemblyzer import preprocess_wav
            wav = preprocess_wav(audio, source_sr=sr)
            # preprocess_wav always returns 16 kHz audio, regardless of source_sr.
            if len(wav) < EMBEDDING_SAMPLE_RATE * 0.5:
                return None
            return self._encoder.embed_utterance(wav)
        except Exception:
            return None

    def _score(self, profile: dict, embedding: np.ndarray) -> float:
        embs = np.asarray(profile["embeddings"], dtype=np.float32)
        mean = np.asarray(profile["mean_embedding"], dtype=np.float32)
        emb = np.asarray(embedding, dtype=np.float32)
        emb_norm = np.linalg.norm(emb) + 1e-9
        sample_norms = np.linalg.norm(embs, axis=1) + 1e-9
        sims = np.dot(embs, emb) / (sample_norms * emb_norm)
        mean_sim = float(
            np.dot(emb, mean) / (np.linalg.norm(emb) * np.linalg.norm(mean) + 1e-9)
        )
        return max(float(np.max(sims)), mean_sim)

    def _iter_windows(self, audio: np.ndarray, sr: int):
        arr = np.asarray(audio, dtype=np.float32)
        if arr.ndim > 1:
            arr = arr.mean(axis=1)
        window = max(int(self.window_seconds * sr), int(0.8 * sr))
        stride = max(int(self.window_stride_seconds * sr), int(0.4 * sr))
        if arr.size <= window:
            yield arr
            return

        start = 0
        count = 0
        while start + int(0.5 * sr) <= arr.size and count < self.max_windows:
            chunk = arr[start : start + window]
            if chunk.size >= int(0.5 * sr):
                yield chunk
                count += 1
            start += stride

    def _scores_for_embedding(self, embedding: np.ndarray) -> dict[str, float]:
        return {
            uid: self._score(profile, embedding)
            for uid, profile in self._profiles.items()
        }

    def identify_detailed(
        self,
        audio: np.ndarray,
        sr: int = 16000,
        *,
        required_user_id: str | None = None,
        threshold_override: float | None = None,
        min_window_ratio: float | None = None,
    ) -> SpeakerMatch:
        """Identify a speaker using full-clip and overlapping-window consistency."""
        if not self.has_profiles:
            return SpeakerMatch(
                user_id="unknown",
                name="알 수 없음",
                accepted=False,
                similarity=0.0,
                median_similarity=0.0,
                threshold=0.0,
                window_ratio=1.0,
                checked_windows=0,
                second_similarity=0.0,
                profile_margin=1.0,
                snr_db=0.0,
                activity=0.0,
                reason="speaker verification unavailable",
            )

        arr = np.asarray(audio, dtype=np.float32)
        if arr.ndim > 1:
            arr = arr.mean(axis=1)
        arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)

        try:
            from audio_enhancement import audio_quality_stats
            quality = audio_quality_stats(arr, sr)
        except Exception:
            quality = {"snr_db": 0.0, "activity": 0.0}

        full_embedding = self._embed(arr, sr)
        if full_embedding is None:
            return SpeakerMatch(
                user_id="unknown",
                name="알 수 없음",
                accepted=False,
                similarity=0.0,
                median_similarity=0.0,
                threshold=threshold_override or IDENTIFY_THRESHOLD,
                window_ratio=0.0,
                checked_windows=0,
                second_similarity=0.0,
                profile_margin=0.0,
                snr_db=float(quality.get("snr_db") or 0.0),
                activity=float(quality.get("activity") or 0.0),
                reason="not enough usable speech",
            )

        full_scores = self._scores_for_embedding(full_embedding)
        if required_user_id is not None:
            if required_user_id not in self._profiles:
                return SpeakerMatch(
                    user_id="unknown", name="알 수 없음", accepted=False,
                    similarity=0.0, median_similarity=0.0,
                    threshold=threshold_override or IDENTIFY_THRESHOLD,
                    window_ratio=0.0, checked_windows=0,
                    second_similarity=max(full_scores.values(), default=0.0),
                    profile_margin=0.0,
                    snr_db=float(quality.get("snr_db") or 0.0),
                    activity=float(quality.get("activity") or 0.0),
                    reason=f"required profile {required_user_id!r} is missing",
                )
            candidate_uid = required_user_id
        else:
            candidate_uid = max(full_scores, key=full_scores.get)

        profile = self._profiles[candidate_uid]
        threshold = float(
            threshold_override
            if threshold_override is not None
            else self.verify_threshold
            if self.verify_threshold is not None
            else profile.get("threshold", IDENTIFY_THRESHOLD)
        )
        fast_threshold = min(threshold, self.fast_threshold)
        ratio_threshold = self.min_window_ratio if min_window_ratio is None else min_window_ratio

        window_rows: list[dict[str, float]] = []
        for chunk in self._iter_windows(arr, sr):
            embedding = self._embed(chunk, sr)
            if embedding is not None:
                window_rows.append(self._scores_for_embedding(embedding))

        candidate_window_scores = [row.get(candidate_uid, 0.0) for row in window_rows]
        median_similarity = (
            float(np.median(candidate_window_scores))
            if candidate_window_scores
            else full_scores.get(candidate_uid, 0.0)
        )
        similarity = max(full_scores.get(candidate_uid, 0.0), median_similarity)

        second_similarity = max(
            (score for uid, score in full_scores.items() if uid != candidate_uid),
            default=0.0,
        )
        profile_margin = full_scores.get(candidate_uid, 0.0) - second_similarity

        owner_hits = 0
        for row in window_rows:
            score = row.get(candidate_uid, 0.0)
            competitor = max((value for uid, value in row.items() if uid != candidate_uid), default=0.0)
            if score >= fast_threshold and score - competitor >= self.min_profile_margin:
                owner_hits += 1
        window_ratio = owner_hits / len(window_rows) if window_rows else 0.0

        enough_similarity = similarity >= threshold
        enough_windows = window_ratio >= ratio_threshold
        enough_margin = len(self._profiles) == 1 or profile_margin >= self.min_profile_margin
        accepted = enough_similarity and enough_windows and enough_margin

        if not enough_similarity:
            reason = "speaker similarity below threshold"
        elif not enough_windows:
            reason = "registered voice is not dominant across the utterance"
        elif not enough_margin:
            reason = "speaker match is ambiguous between profiles"
        else:
            reason = "registered speaker matched consistently"

        name = str(profile.get("name") or candidate_uid)
        if accepted:
            self._profiles[candidate_uid]["last_seen_at"] = datetime.now().isoformat()

        logger.info(
            "화자 판정: user=%s score=%.3f median=%.3f ratio=%.2f margin=%.3f snr=%.1fdB windows=%d -> %s (%s)",
            candidate_uid,
            similarity,
            median_similarity,
            window_ratio,
            profile_margin,
            float(quality.get("snr_db") or 0.0),
            len(window_rows),
            "통과" if accepted else "차단",
            reason,
        )
        return SpeakerMatch(
            user_id=candidate_uid if accepted else "unknown",
            name=name if accepted else "알 수 없음",
            accepted=accepted,
            similarity=similarity,
            median_similarity=median_similarity,
            threshold=threshold,
            window_ratio=window_ratio,
            checked_windows=len(window_rows),
            second_similarity=second_similarity,
            profile_margin=profile_margin,
            snr_db=float(quality.get("snr_db") or 0.0),
            activity=float(quality.get("activity") or 0.0),
            reason=reason,
        )

    # ── 핵심 API ─────────────────────────────────────────────────────────────

    def identify(
        self,
        audio: np.ndarray,
        sr: int = 16000,
    ) -> tuple[str, str, float]:
        """
        오디오에서 누구인지 식별한다.

        Returns
        -------
        (user_id, name, similarity)
            프로필 또는 인코더가 없으면 unknown 반환
            임계값 미달 → ("unknown", "알 수 없음", score)
        """
        match = self.identify_detailed(audio, sr)
        return match.user_id, match.name, match.similarity

    def enroll(
        self,
        user_id: str,
        name: str,
        relation: str,
        audio_samples: list[np.ndarray],
        sr: int = 16000,
        threshold: float = 0.80,
    ) -> int:
        """
        새 사용자 등록. 유효한 임베딩 수를 반환 (3 미만이면 실패).
        같은 user_id가 있으면 덮어씀.
        """
        if self._encoder is None:
            return 0

        embeddings: list[np.ndarray] = []
        for audio in audio_samples:
            emb = self._embed(audio, sr)
            if emb is not None:
                embeddings.append(emb)

        if len(embeddings) < 3:
            return len(embeddings)

        mean_emb = np.mean(embeddings, axis=0)
        now = datetime.now().isoformat()
        self._profiles[user_id] = {
            "name": name,
            "relation": relation,
            "user_id": user_id,
            "embeddings": [e.tolist() for e in embeddings],
            "mean_embedding": mean_emb.tolist(),
            "num_samples": len(embeddings),
            "threshold": threshold,
            "registered_at": now,
            "last_seen_at": now,
        }
        self._save()
        logger.info("프로필 등록 완료: user_id=%s name=%s samples=%d", user_id, name, len(embeddings))
        return len(embeddings)

    def reinforce(self, user_id: str, audio: np.ndarray, sr: int = 16000) -> bool:
        """고신뢰도 발화로 프로필 자동 강화."""
        if user_id not in self._profiles or self._encoder is None:
            return False
        profile = self._profiles[user_id]
        min_score = min(0.95, profile.get("threshold", IDENTIFY_THRESHOLD) + 0.07)

        embedding = self._embed(audio, sr)
        if embedding is None:
            return False
        if self._score(profile, embedding) < min_score:
            return False

        embs = [np.asarray(e) for e in profile["embeddings"]]
        if len(embs) >= MAX_POOL:
            embs = embs[-(MAX_POOL - 1):]
        embs.append(embedding)
        mean_emb = np.mean(embs, axis=0)

        profile["embeddings"] = [e.tolist() for e in embs]
        profile["mean_embedding"] = mean_emb.tolist()
        profile["num_samples"] = len(embs)
        profile["last_seen_at"] = datetime.now().isoformat()
        self._save()
        logger.debug("프로필 강화: user=%s → %d샘플", user_id, len(embs))
        return True

    def remove(self, user_id: str) -> bool:
        if user_id in self._profiles:
            del self._profiles[user_id]
            self._save()
            return True
        return False
