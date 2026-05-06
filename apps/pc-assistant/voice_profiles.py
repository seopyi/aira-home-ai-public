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
import pickle
from datetime import datetime
from pathlib import Path
from typing import Optional

import numpy as np
from app_runtime import data_dir

logger = logging.getLogger("voice_profiles")

PROFILES_PATH = data_dir() / "voice_profiles.pkl"
LEGACY_PATH = data_dir() / "voice_profile.pkl"   # 이전 단일 프로필 자동 마이그레이션용

IDENTIFY_THRESHOLD = 0.78   # 식별 최소 유사도 (verify보다 약간 낮음)
MAX_POOL = 25               # 프로필당 최대 임베딩 수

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
        self._load_encoder()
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
        PROFILES_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(PROFILES_PATH, "wb") as f:
            pickle.dump({"profiles": self._profiles}, f)

    # ── 공개 프로퍼티 ────────────────────────────────────────────────────────

    @property
    def has_profiles(self) -> bool:
        return bool(self._profiles) and self._encoder is not None

    @property
    def owner_user_id(self) -> str:
        if "owner" in self._profiles:
            return "owner"
        return next(iter(self._profiles), "default")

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
            if len(wav) < sr * 0.5:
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
            프로필 없거나 resemblyzer 미설치 → (owner_user_id, ?, 1.0) 패스스루
            임계값 미달 → ("unknown", "알 수 없음", score)
        """
        if not self.has_profiles:
            return self.owner_user_id, "기본 사용자", 1.0

        embedding = self._embed(audio, sr)
        if embedding is None:
            return self.owner_user_id, "기본 사용자", 0.0

        best_uid = "unknown"
        best_name = "알 수 없음"
        best_score = 0.0

        for uid, profile in self._profiles.items():
            score = self._score(profile, embedding)
            if score > best_score:
                best_score = score
                best_uid = uid
                best_name = profile["name"]

        per_threshold = (
            self._profiles[best_uid].get("threshold", IDENTIFY_THRESHOLD)
            if best_uid != "unknown"
            else IDENTIFY_THRESHOLD
        )

        if best_score < per_threshold:
            logger.info("화자 미식별: best_score=%.3f < %.2f", best_score, per_threshold)
            return "unknown", "알 수 없음", best_score

        self._profiles[best_uid]["last_seen_at"] = datetime.now().isoformat()
        logger.info("화자 식별: user=%s(%s) score=%.3f", best_uid, best_name, best_score)
        return best_uid, best_name, best_score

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
