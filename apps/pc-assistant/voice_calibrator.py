"""
Target speaker gate calibration tool.

This tool records owner / other-speaker / noise samples, scores them with the
current VoiceVerifier, and writes recommended verification settings to
data/voice_calibration.json.

No paid API or external token is used.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import sounddevice as sd

from app_runtime import data_dir
from config import CHANNELS, INPUT_DEVICE, SAMPLE_RATE
from voice_verifier import CALIBRATION_PATH, PROFILE_PATH, VoiceVerifier


OWNER_PROMPTS = [
    "아리아, 오늘 일정 알려줘.",
    "아리아, 내일 오전 알람 맞춰줘.",
    "오늘 브리핑해줘.",
    "지금 날씨랑 다음 일정 확인해줘.",
]

OTHER_PROMPTS = [
    "아리아, 오늘 일정 알려줘.",
    "내일 오전 알람 맞춰줘.",
    "오늘 브리핑해줘.",
]


def _record_sample(duration: float) -> np.ndarray:
    print(f"   [녹음 중... {duration:.1f}초]", end="", flush=True)
    audio = sd.rec(
        int(SAMPLE_RATE * duration),
        samplerate=SAMPLE_RATE,
        channels=CHANNELS,
        dtype="float32",
        device=INPUT_DEVICE,
    )
    sd.wait()
    print(" 완료")
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim > 1:
        arr = arr.mean(axis=1)
    return arr


def _score_audio(verifier: VoiceVerifier, audio: np.ndarray) -> dict[str, Any]:
    result = verifier.verify_target_speaker(audio, SAMPLE_RATE)
    return {
        "is_me": bool(result.is_me),
        "similarity": round(float(result.similarity), 4),
        "early_similarity": round(float(result.early_similarity), 4),
        "owner_ratio": round(float(result.owner_ratio), 4),
        "checked_windows": int(result.checked_windows),
    }


def _stats(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {
            "count": 0,
            "min": None,
            "p10": None,
            "median": None,
            "p90": None,
            "max": None,
        }
    arr = np.asarray(values, dtype=np.float32)
    return {
        "count": int(arr.size),
        "min": round(float(np.min(arr)), 4),
        "p10": round(float(np.percentile(arr, 10)), 4),
        "median": round(float(np.median(arr)), 4),
        "p90": round(float(np.percentile(arr, 90)), 4),
        "max": round(float(np.max(arr)), 4),
    }


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _recommend(samples: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    owner_scores = [float(item["similarity"]) for item in samples["owner"]]
    negative_items = samples["other"] + samples["noise"]
    negative_scores = [float(item["similarity"]) for item in negative_items]
    negative_ratios = [float(item["owner_ratio"]) for item in negative_items]

    owner_p10 = float(np.percentile(owner_scores, 10)) if owner_scores else 0.80

    if negative_scores:
        negative_max = max(negative_scores)
        negative_p90 = float(np.percentile(negative_scores, 90))
        if owner_p10 > negative_max + 0.04:
            threshold = (owner_p10 + negative_max) / 2.0
        else:
            threshold = min(owner_p10 - 0.02, negative_p90 + 0.05)
    else:
        threshold = owner_p10 - 0.04

    threshold = _clamp(threshold, 0.70, 0.90)
    fast_threshold = _clamp(threshold - 0.05, 0.65, threshold)

    if negative_ratios:
        neg_ratio_p90 = float(np.percentile(negative_ratios, 90))
        min_owner_ratio = _clamp(max(0.45, neg_ratio_p90 + 0.15), 0.35, 0.75)
    else:
        min_owner_ratio = 0.45

    return {
        "threshold": round(threshold, 3),
        "fast_threshold": round(fast_threshold, 3),
        "min_owner_ratio": round(min_owner_ratio, 3),
        "window_seconds": 1.6,
        "window_stride_seconds": 0.8,
        "max_windows": 6,
        "strict_mode": True,
    }


def _collect_group(
    verifier: VoiceVerifier,
    *,
    label: str,
    count: int,
    duration: float,
    prompts: list[str],
    instruction: str,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    if count <= 0:
        return results

    print(f"\n[{label}] {instruction}")
    for index in range(count):
        prompt = prompts[index % len(prompts)] if prompts else ""
        if prompt:
            print(f"   말할 문장: \"{prompt}\"")
        input("   Enter를 누르면 녹음합니다... ")
        audio = _record_sample(duration)
        score = _score_audio(verifier, audio)
        score["index"] = index + 1
        results.append(score)
        print(
            "   score="
            f"{score['similarity']:.3f}, early={score['early_similarity']:.3f}, "
            f"ratio={score['owner_ratio']:.2f}, pass={score['is_me']}"
        )
    return results


def run_calibration(args: argparse.Namespace) -> None:
    if not PROFILE_PATH.exists():
        print("등록된 음성 프로필이 없습니다. 먼저 voice_registrar.py로 목소리를 등록하세요.")
        sys.exit(1)

    verifier = VoiceVerifier()
    if not verifier.is_registered:
        print("화자 인증 모델을 사용할 수 없습니다. resemblyzer 설치와 프로필 상태를 확인하세요.")
        sys.exit(1)

    samples = {
        "owner": _collect_group(
            verifier,
            label="OWNER",
            count=args.owner_samples,
            duration=args.duration,
            prompts=OWNER_PROMPTS,
            instruction="등록자가 평소처럼 말합니다.",
        ),
        "other": _collect_group(
            verifier,
            label="OTHER",
            count=args.other_samples,
            duration=args.duration,
            prompts=OTHER_PROMPTS,
            instruction="가능하면 다른 사람이 같은 문장을 말합니다. 없으면 0개로 실행해도 됩니다.",
        ),
        "noise": _collect_group(
            verifier,
            label="NOISE",
            count=args.noise_samples,
            duration=args.duration,
            prompts=[""],
            instruction="아무 말도 하지 말고 방 소음만 녹음합니다.",
        ),
    }

    if len(samples["owner"]) < 2:
        print("본인 샘플이 너무 적어서 보정값을 추천하기 어렵습니다. owner 샘플을 2개 이상 녹음하세요.")
        sys.exit(1)

    stats = {
        "owner_similarity": _stats([float(item["similarity"]) for item in samples["owner"]]),
        "other_similarity": _stats([float(item["similarity"]) for item in samples["other"]]),
        "noise_similarity": _stats([float(item["similarity"]) for item in samples["noise"]]),
        "other_owner_ratio": _stats([float(item["owner_ratio"]) for item in samples["other"]]),
        "noise_owner_ratio": _stats([float(item["owner_ratio"]) for item in samples["noise"]]),
    }
    recommended = _recommend(samples)

    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "profile_path": str(PROFILE_PATH),
        "sample_rate": SAMPLE_RATE,
        "duration_sec": args.duration,
        "samples": samples,
        "stats": stats,
        "recommended": recommended,
    }

    data_dir().mkdir(parents=True, exist_ok=True)
    with open(CALIBRATION_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print("\n추천 설정")
    for key, value in recommended.items():
        print(f"   {key}: {value}")
    print(f"\n저장 완료: {CALIBRATION_PATH}")
    print("환경변수로 직접 지정하지 않으면 VoiceVerifier가 이 추천값을 자동으로 사용합니다.")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="ARIA target speaker gate calibration")
    parser.add_argument("--owner-samples", type=int, default=4, help="등록자 테스트 샘플 수")
    parser.add_argument("--other-samples", type=int, default=2, help="타인 음성 샘플 수")
    parser.add_argument("--noise-samples", type=int, default=2, help="무음/잡음 샘플 수")
    parser.add_argument("--duration", type=float, default=4.0, help="각 샘플 녹음 길이(초)")
    return parser.parse_args()


if __name__ == "__main__":
    run_calibration(_parse_args())
