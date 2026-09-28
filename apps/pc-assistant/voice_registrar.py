"""
음성 등록 도구 - 주인 목소리 프로필 생성

등록한 샘플별 임베딩과 평균값을 data/voice_profile.pkl 에 저장.

사용법:
    python voice_registrar.py               # 기본 5샘플 등록
    python voice_registrar.py --samples 10  # 10샘플 (정확도 ↑, 권장)
    python voice_registrar.py --verify      # 목소리 테스트 (유사도 출력)
    python voice_registrar.py --delete      # 프로필 삭제

등록 팁:
    - 실제 사용 환경(같은 방, 같은 마이크)에서 등록하세요.
    - 다양한 문장으로 말하세요 (같은 문장 반복 X).
    - 평소 말하는 거리(마이크에서 30~60cm)에서 녹음하세요.
    - 10샘플이 5샘플보다 훨씬 안정적입니다.
"""
from __future__ import annotations

import argparse
import pickle
import sys
import time
from datetime import datetime

import numpy as np
import sounddevice as sd
import soundfile as sf
from app_runtime import data_dir
from audio_input import VAD_COMPATIBLE_SAMPLE_RATES, choose_input_stream_config
from voice_profiles import PROFILES_PATH

# ── config ──────────────────────────────────────────────────────────────────
from config import SAMPLE_RATE, CHANNELS, INPUT_DEVICE

PROFILE_PATH = data_dir() / "voice_profile.pkl"

# 등록 시 사용할 샘플 문장 (다양성 확보용)
SAMPLE_PROMPTS = [
    "아리아, 오늘 일정 알려줘.",
    "내일 오전 10시에 병원 예약 추가해줘.",
    "지금 날씨 어때?",
    "오늘 할 일 목록 보여줘.",
    "아리아, 안녕! 잘 있었어?",
    "타이머 30분 맞춰줘.",
    "오늘 기분이 좀 피곤한 것 같아.",
    "이번 주 일정 정리해줘.",
    "몸무게 65킬로그램 기록해줘.",
    "오늘 물 몇 잔 마셨어?",
    "스트레칭할 시간 됐어?",
    "아리아, 지금 몇 시야?",
]


# ── 녹음 ─────────────────────────────────────────────────────────────────────

def _record_sample(duration: float = 4.0) -> tuple[np.ndarray, int]:
    """
    duration초 동안 마이크 녹음 → float32 1D numpy 배열 반환.
    """
    stream = choose_input_stream_config(
        INPUT_DEVICE,
        requested_samplerate=SAMPLE_RATE,
        channels=CHANNELS,
        candidate_samplerates=VAD_COMPATIBLE_SAMPLE_RATES,
    )
    print(f"   [녹음 중... {duration:.0f}초 · {stream.samplerate}Hz]", end="", flush=True)
    audio = sd.rec(
        int(stream.samplerate * duration),
        samplerate=stream.samplerate,
        channels=stream.channels,
        dtype="float32",
        device=stream.device,
    )
    sd.wait()
    print(" 완료")
    return audio.flatten(), int(stream.samplerate)


def _get_embedding(encoder, audio: np.ndarray, sample_rate: int) -> np.ndarray | None:
    """resemblyzer로 임베딩 추출. 실패 시 None 반환."""
    try:
        from resemblyzer import preprocess_wav
        wav = preprocess_wav(audio, source_sr=sample_rate)
        if len(wav) < 16000 * 0.5:
            print("   ⚠ 음성이 너무 짧습니다. 다시 시도하세요.")
            return None
        return encoder.embed_utterance(wav)
    except Exception as e:
        print(f"   ⚠ 임베딩 추출 실패: {e}")
        return None


def _sync_owner_profile(data: dict) -> None:
    """Keep the multi-user runtime profile in sync with owner registration."""
    profiles: dict = {}
    if PROFILES_PATH.exists():
        try:
            with open(PROFILES_PATH, "rb") as f:
                stored = pickle.load(f)
            profiles = stored.get("profiles", {}) if isinstance(stored, dict) else {}
        except Exception:
            profiles = {}

    profiles["owner"] = {
        "name": data.get("name", "주인"),
        "relation": "owner",
        "user_id": "owner",
        "embeddings": data["embeddings"],
        "mean_embedding": data["mean_embedding"],
        "num_samples": data["num_samples"],
        "threshold": 0.80,
        "registered_at": datetime.now().isoformat(),
        "last_seen_at": datetime.now().isoformat(),
    }
    PROFILES_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(PROFILES_PATH, "wb") as f:
        pickle.dump({"profiles": profiles}, f)


# ── 등록 ─────────────────────────────────────────────────────────────────────

def register(name: str, num_samples: int = 5) -> None:
    """목소리 N샘플 녹음 후 평균 임베딩 저장"""
    try:
        from resemblyzer import VoiceEncoder
        encoder = VoiceEncoder()
    except ImportError:
        print("❌ resemblyzer가 설치되지 않았습니다.")
        print("   pip install resemblyzer")
        sys.exit(1)

    PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)

    print(f"\n🎤 목소리 등록: {name}")
    print(f"   {num_samples}개 샘플을 녹음합니다.")
    print("   각 샘플마다 아래 문장을 자연스럽게 말해주세요.\n")

    embeddings: list[np.ndarray] = []
    prompts = (SAMPLE_PROMPTS * 3)[:num_samples]  # 샘플 수가 프롬프트보다 많아도 OK

    for i, prompt in enumerate(prompts, start=1):
        print(f"   [{i}/{num_samples}] \"{prompt}\"")
        input("   Enter를 누르고 말씀하세요... ")

        audio, sample_rate = _record_sample(duration=4.0)
        emb = _get_embedding(encoder, audio, sample_rate)

        if emb is None:
            print("   ↩ 이 샘플은 건너뜁니다.")
            continue

        embeddings.append(emb)
        print(f"   ✓ 샘플 {len(embeddings)}/{num_samples} 저장됨\n")

    if len(embeddings) < 3:
        print(f"\n❌ 유효한 샘플이 {len(embeddings)}개밖에 없습니다. 최소 3개가 필요합니다.")
        sys.exit(1)

    mean_emb = np.mean(embeddings, axis=0)
    data = {
        "name": name,
        "embeddings": [emb.tolist() for emb in embeddings],
        "mean_embedding": mean_emb.tolist(),
        "num_samples": len(embeddings),
    }
    with open(PROFILE_PATH, "wb") as f:
        pickle.dump(data, f)
    _sync_owner_profile(data)

    print(f"\n✅ 등록 완료!")
    print(f"   이름: {name}")
    print(f"   샘플 수: {len(embeddings)}")
    print(f"   저장 위치: {PROFILE_PATH}")
    print("\n💡 python voice_registrar.py --verify  로 정확도를 테스트해 보세요.")


# ── 검증 (임계값 튜닝용) ──────────────────────────────────────────────────────

def verify_test(num_tests: int = 3) -> None:
    """
    등록된 프로필 대비 유사도를 출력.
    임계값 튜닝 시 사용: 본인 점수 확인 + 다른 사람과 비교 가능.
    """
    if not PROFILE_PATH.exists():
        print("❌ 등록된 프로필이 없습니다. 먼저 등록하세요.")
        sys.exit(1)

    try:
        from resemblyzer import VoiceEncoder
        encoder = VoiceEncoder()
    except ImportError:
        print("❌ resemblyzer가 설치되지 않았습니다.")
        sys.exit(1)

    with open(PROFILE_PATH, "rb") as f:
        data = pickle.load(f)
    embeddings = data.get("embeddings")
    if embeddings:
        profile_embs = np.asarray(embeddings, dtype=np.float32)
        mean_emb = np.mean(profile_embs, axis=0)
    else:
        mean_emb = np.asarray(data["mean_embedding"], dtype=np.float32)
        profile_embs = np.asarray([mean_emb], dtype=np.float32)
    name = data.get("name", "주인")

    print(f"\n🔍 화자 인증 테스트 (등록자: {name})")
    print("   목소리를 테스트해 보세요. 결과로 임계값을 조정할 수 있어요.\n")

    from voice_verifier import DEFAULT_THRESHOLD

    scores = []
    for i in range(1, num_tests + 1):
        input(f"   [{i}/{num_tests}] Enter를 누르고 아무 말이나 해보세요... ")
        audio, sample_rate = _record_sample(duration=4.0)

        try:
            from resemblyzer import preprocess_wav
            wav = preprocess_wav(audio, source_sr=sample_rate)
            emb = encoder.embed_utterance(wav)
            mean_sim = float(
                np.dot(emb, mean_emb)
                / (np.linalg.norm(emb) * np.linalg.norm(mean_emb) + 1e-9)
            )
            sample_norms = np.linalg.norm(profile_embs, axis=1) + 1e-9
            sample_sims = np.dot(profile_embs, emb) / (sample_norms * (np.linalg.norm(emb) + 1e-9))
            sim = max(mean_sim, float(np.max(sample_sims)))
            scores.append(sim)
            status = "✅ 본인" if sim >= DEFAULT_THRESHOLD else "❌ 타인"
            print(f"   유사도: {sim:.3f}  {status}  (기준: {DEFAULT_THRESHOLD})\n")
        except Exception as e:
            print(f"   ⚠ 오류: {e}\n")

    if scores:
        avg = sum(scores) / len(scores)
        print(f"\n📊 평균 유사도: {avg:.3f}  (현재 임계값: {DEFAULT_THRESHOLD})")
        print("\n   임계값 조정 방법:")
        print("   voice_verifier.py 상단의 DEFAULT_THRESHOLD 값을 수정하세요.")
        print("   0.75 = 관대 / 0.80 = 균형(권장) / 0.85 = 엄격")
        if avg < DEFAULT_THRESHOLD:
            suggestion = max(0.70, avg - 0.05)
            print(f"\n   💡 현재 평균({avg:.3f})이 임계값({DEFAULT_THRESHOLD}) 미달이에요.")
            print(f"      DEFAULT_THRESHOLD = {suggestion:.2f} 로 낮춰보세요.")
        else:
            print(f"\n   ✅ 현재 임계값({DEFAULT_THRESHOLD})으로 충분히 통과합니다.")


# ── 삭제 ─────────────────────────────────────────────────────────────────────

def delete_profile() -> None:
    if not PROFILE_PATH.exists():
        print("삭제할 프로필이 없습니다.")
        return
    PROFILE_PATH.unlink()
    if PROFILES_PATH.exists():
        try:
            with open(PROFILES_PATH, "rb") as f:
                stored = pickle.load(f)
            profiles = stored.get("profiles", {}) if isinstance(stored, dict) else {}
            profiles.pop("owner", None)
            with open(PROFILES_PATH, "wb") as f:
                pickle.dump({"profiles": profiles}, f)
        except Exception:
            pass
    print(f"✅ 프로필 삭제 완료: {PROFILE_PATH}")


# ── 샘플 추가 (기존 프로필 강화) ────────────────────────────────────────────────

def add_samples(num_samples: int = 5) -> None:
    """
    기존 프로필에 샘플을 추가해 인식 정확도를 높인다.
    등록 후 며칠 지나 "내 목소리가 잘 안 잡혀"라고 느낄 때 사용.
    """
    if not PROFILE_PATH.exists():
        print("❌ 등록된 프로필이 없습니다. 먼저 python voice_registrar.py 로 등록하세요.")
        sys.exit(1)

    try:
        from resemblyzer import VoiceEncoder
        encoder = VoiceEncoder()
    except ImportError:
        print("❌ resemblyzer가 설치되지 않았습니다.\n   pip install resemblyzer")
        sys.exit(1)

    with open(PROFILE_PATH, "rb") as f:
        data = pickle.load(f)

    name = data.get("name", "주인")
    existing_raw = data.get("embeddings") or [data["mean_embedding"]]
    existing_embs: list[np.ndarray] = [np.asarray(e, dtype=np.float32) for e in existing_raw]

    print(f"\n🎤 [{name}] 프로필 강화 — 기존 {len(existing_embs)}개 샘플에 {num_samples}개 추가")
    print("   실제 사용 환경(같은 방, 같은 마이크)에서 진행하세요.\n")

    # 기존 샘플 이후 번호부터 다른 프롬프트 사용
    prompts = (SAMPLE_PROMPTS * 3)[len(existing_embs): len(existing_embs) + num_samples]

    new_embs: list[np.ndarray] = list(existing_embs)
    for i, prompt in enumerate(prompts, start=1):
        print(f"   [{i}/{num_samples}] \"{prompt}\"")
        input("   Enter를 누르고 말씀하세요... ")
        audio, sample_rate = _record_sample(duration=4.0)
        emb = _get_embedding(encoder, audio, sample_rate)
        if emb is None:
            print("   ↩ 건너뜁니다.\n")
            continue
        new_embs.append(emb)
        print(f"   ✓ 추가됨 (현재 총 {len(new_embs)}개)\n")

    if len(new_embs) == len(existing_embs):
        print("⚠ 유효한 샘플이 없었어요. 프로필은 변경되지 않았습니다.")
        return

    mean_emb = np.mean(new_embs, axis=0)
    save_data = {
        "name": name,
        "embeddings": [e.tolist() for e in new_embs],
        "mean_embedding": mean_emb.tolist(),
        "num_samples": len(new_embs),
    }
    with open(PROFILE_PATH, "wb") as f:
        pickle.dump(save_data, f)
    _sync_owner_profile(save_data)

    added = len(new_embs) - len(existing_embs)
    print(f"✅ 완료! {added}개 추가 → 총 {len(new_embs)}개 샘플로 프로필 업데이트됨")
    print("💡 python voice_registrar.py --verify  로 정확도를 확인해 보세요.")


# ── CLI ───────────────────────────────────────────────────────────────────────

def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="ARIA 음성 프로필 관리")
    p.add_argument("--name", default="주인", help="등록할 이름 (기본: 주인)")
    p.add_argument(
        "--samples",
        type=int,
        default=5,
        help="등록/추가 샘플 수 (기본 5, 권장 10)",
    )
    p.add_argument("--verify", action="store_true", help="유사도 테스트 (임계값 튜닝용)")
    p.add_argument("--add-samples", action="store_true", help="기존 프로필에 샘플 추가 (정확도 향상)")
    p.add_argument("--delete", action="store_true", help="프로필 삭제")
    return p.parse_args()


if __name__ == "__main__":
    args = _parse_args()

    if args.delete:
        delete_profile()
    elif args.verify:
        verify_test()
    elif args.add_samples:
        add_samples(num_samples=args.samples)
    else:
        register(name=args.name, num_samples=args.samples)
