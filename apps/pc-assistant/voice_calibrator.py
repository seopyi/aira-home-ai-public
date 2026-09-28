"""Measure and calibrate ARIA's real speaker gate in realistic room conditions."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from typing import Any

import numpy as np
import sounddevice as sd

from app_runtime import data_dir
from audio_input import VAD_COMPATIBLE_SAMPLE_RATES, choose_input_stream_config
from config import CHANNELS, INPUT_DEVICE, SAMPLE_RATE
from voice_profiles import CALIBRATION_PATH, VoiceProfileManager


OWNER_PROMPTS = [
    "아리아, 오늘 일정 브리핑해줘.",
    "아리아, 내일 오전 알람 맞춰줘.",
    "지금 날씨랑 다음 일정 확인해줘.",
    "오늘 할 일 목록을 차례대로 알려줘.",
]


def _record_sample(duration: float) -> tuple[np.ndarray, int]:
    stream = choose_input_stream_config(
        INPUT_DEVICE,
        requested_samplerate=SAMPLE_RATE,
        channels=CHANNELS,
        candidate_samplerates=VAD_COMPATIBLE_SAMPLE_RATES,
    )
    print(
        f"   [녹음 중 {duration:.1f}초 · {stream.device_name} · "
        f"{stream.samplerate}Hz]",
        end="",
        flush=True,
    )
    audio = sd.rec(
        int(stream.samplerate * duration),
        samplerate=stream.samplerate,
        channels=stream.channels,
        dtype="float32",
        device=stream.device,
    )
    sd.wait()
    print(" 완료")
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim > 1:
        arr = arr.mean(axis=1)
    return arr, int(stream.samplerate)


def _score_audio(manager: VoiceProfileManager, audio: np.ndarray, sample_rate: int) -> dict[str, Any]:
    result = manager.identify_detailed(
        audio,
        sample_rate,
        required_user_id=manager.owner_user_id,
    )
    return {
        "accepted": bool(result.accepted),
        "similarity": round(float(result.similarity), 4),
        "median_similarity": round(float(result.median_similarity), 4),
        "window_ratio": round(float(result.window_ratio), 4),
        "profile_margin": round(float(result.profile_margin), 4),
        "snr_db": round(float(result.snr_db), 2),
        "activity": round(float(result.activity), 4),
        "checked_windows": int(result.checked_windows),
        "reason": result.reason,
    }


def _stats(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {"count": 0, "min": None, "p10": None, "median": None, "p90": None, "max": None}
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
    positive = samples["owner_clean"] + samples["owner_noisy"]
    negative = samples["other"] + samples["media"] + samples["ambient"]
    positive_scores = [float(item["similarity"]) for item in positive]
    negative_scores = [float(item["similarity"]) for item in negative]
    positive_ratios = [float(item["window_ratio"]) for item in positive]
    negative_ratios = [float(item["window_ratio"]) for item in negative]

    owner_p10 = float(np.percentile(positive_scores, 10)) if positive_scores else 0.80
    negative_p90 = float(np.percentile(negative_scores, 90)) if negative_scores else 0.70
    if owner_p10 > negative_p90 + 0.04:
        threshold = (owner_p10 + negative_p90) / 2.0
    else:
        threshold = min(owner_p10 - 0.02, negative_p90 + 0.04)
    threshold = _clamp(threshold, 0.70, 0.90)

    owner_ratio_p10 = float(np.percentile(positive_ratios, 10)) if positive_ratios else 0.55
    negative_ratio_p90 = float(np.percentile(negative_ratios, 90)) if negative_ratios else 0.30
    ratio = _clamp(min(owner_ratio_p10 - 0.05, negative_ratio_p90 + 0.15), 0.35, 0.80)

    return {
        "threshold": round(threshold, 3),
        "fast_threshold": round(_clamp(threshold - 0.05, 0.65, threshold), 3),
        "min_owner_ratio": round(ratio, 3),
        "min_profile_margin": 0.025,
        "window_seconds": 1.6,
        "window_stride_seconds": 0.8,
        "max_windows": 6,
        "strict_mode": True,
    }


def _collect_group(
    manager: VoiceProfileManager,
    *,
    key: str,
    count: int,
    duration: float,
    instruction: str,
    prompts: list[str] | None = None,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    if count <= 0:
        return results

    print(f"\n[{key.upper()}] {instruction}")
    for index in range(count):
        prompt = prompts[index % len(prompts)] if prompts else ""
        if prompt:
            print(f"   말할 문장: \"{prompt}\"")
        input("   준비되면 Enter를 누르세요... ")
        audio, sample_rate = _record_sample(duration)
        score = _score_audio(manager, audio, sample_rate)
        score["index"] = index + 1
        results.append(score)
        print(
            f"   score={score['similarity']:.3f}, median={score['median_similarity']:.3f}, "
            f"voice_ratio={score['window_ratio']:.0%}, snr={score['snr_db']:.1f}dB, "
            f"pass={score['accepted']}"
        )
    return results


def _rate(samples: list[dict[str, Any]], expected: bool) -> float | None:
    if not samples:
        return None
    correct = sum(bool(item["accepted"]) is expected for item in samples)
    return correct / len(samples)


def run_calibration(args: argparse.Namespace) -> None:
    manager = VoiceProfileManager()
    if not manager.has_profiles:
        print("등록된 음성 프로필이 없습니다. 먼저 voice_registrar.py로 주인 목소리를 등록하세요.")
        sys.exit(1)

    samples = {
        "owner_clean": _collect_group(
            manager,
            key="owner clean",
            count=args.owner_samples,
            duration=args.duration,
            prompts=OWNER_PROMPTS,
            instruction="조용한 상태에서 주인이 평소 거리와 목소리로 말합니다.",
        ),
        "owner_noisy": _collect_group(
            manager,
            key="owner noisy",
            count=args.noisy_owner_samples,
            duration=args.duration,
            prompts=OWNER_PROMPTS,
            instruction="에어컨이나 유튜브를 평소 볼륨으로 켠 채 주인이 말합니다.",
        ),
        "other": _collect_group(
            manager,
            key="other speaker",
            count=args.other_samples,
            duration=args.duration,
            prompts=OWNER_PROMPTS,
            instruction="가능하면 다른 사람이 같은 문장을 말합니다. 불가능하면 --other-samples 0을 쓰세요.",
        ),
        "media": _collect_group(
            manager,
            key="media only",
            count=args.media_samples,
            duration=args.duration,
            instruction="주인은 말하지 말고 유튜브 대화나 노래만 재생합니다.",
        ),
        "ambient": _collect_group(
            manager,
            key="ambient only",
            count=args.noise_samples,
            duration=args.duration,
            instruction="아무도 말하지 말고 에어컨·키보드 등 방 소음만 둡니다.",
        ),
    }

    positives = samples["owner_clean"] + samples["owner_noisy"]
    negatives = samples["other"] + samples["media"] + samples["ambient"]
    if len(positives) < 3:
        print("본인 샘플이 너무 적습니다. clean+noisy 합계 3개 이상이 필요합니다.")
        sys.exit(1)

    recommended = _recommend(samples)
    true_accept_rate = _rate(positives, True)
    true_reject_rate = _rate(negatives, False)
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "profile_path": str(data_dir() / "voice_profiles.pkl"),
        "samples": samples,
        "stats": {
            key: {
                "similarity": _stats([float(item["similarity"]) for item in group]),
                "window_ratio": _stats([float(item["window_ratio"]) for item in group]),
                "snr_db": _stats([float(item["snr_db"]) for item in group]),
            }
            for key, group in samples.items()
        },
        "accuracy": {
            "owner_accept_rate": None if true_accept_rate is None else round(true_accept_rate, 4),
            "non_owner_reject_rate": None if true_reject_rate is None else round(true_reject_rate, 4),
            "positive_samples": len(positives),
            "negative_samples": len(negatives),
        },
        "recommended": recommended,
    }

    data_dir().mkdir(parents=True, exist_ok=True)
    with open(CALIBRATION_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print("\n측정 결과")
    print(f"   내 목소리 통과율: {(true_accept_rate or 0.0):.1%} ({len(positives)}개 샘플)")
    if negatives:
        print(f"   타인/미디어/소음 차단율: {(true_reject_rate or 0.0):.1%} ({len(negatives)}개 샘플)")
    else:
        print("   타인/미디어/소음 차단율: 측정 샘플 없음")

    print("\n추천 설정")
    for key, value in recommended.items():
        print(f"   {key}: {value}")
    print(f"\n저장 완료: {CALIBRATION_PATH}")
    print("다음 실행부터 메인 화자 게이트가 이 보정값을 자동으로 사용합니다.")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="ARIA real-world target-speaker accuracy calibration")
    parser.add_argument("--owner-samples", type=int, default=4, help="조용한 환경의 주인 샘플 수")
    parser.add_argument("--noisy-owner-samples", type=int, default=4, help="소음 속 주인 발화 샘플 수")
    parser.add_argument("--other-samples", type=int, default=2, help="다른 사람 발화 샘플 수")
    parser.add_argument("--media-samples", type=int, default=3, help="유튜브/노래만 재생한 샘플 수")
    parser.add_argument("--noise-samples", type=int, default=2, help="에어컨/키보드 등 주변 소음 샘플 수")
    parser.add_argument("--duration", type=float, default=4.0, help="각 샘플 녹음 길이(초)")
    return parser.parse_args()


if __name__ == "__main__":
    run_calibration(_parse_args())
